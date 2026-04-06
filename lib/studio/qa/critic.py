"""
Critic — Grid Quality Gate.

Port of 05_grid_quality_gate.py using a vision-capable BaseLLM backend.
"""
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image

from lib.animation.prompt_builder import without_unseen
from lib.core.prompts import MANNEQUIN_LEGEND, POSTURE_CLASSES, place_physics, spell_orientation, visual_facings
from lib.core.schemas import PANEL_QA_SCHEMA
from lib.core.utils import DEFAULT_OUTPUT_DIR, grid_dims, panel_boxes, ref_jsons
from lib.llm.base import BaseLLM
from lib.studio.artist.render_utils import resolved_label
from lib.studio.bible.ref_names import match_ref
from lib.studio.geometry.blocking.annotation import far_block
from lib.studio.geometry.blocking.blocking import blocking_mode
from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking, panel_sketch
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.vehicles.car_prompt import seat_truth
from lib.studio.geometry.views.view_catalog import VIEW_ALIKE
from lib.studio.qa.panel_truth import _compute_anchor_visibility, _compute_background_ground_truth
from lib.studio.qa.qa_gate import (
    DRAMA_FLOOR, FRAME_SCALE_RULE, NOBODY, apply_score_gate, CRITICAL_TAGGING, QA_FIX_RULE, SCORE_SCALE,
    UNEXPLAINED_QUESTION, SEAT_QUESTION, apply_critical_artifact_gate, apply_seat_gate, unexplained_scores, unscored,
)
from lib.studio.refs.ref_resolver import resolve_panel_refs

logger = logging.getLogger(__name__)

MAX_REFS_PER_PANEL = 6

# How many PREVIOUS panels the continuity check is given. Only the most
# recent ones matter for a spatial flip: the earlier ones are already
# superseded by the newest. Keeps the QA prompt from growing with scene
# length.
#
# MEASURED 2026-11-12 (scene 1 panel 6, gemini-3.8-flash): keeping all 5
# previous panels costs 15 121 prompt tokens, keeping the last 2 costs
# 13 452 - an 11 % cut on every judge call.
#
# NOTE: the sibling lever - downscaping the reference images - was MEASURED
# and does NOT work. 896x1200 refs and 384x512 refs cost the SAME 13 452
# prompt tokens, because Gemini already resizes an image into a single
# 768x768 tile before billing it. Do not re-add a downscale.
PREV_PANELS_FOR_QA = 2


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def load_ref_catalog(ref_dir: Path) -> Dict[str, Dict]:
    """Build catalog: { "Name": { "json": {...}, "img_path": Path, ... } }"""
    catalog: Dict[str, Dict] = {}
    if not ref_dir.exists():
        logger.warning(f"⚠️  Ref dir not found: {ref_dir}")
        return catalog

    for json_file in ref_jsons(ref_dir):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning(f"⚠️  Unreadable ref {json_file.name}: {e}")
            continue

        name = data.get("name", json_file.stem)
        img_path = json_file.with_suffix(".png")

        entry: Dict[str, Any] = {
            "json": data,
            "json_path": json_file,
            "img_path": img_path if img_path.exists() else None,
            "visual_desc": data.get("visual_desc", ""),
            "video_visual_desc": data.get("video_visual_desc", ""),
            "type": data.get("type", "unknown"),
        }
        catalog[name] = entry
        norm = name.lower().replace(" ", "_").replace("-", "_")
        if norm != name:
            catalog[norm] = entry

    logger.info(f"📂 Loaded {len(set(id(v) for v in catalog.values()))} refs from {ref_dir}")
    return catalog


def find_ref(name: str, catalog: Dict[str, Dict]) -> Optional[Dict]:
    if name in catalog:
        return catalog[name]
    norm = name.lower().replace(" ", "_").replace("-", "_").replace("'", "").replace('"', "")
    if norm in catalog:
        return catalog[norm]
    title = name.replace("-", " ").replace("_", " ").title().replace(" ", "_")
    if title in catalog:
        return catalog[title]
    return catalog.get(match_ref(name, catalog))


# ---------------------------------------------------------------------------
# Grid slicing
# ---------------------------------------------------------------------------
def slice_grid(grid_path: Path, panels_count: int, panel_ar: str = "9:16") -> List[Image.Image]:
    """A landscape 12-grid is 3×4, a portrait one 4×3: the panels' aspect picks the layout."""
    with Image.open(grid_path) as img:
        w, h = img.size
        cols, rows, _ = grid_dims(panels_count, panel_ar)
        return [img.crop(box).copy() for box in panel_boxes(w, h, cols, rows, panels_count)]


# ---------------------------------------------------------------------------
# Panel analysis
# ---------------------------------------------------------------------------
def _qa_sketch(blocking, panel_meta: Dict, ref_catalog: Dict[str, Dict]) -> Image.Image | None:
    """The panel's blocking sketch, from the cache the render filled (ref_dir/.blocking_sketches beside the location
    ref), rendered on demand; None in text mode or with no engine."""
    loc = next((r for n in panel_meta.get('location_references') or [] if (r := find_ref(n, ref_catalog))
                and r.get('json_path')), None)
    if loc is None or blocking_mode() != 'sketch':
        return None
    path = panel_sketch(blocking, Path(loc['json_path']).parent)
    if path is None:
        return None
    with Image.open(path) as img:
        return img.copy()


def _blocking_qa_block(panel_meta: Dict, scene_meta: Dict, ref_catalog: Dict[str, Dict],
                       size: tuple[int, int], scale_rule: str = FRAME_SCALE_RULE
                       ) -> tuple[str, bool, Image.Image | None, dict[str, tuple[str, str]]]:
    """(people → frame truth, replaces the anchor block, blocking sketch, car seats by name for
    qa_gate.apply_seat_gate) projected with the judged image's own aspect. Only the room-view judge had a sketch; the
    panel judge read the block alone and passed a moved chair."""
    if blocking_mode() == 'off':
        return '', False, None, {}
    blocking = panel_blocking(panel_meta, scene_meta,
                              lambda n: (find_ref(n, ref_catalog) or {}).get('json'), f'{size[0]}:{size[1]}')
    if blocking is None:
        return '', False, None, {}
    car = not isinstance(blocking, RoomBlocking)
    sketch = _qa_sketch(blocking, panel_meta, ref_catalog)
    sketch_note = ("The BLOCKING SKETCH image, just before the panel, is this exact camera in flat colour: geometry "
                   "truth for camera, perspective, furniture layout and each coloured mannequin's place, posture and "
                   f"head direction; its grey shapes and mannequins carry no materials, looks or limbs. {MANNEQUIN_LEGEND} "
                   "When it is wider than the panel, the panel is its undimmed central band.\n") if sketch else ''
    return (
        "\n## BLOCKING GROUND TRUTH\n"
        f"{block_text(blocking)}\n{sketch_note}"
        "Check every visible person against this list. A mirrored frame side (a person on frame-left who must be "
        f"on frame-right) or people in another left-to-right order, a person drawn who must be out of frame, {'a wrong seat or an extra seat row' if car else 'a person at the wrong furniture or a wrong posture'}, "
        "or a camera position the location cannot hold is a CRITICAL artifact: prefix each with "
        f"'BLOCKING:', cap composition_match at 4 and set needs_refinement. {POSTURE_CLASSES}\n"
        f"{scale_rule.strip()}\n"
        + (SEAT_QUESTION if car else '')
    ), car, sketch, seat_truth(blocking) if car else {}


_OUTCOME = {True: 'kept, still failing', False: 'rejected: new defects or a lower score', None: 'applied: this is its result'}


def _judge_error(artifact: str, reasoning: str) -> dict:
    return {"fidelity": 0, "character_consistency": 0, "composition_match": 0, "dramatic_intensity": 0,
            "artifacts": [artifact], "needs_refinement": True, "api_error": True,
            "refinement_prompt": "API call failed, manual review required.", "reasoning": reasoning,
            "suggest_mirror": False, "mirror_reason": "", "shot_impossible": False, "shot_impossible_reason": ""}


def _history_block(history: list | None) -> str:
    if not history:
        return ''
    lines = [f"{h.get('attempt')}. {h.get('action')}: {str(h.get('fix') or '')[:400]} -> "
             f"{_OUTCOME[h.get('kept')]}" for h in history]
    return ("\n## EARLIER FIXES ON THIS PANEL\n" + '\n'.join(lines)
            + "\nDo not prescribe a fix that did not hold again: write a different one, or fix_action regen.\n")


def capped_refs(chars: list[str], locs: list[str], cap: int = MAX_REFS_PER_PANEL) -> list[str]:
    """The refs whose images the judge gets, up to cap: characters and props first, but the first location always
    keeps a slot (a crowded panel was judged with no room to judge it against)."""
    locs = list(dict.fromkeys(locs))
    names = [n for n in dict.fromkeys(chars) if n not in locs]
    kept = names[:cap - min(1, len(locs))]
    kept += locs[:cap - len(kept)]
    if dropped := [n for n in names + locs if n not in kept]:
        logger.warning(f"  ⚠️  over {cap} refs: no image of {', '.join(dropped)} for the judge")
    return kept


def analyze_panel(
    llm: BaseLLM,
    panel_img: Image.Image,
    panel_meta: Dict,
    scene_meta: Dict,
    ref_catalog: Dict[str, Dict],
    scene_id: int,
    panel_id: int,
    threshold: int,
    prev_scene_terminal: str = None,
    prompts: dict = None,
    drama_floor: int = DRAMA_FLOOR,
    history: list | None = None,
    project=None,
) -> Dict:
    """drama_floor: config.json qa.drama_floor (qa_gate.drama_floor); the frame-scale rule is the style's
    qa_frame_scale.md, else qa_gate.FRAME_SCALE_RULE. history: the earlier fixes on this panel
    ({'attempt', 'action', 'fix', 'kept'}), so the judge does not prescribe one that did not hold."""
    char_ref_names = panel_meta.get("references", [])
    loc_ref_names = panel_meta.get("location_references", [])
    ref_names = list(dict.fromkeys(char_ref_names + loc_ref_names))  # preserve order, dedupe
    ref_images_content: List[Any] = []
    ref_descriptions: List[str] = []
    loaded_refs: List[str] = []

    opened_ref_imgs: List[Image.Image] = []
    if project is not None:
        resolved = resolve_panel_refs(panel_meta, scene_meta, project, "qa")
        by_name = {r.name: r for r in resolved.refs}
        ordered_refs = []
        seen_refs: set[str] = set()
        for raw_name in capped_refs(char_ref_names, loc_ref_names):
            key = match_ref(raw_name, by_name) or raw_name
            ref = by_name.get(key)
            if ref and ref.name not in seen_refs:
                seen_refs.add(ref.name)
                ordered_refs.append(ref)
        for ref in resolved.refs:
            if (ref.inset or ref.prior_shot) and ref.name not in seen_refs:
                seen_refs.add(ref.name)
                ordered_refs.append(ref)
        for ref in ordered_refs:
            try:
                rimg = Image.open(ref.png_path)
                opened_ref_imgs.append(rimg)
                desc = ref.info.get("video_visual_desc") or ref.info.get("visual_desc", "")
                ref_type = ref.ref_type
                if ref.variation or ref.inset or ref.fallback_variation or ref.prior_shot or ref.composite_kind:
                    annotation = resolved_label(ref, desc)
                else:
                    annotation = f'↑ Reference "{ref.name}" ({ref_type}):\n{desc}'
                ref_images_content.append(rimg)
                ref_images_content.append(annotation)
                ref_descriptions.append(f"- {ref.name}: {desc[:200]}")
                loaded_refs.append(ref.name)
            except Exception as e:
                logger.warning(f"  ⚠️  Could not load ref {ref.name}: {e}")
    else:
        for rname in capped_refs(char_ref_names, loc_ref_names):
            ref = find_ref(rname, ref_catalog)
            if ref and ref.get("img_path"):
                try:
                    rimg = Image.open(ref["img_path"])
                    opened_ref_imgs.append(rimg)
                    desc = ref.get("video_visual_desc") or ref.get("visual_desc", "")
                    ref_type = ref.get("type", "?")
                    # Image before annotation — model sees visual before reading label
                    ref_images_content.append(rimg)
                    ref_images_content.append(f'↑ Reference "{rname}" ({ref_type}):\n{desc}')
                    ref_descriptions.append(f"- {rname}: {desc[:200]}")
                    loaded_refs.append(rname)
                except Exception as e:
                    logger.warning(f"  ⚠️  Could not load ref {rname}: {e}")

    shown = without_unseen(panel_meta)  # the render's frame text: no lines of whom the blocking framed out
    visual_start = shown.get("visual_start", "")
    visual_end = shown.get("visual_end", "")
    visual_desc = spell_orientation(visual_start or visual_end, visual_facings(panel_meta))
    far = far_block(panel_meta, lambda n: (find_ref(n, ref_catalog) or {}).get('json'))
    actors_info = [  # a placed actor faces where the blocking turned them, not Pass 1A's directions
        f"{a.get('name','?')}: {a.get('pose','')} {a.get('position','')}, looking at {a.get('gaze_target','?')}"
        + ('' if a.get('pos') else f", body turned to {a.get('chest_direction','?')}, head turned to {a.get('head_direction','?')}")
        + '.'
        for a in panel_meta.get('state', {}).get('actors', []) if a.get('in_frame')
    ]
    actors_line = ' '.join(actors_info)
    anyone = bool(actors_info)  # NOBODY: an atmospheric panel is judged on fidelity alone

    # Derive camera_direction from location_references for PROFILE consistency check.
    _VIEW_TO_CAMERA_DIR: dict[str, str] = {
        'View-From-Entrance':      'toward far wall (camera at entrance, y≈0 → looking toward y=1)',
        'View-Center-To-Far':      'toward far wall (camera at center → looking toward y=1)',
        'View-By-Far-Wall':        'toward far wall (camera near far wall → looking toward y=1)',
        'View-Primary':            'toward primary landmark (away from camera)',
        'Interior-From-Entrance':  'toward the rear seats (camera at the rear-view mirror)',
        'View-To-Entrance':        'toward entrance (camera at far wall, y≈1 → looking toward y=0)',
        'View-Center-To-Entrance': 'toward entrance (camera at center → looking toward y=0)',
        'View-By-Entrance':        'toward entrance (camera near entrance → looking toward y=0)',
        'View-Opposite':           'toward opposite landmark (away from primary)',
        'Interior-To-Entrance':    'toward the windshield (camera behind the rear seat)',
        'View-From-Left-Wall':     'toward right wall (camera at x=0 → looking toward x=1)',
        'View-From-Right-Wall':    'toward left wall (camera at x=1 → looking toward x=0)',
        'View-Center-To-Right':    'toward right wall (camera at center → looking toward x=1)',
        'View-Center-To-Left':     'toward left wall (camera at center → looking toward x=0)',
        'View-Ortho-Primary':      'toward the x=1 side (camera on the x=0 side, 90° right of primary)',
        'View-Ortho-Opposite':     'toward the x=0 side (camera on the x=1 side, 90° left of primary)',
    }
    _VIEW_TO_CAMERA_DIR.update({s: _VIEW_TO_CAMERA_DIR[a] for s, a in VIEW_ALIKE.items()})
    camera_direction = ''
    for loc_ref in panel_meta.get('location_references', []):
        for suffix, direction in _VIEW_TO_CAMERA_DIR.items():
            if loc_ref.endswith(suffix):
                camera_direction = direction
                break
        if camera_direction:
            break
    prev_panels = [
        {
            'panel_index': p['panel_index'],
            'visual_desc': p['visual_end'],
            'lights_and_camera': p.get('lights_and_camera', ''),
            'references': p.get('references', []) + p.get('location_references', []),
            **({'visual_disposition': p['visual_disposition']} if p.get('visual_disposition') else {}),
        }
        for p in scene_meta.get('panels', [])
        if p['panel_index'] < panel_meta['panel_index']
    ]
    if len(prev_panels) > PREV_PANELS_FOR_QA:
        prev_panels = prev_panels[-PREV_PANELS_FOR_QA:]

    inter_scene_block = ""
    if panel_id == 1 and prev_scene_terminal:
        inter_scene_block = f"""
## PREVIOUS SCENE TERMINAL FRAME (cross-scene continuity check)
The previous scene ended on this visual state:
{prev_scene_terminal}
Check panel 1: does it maintain spatial continuity (location, lighting, character positions)?
If a location change or time-skip occurs, it must be stated explicitly in visual_start.
Flag in artifacts if there is an unexplained discontinuity.
"""

    dramatic_intensity_panel_type = "  Evaluate: is there a visible power struggle, physical threat, raw emotion on a face, or a visual secret in the frame?"

    people, replaces_anchors, sketch, seats = _blocking_qa_block(panel_meta, scene_meta, ref_catalog, panel_img.size,
                                                  (prompts or {}).get('qa_frame_scale') or FRAME_SCALE_RULE)
    # the 2D ray can contradict the 3D block
    spatial_ground_truth = '' if people else _compute_background_ground_truth(panel_meta, ref_catalog)
    anchor_visibility = people + ('' if replaces_anchors else _compute_anchor_visibility(panel_meta, ref_catalog))

    qa_criteria = (prompts or {}).get('qa', '')
    if qa_criteria:
        scoring_section = (
            qa_criteria
            .replace('__THRESHOLD__', str(threshold))
            .replace('__DRAMA_FLOOR__', str(min(threshold, drama_floor)))
            .replace('__DRAMATIC_INTENSITY_PANEL_TYPE__', dramatic_intensity_panel_type)
        )
    else:
        scoring_section = f"""You are a QA supervisor for an AI film production pipeline.

## SCORING CRITERIA
- **fidelity** (0-10): Overall match to the description above.
- **character_consistency** (0-10): Do characters match the reference images?
  Check: face shape, hair color/style, age, build, clothing, helmet design.
  If the same character appears different from their reference, score LOW.
  Score 10 if nobody is in this panel: nothing to match.
- **composition_match** (0-10): Does the shot type, angle, framing match?
- **dramatic_intensity** (0-10): Is this panel dramatically engaging?
  Ask: could this frame stop a scrolling thumb in 0.3 seconds?
  10 = maximum visible tension, conflict, or emotional shock — impossible to look away.
  0 = static, generic, no visible conflict, inert pose, nothing at stake.
  A technically perfect but empty panel (no conflict, no hook, no subtext) scores 0 and is DEFECTIVE.
{dramatic_intensity_panel_type}
  **Animation seed exception**: If "Motion intent" below is non-empty, this panel is a START KEYFRAME for I2V animation. The I2V model will animate the face and body from this initial pose — the target expression (smirk, sneer, glare, etc.) will emerge during animation. Do NOT penalize a neutral or transitional initial expression (e.g., "generic smile" vs. "smirk"). Score `dramatic_intensity` on pose, body language, spatial tension, and staging — not on whether the final target expression is already visible.
- **artifacts**: List ALL visual problems (extra limbs, wrong face, melted features,
  text overlays, wrong number of people, missing objects, etc.)
- **needs_refinement**: True if fidelity < {threshold} OR character_consistency < {threshold}
  OR dramatic_intensity < {min(threshold, drama_floor)} OR critical artifacts exist; any other defect you fail it for goes in artifacts.
- **must** / **not_in_frame** (fix_action regen; see REPORT, THEN FIX): the frame the fresh re-render draws, as end states, and what it must not show. Local fixes go in edit_instructions.
  For character/fidelity issues: "Alisa's jaw is narrow and her hair silver, as on her reference" (what is wrong now goes in artifacts).
  For dramatic_intensity failures: the concrete visual element the frame shows — power indicator, emotional expression, or stake object.
  Example: ["A stands over seated B, A's hand resting on B's shoulder from above", "an unsigned contract lies in the foreground", "B's jaw is clenched, eyes averted downward"].
  Never write "panel lacks drama" — write what specific visual element would create it.

## IMPORTANT
- Compare character faces CAREFULLY against reference images.
- Even small differences (hair color, eye color, facial structure) matter.
- A panel with beautiful composition but WRONG character face scores LOW on character_consistency.
- A panel with nobody in frame (a landscape, an object) scores 10 on character_consistency: nothing to match.
- Check narrative continuity
"""

    physics = place_physics(**panel_meta.get('terrain') or {})[0]
    physics = f'Physics: {physics}\n' if physics else ''
    prompt = f"""{scoring_section}
{CRITICAL_TAGGING}{SCORE_SCALE}{QA_FIX_RULE}{'' if anyone else NOBODY}{spatial_ground_truth}{anchor_visibility}
## TASK
Analyze this PANEL IMAGE against its script description and character references.
Score the visual fidelity and decide if the panel needs regeneration.

## SCENE CONTEXT
Scene ID: {scene_meta.get('scene_id')}
Location: {scene_meta.get('location', 'N/A')}
Setup: {scene_meta.get('pre_action_description', '')}
Camera master: {scene_meta.get('camera_master', 'N/A')}
Lighting master: {scene_meta.get('lighting_master', 'N/A')}
{physics}{inter_scene_block}{_history_block(history)}
## PREVIOUS PANELS - FOR CONTEXT AND CONSISTENCY CHECKS
<PREV_PANELS>{json.dumps(prev_panels, ensure_ascii=False, indent=2)}</PREV_PANELS>

## ANALYZED PANEL {panel_id} DESCRIPTION
Panel type: {panel_meta.get('panel_type', 'narrative')}{f"  |  Hook: {panel_meta['hook_type']}" if panel_meta.get('hook_type') and panel_meta['hook_type'] != 'none' else ''}{f"  |  Emotional beat: {panel_meta['emotional_beat']}" if panel_meta.get('emotional_beat') else ''}
{f"Actors: {actors_line}" + chr(10) if actors_line else ""}Visual (start frame rendered): {visual_desc}
{f"Visual (end state after motion): {visual_end}" + chr(10) if visual_end and visual_end != visual_desc else ""}{f"Disposition: {panel_meta['visual_disposition']}" + chr(10) if panel_meta.get('visual_disposition') else ""}{far + chr(10) if far else ""}Camera/Lighting: {panel_meta.get('lights_and_camera', '')}
{f"Camera direction: {camera_direction}" + chr(10) if camera_direction else ""}Motion intent: {panel_meta.get('motion_prompt', '')[:300]}
Expected characters/objects: {', '.join(ref_names) if ref_names else 'None specified'}

"""

    image_contents: List[Any] = []
    if ref_images_content:
        image_contents.append("# CHARACTER/OBJECT REFERENCE IMAGES\n")
        image_contents.extend(ref_images_content)
    if sketch is not None:
        image_contents += ["\n# BLOCKING SKETCH (geometry truth for this camera; see BLOCKING GROUND TRUTH)\n", sketch]
    image_contents.append(f"\n# PANEL {panel_id} TO ANALYZE\n")
    image_contents.append(panel_img)

    def ask(text: str) -> dict:
        try:
            raw = llm.analyze_image(image=image_contents, prompt=text, schema=PANEL_QA_SCHEMA)
        except Exception as e:
            logger.error(f"  ❌ Gemini error scene {scene_id} panel {panel_id}: {e}")
            return _judge_error(f"API_ERROR: {str(e)[:200]}", f"Error: {e}")
        # A weaker judge can return a JSON array (or a string) instead of the object the schema asks for.
        if isinstance(raw, list):
            raw = raw[0] if raw and isinstance(raw[0], dict) else {}
        if not isinstance(raw, dict) or not raw:
            logger.error(f"  ❌ QA judge returned a non-object result (scene {scene_id} panel {panel_id})")
            return _judge_error("API_ERROR: judge returned a non-object result", "Judge returned a non-object result.")
        return raw

    def judge(text: str) -> dict:
        raw = ask(text)
        if missing := unscored(raw, anyone):
            logger.warning(f"  ❓ Panel {panel_id}: no {', '.join(missing)} in the verdict — asking again")
            if missing := unscored(raw := ask(text), anyone):  # an unjudged panel, never a passed one
                logger.error(f"  ❌ Panel {panel_id}: still no {', '.join(missing)}")
                return _judge_error(f"API_ERROR: verdict without {', '.join(missing)}", "Judge returned no scores.")
        if raw.get('api_error'):
            return raw
        # Hard-artifact gate: a perspective/scale/duplicate-character defect leaves the numeric scores HIGH, so the
        # panel used to PASS with broken geometry. Promote the critical classes to a hard needs_refinement trigger.
        return apply_critical_artifact_gate(apply_score_gate(apply_seat_gate(raw, seats), threshold, drama_floor,
                                                             anyone))

    try:
        result = judge(prompt)
        if unexplained := unexplained_scores(result, threshold, anyone):
            # Fidelity 7 with no artifacts, fix_action none and praise for reasoning: a fail with nothing to fix.
            logger.warning(f"  ❓ Panel {panel_id}: {', '.join(unexplained)} with no defect named — asking again")
            second = judge(prompt + UNEXPLAINED_QUESTION.format(scores=', '.join(unexplained), threshold=threshold,
                                                                reasoning=result.get('reasoning') or ''))
            if not second.get('api_error'):
                result = second
            if unexplained_scores(result, threshold, anyone):
                logger.warning(f"  ❓ Panel {panel_id}: still no defect named — a fresh render, undirected")
    finally:
        for img in opened_ref_imgs:
            img.close()

    result["scene_id"] = scene_id
    result["panel_id"] = panel_id
    result["references_expected"] = ref_names
    result["references_loaded"] = loaded_refs
    return result


# ---------------------------------------------------------------------------
# Scene processing
# ---------------------------------------------------------------------------
def _load_panel_images_individual(
    output_dir: Path,
    scene_id: int,
    panels: list,
) -> Dict[int, "Image.Image"]:
    """Load individual panel PNGs from panels/ dir. Returns {panel_index: Image}."""
    panels_dir = output_dir / "panels"
    result: Dict[int, "Image.Image"] = {}
    for panel in panels:
        pid = panel["panel_index"]
        for suffix in ("_static", "_start"):
            p = panels_dir / f"{scene_id:03d}_{pid:02d}{suffix}.png"
            if p.exists():
                try:
                    result[pid] = Image.open(p)
                except Exception as e:
                    logger.warning(f"  ⚠️  Could not open {p}: {e}")
                break
    return result


def process_scene(
    llm: BaseLLM,
    scene: Dict,
    ref_catalog: Dict[str, Dict],
    grid_format: str,
    panels_per_scene: int,  # kept for call-site compat; derived from scene when possible
    threshold: int,
    panel_filter: Optional[List[int]] = None,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    prev_scene_last_panel: str = None,
    prompts: dict = None,
    panel_ar: str = "9:16",
    project=None,
) -> List[Dict]:
    scene_id = scene["scene_id"]
    grid_path = output_dir / f"scene_{scene_id:03d}_grid_combined.png"
    panels = sorted(scene.get("panels", []), key=lambda p: p["panel_index"])
    # Prefer actual panel count from scene data over config-level default
    actual_panel_count = len(panels) if panels else panels_per_scene

    if grid_path.exists():
        panel_images_list = slice_grid(grid_path, actual_panel_count, panel_ar)
        # index 0-based list → dict by panel_index for uniform access below
        panel_images: Dict[int, "Image.Image"] = {
            i + 1: img for i, img in enumerate(panel_images_list)
        }
    else:
        logger.warning(f"⏭️  Grid not found: {grid_path} — trying individual panel files")
        panel_images = _load_panel_images_individual(output_dir, scene_id, panels)
        if not panel_images:
            logger.warning(f"⏭️  No panel images found for scene {scene_id}, skipping")
            return []
    results = []

    for panel_meta in panels:
        pid = panel_meta["panel_index"]
        if panel_filter and pid not in panel_filter:
            continue
        if pid not in panel_images:
            logger.warning(f"  ⚠️  Panel {pid} image not available (have {sorted(panel_images)})")
            continue

        logger.info(f"  🔍 Scene {scene_id}, Panel {pid} (refs: {panel_meta.get('references', [])})")

        result = analyze_panel(
            llm=llm,
            panel_img=panel_images[pid],
            panel_meta=panel_meta,
            scene_meta=scene,
            ref_catalog=ref_catalog,
            scene_id=scene_id,
            panel_id=pid,
            threshold=threshold,
            prev_scene_terminal=prev_scene_last_panel if pid == 1 else None,
            prompts=prompts,
            project=project,
        )
        results.append(result)

        fid = result["fidelity"]
        cc = result["character_consistency"]
        di = result.get("dramatic_intensity", "?")
        impossible_tag = "  🚫 IMPOSSIBLE" if result.get("shot_impossible") else ""
        need = "🔴 NEEDS FIX" if result["needs_refinement"] else "🟢 OK"
        mirror_tag = "  🪞 MIRROR" if result.get("suggest_mirror") else ""
        logger.info(f"    → fidelity={fid}/10  char_consistency={cc}/10  drama={di}/10  {need}{mirror_tag}{impossible_tag}")
        if result.get("shot_impossible"):
            logger.info(f"       🚫 IMPOSSIBLE SHOT: {result.get('shot_impossible_reason', '')}")
        if result.get("suggest_mirror"):
            logger.info(f"       🪞 {result.get('mirror_reason', '')}")
        if result["artifacts"]:
            for art in result["artifacts"][:3]:
                logger.info(f"       ⚠️  {art}")

    return results
