"""One scene through the four passes with continuity enforcement; one episode scene by scene."""
import copy
import hashlib
import json
import logging
from collections.abc import Callable

from lib.core.utils import detour, panel_counts, timeline
from lib.llm.base import BaseLLM
from lib.studio.continuity import ledger
from lib.studio.geometry.blocking import annotation, panel_checks
from lib.studio.geometry.vehicles import car_drivers
from lib.studio.qa import panel_lint
from lib.studio.screenwriter import cast
from lib.studio.screenwriter.enforce import (
    _enforce_ledger,
    _enforce_lint,
    _enforce_positions,
    canonical_contract,
    extras_issues,
    canonical_focus,
    canonical_panel_refs,
    frame_focus_holders,
    canonical_refs,
    drop_elsewhere,
    fill_places,
    unknown_ref_issues,
)
from lib.studio.screenwriter.episodes import (
    active_lighting,
    state_changes,
    _episode_type_block,
    _extract_episode_exit,
    _get_location_anchors,
    _scope_refs_to_scene,
)
from lib.studio.screenwriter.passes import (
    _merge_scene_passes,
    _pass1_architecture,
    _pass1a_state,
    _pass1b_disposition,
    _pass2_visual,
    _pass3_motion_audio,
    _resolve_effective_char_info,
    framed_state,
    pass2_frames,
    scene_scales,
    staging_block,
)

logger = logging.getLogger(__name__)


def generate_scene_4pass(
    scene_spec: dict,
    episode_context: dict,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    character_info: dict,
    continuity_block: str,
    episode_type_block: str,
    prev_episode_exit: dict = None,
    other_scenes: str = '',
) -> dict | None:
    """
    Orchestrate 4-pass scene generation.
    Falls back to None on failure (caller should use legacy single-call path).
    prev_episode_exit: _extract_episode_exit of the previous scene (this episode's or the last episode's).
    other_scenes: the episode's other scenes' scene_instructions: Pass 3 speaks none of their lines.
      visual_end → Pass 1; state → Pass 1A; Pass 1A is then checked against it by the ledger.
    """
    scene_id = scene_spec.get('scene_local_id', 1)
    logger.info(f"    🎬 4-pass generation: scene {scene_id}")

    every_ref = character_info
    character_info = _scope_refs_to_scene(character_info, ' '.join(
        [*(scene_spec.get(k) or '' for k in ('location', 'initial_disposition', 'scene_instructions')),
         *ledger.scene_places(scene_spec)]))  # every place of the environment keeps its refs and anchors
    canonical_contract(scene_spec, character_info)
    scene_cast = cast.scoped(character_info, scene_spec, prev_episode_exit)  # prompts only; checks see every ref
    location_anchors = _get_location_anchors(scene_cast)
    if location_anchors:
        logger.debug(f"      📐 Anchors loaded: {list(location_anchors.keys())}")
    elif any(info.get('type') in ('Room', 'Outdoor') for info in scene_cast.values()):  # a car blocks by seats
        logger.warning("      ⚠️  No room anchor_points found — spatial positions may be inaccurate. Run room-views first.")

    def run_1(correction=''):
        p1 = _pass1_architecture(scene_spec, episode_context, prompts, config, llm, continuity_block,
                                 episode_type_block, prev_episode_exit=prev_episode_exit, character_info=scene_cast,
                                 correction=correction)
        panel_lint.name_speakers(p1, scene_spec)
        return p1

    p1 = _enforce_lint(run_1(), run_1, lambda r: panel_lint.count_issues(r, scene_spec.get('panel_count', 9), scene_id)
                       + panel_lint.planned_issues(r, scene_spec, scene_id)
                       + panel_lint.architecture_issues(r, scene_id)
                       + panel_lint.packed_fall_issues(r, scene_id)
                       + panel_lint.scale_issues(r, scene_id, scene_scales((prev_episode_exit or {}).get('scene')))
                       + panel_lint.reveal_issues(
        r, scene_id, lambda name: cast.person(name, character_info)), 'Pass 1', patch=False,
                       severe=lambda issue: issue.message.startswith(panel_lint.PLANNED)
                       or issue.message.endswith(f"write exactly {scene_spec.get('panel_count', 9)}"))
    if not p1:
        return None
    canonical_focus(p1, character_info)
    logger.info(f"      ✅ Pass 1 done ({len(p1.get('panels', []))} panel stubs)")

    place_ids = ledger.anchor_ids(every_ref)

    def run_1a(correction=''):
        p1a = _pass1a_state(scene_spec, p1, prompts, config, llm, scene_cast, location_anchors,
                            episode_context=episode_context, prev_episode_exit=prev_episode_exit, correction=correction)
        fill_places(p1a, scene_spec)  # first: a vehicle prop is seen from the panel's place
        canonical_refs(p1a, character_info, ledger.scene_places(scene_spec))
        drop_elsewhere(p1a, scene_spec, place_ids)  # after: it tells people by name
        return p1a

    def counted(r):
        return panel_lint.count_issues(r, len(p1['panels']), scene_id)

    def short_of_panels(issue):
        return getattr(issue, 'message', '').endswith(f"write exactly {len(p1['panels'])}")

    p1a = _enforce_lint(run_1a(), run_1a, lambda r: counted(r) + unknown_ref_issues(r, character_info)
                         + panel_lint.state_issues(r, scene_id) + panel_lint.place_issues(r, scene_spec, scene_id)
                         + panel_lint.scope_issues(r, p1, scene_spec, scene_id, place_ids, ledger.vehicle_names(every_ref),
                                                   lambda name: cast.person(name, character_info))
                         + panel_lint.call_issues(r, scene_id)
                         + panel_lint.crossing_issues(r, p1, scene_spec, scene_id, character_info.get)
                         + panel_lint.gang_issues(r, scene_id, lambda name: cast.split_gang(name, character_info))
                         + panel_lint.agent_prop_issues(r, scene_id, lambda n: bool(
                             (info := character_info.get(cast.resolve(n, character_info) or ''))
                             and (info.get('type') == 'Vehicle' or cast.kind(info) == 'place'))),
                         'Pass 1A', severe=short_of_panels, vital=short_of_panels)
    p1a = _enforce_ledger(p1a, run_1a, scene_spec, prev_episode_exit, ledger.vehicle_names(character_info),
                          character_info.get)
    if short := counted(p1a):  # a stub state chain draws nobody: no positions, no sketches
        logger.error(f"      ❌ Pass 1A: {short[0]} — scene lost")
        return None
    frame_focus_holders(p1, p1a)
    if seated := [p.get('panel_index') for p in (p1a or {}).get('panels', [])
                  if car_drivers.seat_driver(p, scene_spec, character_info)]:
        logger.info(f"      🚗 a driver at the free wheel in panel(s) {seated}")
    logger.info(f"      ✅ Pass 1A done ({len(p1a['panels'])} states)")

    def run_1b(correction=''):
        return _pass1b_disposition(scene_spec, p1, p1a, prompts, llm, location_anchors, correction=correction,
                                   staging=staging_block(scene_spec, character_info.get))

    aspect = (config.get('image_generation') or {}).get('aspect_ratio', '9:16')
    p1b = _enforce_positions(p1a, run_1b(), run_1b, scene_spec, character_info, aspect, prev_episode_exit)
    if p1b:
        logger.info(f"      ✅ Pass 1B done ({len(p1b.get('panels', []))} camera/disposition entries)")
    else:
        logger.debug("      ⏭  Pass 1B skipped (no anchors or prompt) — Pass 2 will self-compute camera")

    # Substitute active variation refs for base character refs in Pass 2 char block
    effective_char_info = _resolve_effective_char_info(cast.with_used(scene_cast, character_info, p1a), p1a)

    def run_2(correction=''):
        return _pass2_visual(scene_spec, p1, p1a, prompts, config, llm, effective_char_info, location_anchors,
                             episode_context=episode_context, p1b_result=p1b, correction=correction)

    p2 = run_2()
    if not p2:
        return None
    frames, cars, framing = pass2_frames(scene_spec, p1, p1a, p1b, character_info, config)
    rules = (episode_context or {}).get('visual_continuity_rules', '')
    light, changes = active_lighting(rules), state_changes(rules)
    p2 = _enforce_lint(p2, run_2, lambda r: panel_lint.visual_issues(r, p1a, scene_id, frames, cars, p1)
                       + panel_lint.light_issues(r, light, scene_id, changes)
                       + extras_issues(r, p1b, character_info, scene_id), 'Pass 2')
    logger.info(f"      ✅ Pass 2 done ({len(p2.get('panels', []))} visuals)")

    p1a_framed = framed_state(p1a, framing)

    def run_3(correction=''):
        return _pass3_motion_audio(scene_spec, p1, p1a_framed, p2, prompts, config, llm,
                                   episode_context=episode_context, correction=correction,
                                   character_info=effective_char_info)

    p3 = run_3()
    if not p3:
        return None
    source = ' '.join((episode_context or {}).get(k) or '' for k in ('raw_narrative', 'rewritten_condensed_narrative'))
    p3 = _enforce_lint(p3, run_3, lambda r: panel_lint.motion_issues(
        r, scene_id, p1a_framed, p1, p2)
        + panel_lint.kept_issues(r, p1, scene_id, lambda nick: cast.person(nick, character_info))
        + panel_lint.reveal_speech_issues(r, p1, scene_id)
        + panel_lint.impact_issues(r, p1, scene_id)
        + panel_lint.foreign_line_issues(r, scene_id, scene_spec.get('scene_instructions') or '', other_scenes)
        + panel_lint.voiceover_issues(r, scene_id, source), 'Pass 3', severe=panel_lint.speech_weight)
    for note in panel_lint.motion_notes(p3, scene_id, source):
        logger.warning(f"      ⚠️  Pass 3 note: {note}")
    logger.info(f"      ✅ Pass 3 done ({len(p3.get('panels', []))} motion/audio entries)")

    merged = _merge_scene_passes(scene_spec, p1, p1a, p2, p3, p1b_result=p1b)
    canonical_panel_refs(merged, character_info, (episode_context or {}).get('daytime') or '')
    stats = annotation.annotate([merged], character_info.get, aspect, character_info)
    for sid, pid, note in stats['notes']:
        logger.warning(f"      ⚠️  Camera S{sid} P{pid}: {note}")
    for sid, pid, who, message in stats['conflicts']:
        if message.startswith(panel_checks.UNFRAMED_FOCUS):
            logger.error(f"      ❌ S{sid} P{pid} {who} {message} — scene kept; fix the placement or camera_position, "
                         "then `positions --write`")
        else:
            logger.warning(f"      ⚠️  Conflict kept after the retry: S{sid} P{pid} {who} {message}")
    logger.info(f"      ✅ Merged: {len(merged.get('panels', []))} panels")
    return merged


# ---------------------------------------------------------------------------
# Scene keyframe generation
# ---------------------------------------------------------------------------
def analyze_scenes_for_episode(
    episode_counter: int,
    text: str,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    all_episodes: list,
    character_info: dict = None,
    prev_continuity_rules: str = None,
    prev_active_questions: dict = None,
    prev_episode_exit: dict = None,
    saved: dict | None = None,
    save: Callable[[dict], None] | None = None,
) -> list:
    """Append (episode_counter, {'scenes': [...]}) to all_episodes; return the scene_local_ids that failed.
    `saved` maps a scene's key (its spec and the state it enters from) to the scene a stopped run already wrote; each
    new scene is added to it and handed to `save`."""
    saved = {} if saved is None else saved
    logger.info(f"\n🎥 MASTER CINEMATOGRAPHER: Preparing Keyframes for episode {episode_counter}...")

    # Extract episode metadata
    try:
        episode_data = json.loads(text)
        current_continuity = episode_data.get('visual_continuity_rules', '')
        episode_type = episode_data.get('episode_type', '')
        pov_character = episode_data.get('pov_character', '')
    except (json.JSONDecodeError, AttributeError):
        episode_data = {}
        current_continuity = ''
        episode_type = ''
        pov_character = ''

    continuity_block = ""
    if prev_continuity_rules:
        continuity_block += (
            f"\n## VISUAL CONTINUITY FROM PREVIOUS EPISODE — MANDATORY\n"
            f"These rules MUST be enforced in every panel of this episode:\n{prev_continuity_rules}\n"
        )
    if current_continuity:
        continuity_block += (
            f"\n## THIS EPISODE'S VISUAL STATE (carry forward to future scenes)\n{current_continuity}\n"
        )
    active_questions = episode_data.get('active_questions', {})
    if active_questions:
        q_lines = []
        for key, label in [('macro', 'MACRO'), ('episode', 'EPISODE'), ('scene', 'SCENE')]:
            val = active_questions.get(key, '')
            if val:
                q_lines.append(f"  {label}: {val}")
        planted = active_questions.get('planted_this_episode', '')
        if planted:
            q_lines.append(f"  PLANTED (pay off within 3 episodes): {planted}")
        if q_lines:
            continuity_block += (
                "\n## ACTIVE DRAMATIC QUESTIONS — keep these alive in panels\n"
                "Do NOT resolve the MACRO question. SCENE question should be visible through action/reaction:\n"
                + "\n".join(q_lines) + "\n"
            )
    if prev_active_questions:
        prev_planted = prev_active_questions.get('planted_this_episode', '')
        if prev_planted:
            continuity_block += (
                f"\n## PREVIOUSLY PLANTED QUESTIONS — must remain visibly alive or pay off this episode\n"
                f"  {prev_planted}\n"
            )

    episode_type_block = _episode_type_block(episode_type, pov_character, prompts, config)

    # Resolve scenes_spec: new format has scenes[], old format has screenplay_instructions
    scenes_spec = episode_data.get('scenes', [])
    if not scenes_spec:
        # Compat shim: old-format episode without scenes[] — synthesize a single scene
        panel_count_options = panel_counts(config)
        default_count = 9 if 9 in panel_count_options else panel_count_options[-1]
        scenes_spec = [{
            'scene_local_id': 1,
            'location': episode_data.get('location', ''),
            'panel_count': default_count,
            'scene_instructions': episode_data.get('screenplay_instructions', ''),
        }]
        logger.debug(f"  Episode {episode_counter}: no scenes[] found — using compat single-scene ({default_count} panels)")

    # Strip keys that go into scene-level context to avoid confusion
    episode_context = {
        k: v for k, v in episode_data.items()
        if k not in ('scenes', 'screenplay_instructions')
    }

    all_raw_scenes, missing = [], []
    for scene_spec in scenes_spec:
        scene_id = scene_spec.get('scene_local_id', 1)
        # the last scene of its own time: a detour continues its own earlier scene, the present its own
        exit_ctx = _extract_episode_exit({'scenes': all_raw_scenes}, timeline(scene_spec)) or (
            None if detour(scene_spec) else prev_episode_exit)
        if scene_spec.get('transition_in') == 'new_location':
            exit_ctx = None  # a declared cut elsewhere: no positions to carry
        key = hashlib.sha256(json.dumps([scene_spec, exit_ctx], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if key in saved:
            logger.info(f"    ⏭  Scene {scene_id}: loaded from the stopped run")
            all_raw_scenes.append(copy.deepcopy(saved[key]))
            continue
        try:
            scene = generate_scene_4pass(
                scene_spec=scene_spec,
                episode_context=episode_context,
                prompts=prompts,
                config=config,
                llm=llm,
                character_info=character_info,
                continuity_block=continuity_block,
                episode_type_block=episode_type_block,
                prev_episode_exit=exit_ctx,
                other_scenes='\n'.join(s.get('scene_instructions') or '' for s in scenes_spec if s is not scene_spec),
            )
        except Exception as e:
            logger.error(f"❌ Episode {episode_counter}, scene {scene_id}: {type(e).__name__}: {e}")
            scene = None
        if scene:
            scene['episode_id'] = episode_counter
            all_raw_scenes.append(scene)
            if save:
                saved[key] = copy.deepcopy(scene)
                save(saved)
        else:
            logger.error(f"❌ 4-pass failed for episode {episode_counter}, scene {scene_id} — skipping")
            missing.append(scene_id)

    all_episodes.append((episode_counter, {'scenes': all_raw_scenes}))
    logger.info(f"CINEMATOGRAPHER: Ready Keyframes for episode {episode_counter}")
    return missing
