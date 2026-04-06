"""
Editor — Panel Refinement.

Port of panel_refinement.py using a BaseLLM backend.
Dead code (return before image API call at line 358) has been removed.
"""
import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

from lib.core.project import Project
from lib.core.prompts import actor_line, spell_orientation, visual_facings
from lib.core.utils import DEFAULT_OUTPUT_DIR, DEFAULT_REF_DIR, atomic_write, orientation, safe_name
from lib.llm.base import BaseLLM
from lib.studio.artist.panels import (
    _build_panel_prompt, _panel_image_size, make_panel_image, _panel_blocking_context, _with_sketch,
)
from lib.studio.geometry.blocking.blocking import ROOM_BLOCKING_TITLE
from lib.studio.qa.qa_gate import critical_artifacts
from lib.studio.artist.render_utils import _ref_label, resolved_label
from lib.studio.refs.ref_resolver import resolve_panel_refs

logger = logging.getLogger(__name__)



def find_scene_panel(metadata: Dict, scene_id: int, panel_id: int) -> Optional[Dict]:
    for scene in metadata.get('scenes', []):
        if scene['scene_id'] == scene_id:
            for panel in scene.get('panels', []):
                if panel['panel_index'] == panel_id:
                    return {'scene': scene, 'panel': panel}
    return None


def load_character_references(references: List[str], ref_dir: Path = DEFAULT_REF_DIR) -> Tuple[List, List[str], List[Image.Image]]:
    """
    Load PIL images and text blocks for each reference.
    Returns (content_list, loaded_names, opened_imgs) — caller must close opened_imgs after use.
    """
    ref_content = []
    loaded_refs = []
    opened_imgs = []

    for ref_name in references:
        img_path = ref_dir / f"{safe_name(ref_name)}.png"
        json_path = ref_dir / f"{safe_name(ref_name)}.json"

        if img_path.exists():
            try:
                img = Image.open(img_path)
                opened_imgs.append(img)
                desc = ""
                ref_type = "Character"
                if json_path.exists():
                    try:
                        data = json.loads(json_path.read_text(encoding='utf-8'))
                        desc = data.get('visual_desc', '')
                        ref_type = data.get('type', 'Character')
                    except Exception as e:
                        logger.warning(f"⚠️  Unreadable {json_path.name}: {e}")

                # Image before annotation — model sees visual before reading label
                ref_content.append(img)
                ref_content.append(_ref_label(ref_name, ref_type, desc))
                loaded_refs.append(ref_name)
                logger.info(f"  ✓ Loaded ref: {ref_name}")
            except Exception as e:
                logger.warning(f"  ⚠️  Error loading {img_path}: {e}")
        else:
            logger.warning(f"  ⚠️  Ref not found: {img_path}")

    return ref_content, loaded_refs, opened_imgs


def _load_resolved_references(refs: List, project: Project) -> Tuple[List, List[str], List[Image.Image]]:
    """Load resolver-selected refs (variants/insets) with their metadata and labels."""
    ref_content = []
    loaded_refs = []
    opened_imgs = []
    for ref in refs:
        try:
            img = Image.open(ref.png_path)
            opened_imgs.append(img)
            desc = ref.info.get('visual_desc') or ref.info.get('video_visual_desc', '')
            ref_content.append(img)
            ref_content.append(resolved_label(ref, desc))
            loaded_refs.append(ref.name)
            logger.info(f"  ✓ Loaded ref: {ref.name}")
        except Exception as e:
            logger.warning(f"  ⚠️  Error loading {ref.png_path}: {e}")
    return ref_content, loaded_refs, opened_imgs


# Panels with fidelity below this score are too broken for I2I — use full T2I regeneration instead.
_REGEN_FIDELITY_THRESHOLD = 3

# A SCALE/framing defect is structurally unfixable by an I2I edit: the edit
# inherits the source crop. Measured 2026-11-11 on panel 6 with three image
# models - told "Reframe to a low-angle Medium Shot (MS) from the waist up",
# EVERY model kept the source full-body crop, and the scale error survived
# every attempt. So a scale defect must go through a full T2I re-render
# (no source frame to inherit), not an edit.
_SCALE_DEFECT_PATTERNS = (
    "shot scale",
    "wrong scale",
    "scale error",
    "size/scale",
    "relative size",
    "instead of the requested",
    "framing",
    "camera angle",
    "wide shot",
    "medium shot",
    "close-up",
    "close up",
    "full body",
    "full-body",
    "crop",
)


def _regen_reason(fidelity, correction: str, artifacts: list) -> str:
    """Why a full T2I re-render replaces an I2I edit ('' = edit). Panels with very low fidelity are too broken
    for an edit. A shot-scale/framing defect is structurally unfixable by one (the edit inherits the source crop —
    measured 2026-11-11, all three image models kept the full-body crop through a reframe instruction), and so is
    a BLOCKING defect: an edit keeps who stands where (WWIMF S1P8: Groom and Evelin swapped after every edit)."""
    if fidelity < _REGEN_FIDELITY_THRESHOLD:
        return f"fidelity {fidelity} < {_REGEN_FIDELITY_THRESHOLD}"
    if _is_scale_defect(correction):
        return "a shot-scale/framing change (an I2I edit cannot change the source crop)"
    if any('BLOCKING:' in str(a) for a in artifacts):
        return "a BLOCKING defect (an I2I edit cannot move people)"
    return ''


# More local defects than this is another picture: re-render it.
MAX_PANEL_EDITS = 3


def edit_ops(qa: dict) -> list[dict]:
    """The judge's edit_instructions that name an op and a target."""
    return [o for o in (qa.get('edit_instructions') or [])
            if isinstance(o, dict) and o.get('op') and str(o.get('target') or '').strip()]


def refine_plan(qa: dict, escalate: bool = False) -> tuple[str, str]:
    """('targeted' | 'edit' | 'regen', why). The judge's fix_action decides, and code overrules it only toward a
    re-render: a hard scale or BLOCKING artifact, a broken panel, too many ops. 'targeted' edits only the judge's ops;
    'edit' is the free-text I2I edit of a judge that gave none. escalate: the last edit left the panel failing, and
    the same edit would again."""
    fidelity, artifacts = qa.get('fidelity', 10), qa.get('artifacts') or []
    if escalate:
        return 'regen', 'the last edit did not fix the panel'
    if qa.get('fix_action') == 'regen':  # the judge saw a pose, a place or a scale an edit cannot change
        return 'regen', "the judge's fix is a re-render"
    ops = edit_ops(qa)
    if 0 < len(ops) <= MAX_PANEL_EDITS:
        # the judge called every defect local; only a hard scale or BLOCKING artifact overrules it, never a stray
        # 'close up' in its prose
        reason = _regen_reason(fidelity, ' '.join(critical_artifacts(artifacts)), artifacts)
        return ('regen', reason) if reason else ('targeted', f'{len(ops)} edit op(s)')
    if len(ops) > MAX_PANEL_EDITS:
        return 'regen', f'{len(ops)} edit ops > {MAX_PANEL_EDITS}'
    correction = edit_correction(qa)
    if qa and not correction and not artifacts:
        # a verdict failed on a score alone: an edit would get the generic 'refine everything' prompt and recompose
        # the frame (no verdict at all keeps that edit)
        return 'regen', 'no defect named: a fresh render'
    reason = _regen_reason(fidelity, correction, artifacts)
    return ('regen', reason) if reason else ('edit', '')


def edit_correction(qa: dict) -> str:
    """A free-text I2I edit's correction: the judge's refinement_prompt (an old record's), else the defects it names
    — never its reasoning, which praised the panel it failed. An edit sees the panel, so a defect means something to
    it; a re-render gets regen_brief instead."""
    if prompt := (qa.get('refinement_prompt') or '').strip():
        return prompt
    return f"Fix these defects: {'; '.join(map(str, arts))}" if (arts := qa.get('artifacts')) else ''


def _op_line(o: dict) -> str:
    """One supervisor's note: 'turn The-Man's head (now: frame-left) → toward Evelin, as in the reference Kerk'."""
    region, to, ref = (str(o.get(k) or '').strip() for k in ('region', 'to', 'ref'))
    return (f"{o['op']} {o['target'].strip()}" + (f" (now: {region})" if region else '') + (f" → {to}" if to else '')
            + (f", its look exactly as in the reference {ref}" if ref else ''))


def targeted_edit_prompt(ops: list[dict]) -> str:
    """The judge's ops alone, under a keep-everything-else lock: no generation template, no scene masters."""
    return ("Edit the source image. Apply ONLY the numbered changes below and keep everything they do not name "
            "pixel-identical: camera, framing and crop, composition, every person's place, pose and face, lighting, "
            "background. A person a change turns, flips or dresses keeps their face and identity.\n"
            "CHANGES:\n" + '\n'.join(f"{i}. {_op_line(o)}" for i, o in enumerate(ops, 1)))


def edit_refs(references: list[str], ops: list[dict]) -> list[str]:
    """The refs an op names (its ref, target or end state): the knife's ref for moving the knife, not the whole cast."""
    named = {str(o.get('ref') or '').strip().lower() for o in ops}
    text = ' '.join(f"{o.get('target', '')} {o.get('to', '')}" for o in ops).lower()
    return [r for r in references if r.lower() in named or r.lower() in text]


def _wants_reframe(correction: str) -> bool:
    """Does this refinement request a change of framing / camera / scale?

    Such a request contradicts "preserve composition and framing exactly",
    so that lock must be dropped for it.
    """
    if not correction:
        return False
    low = correction.lower()
    if any(w in low for w in ("reframe", "re-frame", "change the framing",
                              "change framing", "change the camera",
                              "change camera", "wider shot", "tighter shot",
                              "pull back", "push in", "crop")):
        return True
    return any(p in low for p in _SCALE_DEFECT_PATTERNS)


def _is_scale_defect(correction: str) -> bool:
    """Is this refinement request specifically about shot scale / framing?

    Those need a T2I re-render, not an I2I edit.
    """
    if not correction:
        return False
    low = correction.lower()
    return any(p in low for p in _SCALE_DEFECT_PATTERNS) or \
        any(w in low for w in ("reframe", "re-frame", "change the framing",
                               "change framing", "change the camera"))


# A fresh render never sees the failed panel: 'Re-render as…', 'Remove Ruslan…', '…instead of a medium shot' told
# it nothing it could draw, and named what it must not (Billionaire-fresh S2P4). A fix item is an end state or nothing.
_DELTA = re.compile(r"^\W*(re-?render|redraw|regenerate|remove|delete|erase|move|shift|reposition|fix|correct|change|"
                    r"replace|restore|raise)\b|\b(instead of|no longer|rather than|re-?render)\b", re.I)
_REMOVE = re.compile(r"^\W*(?:remove|delete|erase)\s+(.+?)(?:\s+(?:entirely|completely))?"
                     r"(?:\s+from\s+(?:the\s+)?(?:frame|image|panel|shot|scene))?\W*$", re.I)
_UNDRAWN = re.compile(r"^- ([^\s\[(]+)[^\n]*do not draw this person", re.M)
_ACTOR = re.compile(r"^- ([^\s\[(]+)", re.M)
_SHOT_SIZE = re.compile(r"^Shot size: .*$", re.M)


def _items(qa: dict) -> tuple[list[str], list[str]]:
    """(must, not_in_frame) the judge wrote; with no must, its edit ops' end states ('Photographs: in The-Man's left
    hand at his hip': an edit code overruled, or one that failed); a record from before them splits its
    refinement_prompt."""
    ops = edit_ops(qa)
    ends = [f"{o['target'].strip()}: {o['to']}" for o in ops if o['op'] != 'remove' and str(o.get('to') or '').strip()]
    gone = [o['target'].strip() for o in ops if o['op'] == 'remove']
    if 'must' in qa or 'not_in_frame' in qa:
        must, absent = [str(m) for m in qa.get('must') or []], [str(n) for n in qa.get('not_in_frame') or []]
        return (must, absent) if must or absent else (ends, gone)
    if ends or gone:
        return ends, gone
    return [s for s in re.split(r'(?<=[.;])\s+', qa.get('refinement_prompt') or '') if s.strip()], []


def regen_brief(qa: dict, block: str = '') -> str:
    """The MUST list a fresh re-render is held to: the blocking block's shot size and the people it does not draw
    (the same block the render gets), then the judge's end states. A change to the failed panel is no end state:
    'remove X' becomes X not in the frame, any other is dropped and logged; artifacts never enter."""
    must, absent = _items(qa)
    kept = []
    for item in map(str.strip, must):
        if not item:
            continue
        if gone := _REMOVE.match(item):
            absent.append(gone.group(1))
        elif _DELTA.search(item):
            logger.warning(f"  ⚠️  re-render brief: dropped a change to the failed panel, not an end state: {item}")
        else:
            kept.append(item.rstrip('.') + '.')
    lines = [*_SHOT_SIZE.findall(block), *kept]
    undrawn = _UNDRAWN.findall(block)
    drawn = [n.lower() for n in _ACTOR.findall(block) if n not in undrawn]
    for item in [a for a in absent if any(n in a.lower() for n in drawn)]:
        # 'Ruslan-Vikontov seated in the rear row' for a Ruslan the frame shows: a wrong place, not an absence,
        # and naming it draws it
        logger.warning(f"  ⚠️  re-render brief: dropped NOT IN THE FRAME for someone the frame shows: {item}")
        absent.remove(item)
    absent = list(dict.fromkeys(a.strip().rstrip('.') for a in [*undrawn, *absent] if a.strip()))
    if not lines and not absent:
        return ''
    return '\n'.join(['MUST: this frame is checked against each line below after rendering.',
                      *(f'- {line}' for line in lines),
                      *([f"NOT IN THE FRAME: {'; '.join(absent)}."] if absent else [])])


def _regenerate_t2i(llm: BaseLLM, scene: dict, panel: dict, frame_type: str, char_refs: list, aspect_ratio: str,
                    prompts: dict = None, anchor_context: str = '', brief: str = '', config: dict = None,
                    gate: tuple[int, int] | None = None) -> bytes:
    """Full T2I regeneration for panels too broken for I2I editing: the panel's own prompt under its MUST brief
    (regen_brief), first and checked again last, where an image model reads hardest. A gated panel is cropped here;
    its uncropped image is not kept (a promotion drops the panel's stale one)."""
    prompt = _build_panel_prompt(scene, panel, frame_type, prompts or {}, aspect_ratio, anchor_context, gate)
    if brief:
        prompt = f"{brief}\n\n{prompt}\n\nBefore finishing, check every MUST line at the top and that nothing NOT IN THE FRAME shows."
    return make_panel_image(llm, prompt, char_refs, aspect_ratio, _panel_image_size(config), gate)[0]


def refine_panel(
    scene_id: int,
    panel_id: int,
    frame_type: str,
    metadata: Dict,
    config: Dict,
    llm: BaseLLM,
    quality_prompts: Dict[str, dict] = None,
    project: Project = None,
    prompts: Dict = None,
    escalate: bool = False,
) -> str:
    """Write refined/<panel>_refined.png. Returns the action taken ('targeted' | 'edit' | 'regen'), '' when
    there is nothing to refine; a failed or empty render raises, and the caller records it.
    escalate: the last edit did not fix the panel, so re-render it."""
    panels_dir = project.panels_dir if project else DEFAULT_OUTPUT_DIR / "panels"
    refined_dir = project.refined_dir if project else DEFAULT_OUTPUT_DIR / "refined"

    data = find_scene_panel(metadata, scene_id, panel_id)
    if not data:
        logger.error(f"❌ Panel {panel_id} not found in scene {scene_id}")
        return ''

    scene = data['scene']
    panel = data['panel']

    logger.info(f"\n{'='*60}")
    logger.info(f"🔧 Refinement: Scene {scene_id}, Panel {panel_id}, Frame: {frame_type}")
    logger.info(f"{'='*60}")

    panel_filename = f"{scene_id:03d}_{panel_id:02d}_{frame_type}.png"
    original_path = panels_dir / panel_filename

    if not original_path.exists():
        logger.error(f"❌ Panel file not found: {original_path}")
        return ''

    qa_data = (quality_prompts or {}).get(f"{scene_id}_{panel_id}", {})
    if not isinstance(qa_data, dict):
        qa_data = {'refinement_prompt': str(qa_data)}
    panel_specific = edit_correction(qa_data)
    fidelity = qa_data.get('fidelity', 10)
    mode, why = refine_plan(qa_data, escalate)
    ops = edit_ops(qa_data) if mode == 'targeted' else []

    all_references = list(dict.fromkeys(panel.get('references', []) + panel.get('location_references', [])))
    resolved_refs = []
    if project and project.character_images:
        resolved_refs = resolve_panel_refs(panel, scene, project, "edit").refs
        all_references = [r.name for r in resolved_refs]
    references = edit_refs(all_references, ops) if ops else all_references  # none named: the ops alone steer the edit
    prior_names = [r.name for r in resolved_refs if r.prior_shot]
    if prior_names:
        # Targeted ops name only the refs they change; keep the details reference for consistency.
        references = list(dict.fromkeys([*references, *prior_names]))
    if not ops and not references:
        logger.warning(
            f"⚠️  Scene {scene_id} panel {panel_id}: no references specified, "
            f"cannot refine. Add refs to metadata or regenerate via 'storyboard'."
        )
        return ''

    refined_filename = f"{scene_id:03d}_{panel_id:02d}_{frame_type}_refined.png"
    refined_path = refined_dir / refined_filename
    refined_dir.mkdir(parents=True, exist_ok=True)

    if refined_path.exists():
        logger.info(f"⏭  Refined version already exists: {refined_path}")
        return mode

    def load_refs(names: List[str]):
        if resolved_refs:
            wanted = set(names)
            return _load_resolved_references([r for r in resolved_refs if r.name in wanted], project)
        return load_character_references(names, project.ref_dir if project else DEFAULT_REF_DIR)

    ref_content, loaded_refs, opened_ref_imgs = load_refs(references)
    if references and not ref_content:
        logger.warning("⚠️  Could not load any references")
        return ''

    if frame_type == 'end':
        visual_desc = panel.get('visual_end', '')
    elif frame_type == 'start':
        visual_desc = panel.get('visual_start', '')
    else:  # static
        visual_desc = panel.get('visual_start', panel.get('visual_end', ''))
    visual_desc = spell_orientation(visual_desc, visual_facings(panel))

    force_regen = mode == 'regen'

    aspect_ratio = config['image_generation'].get('aspect_ratio', '9:16')
    char_refs = []
    if ref_content:
        char_refs.append("# CHARACTER/LOCATION REFERENCE LIBRARY\nUse these for accurate visual details:\n")
        char_refs.extend(ref_content)

    def regen_context(with_sketch: bool) -> tuple[str, list, bool]:
        """(anchor context, refs, open gate): an I2I edit's image 1 is the panel itself, so only a full regeneration
        gets the sketch."""
        if not project:
            return '', char_refs, False
        anchor, sketch, gate = _panel_blocking_context(scene, panel, project, aspect_ratio, with_sketch=with_sketch)
        return anchor, _with_sketch(char_refs, sketch), gate

    img_bytes = None
    original_img = Image.open(original_path)
    try:
        anchor_context, regen_refs, gate = regen_context(force_regen)
        if force_regen:
            logger.info(f"🔄 Full T2I regeneration for {why} (using {len(loaded_refs)} refs)...")
            img_bytes = _regenerate_t2i(llm, scene, panel, frame_type, regen_refs, aspect_ratio, prompts=prompts, anchor_context=anchor_context, brief=regen_brief(qa_data, anchor_context), config=config, gate=gate)
        elif ops:
            prompt = targeted_edit_prompt(ops)
            logger.info(f"🎯 Targeted edit, {why} (refs: {', '.join(loaded_refs) or 'none'}):\n{prompt}")
            try:
                img_bytes = llm.edit_image(src_img=original_img, prompt=prompt, refs=ref_content,
                                           aspect_ratio=aspect_ratio, image_size=_panel_image_size(config))
            except Exception as e:
                logger.warning(f"  ⚠️  edit_image failed ({e}), falling back to T2I regeneration...")
                mode = 'regen'
                # The re-render draws the whole panel: it needs the full cast and places, and the ops as its correction.
                full_content, _, full_imgs = load_refs(all_references)
                opened_ref_imgs.extend(full_imgs)
                char_refs = ["# CHARACTER/LOCATION REFERENCE LIBRARY\nUse these for accurate visual details:\n",
                             *full_content] if full_content else []
                anchor_context, regen_refs, gate = regen_context(True)
                img_bytes = _regenerate_t2i(llm, scene, panel, frame_type, regen_refs, aspect_ratio, prompts=prompts, anchor_context=anchor_context, brief=regen_brief(qa_data, anchor_context), config=config, gate=gate)
        else:
            logger.info(f"🎨 I2I refinement (fidelity={fidelity}, using {len(loaded_refs)} refs)...")
            disposition = panel.get('visual_disposition', '')
            lighting_context = " | ".join(filter(None, [
                scene.get('camera_master', ''),
                scene.get('lighting_master', ''),
                panel.get('lights_and_camera', ''),
            ]))
            actors_info = [
                actor_line(a, a.get('visual_ref') or a.get('name', ''))
                for a in panel.get('state', {}).get('actors', []) if a.get('in_frame')
            ]
            actors_line = ' '.join(actors_info)
            correction = panel_specific.strip() or (
                "Refine character appearances to match the provided references. "
                "Fix face, hair, clothing, accessories, and location details. "
                + (f"Actors: {actors_line}. " if actors_line else "")
                + f"Panel description: {visual_desc}"
                + (f" Spatial disposition: {disposition}" if disposition and ROOM_BLOCKING_TITLE not in anchor_context else "")
                + (f"\n{anchor_context}" if anchor_context else "")
            )
            single_panel_spec = f"Render a SINGLE {aspect_ratio} {orientation(aspect_ratio)} image. One panel only — no grid."
            imagery_rules = (prompts or {}).get('imagery', '').replace('{grid_layout}', single_panel_spec)
            # The "preserve composition" lock is CONDITIONAL. It used to be
            # appended unconditionally, which directly contradicted a QA
            # request to reframe ("Reframe to a low-angle Medium Shot (MS)
            # from the waist up" + "preserve composition and framing
            # exactly" = an impossible instruction). Measured 2026-11-11:
            # every model kept the source crop through a reframe instruction
            # and the scale error survived every attempt.
            #
            # A SCALE/framing change also cannot be fixed by an I2I edit at
            # all - the edit inherits the source crop. Those panels must be
            # re-rendered from scratch (see force_regen below).
            wants_reframe = _wants_reframe(correction)
            preserve_lock = (
                "" if wants_reframe else
                " Preserve composition, framing, camera angle, lighting mood, "
                "and character poses exactly."
            )
            correction = (
                (f"{imagery_rules}\n\n" if imagery_rules else "")
                + correction
                + (f" Required camera/lighting: {lighting_context}." if lighting_context else "")
                + preserve_lock
            )
            try:
                img_bytes = llm.edit_image(
                    src_img=original_img,
                    prompt=correction,
                    refs=char_refs,
                    aspect_ratio=aspect_ratio,
                    image_size=_panel_image_size(config),
                )
            except Exception as e:
                logger.warning(f"  ⚠️  edit_image failed ({e}), falling back to T2I regeneration...")
                mode = 'regen'
                anchor_context, regen_refs, gate = regen_context(True)
                img_bytes = _regenerate_t2i(llm, scene, panel, frame_type, regen_refs, aspect_ratio, prompts=prompts, anchor_context=anchor_context, brief=regen_brief(qa_data, anchor_context), config=config, gate=gate)
    finally:
        original_img.close()
        for img in opened_ref_imgs:
            img.close()

    if not img_bytes:
        raise RuntimeError("empty image response")
    try:
        atomic_write(refined_path, img_bytes)
        logger.info(f"✅ Saved: {refined_path}")

        meta_path = refined_path.with_suffix('.json')
        meta = {
            'scene_id': scene_id,
            'panel_id': panel_id,
            'frame_type': frame_type,
            'original_file': str(original_path),
            'references_used': loaded_refs,
            'visual_description': visual_desc,
            'action': mode,
            **({'edit_instructions': ops} if ops else {}),
        }
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
        return mode
    except Exception as e:
        logger.error(f"❌ Write error: {e}", exc_info=True)
        return ''
