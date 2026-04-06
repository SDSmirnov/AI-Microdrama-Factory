"""Panel-by-panel rendering."""
import dataclasses
import logging
import math
import os
import re
from pathlib import Path
from typing import Optional

from PIL import Image

from lib.animation.prompt_builder import without_unseen
from lib.core.project import Project
from lib.core.prompts import BODY_AS_CARD, NO_LABEL_TEXT, actor_line, place_physics, scene_setting, spell_orientation, visual_facings
from lib.core.utils import atomic_write, is_portrait, orientation
from lib.llm.base import BaseLLM
from lib.studio.geometry.views.anchor_prompt import (
    _anchor_id, _anchor_visibility_block, _extract_camera_anchor_labels,
    _load_entrance_anchor_points,
)
from lib.studio.artist.render_utils import _load_scenes, _ref_label, _run_render_tasks, resolved_label
from lib.studio.continuity import lost_found
from lib.studio.geometry.views.view_catalog import ZOOM_VIEWS, _OUTDOOR_VIEWS, _ROOFTOP_VIEWS, _ROOM_VIEWS, _VEHICLE_VIEWS
from lib.studio.geometry.blocking.blocking import ROOM_BLOCKING_TITLE, blocking_mode, gate_line, parse_aspect
from lib.studio.geometry.blocking.blocking_sketch import (
    block_text, gated, label, layer_mode, mannequin_layer, on_view, panel_blocking, panel_sketch, gate_crop, gate_path,
)
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.annotation import far_block
from lib.studio.geometry.blocking.place_lines import place_block
from lib.studio.geometry.blocking.room_blocking import DUTCH_DEG
from lib.studio.refs.ref_resolver import resolve_panel_refs, scene_uses_prior_shot

logger = logging.getLogger(__name__)

# A/B switch: lean = the panel first, then the style minus what a single panel does not use or what contradicts it.
PANEL_PROMPT_ENV = 'AI_PANEL_PROMPT'
# 'Screenplay' covers a setting's 'Screenplay instructions' (Billionaire: seats under a wrong name); 'Composition
# Style' is stylist's camera_style, 'cinematic_fpov' everywhere: a first-person camera
LEAN_DROP = ('Grid Layout', 'Protagonist', 'Screenplay', 'Composition Style')
# the blocking block states scale, lens, frame sides and camera: these restate them otherwise (Camera Grammar's
# eyeline height and power cropping, Composition Rules' rule of thirds)
LEAN_DROP_BLOCKED = ('Spatial Language Protocol', 'Shot-Scale Palette', 'Camera Grammar', 'Composition Rules')
# image-stage lines a single panel overrides: FORMAT is the 9-panel grid, RESOLUTION the grid's master size
LEAN_DROP_LINES = ('FORMAT', 'RESOLUTION', 'ASPECT_RATIO')
LEAN_DROP_LINES_BLOCKED = ('CAMERA', 'LENS')  # a lens set and camera body against the block's computed lens
# the setting's Real-world anchor evidence: source quotes the screenplay checks against; lettering for an image model
_EVIDENCE = re.compile(r'(?m)^- \*\*Evidence\*\*:.*\n?')


def _drop_sections(text: str, headings: tuple[str, ...]) -> str:
    """text without its '## ' sections whose heading starts with one of headings."""
    parts = re.split(r'(?m)^(?=## )', text)
    return ''.join(p for p in parts if not p.startswith(tuple(f'## {h}' for h in headings)))


def _drop_lines(text: str, keys: tuple[str, ...]) -> str:
    """text without its 'KEY: …' lines."""
    return re.sub(rf"(?m)^\s*(?:{'|'.join(map(re.escape, keys))}):.*\n?", '', text)


def lean_preamble(preamble: str, blocked: bool) -> str:
    """The style, imagery and setting a single panel uses: AI_PANEL_PROMPT=lean."""
    text = _drop_sections(preamble, LEAN_DROP + (LEAN_DROP_BLOCKED if blocked else ()))
    return _EVIDENCE.sub('', _drop_lines(text, LEAN_DROP_LINES + (LEAN_DROP_LINES_BLOCKED if blocked else ())))


def panel_anchor_block_enabled() -> bool:
    """AI_PANEL_ANCHOR_BLOCK=0 drops the anchor block from panel render and QA prompts.

    The block never reached a model before 2026-11-13 (anchors were matched by display
    label, panels name them by id), so its effect on output is unmeasured: this switch
    is how to compare a panel with and without it.
    """
    return (os.getenv('AI_PANEL_ANCHOR_BLOCK', '1') or '1').strip().lower() not in ('0', 'false', 'no', 'off')


SKETCH_LABEL = '↑ IMAGE 1 — BLOCKING SKETCH: geometry only, see the BLOCKING block in the prompt.\n'
BACKGROUND_HEAD = ('IMAGE 1 — BACKGROUND: the panel\'s location, seen from the camera the mannequin layer (IMAGE 3) '
                   'is drawn from.\n')
LAYER_LABEL = ('↑ IMAGE 3 — MANNEQUIN LAYER: the coloured mannequins of the blocking sketch (IMAGE 2) laid over a '
               'light grey copy of IMAGE 1, drawn from IMAGE 1\'s own camera: each shape stands on the spot of the '
               'location where that person stands, at that size, hidden where the location\'s furniture is in front '
               'of them. It places people only: the panel\'s camera, lens and framing are IMAGE 2\'s, its colours and '
               'materials IMAGE 1\'s; draw no shape, colour or grey from it.\n')
LAYER_STEPS = ('RENDERING INSTRUCTIONS:\n'
               '1. First, place each person as their mannequin stands on the grey copy of the location (IMAGE 3): on '
               'that spot of IMAGE 1, at that size.\n'
               '2. Then, frame the shot to match the blocking sketch\'s camera (IMAGE 2): its position, lens, zoom and '
               'angle; the people keep the spots step 1 gave them.\n')


def _panel_blocking_context(scene: dict, panel: dict, project: 'Project', aspect_ratio: str,
                            with_sketch: bool = True) -> tuple[str, Image.Image | list | None, tuple[int, int] | None]:
    """(spatial prompt context, sketch, open gate): car blocking replaces the anchor block; room blocking joins it.
    The sketch is the blocking sketch, or in the mannequin-layer test (blocking_sketch.layer_mode) the labelled image
    parts: background view, blocking sketch, mannequin layer. A gated panel's sketch spans the gate render."""

    mode = blocking_mode()
    blocking = panel_blocking(panel, scene, project.character_info.get, aspect_ratio, project.character_images) if mode != 'off' else None
    anchors = '' if blocking and not isinstance(blocking, RoomBlocking) else _panel_anchor_context(panel, project)
    far = far_block(panel, project.character_info.get)
    if blocking is None:
        return ('\n'.join(filter(None, [place_block(panel, scene, project.character_info.get), anchors, far])), None,
                gated(panel, aspect_ratio))
    if gate := gated(panel, aspect_ratio, blocking):
        blocking = dataclasses.replace(blocking, gate=gate)
    sketch = None
    path = panel_sketch(blocking, project.ref_dir) if mode == 'sketch' and with_sketch else None
    if path:
        sketch = _copy(path)
        view = f'{blocking.location}-{blocking.suffix}' if isinstance(blocking, RoomBlocking) else ''
        if layer_mode() and view:
            png, view_label = _background_view(view, panel, scene, project)
            if not png:
                logger.info(f"    🎭 No mannequin layer: {view} has no PNG")
            elif not (layer := mannequin_layer(blocking, project.ref_dir)):
                logger.info(f"    🎭 No mannequin layer: {view}'s camera frames none of the panel's people")
            else:
                sketch = [BACKGROUND_HEAD, _copy(png), view_label,
                          sketch, SKETCH_LABEL.replace('IMAGE 1', 'IMAGE 2'), on_view(png, layer), LAYER_LABEL, LAYER_STEPS]
    logger.info(f"    🎭 Blocking: {label(blocking)}{' + sketch' if sketch else ''}{' (open gate)' if gate else ''}"
                f"{' + background + mannequin layer' if isinstance(sketch, list) else ''}")
    text = block_text(blocking, with_sketch=sketch is not None, image=2 if isinstance(sketch, list) else 1)
    return '\n'.join(filter(None, [text, anchors, far])), sketch, gate


def _background_view(view: str, panel: dict, scene: dict | None, project: 'Project') -> tuple[Path | str | None, str]:
    """(PNG, label) of the mannequin layer's background as the panel's refs show the view, its variation included; no
    PNG when the panel varies its place and the refs lack this view: the base picture would show the wrong state."""
    refs = resolve_panel_refs(panel, scene, project, include_prior_shot=False).refs
    if ref := next((r for r in refs if r.name == view), None):
        return ref.png_path, resolved_label(ref, ref.info.get('visual_desc') or ref.info.get('video_visual_desc', ''))
    if panel.get('location_variations'):
        return None, ''
    info = project.character_info.get(view, {})
    return project.character_images.get(view), _ref_label(view, info.get('type', 'Room'), info.get('visual_desc')
                                                          or info.get('video_visual_desc', ''))


def _copy(path) -> Image.Image:
    with Image.open(path) as img:
        img.load()
        return img.copy()


def _with_sketch(refs: list, sketch: Image.Image | list | None) -> list:
    """First, because the image model weights earlier references more. Labelled parts (the mannequin-layer test) go
    as they are, and a reference image they already carry (the background view: same label) leaves the refs."""
    if sketch is None:
        return refs
    if not isinstance(sketch, list):
        return [sketch, SKETCH_LABEL, *refs]
    carried = {p for p in sketch if isinstance(p, str)}
    kept = [r for i, r in enumerate(refs)
            if not (r in carried if isinstance(r, str) else i + 1 < len(refs) and refs[i + 1] in carried)]
    return [*sketch, *kept]


def _panel_camera_xy(panel: dict) -> tuple[float, float] | None:
    """The panel's camera in room coords, or None when absent or outside the room."""
    cam = (panel.get('camera_x'), panel.get('camera_y'))
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in cam):
        return float(cam[0]), float(cam[1])
    return None


def _panel_anchor_context(panel: dict, project: 'Project') -> str:
    """Return a filtered anchor visibility block for the panel's active location ref.

    Includes objects named in panel.state.anchor_refs plus any anchor referenced by
    panel.camera_position (annotated as the camera placement anchor).
    Reprojects to the view used in location_references.
    Empty string when anchor data is unavailable or AI_PANEL_ANCHOR_BLOCK=0.
    """
    if not panel_anchor_block_enabled():
        return ''
    anchor_refs = set(panel.get('state', {}).get('anchor_refs', []))

    all_suffixes = sorted(
        [s for s, _ in _ROOM_VIEWS + _VEHICLE_VIEWS + _OUTDOOR_VIEWS + _ROOFTOP_VIEWS] + list(ZOOM_VIEWS),
        key=len,
        reverse=True,
    )
    view_suffix = None
    loc_ref_name = None
    for ref_name in panel.get('location_references', []):
        for suffix in all_suffixes:
            if ref_name.endswith(f'-{suffix}'):
                view_suffix = suffix
                loc_ref_name = ref_name
                break
        if view_suffix:
            break

    if not view_suffix or not loc_ref_name:
        return ''

    # For View-From-Entrance (and View-Primary) anchor_points live on the ref itself;
    # for all other views they must be loaded from the canonical entrance sibling.
    anchor_points = (
        _load_entrance_anchor_points(loc_ref_name, view_suffix, project)
        or project.character_info.get(loc_ref_name, {}).get('anchor_points', {})
    )
    if not anchor_points:
        return ''

    camera_anchors = _extract_camera_anchor_labels(panel.get('camera_position', ''), anchor_points)
    include = anchor_refs | camera_anchors
    if not include:
        return ''

    filtered = dict(anchor_points)
    filtered['objects'] = [
        obj for obj in anchor_points.get('objects', [])
        if _anchor_id(obj) in include
    ]
    if not filtered['objects']:
        return ''

    return _anchor_visibility_block(filtered, view_suffix, frozenset(camera_anchors), _panel_camera_xy(panel))


def _build_panel_prompt(scene: dict, panel: dict, frame_type: str, prompts: dict, aspect_ratio: str = '9:16',
                        anchor_context: str = '', gate: tuple[int, int] | None = None) -> str:
    """Build a focused single-panel image generation prompt; `gate`: the open-gate aspect it is rendered at and cropped to
    aspect_ratio (blocking_sketch.gated)."""
    style_prompt = prompts.get('style', '')
    image_ratio = '{}:{}'.format(*gate) if gate else aspect_ratio
    single_panel_spec = f"Render a SINGLE {image_ratio} {orientation(image_ratio)} image. One panel only — no grid."
    imagery_prompt = prompts.get('imagery', '').replace('{grid_layout}', single_panel_spec)
    setting_context = prompts.get('setting', '')

    shown = without_unseen(panel)  # Pass 2 wrote lines for whom the blocking framed out, as the clip drops them
    if frame_type == 'start':
        visual = shown.get('visual_start', '')
    elif frame_type == 'end':
        visual = shown.get('visual_end', '')
    else:  # static
        visual = shown.get('visual_start') or shown.get('visual_end', '')
    visual = spell_orientation(visual, visual_facings(panel))

    tags = []
    if panel.get('hook_type') and panel['hook_type'] != 'none':
        tags.append(panel['hook_type'].upper())
    if panel.get('emotional_beat'):
        tags.append(panel['emotional_beat'])
    tag_str = f" [{' | '.join(tags)}]" if tags else ""

    # room blocking states the same positions, computed from the same poses: one copy is enough
    disposition_line = (f"\nDisposition: {panel['visual_disposition']}"
                        if panel.get('visual_disposition') and ROOM_BLOCKING_TITLE not in anchor_context else "")
    anchor_block = f"\n{anchor_context}" if anchor_context else ""

    far = {f['name'] for f in panel.get('far_refs') or []}  # no reference image: named, never by a ref to match
    actors_info = [
        actor_line(actor, actor.get('name', '') if actor.get('name') in far else actor.get('visual_ref') or actor.get('name', ''))
        for actor in panel.get('state', {}).get('actors', []) if actor.get('in_frame')
    ]
    actors_line = '\n'.join(actors_info)

    preamble = f"""{style_prompt}

{imagery_prompt}

{setting_context}
"""
    physics = place_physics(**panel.get('terrain') or {})[0]
    core = f"""{scene_setting(scene)}

Location: {scene['location']}{f'{chr(10)}{physics}' if physics else ''}

CONSISTENCY RULE: Maintain IDENTICAL face, hair, clothing, and body proportions as shown in the reference images.
{BODY_AS_CARD}
NO CAPTIONS. NO TEXT OVERLAYS. NO WATERMARKS. NO TEARS. NO SPITTING.
{NO_LABEL_TEXT}

Generate a SINGLE {orientation(image_ratio)} image ({image_ratio}) for:
Panel {panel['panel_index']} — {frame_type.upper()} frame{tag_str}

Actors: {actors_line}
Visual: {visual}{disposition_line}{anchor_block}
Camera / Lighting: {" | ".join(filter(None, [scene.get("camera_master", ""), scene.get("lighting_master", ""), panel.get("lights_and_camera", "")]))}

{gate_line(parse_aspect(aspect_ratio), gate) if gate else "**IMPORTANT: THIS IS VERTICAL PORTRAIT IMAGE, IT SHOULD BE VIEWED NORMALLY, WITHOUT ROTATION**" if is_portrait(aspect_ratio) else ""}
"""
    if os.getenv(PANEL_PROMPT_ENV) == 'lean':
        return f"{core}\n{lean_preamble(preamble, bool(anchor_context))}"
    return f"{preamble}\n{core}"


def _build_ref_contents(panel: dict, project: Project, scene: dict | None = None) -> tuple[list, list]:
    """Build reference image content parts for a panel.

    Image comes before its text annotation so the model sees the visual first.
    Returns (contents, opened_imgs) — caller must close opened_imgs after use.
    """
    roll = DUTCH_DEG if (panel.get('drama_requirements') or {}).get('camera_angle') == 'Dutch-angle' else 0.0
    resolved = resolve_panel_refs(panel, scene, project, "render")
    if not resolved.refs:
        return [], []

    contents = [
        "# Visual Reference Library\n"
        "IMPORTANT: Always prioritize the visual design from the provided images "
        "over your internal concepts."
    ]
    opened_imgs = []
    for ref in resolved.refs:
        info = ref.info.get('visual_desc') or ref.info.get('video_visual_desc', '')
        ref_type = ref.ref_type
        img = Image.open(ref.png_path)
        opened_imgs.append(img)
        if roll and ref_type in ('Location', 'Room', 'Outdoor') and not ref.inset and not ref.prior_shot:
            img = _dutch(img, roll)
            opened_imgs.append(img)
        contents.append(img)
        contents.append(resolved_label(ref, info))
    return contents, opened_imgs


def _dutch(img: Image.Image, deg: float) -> Image.Image:
    """Rolled `deg` clockwise and cropped to the largest frame of its own aspect inside the turned picture."""
    w, h = img.size
    c, s = math.cos(math.radians(deg)), abs(math.sin(math.radians(deg)))
    k = min(w / (w * c + h * s), h / (w * s + h * c))
    box = ((w - w * k) / 2, (h - h * k) / 2, (w + w * k) / 2, (h + h * k) / 2)
    return img.rotate(-deg, resample=Image.BICUBIC).crop(box).resize((w, h), Image.BICUBIC)


def make_panel_image(llm: BaseLLM, prompt: str, refs: list, aspect_ratio: str, image_size: str,
                     gate: tuple[int, int] | None) -> tuple[bytes | None, bytes | None]:
    """(panel PNG, the uncropped open-gate image or None): a gated panel renders at the gate's aspect and is cropped to
    aspect_ratio (blocking_sketch.gate_crop)."""
    if not gate:
        return llm.make_image(prompt, refs=refs, aspect_ratio=aspect_ratio, image_size=image_size), None
    full = llm.make_image(prompt, refs=refs, aspect_ratio='{}:{}'.format(*gate), image_size=image_size)
    return (gate_crop(full, aspect_ratio) if full else None), full


def _save_panel(out_path: Path, img_bytes: bytes, full: bytes | None) -> None:
    """The panel, and its open-gate image beside it; a stale one from an earlier gated render goes."""
    atomic_write(out_path, img_bytes)
    if full:
        atomic_write(gate_path(out_path), full)
    else:
        gate_path(out_path).unlink(missing_ok=True)


def _panel_image_size(config: dict) -> str:
    """Render resolution for a storyboard PANEL.

    Was hardcoded to '1K' while the project's own style block advertised
    "RESOLUTION: 2K / RENDER: Photorealistic 2K" — the style text and the
    actual render disagreed. A 1K 9:16 panel is 768x1360 (1.04 MP); the
    video model then receives a first frame SMALLER than its own 720p
    output and has to invent the detail.

    Measured cost curve (google/gemini-nano-banana-2.1, chat path):
        1K  (1.05 MP) $0.03490
        2K  (4.19 MP) $0.05172   1.48x the price for 4x the pixels
        4K (16.78 MP) $0.11487   3.29x the price for 16x the pixels

    So the default follows config['image_generation']['image_size'] (2K in
    the shipped presets, 1K in the CRAB test project) and can be overridden
    with AI_PANEL_IMAGE_SIZE.
    """
    env = (os.getenv('AI_PANEL_IMAGE_SIZE', '') or '').strip()
    if env:
        return env
    try:
        return ((config or {}).get('image_generation', {}) or {}).get(
            'image_size', '2K')
    except Exception:
        return '2K'


def _panel_output_path(project: Project, scene_id: int, panel_index: int, frame_type: str) -> Path:
    suffix = {'start': '_start', 'end': '_end', 'static': '_static'}[frame_type]
    return project.panels_dir / f"{scene_id:03d}_{panel_index:02d}{suffix}.png"


def _render_single_panel(
    scene: dict,
    panel: dict,
    scene_id: int,
    frame_type: str,
    aspect_ratio: str,
    project: Project,
    llm: BaseLLM,
    prompts: dict,
    config: dict,
    force: bool = False,
) -> bool:
    """Render one panel frame; True when a new image was written. An existing one is kept unless `force`
    (panel-by-panel-with-qa without --skip-existing re-renders: it re-judged the old image instead, Learning S3P6)."""
    out_path = _panel_output_path(project, scene_id, panel['panel_index'], frame_type)
    if out_path.exists() and not force:
        logger.info(f"  ⏭  Skip {out_path.name} (exists)")
        return False

    logger.info(f"  🎨 Rendering {out_path.name} ...")

    refs, opened_imgs = _build_ref_contents(panel, project, scene)

    # Cross-scene continuity anchor for the first panel of each scene
    if panel['panel_index'] == 1 and scene_id > 1:
        prev_panels = sorted(project.panels_dir.glob(f"{scene_id - 1:03d}_*_static.png"))
        if prev_panels:
            try:
                anchor_img = Image.open(prev_panels[-1])
                opened_imgs.append(anchor_img)
                refs.append(anchor_img)
                refs.append(
                    "↑ PREVIOUS SCENE TERMINAL FRAME — match character appearance "
                    "continuity (clothing, hair, build) from this frame.\n"
                )
            except Exception as e:
                logger.warning(f"  ⚠️  Could not load cross-scene anchor: {e}")

    anchor_context, sketch, gate = _panel_blocking_context(scene, panel, project, aspect_ratio)
    refs = _with_sketch(refs, sketch)
    prompt_text = _build_panel_prompt(scene, panel, frame_type, prompts, aspect_ratio, anchor_context, gate)

    try:
        img_bytes, full = make_panel_image(llm, prompt_text, refs, aspect_ratio, _panel_image_size(config), gate)
        if img_bytes:
            _save_panel(out_path, img_bytes, full)
            logger.info(f"    ✅ Saved {out_path}")
            return True
        logger.error(f"    ❌ Empty response for {out_path.name}")
    except Exception as e:
        logger.error(f"    ❌ Failed {out_path.name}: {e}")
    finally:
        for img in opened_imgs:
            img.close()
    return False


def render_panels(
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    project: Project,
    scene_filter: Optional[int] = None,
    panel_filter: Optional[int] = None,
):
    """Render individual panel images from animation_metadata.json (single source of truth)."""
    logger.info("\n🎬 PANEL RENDER: Generating individual panel images...")

    scenes = _load_scenes(project)
    if not scenes:
        logger.warning("  ⚠️  No scenes found in animation_metadata.json or per-episode refined JSONs")
        return

    aspect_ratio = config['image_generation'].get('aspect_ratio', '9:16')
    lost_found.dress(scenes, project.ref_dir, project.character_info.get, aspect_ratio)

    if scene_filter is not None:
        scenes = [s for s in scenes if s.get('scene_id') == scene_filter]

    scene_groups = []
    for scene in scenes:
        sid = scene['scene_id']
        panels = sorted(scene.get('panels', []),
                        key=lambda p: p.get('panel_index') if isinstance(p.get('panel_index'), int) else 0)
        if panel_filter is not None:
            panels = [p for p in panels if p.get('panel_index') == panel_filter]
        tasks = [(scene, panel, sid, 'static', aspect_ratio) for panel in panels]
        if tasks:
            scene_groups.append((scene, tasks))

    if not scene_groups:
        return

    task_count = sum(len(tasks) for _, tasks in scene_groups)
    logger.info(f"  📋 {task_count} panel frame(s) to render.")
    render = lambda t: _render_single_panel(*t, project=project, llm=llm, prompts=prompts, config=config)
    describe = lambda t: f"scene {t[2]} panel {t[1].get('panel_index')}"
    if not any(scene_uses_prior_shot(scene) for scene, _ in scene_groups):
        _run_render_tasks(render, [t for _, tasks in scene_groups for t in tasks], describe,
                          project.image_workers)
        return
    for scene, tasks in scene_groups:
        if scene_uses_prior_shot(scene):
            logger.info(f"  🔗 Scene {scene['scene_id']}: prior-shot details refs enabled — rendering sequentially")
            _run_render_tasks(render, tasks, describe, 1)
        else:
            _run_render_tasks(render, tasks, describe, project.image_workers)


def render_extra_panel(
    scene: dict,
    panel: dict,
    out_path: Path,
    aspect_ratio: str,
    project: "Project",
    llm: "BaseLLM",
    prompts: dict,
    config: dict,
):
    """Render a single extra panel to an arbitrary output path.

    Reuses the same prompt/ref building logic as normal panel rendering,
    but writes to *out_path* instead of the canonical panels/ directory.
    """
    if out_path.exists():
        logger.info(f"  ⏭  Skip {out_path.name} (exists)")
        return

    out_path.parent.mkdir(parents=True, exist_ok=True)
    logger.info(f"  🎨 Rendering extra panel → {out_path} ...")

    refs, opened_imgs = _build_ref_contents(panel, project, scene)
    anchor_context, sketch, gate = _panel_blocking_context(scene, panel, project, aspect_ratio)
    refs = _with_sketch(refs, sketch)
    prompt_text = _build_panel_prompt(scene, panel, 'static', prompts, aspect_ratio, anchor_context, gate)

    try:
        img_bytes, full = make_panel_image(llm, prompt_text, refs, aspect_ratio, _panel_image_size(config), gate)
        if img_bytes:
            _save_panel(out_path, img_bytes, full)
            logger.info(f"    ✅ Saved {out_path}")
        else:
            logger.error(f"    ❌ Empty image response for {out_path.name}")
    except Exception as e:
        logger.error(f"    ❌ Failed to render {out_path.name}: {e}")
    finally:
        for img in opened_imgs:
            img.close()
