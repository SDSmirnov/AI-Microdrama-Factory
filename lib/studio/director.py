"""
Director — Continuity Enforcer.

Port of 06_continuity_enforcer.py using a BaseLLM backend.
"""
import json
import logging
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from lib.core.schemas import UPDATED_REF_SCHEMA, SCENE_REWRITE_SCHEMA
from lib.core.utils import DEFAULT_OUTPUT_DIR, DEFAULT_REF_DIR, atomic_write, ref_jsons, safe_name
from lib.llm.base import BaseLLM
from lib.studio.panel_lint import geometry
from lib.studio.room_blocking import with_header

logger = logging.getLogger(__name__)

def _backup_refs(ref_dir: Path, extra_files: list = None) -> Path:
    """Copy all ref JSON + PNG files (and any extra_files) into ref_dir/backup-YYYYMMDDHHmm/."""
    timestamp = datetime.now().strftime("%Y%m%d%H%M")
    backup_dir = ref_dir / f"backup-{timestamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for pattern in ("*.json", "*.png"):
        for f in ref_dir.glob(pattern):
            shutil.copy2(f, backup_dir / f.name)
            count += 1
    for f in (extra_files or []):
        f = Path(f)
        if f.exists():
            shutil.copy2(f, backup_dir / f.name)
            count += 1
    logger.info(f"📦 Backed up {count} files → {backup_dir}")
    return backup_dir


def collect_reference_usage(metadata: Dict) -> Dict[str, List[str]]:
    """Collect panel descriptions per reference, sorted chronologically by scene_id."""
    ref_usage: Dict[str, List[str]] = {}
    scenes_sorted = sorted(metadata.get('scenes', []), key=lambda s: s.get('scene_id', 0))
    for scene in scenes_sorted:
        for panel in scene.get('panels', []):
            context = (
                f"[Scene {scene['scene_id']}, Panel {panel['panel_index']}] "
                f"Start: {panel['visual_start']} | End: {panel['visual_end']} | "
                f"Camera: {panel.get('lights_and_camera', '')}"
            )
            for ref in panel.get('references', []) + panel.get('location_references', []):
                if ref not in ref_usage:
                    ref_usage[ref] = []
                ref_usage[ref].append(context)
    return ref_usage


def enrich_reference(
    ref_name: str,
    usage_contexts: List[str],
    llm: BaseLLM,
    ref_dir: Path = DEFAULT_REF_DIR,
):
    """Enrich a reference description and mark its PNG stale for `refs` to render."""
    json_path = ref_dir / f"{safe_name(ref_name)}.json"

    if not json_path.exists():
        logger.warning(f"⚠️  JSON for {ref_name} not found, skipping.")
        return

    ref_data = json.loads(json_path.read_text(encoding='utf-8'))
    if ref_data.get('type') in ('Room', 'Outdoor'):
        logger.info(f"  ⏭  {ref_name}: {ref_data['type']} view — owned by room-views, not enriched")
        return
    if len(usage_contexts) > 20:
        logger.info(f"  ℹ️  Truncating context for {ref_name}: {len(usage_contexts)} usages → 20")
    logger.info(f"🔍 Enriching: {ref_name} (used in {len(usage_contexts)} panels)")

    ref_type = ref_data.get('type', 'entity').lower()
    is_character = ref_type in ('character', 'person', 'hero', 'villain', 'antagonist', 'protagonist')
    is_variation = bool(ref_data.get('character_ref'))  # variation refs have a parent character

    if is_variation:
        # Variation refs represent intentional costume/context-specific looks.
        # All usages are by design (outfit is only worn in specific scenes), so temporal
        # filtering would strip valid outfit details. Treat like a location: add ALL details.
        temporal_rules = """
    TEMPORAL RULES (character variation — outfit/context specific):
    This reference is a VARIATION of a base character (specific outfit or context).
    Add ALL visually consistent details observed across scenes — the outfit is intentional —
    except a carried or worn item ORIGINAL_DESC does not have: scene text is no evidence of it.
    DO NOT add transient states (injury, dirt, wetness) — only permanent outfit/accessory details.
    DO NOT add behavioral signatures or physical vocabulary — those are inherited from the base character ref.
"""
    elif is_character:
        temporal_rules = """
    TEMPORAL RULES (character):
    These usages are in CHRONOLOGICAL ORDER (earliest scene first).
    Add ONLY details present from the EARLIEST scenes — these are permanent traits the character always had.
    DO NOT add anything that first appears in a LATER scene: it likely represents something acquired,
    gifted, or changed during the story (e.g. a bracelet received mid-plot, a scar from a later fight,
    a costume change after a plot event). Such story-state details MUST NOT enter the initial reference.
    Add no carried or worn item ORIGINAL_DESC does not have: the storyboard artist may have invented it.
"""
    else:
        temporal_rules = """
    TEMPORAL RULES (location / room / object / vehicle):
    Fixtures and furniture do NOT materialize — if the storyboard shows a bookcase by the window
    in episode 5, that bookcase was always there. Add ALL mentioned permanent physical details regardless
    of which scene they appear in; a loose hand prop on a surface (a phone, a cup, papers) is not one.
    DO NOT add transient states: open/closed doors, scattered papers from a fight, temporary lighting
    changes, or anything clearly caused by an in-scene action.
"""

    existing_behavioral = ""
    if is_character and not is_variation:
        bsig = ref_data.get('behavioral_signature', '')
        pvoc = ref_data.get('physical_vocabulary', '')
        if bsig or pvoc:
            existing_behavioral = f"""
    <EXISTING_BEHAVIORAL_DNA>
    behavioral_signature: {bsig}
    physical_vocabulary: {pvoc}
    </EXISTING_BEHAVIORAL_DNA>
    Merge new behavioral evidence from scenes into these — do NOT discard existing entries.
    Characters only: return updated behavioral_signature and physical_vocabulary fields.
"""
        else:
            existing_behavioral = "No existing behavioral DNA — derive from scene usages if sufficient evidence exists. Characters only."

    prompt = f"""
    You are a Lead Production Designer.
    We have an original visual description for the entity "{ref_name}" (type: {ref_type}):
    <ORIGINAL_DESC>
    {ref_data['visual_desc']}
    </ORIGINAL_DESC>
    {existing_behavioral}
    The storyboard artist added specific details in various scenes.
    These usages are listed in CHRONOLOGICAL ORDER (earliest scene first):
    <SCENE_USAGES_CHRONOLOGICAL>
    {chr(10).join(usage_contexts[:20])}
    </SCENE_USAGES_CHRONOLOGICAL>

    TASK:
    Produce an enriched visual description of "{ref_name}" as it exists AT THE START OF THE STORY.
    {temporal_rules}
    ALWAYS EXCLUDE: actions, emotions, character positions, lighting conditions caused by scene events.
    ONLY permanent, initial visual design features.
    For characters: also return updated behavioral_signature and physical_vocabulary merging existing + new evidence.
    For non-characters: return empty strings for behavioral_signature and physical_vocabulary.
    """

    updated_desc = llm.make_json(prompt, UPDATED_REF_SCHEMA)

    if not updated_desc:
        return

    ref_data['visual_desc'] = updated_desc['visual_desc']
    ref_data['video_visual_desc'] = updated_desc['video_visual_desc']
    if is_character and not is_variation:
        if updated_desc.get('behavioral_signature'):
            ref_data['behavioral_signature'] = updated_desc['behavioral_signature']
        if updated_desc.get('physical_vocabulary'):
            ref_data['physical_vocabulary'] = updated_desc['physical_vocabulary']
    ref_data['needs_regenerate'] = True
    atomic_write(json_path, json.dumps(ref_data, ensure_ascii=False, indent=2))


def align_scene_prompts(scene: Dict, all_refs_data: Dict, llm: BaseLLM) -> Dict:
    """Rewrite panel visual_start/visual_end to match approved references."""
    logger.info(f"🎬 Aligning Scene {scene['scene_id']}...")

    scene_refs = set()
    for panel in scene['panels']:
        scene_refs.update(panel.get('references', []))

    if not scene_refs:
        return scene

    ref_context = {}
    behavior_context = {}
    for ref in scene_refs:
        ref_key = safe_name(ref)
        if ref_key in all_refs_data:
            ref_context[ref] = all_refs_data[ref_key].get('video_visual_desc') or all_refs_data[ref_key].get('visual_desc', '')
            bsig = all_refs_data[ref_key].get('behavioral_signature', '')
            pvoc = all_refs_data[ref_key].get('physical_vocabulary', '')
            if bsig or pvoc:
                behavior_context[ref] = {'behavioral_signature': bsig, 'physical_vocabulary': pvoc}

    camera_master = scene.get('camera_master', '')
    lighting_master = scene.get('lighting_master', '')
    master_block = ""
    if camera_master or lighting_master:
        master_block = f"""
    Scene camera master: {camera_master}
    Scene lighting master: {lighting_master}
    Enforce these across all panels — correct lights_and_camera when it contradicts the master.
"""

    behavior_block = ""
    if behavior_context:
        behavior_block = f"""
    BEHAVIORAL SIGNATURES — use to verify motion_intent and blocking plausibility:
    {json.dumps(behavior_context, indent=2)}
    These are permanent character traits — correct any panel where a character acts against their established behavioral signature without a narrative reason.
"""

    prompt = f"""
    You are a Script Supervisor enforcing Visual Continuity.

    Here is the FINAL, APPROVED visual design for the entities in this scene:
    <APPROVED_REFERENCES>
    {json.dumps(ref_context, indent=2)}
    </APPROVED_REFERENCES>
    {behavior_block}
    {master_block}
    Here is the current scene data:
    <CURRENT_SCENE>
    {json.dumps(scene['panels'], indent=2)}
    </CURRENT_SCENE>

    TASK:
    For each panel, correct ONLY accidental inconsistencies against APPROVED_REFERENCES or scene masters.
    1. Fix accidental drift in baseline physical features (wrong eye color, face shape, body type,
       architectural details, location atmosphere that contradicts the reference).
    2. Fix 'lights_and_camera' where it contradicts camera_master or lighting_master.
    PRESERVE intentional scene-specific deviations — do NOT revert them:
    - Costume/wardrobe changes explicitly stated in the panel (e.g. "silk robe", "uniform", "bikini")
    - Flashback or alternate-timeline appearances (e.g. "younger", "school uniform", "flashback")
    - Transient physical state (injury, wetness, dirt, emotional dishevelment)
    - Props carried or worn that are relevant to the scene action
    A character wearing different clothing than their reference is INTENTIONAL — preserve it.
    Do not change action, dialogue, or structure — only enforce physical and technical consistency.
    Return the full list of panels with adjusted visual_start, visual_end, and lights_and_camera.
    """

    aligned_data = llm.make_json(prompt, SCENE_REWRITE_SCHEMA)

    if aligned_data and 'panels' in aligned_data:
        aligned_map = {p['panel_index']: p for p in aligned_data['panels']}
        for panel in scene['panels']:
            if aligned := aligned_map.get(panel['panel_index']):
                for field in ('visual_start', 'visual_end'):
                    _align_field(scene['scene_id'], panel, field, aligned.get(field) or '')
                if lc := aligned.get('lights_and_camera'):
                    panel['lights_and_camera'] = lc

    return scene


def _align_field(scene_id, panel: dict, field: str, text: str) -> None:
    """Keeps annotate's camera header line; no lint runs after consistency."""
    old = panel.get(field) or ''
    if not text.strip():
        return
    if 'cam@' in (header := next(iter(old.strip().splitlines()), '')):
        text = with_header(text, header)
        if added := geometry(text) - geometry(old):
            logger.warning(f"   ⚠️  S{scene_id} P{panel['panel_index']} {field}: alignment adds geometry {sorted(added)}, kept out")
            return
    panel[field] = text


def run_continuity_pass(
    llm: BaseLLM,
    ref_dir: Path = DEFAULT_REF_DIR,
    max_workers: int = 5,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> Path:
    """
    Full continuity pipeline:
    1. Collect reference usage across all scenes
    2. Enrich reference descriptions (their PNGs marked needs_regenerate)
    3. Align scene prompts to approved references
    4. Save animation_metadata_consistent.json
    """
    metadata_path = output_dir / "animation_metadata.json"
    if not metadata_path.exists():
        logger.error("❌ animation_metadata.json not found. Run screenplay first.")
        raise FileNotFoundError(metadata_path)

    metadata = json.loads(metadata_path.read_text(encoding='utf-8'))

    logger.info("=== STEP 1: REFERENCE USAGE ANALYSIS ===")
    ref_usage = collect_reference_usage(metadata)

    logger.info("=== STEP 1b: BACKING UP REFERENCES + METADATA ===")
    _backup_refs(ref_dir, extra_files=[metadata_path])

    logger.info("=== STEP 2: ENRICHING REFERENCES ===")
    error_count = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(enrich_reference, ref_name, usages, llm, ref_dir): ref_name
            for ref_name, usages in ref_usage.items()
        }
        for future in as_completed(futures):
            ref_name = futures[future]
            if exc := future.exception():
                logger.error(f"❌ Enrichment failed for {ref_name}: {exc}")
                error_count += 1
    if error_count > 0:
        logger.warning(f"⚠️  {error_count}/{len(ref_usage)} enrichment(s) failed. Proceeding with available data.")

    all_refs_data = {}
    for ref_file in ref_jsons(ref_dir):
        all_refs_data[ref_file.stem] = json.loads(ref_file.read_text(encoding='utf-8'))

    logger.info("=== STEP 3: ALIGNING SCENE PROMPTS ===")
    aligned_scenes = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(align_scene_prompts, s, all_refs_data, llm): s for s in metadata['scenes']}
        for future in as_completed(futures):
            original_scene = futures[future]
            try:
                aligned_scenes.append(future.result())
            except Exception as e:
                logger.error(f"❌ Scene {original_scene.get('scene_id', '?')} alignment failed, keeping original: {e}")
                aligned_scenes.append(original_scene)
    aligned_scenes.sort(key=lambda s: s.get('scene_id', 0))

    metadata['scenes'] = aligned_scenes
    # Overwrite animation_metadata.json in-place — it IS the single source of truth
    out_path = metadata_path
    atomic_write(out_path, json.dumps(metadata, ensure_ascii=False, indent=2))
    logger.info(f"✅ Done. Metadata updated in-place: {out_path}")
    return out_path
