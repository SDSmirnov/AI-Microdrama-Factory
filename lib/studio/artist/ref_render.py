"""Reference portrait rendering."""
import json
import logging
import re
from pathlib import Path

from PIL import Image

from lib.core.project import Project
from lib.core.prompts import NO_LABEL_TEXT, cast_look
from lib.core.utils import atomic_write, ref_jsons, safe_name
from lib.llm.base import BaseLLM
from lib.studio.artist.room_views import zoom_crop_image
from lib.studio.geometry.views.anchor_prompt import _anchor_visibility_block, _load_entrance_anchor_points
from lib.studio.geometry.views.view_catalog import (
    ZOOM_FACTOR, ZOOM_VIEWS, _OUTDOOR_VIEWS, _ROOFTOP_VIEWS, _ROOM_VIEWS, _VIEW_RENDER_CONSISTENCY, _X_AXIS_VIEWS,
    _Y_AXIS_VIEWS, rooftop,
)
from lib.studio.geometry.views.view_geometry import OUTDOOR_ASPECT, _parse_room_dims, _view_aspect_ratio
from lib.studio.geometry.rooms.street_rules import LANDMARKS
from lib.studio.geometry.rooms.view_rules import view_rule
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_geometry import WALL_INSET_M
from lib.studio.geometry.views.view_refs import style_anchor_png, compose_render_desc, with_sun, with_design
from lib.studio.qa.portrait_critic import correction, missing_traits, summary, worth_a_render

logger = logging.getLogger(__name__)

# prompts.OWN_FACE for the image model, which draws what it is told not to: no stock figure is named
KEEP_FACE = ("The face is this person's own: every feature described above plain to see, with its asymmetry, marks and "
             "age, never smoothed or beautified away.")

STYLE_ANCHOR_RULE = ("match its materials, colours, wear, lighting fixtures, era and design language. Not its layout, "
                     "objects, camera or size: this is a different place.")

# A "BEHIND THE CAMERA:" list: its bullet lines only, never past a blank line.
_BEHIND_BLOCK_RE = re.compile(
    r'(?:^|\n\n)[ \t]*(?:BEHIND THE CAMERA|Behind the camera)\b[^\n]*:\n'
    r'(?:[ \t]*[-*•][^\n]*(?:\n|$))+',
)
# One sentence or wall line about what is behind the camera: never crosses a newline or a sentence end (no re.S);
# a decimal such as 0.5m is not an end (\.(?=\d)).
_BEHIND_SENTENCE_RE = re.compile(
    r'(?:^|(?<=[.!?])[ \t]+|\n[ \t]*)'
    r'(?:(?:ENTRANCE|FAR|LEFT|RIGHT)[ \t]+WALL[^\n.]{0,40}?)?'
    r'(?:BEHIND THE CAMERA|Behind the camera)\b'
    r'(?:[^.\n]|\.(?=\d))*\.?',
)
_WIDE_SHOT_LEAD_RE = re.compile(r'\b(?:Architectural interior\s+)?[Ww]ide shot\b')


def _clean_room_render_desc(desc: str, view_suffix: str | None) -> str:
    raw = (desc or '').strip()
    cleaned = _BEHIND_BLOCK_RE.sub('\n\n', raw)
    cleaned = _BEHIND_SENTENCE_RE.sub('', cleaned)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
    if len(raw) >= 120 and len(cleaned) < max(60, int(len(raw) * 0.35)):
        logger.warning(
            "  ⚠️  _clean_room_render_desc stripped too much (%d -> %d chars); keeping original",
            len(raw), len(cleaned),
        )
        cleaned = raw
    if view_suffix and view_suffix != 'View-From-Entrance':
        cleaned = _WIDE_SHOT_LEAD_RE.sub('Rectilinear 1-point perspective interior photograph', cleaned, count=2)
    return cleaned

def _render_single_ref(char: dict, config: dict, project: Project, llm: BaseLLM,
                       force: bool = False, output_path: Path | None = None, look: str = '', fix: str = ''):
    """`look`: the style's Cast Look, `fix`: what the last render got wrong; characters only."""
    name = char['name']
    sname = safe_name(name)
    png_path = project.ref_dir / f"{sname}.png"
    target_path = Path(output_path) if output_path else png_path

    # A staged render (output_path) must not be skipped because the live PNG
    # already exists — that is the whole point of staging a candidate.
    if output_path is None and png_path.exists() and not force:
        logger.info(f"  ⏭  Skip {name} (PNG exists)")
        return png_path

    logger.info(f"  🎬 Rendering reference: {name}")

    view_suffix = next(
        (s for s, _ in _ROOM_VIEWS + _OUTDOOR_VIEWS + _ROOFTOP_VIEWS if name.endswith(f'-{s}')),
        None,
    ) or next((z for z in sorted(ZOOM_VIEWS, key=len, reverse=True) if name.endswith(f'-{z}')), None)

    refs = []
    opened_imgs = []
    truth_labels: list[str] = []
    plan_sketch = False

    ref_type = char.get('type', 'Character')
    style_ref = char.get('style_reference', '')
    is_room = ref_type.lower() == 'room' and bool(view_suffix)
    is_outdoor_view = ref_type.lower() == 'outdoor' and bool(view_suffix)
    aerial = is_outdoor_view and view_suffix == 'View-Primary' and rooftop(name)  # no station: from above
    place, solids = ('roof', 'the roof deck, its parapets') if aerial else ('place', 'its ground')

    if is_room:
        # Room views have an explicit truth hierarchy:
        #   VFE  → no refs (base truth)
        #   VTE  → VFE only (second truth), plus the VTE sketch when a floor plan exists
        #   rest → sketch + VFE + VTE
        base = name[: -(len(view_suffix) + 1)]
        vfe_png = project.ref_dir / f"{safe_name(base + '-View-From-Entrance')}.png"
        vte_png = project.ref_dir / f"{safe_name(base + '-View-To-Entrance')}.png"
        sketch_png = project.ref_dir / f"{safe_name(name)}.sketch.png"
        has_plan = bool(char.get('floor_plan'))
        if not has_plan:
            vfe_json = project.ref_dir / f"{safe_name(base + '-View-From-Entrance')}.json"
            try:
                has_plan = bool(json.loads(vfe_json.read_text(encoding='utf-8')).get('floor_plan'))
            except (OSError, ValueError):
                pass

        def _attach(path: Path, label: str) -> None:
            img = Image.open(path)
            opened_imgs.append(img)
            refs.append(img)
            refs.append(label)

        if view_suffix == 'View-To-Entrance':
            index = 1
            if has_plan and sketch_png.exists():
                _attach(
                    sketch_png,
                    "IMAGE 1 — 3D PERSPECTIVE GEOMETRY LOCK of this exact 180° camera: strict 1-point rectilinear "
                    "geometry lock. Match its camera angle, lens, perspective, occlusion and every object's placement "
                    "and clear floor gaps; replace all wireframe lines and flat fills with photorealistic materials "
                    "and lighting — NEVER render a floor plan, CAD diagram, dimension lines or text labels.\n",
                )
                plan_sketch = True
                index = 2
            if vfe_png.exists():
                _attach(
                    vfe_png,
                    f"IMAGE {index} — BASE TRUTH (View-From-Entrance): the same room seen "
                    "from the entrance. Keep every material, fixture, object identity "
                    "and object count identical. Only the camera has turned 180°.\n",
                )
                truth_labels.append('View-From-Entrance')
        elif view_suffix == 'View-From-Entrance':
            if plan_sketch := bool(char.get('floor_plan') and sketch_png.exists()):
                _attach(
                    sketch_png,
                    "IMAGE 1 — 3D PERSPECTIVE GEOMETRY LOCK of this exact camera: match camera angle, lens, "
                    "perspective, occlusion and every object's position, footprint and height; replace all wireframe "
                    "lines and flat fills with photorealistic materials and lighting — NEVER render a floor plan, "
                    "CAD diagram, dimension lines or text labels.\n",
                )
        else:
            index = 1
            if sketch_png.exists():
                _attach(
                    sketch_png,
                    "IMAGE 1 — GEOMETRY & FRAMING LOCK: strict 1-point rectilinear camera perpendicular (90°) to the "
                    "opposite wall. Match its exact camera frustum, horizon, verticals, frame-edge cropping, occlusion, "
                    "object placement, and clear floor gaps between furniture; NEVER pull back or rotate into a corner "
                    "view. Ignore its lines and flat fills.\n",
                )
                index = 2
            if vfe_png.exists():
                _attach(
                    vfe_png,
                    f"IMAGE {index} — BASE TRUTH (View-From-Entrance): authoritative "
                    "for wall, floor, ceiling, fixture and furniture materials, colors, "
                    "lighting and object count.\n",
                )
                truth_labels.append('View-From-Entrance')
                index += 1
            if vte_png.exists():
                _attach(
                    vte_png,
                    f"IMAGE {index} — SECOND TRUTH (View-To-Entrance): authoritative "
                    "for the entrance wall, door, and details that are behind the camera "
                    "in the base-truth view. Match it exactly where it shows the same "
                    "elements.\n",
                )
                truth_labels.append('View-To-Entrance')

        # Legacy fallback: old room JSONs may only carry style_reference.
        if not refs and style_ref and style_ref != name:
            ref_png = project.ref_dir / f"{safe_name(style_ref)}.png"
            if ref_png.exists():
                img = Image.open(ref_png)
                opened_imgs.append(img)
                refs.append(img)
                refs.append(
                    f"↑ Visual style reference for \"{style_ref}\" — match this aesthetic.\n"
                )
    elif (aerial or (is_outdoor_view and view_suffix == 'View-Primary' and char.get('floor_plan'))) and (sketch_png := project.ref_dir / f"{safe_name(name)}.sketch.png").exists():
        img = Image.open(sketch_png)  # the place's size and layout from its anchors
        opened_imgs.append(img)
        refs += [img, f"IMAGE 1 — PLAN SKETCH of this exact camera: the {place} from its anchors. Match camera angle, "
                      f"lens, perspective, the {place}'s size and every object's position, footprint and height; ignore "
                      "its lines and flat colours.\n"]
        plan_sketch = True
    elif is_outdoor_view and view_suffix in ZOOM_VIEWS:
        parent_suffix = ZOOM_VIEWS[view_suffix]
        parent_name = char.get('zoom_of') or f"{name[: -(len(view_suffix) + 1)]}-{parent_suffix}"
        parent_png = project.ref_dir / f"{safe_name(parent_name)}.png"
        sketch_png = project.ref_dir / f"{safe_name(name)}.sketch.png"
        if parent_png.exists():
            factor = float(char.get('zoom_factor') or ZOOM_FACTOR)
            crop = zoom_crop_image(parent_png, factor)
            opened_imgs.append(crop)
            refs += [crop, f"IMAGE 1 — {factor:g}× CENTRE CROP OF {parent_name}: exact camera, framing, geometry, "
                           f"structures, materials, colours and lighting. Reproduce this exact crop at high resolution "
                           f"— keep every seat row, bench, opening, tower, angle and proportion identical; only sharpen "
                           f"and resolve detail at twice the scale.\n"]
            if sketch_png.exists():
                img = Image.open(sketch_png)
                opened_imgs.append(img)
                refs += [img, f"IMAGE 2 — {factor:g}× ZOOMED LAYOUT SKETCH: confirms the exact zoomed frustum and "
                              f"object positions; ignore its lines and flat fills.\n"]
        else:
            logger.warning(f"    ⚠️  {name}: parent PNG {parent_png.name} missing — rendering from style_reference/text")
            if sketch_png.exists():
                img = Image.open(sketch_png)
                opened_imgs.append(img)
                refs += [img, "IMAGE 1 — LAYOUT SKETCH: match camera angle, perspective, occlusion and object "
                              "placement; ignore its lines and gray fills.\n"]
            if style_ref and style_ref != name and (ref_png := project.ref_dir / f"{safe_name(style_ref)}.png").exists():
                img = Image.open(ref_png)
                opened_imgs.append(img)
                refs += [img, f"↑ Visual style reference for \"{style_ref}\" — match this aesthetic.\n"]
    elif style_ref and style_ref != name:
        sketch_png = project.ref_dir / f"{safe_name(name)}.sketch.png"
        if ref_type.lower() == 'outdoor' and sketch_png.exists():  # derived outdoor views: geometry from the sketch
            img = Image.open(sketch_png)
            opened_imgs.append(img)
            refs += [img, "IMAGE 1 — LAYOUT SKETCH: match camera angle, perspective, occlusion and object placement; "
                          "ignore its lines and gray fills.\n"]
        ref_png = project.ref_dir / f"{safe_name(style_ref)}.png"
        if ref_png.exists():
            img = Image.open(ref_png)
            opened_imgs.append(img)
            refs.append(img)
            refs.append(
                f"↑ SAME PERSON: \"{style_ref}\" — keep the face and hair IDENTICAL, aged as the description "
                f"below says when it gives another age; the outfit and accessories are the description's alone: "
                f"nothing of this image's clothing or its colours carries over.\n"
                if style_ref == char.get('character_ref') else
                f"↑ Visual style reference for \"{style_ref}\" — match this aesthetic.\n"
            )

    style_anchor = None
    if view_suffix in ('View-From-Entrance', 'View-Primary') and (is_room or is_outdoor_view):
        if style_anchor := style_anchor_png(project, char):
            img = Image.open(style_anchor)
            opened_imgs.append(img)
            refs += [img, f"IMAGE {len(refs) // 2 + 1} — STYLE ANCHOR ({char['style_anchor']}, another place of the "
                          f"same {char.get('complex') or 'complex'}): {STYLE_ANCHOR_RULE}\n"]
        elif char.get('style_anchor'):
            logger.warning(f"    ⚠️  {name}: style anchor {char['style_anchor']} has no passed image — "
                           "styled by the shared design text alone")

    anchor_points: dict = {}
    framing_note = ''
    room_height = None
    if ref_type.lower() == 'room' and view_suffix:
        # Prefer anchor_points.room_m as the authoritative dimension source
        anchor_points = char.get('anchor_points') or _load_entrance_anchor_points(name, view_suffix, project)
        room_m = anchor_points.get('room_m') if anchor_points else None
        if isinstance(room_m, (list, tuple)) and len(room_m) >= 2:
            dims_t: tuple[float, float] | None = (float(room_m[0]), float(room_m[1]))
        else:
            dims_raw = char.get('room_dims')
            dims_t = (
                (float(dims_raw[0]), float(dims_raw[1]))
                if isinstance(dims_raw, (list, tuple)) and len(dims_raw) == 2
                else _parse_room_dims(char.get('visual_desc', ''))
            )
        room_height, _ = resolve_room_height_m(
            anchor_points, char.get('visual_desc', '')
        )
        ref_aspect = _view_aspect_ratio(view_suffix, dims_t, config, room_height)
        horizontal = None
        if dims_t:
            if view_suffix in _Y_AXIS_VIEWS:
                horizontal = dims_t[0]
            elif view_suffix in _X_AXIS_VIEWS:
                horizontal = dims_t[1]
        if horizontal:
            framing_note = (
                f"FRAMING: this view faces a {horizontal:.1f} m wide, "
                f"{room_height:.1f} m high wall — compose for the {ref_aspect} "
                "frame, not the film's vertical format. "
            )
    elif is_outdoor_view:
        anchor_points = char.get('anchor_points') or _load_entrance_anchor_points(name, view_suffix, project)
        ref_aspect = OUTDOOR_ASPECT
    else:
        ref_aspect = config.get('reference_characters', {}).get('ref_aspect_ratio', '3:4')

    anchor_block = (
        _anchor_visibility_block(
            anchor_points, view_suffix,
            camera_inset_m=WALL_INSET_M if ref_type.lower() == 'room' else 0.0,
            room_height_m=room_height,
        )
        if anchor_points and view_suffix and not aerial else ''  # the station's visibility; the aerial sees it all
    )

    if is_room or is_outdoor_view:
        source_char = (
            {**char, 'visual_desc': _clean_room_render_desc(char.get('visual_desc', ''), view_suffix)}
            if is_room else char
        )
        render_desc = with_sun(project, name, compose_render_desc(source_char), anchor_points, view_suffix)
    else:
        render_desc = with_design(char, char.get('visual_desc', ''))

    if char.get('setting'):  # a ref of another era or world (bible casting): the description alone may not say so
        render_desc = f"SETTING: {char['setting']}. {render_desc}"

    if ref_type.lower() in ('room', 'vehicle'):
        if is_room and view_suffix == 'View-From-Entrance' and refs:
            consistency_rules = (
                "GEOMETRY CONTRACT: IMAGE 1 is a 3D perspective massing guide seen from this exact camera. "
                "Walls, openings and furniture stand exactly where it places them, rendered as a finished "
                "photorealistic interior photograph (never a sketch, blueprint or floor plan) with materials, "
                "colours and lighting from the description. " if plan_sketch else ''
            ) + (
                "STYLE CONTRACT: the style anchor gives only the look; the layout is this description's. "
                if style_anchor else ''
            )
        elif is_room and view_suffix != 'View-From-Entrance':
            spatial = _VIEW_RENDER_CONSISTENCY.get(view_suffix, '')
            if view_suffix == 'View-To-Entrance':
                truth_contract = (
                    "TRUTH CONTRACT: the attached View-From-Entrance image is the base truth. "
                    "Strict 1-point rectilinear perspective perpendicular (90°) to the entrance wall. "
                    "This is a 180-degree turn: left and right are SWAPPED, and directional floor/rug/ceiling "
                    "patterns rotate 180°. Preserve the identity, material, door hinge/swing and count of visible "
                    "objects; keep bare wall segments empty — never invent extra doors, coat racks or side tables. "
                    + ("Follow IMAGE 1 for exact framing, occlusion and floor spacing. " if plan_sketch else "")
                )
            else:
                truth_contract = (
                    "TRUTH & FRAMING CONTRACT: IMAGE 1 (sketch) locks the exact 1-point rectilinear camera frustum "
                    "(optical axis 90° perpendicular to the opposite wall, horizontal wall lines parallel to frame "
                    "edges, zero diagonal corner yaw) and floor gaps between objects. View-From-Entrance defines "
                    "materials, colors, lighting and far/side furniture; View-To-Entrance defines only the entrance "
                    "wall and door. Preserve object identity and count ONLY for items visible inside IMAGE 1's "
                    "frustum — objects cropped out or absent in IMAGE 1 MUST stay outside the frame (NEVER pull back "
                    "or angle into a corner to fit them). Rotate directional rug patterns, floor stripes, ceiling "
                    "beams/lamps and window light by 90°/180° with the camera — never paste 2D screen orientation "
                    "from View-From-Entrance. Closed inventory: never invent extra doors, racks or tables. "
                )
            consistency_rules = truth_contract + spatial
        elif refs and view_suffix:
            consistency_rules = _VIEW_RENDER_CONSISTENCY.get(view_suffix, (
                "MATERIAL MATCH: ALL shared architectural elements must be identical to the style reference — "
                "wall surfaces, floor finish, ceiling, lighting fixtures, furniture."
            ))
        elif refs:
            consistency_rules = (
                "MATERIAL MATCH: ALL shared architectural elements must be identical to the style reference — "
                "wall surfaces, floor finish, ceiling, lighting fixtures, furniture."
            )
        else:
            consistency_rules = ""
        prompt_text = (
            f"CINEMATIC ENVIRONMENT REFERENCE: {name}. "
            f"{render_desc}. "
            f"{anchor_block}"
            f"{framing_note}"
            f"Architectural photography, empty — no people, 8k. "
            # the description sets the light (time of day, lamps, windows); studio light flattened it
            f"LIGHTING exactly as described above — no added studio lights, no flat fill that erases it. "
            f"SINGLE IMAGE, single camera angle. "
            f"Show ONLY what is directly visible from this exact camera position within the described walls. "
            f"DO NOT show adjacent rooms, pools, corridors, or any space beyond the walls. "
            f"DO NOT add glass walls, mirrors, or openings not explicitly described. "
            f"DO NOT invent furniture, objects, or architectural features not listed above. "
            f"{view_rule(view_suffix)} {NO_LABEL_TEXT} "
            f"{consistency_rules}"
        )
    elif is_outdoor_view:
        prompt_text = (
            f"CINEMATIC LOCATION REFERENCE: {name}. "
            f"{render_desc}. "
            f"{anchor_block}"
            + (f"GEOMETRY CONTRACT: the attached sketch is the {place}'s plan seen from this camera; {solids} and every "
               "object stand exactly where and as large as it draws them. " if plan_sketch else '')
            + (f"Location-scout photograph from {'the elevated camera described' if rooftop(name) else 'eye height'}, "
               "empty — no people, no moving traffic. "
               if char.get('ground') is not False else  # open sky, space or water: nothing to stand on
               "Background plate of the open expanse itself, seen from where the action floats: nothing underfoot at "
               "the camera, distant ground only as described; empty — no people, no craft. ")
            + "SINGLE IMAGE, single camera angle. "
            "DO NOT invent buildings, landmarks or street furniture not described above. "
            f"{'' if aerial else view_rule(view_suffix)} {NO_LABEL_TEXT} "
            # the truth view decides the place's look; derived views copy it and must not add landmarks it lacks
            f"{LANDMARKS + ' ' if view_suffix == 'View-Primary' and not aerial and char.get('ground') is not False else ''}"
            f"{_VIEW_RENDER_CONSISTENCY.get(view_suffix, '') if refs and not style_anchor else ''}"
        )
    else:
        heads = char.get('headcount') or 1
        group = f' of all {heads} people side by side' if heads > 1 else ''
        prompt_text = (
            f"CINEMATIC REFERENCE FOR {char['type']}: {name}. "
            f"{render_desc}. "
            # The "no text / no sheet" clause is measured (CRAB probes, 2026-11-11): without it
            # minimax-h3-image returns a character SHEET with lettering and an inset face crop,
            # which is then fed to panels and clips as if it were a portrait.
            + ("Full-height figure, head to toe in frame, neutral expression, uniform lighting, 8k. "
               f"ONE single full-body photographic portrait{group} on a plain dark studio backdrop. "
               "No text anywhere, no labels, no character sheet, no panels, no inset crops. "
               f"{KEEP_FACE} {look} {fix}"
               if ref_type.lower() == 'character' else
               f"The whole {ref_type.lower()} in frame, product photograph on a plain neutral studio backdrop, "
               "soft even light, 8k. No people, no hands, no text anywhere, no labels.")
        )

    try:
        img_bytes = llm.make_image(prompt_text, refs=refs, aspect_ratio=ref_aspect, image_size="1K")
        if img_bytes:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(target_path, img_bytes)
            if output_path is None:
                project.character_images[name] = str(png_path)
            logger.info(f"    ✅ Saved {target_path}")
            return target_path
        logger.error(f"    ❌ Empty response for {name}")
        return None
    except Exception as e:
        logger.error(f"    ❌ Failed to render {name}: {e}")
        return None
    finally:
        for img in opened_imgs:
            img.close()


def _topo_sort_refs(to_render: list) -> list:
    """Sort (char, json_path) pairs so style_reference dependencies render before dependents."""
    by_name = {c['name']: (c, jp) for c, jp in to_render}
    visited: set = set()
    result: list = []

    def visit(name: str) -> None:
        if name in visited:
            return
        visited.add(name)
        pair = by_name.get(name)
        if pair is None:
            return
        dep = pair[0].get('style_reference', '')
        if dep and dep != name and dep in by_name:
            visit(dep)
        result.append(pair)

    for name in list(by_name):
        visit(name)
    return result


def _checked_portrait(char: dict, png: Path, config: dict, project: Project, llm: BaseLLM, judge: BaseLLM,
                      look: str) -> list[dict]:
    """Judge a base look's new portrait against its card and render it once more when it lost a trait; the one that
    lost fewer stays. → the traits still missing."""
    def judged(path: Path) -> list[dict] | None:
        return missing_traits(judge, path, char.get('visual_desc', ''), look)

    missing = judged(png)
    if not worth_a_render(missing):
        return missing or []
    logger.warning(f"  🎭 {char['name']}: portrait lost {summary(missing)} — rendering once more")
    second = png.with_suffix('.retake.png')
    try:
        if _render_single_ref(char, config, project, llm, output_path=second, look=look, fix=correction(missing)) \
                and (still := judged(second)) is not None and len(still) < len(missing):
            second.replace(png)
            missing = still
    finally:
        second.unlink(missing_ok=True)
    if missing:
        logger.warning(f"  ⚠️  {char['name']}: portrait still without {summary(missing)}")
    return missing


def render_character_refs(prompts: dict, config: dict, llm: BaseLLM, project: Project,
                          no_rooms: bool = False,
                          types: set[str] | None = None, judge: BaseLLM | None = None):
    """Render missing character reference portraits from ref_dir/*.json.

    no_rooms leaves Room and Outdoor views to room-views: its truth chain renders them from sketches
    and QA-gates them; a render here would skip both. judge: the vision model that checks new portraits against their
    cards (portrait_critic); without one they are taken as rendered.
    """
    logger.info("\n🎭 RENDER REFS: Generating missing character reference portraits...")

    to_render = []
    for json_path in ref_jsons(project.ref_dir):
        try:
            char = json.loads(json_path.read_text(encoding='utf-8'))
            name = char.get('name', '')
            if not name:
                continue
            if no_rooms and char.get('type') in ('Room', 'Outdoor'):
                continue
            if types and char.get('type') not in types:
                continue
            png_missing = not (project.ref_dir / f"{safe_name(name)}.png").exists()
            if png_missing or char.get('needs_regenerate'):
                to_render.append((char, json_path))
        except Exception as e:
            logger.warning(f"  ⚠️  Could not read {json_path}: {e}")

    if not to_render:
        logger.info("  ✅ All character references already rendered.")
        return

    to_render = _topo_sort_refs(to_render)
    logger.info(f"  📋 {len(to_render)} references to render.")
    failed, look = [], cast_look(prompts.get('style', ''))
    for c, json_path in to_render:
        png = _render_single_ref(c, config, project, llm, force=bool(c.get('needs_regenerate')), look=look)
        if png is None:
            failed.append(c.get('name', '?'))
            continue
        before = dict(c)
        c.pop('needs_regenerate', None)
        if judge and c.get('type') == 'Character' and not c.get('character_ref'):  # a variation copies the base's face
            c.pop('portrait_missing', None)
            if missing := _checked_portrait(c, png, config, project, llm, judge, look):
                c['portrait_missing'] = missing
        if c != before:
            atomic_write(json_path, json.dumps(c, indent=2, ensure_ascii=False))

    if failed:
        logger.warning(f"  ⚠️  {len(failed)}/{len(to_render)} ref(s) failed to render: {failed}. Run 'python cli.py refs' to retry.")
