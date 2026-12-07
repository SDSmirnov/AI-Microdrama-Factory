"""Pipeline driver: scenes per episode with checkpoints, merged into animation_metadata.json."""
import json
import logging
import os
import re
import tempfile
from pathlib import Path

from lib.core.state import ProjectState
from lib.core.utils import DEFAULT_OUTPUT_DIR
from lib.llm.base import BaseLLM
from lib.studio.screenwriter.episodes import (
    _extract_episode_exit,
    analyze_episodes_master,
)
from lib.studio.screenwriter.renumber import renumber
from lib.studio.screenwriter import cast, reversal
from lib.studio.screenwriter.reversal import apply_reversal_pass
from lib.studio.screenwriter.scenes import analyze_scenes_for_episode

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Checkpoint writer
# ---------------------------------------------------------------------------
def _write_episode_checkpoint(episode_counter: int, scenes: list, output_dir: Path):
    """Atomically write all refined scenes for an episode to its checkpoint file."""
    out_path = output_dir / f"animation_episode_scenes_{episode_counter:03d}_refined.json"
    content = json.dumps({'scenes': scenes}, ensure_ascii=False, indent=2)
    tmp_fd, tmp_name = tempfile.mkstemp(dir=output_dir, suffix='.json.tmp')
    try:
        with os.fdopen(tmp_fd, 'w', encoding='utf-8') as f:
            f.write(content)
        os.replace(tmp_name, out_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Single scene processing
# ---------------------------------------------------------------------------
def process_single_scene(
    episode_counter: int,
    scene_id: int,
    scene: dict,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    all_scenes: list,
    output_dir: Path = None,
) -> dict:
    output_dir = output_dir or DEFAULT_OUTPUT_DIR
    scene['scene_id'] = scene_id
    scene['episode_id'] = episode_counter
    for idx, panel in enumerate(scene.get('panels', []), 1):
        panel['panel_index'] = idx
        panel.setdefault('is_reversed', False)
        panel.setdefault('motion_prompt_reversed', '')
        panel.setdefault('motion_intent', '')
        panel.setdefault('voiceover', '')
        panel.setdefault('voiceover_settings', {})
        panel.setdefault('emotional_beat', '')
        panel.setdefault('hook_type', 'none')
        panel.setdefault('text_safe_composition', True)
        panel.setdefault('panel_type', 'narrative')
        panel.setdefault('transition_to_next', 'hard_cut')
        panel.setdefault('sound_design', 'silence')
        panel.setdefault('location_references', [])
        panel.setdefault('visual_disposition', '')

    if reversal.enabled(config):
        scene = apply_reversal_pass(scene, prompts, config, llm)
    else:
        # Reversal pass disabled: clear is_reversed so downstream animation/render
        # treats all panels as forward clips.
        for panel in scene.get('panels', []):
            panel['is_reversed'] = False
            panel['motion_prompt_reversed'] = ''
        logger.info(f"      ⏭  Scene {scene['scene_id']}: reversal pass disabled — all panels treated as forward")

    all_scenes.append(scene)
    return scene


# ---------------------------------------------------------------------------
# Scene phases, shared by `screenplay` and `scenes`
# ---------------------------------------------------------------------------
def _raw_path(output_dir: Path, ep_id: int) -> Path:
    return output_dir / f"animation_episode_scenes_{ep_id:03d}.json"


def _refined_path(output_dir: Path, ep_id: int) -> Path:
    return output_dir / f"animation_episode_scenes_{ep_id:03d}_refined.json"


def _load_checkpoint(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning(f"⚠️  {path.name} unreadable ({exc}), re-running")
        return None


def _scene_phases(
    episodes: list,
    episodes_list: list,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    output_dir: Path,
    character_info: dict = None,
    state: ProjectState | None = None,
    resume: bool = False,
    prev_episode_exit: dict | None = None,
) -> tuple[list, list]:
    """
    Phase 2: the four passes, episode by episode, each scene continuing from the last present-day one
    (prev_episode_exit seeds the first). Phase 3: the reversal pass. Both checkpoint per episode.
    Returns (scenes with scene_id 1..N in story order, ids of episodes that lost a scene or failed whole,
    ids of episodes written anew rather than loaded from their reversal checkpoint).

    An episode is marked done only when every one of its scenes came through, so a resumed run redoes
    an incomplete episode instead of keeping its holes; new raw scenes make its reversal checkpoint stale.
    """
    prev_of = {ep['episode_id']: episodes_list[i - 1] for i, ep in enumerate(episodes_list) if i}
    analyzed, incomplete = [], []
    for ep in episodes:
        ep_id = ep['episode_id']
        data = resume and state and state.episode_raw_done(ep_id) and _load_checkpoint(_raw_path(output_dir, ep_id))
        if data:
            logger.info(f"⏭  Episode {ep_id}: raw checkpoint loaded (skipping LLM analysis)")
        else:
            if state:
                state.reset('screenplay', 'ep_raw', ep_id)
                state.reset('screenplay', 'ep_refined', ep_id)
            prev = prev_of.get(ep_id, {})
            done: list = []
            try:
                missing = analyze_scenes_for_episode(
                    ep_id, json.dumps(ep, ensure_ascii=False, indent=2), prompts, config, llm, done,
                    character_info=character_info,
                    prev_continuity_rules=prev.get('visual_continuity_rules', ''),
                    prev_active_questions=prev.get('active_questions', {}),
                    prev_episode_exit=prev_episode_exit,
                )
            except Exception as e:
                logger.error(f"❌ Episode {ep_id} scene analysis failed: {e}")
                incomplete.append(ep_id)
                continue
            data = done[0][1]
            _raw_path(output_dir, ep_id).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            if missing:
                logger.error(f"❌ Episode {ep_id}: scene(s) {missing} failed — not checkpointed, "
                             f"a resumed run redoes the episode")
                incomplete.append(ep_id)
            elif state:
                state.mark_episode_raw_done(ep_id)
            logger.info(f"  💾 Episode {ep_id}: raw checkpoint written")
        analyzed.append((ep_id, data))
        prev_episode_exit = _extract_episode_exit(data) or prev_episode_exit

    scenes, fresh = [], set()
    for ep_id, data in sorted(analyzed, key=lambda e: e[0]):
        raw = data.get('scenes', [])
        ids = range(len(scenes) + 1, len(scenes) + 1 + len(raw))
        refined = (resume and state and state.episode_refined_done(ep_id)
                   and _load_checkpoint(_refined_path(output_dir, ep_id)))
        if refined and len(refined.get('scenes', [])) == len(raw):
            for scene, sid in zip(refined['scenes'], ids):
                scene['scene_id'] = sid  # an earlier episode may have gained or lost scenes
            scenes += refined['scenes']
            logger.info(f"⏭  Episode {ep_id}: reversal checkpoint loaded (skipping)")
            continue
        fresh.add(ep_id)
        processed, failed = [], []
        for sid, scene in zip(ids, raw):
            try:
                processed.append(process_single_scene(ep_id, sid, scene, prompts, config, llm, scenes, output_dir))
            except Exception as e:
                logger.error(f"❌ Scene {sid} (episode {ep_id}) reversal failed: {e}")
                failed.append(sid)
        if failed:
            incomplete.append(ep_id)
        if processed:
            try:
                _write_episode_checkpoint(ep_id, processed, output_dir)
                if state and ep_id not in incomplete:
                    state.mark_episode_refined_done(ep_id)
            except Exception as e:
                logger.warning(f"⚠️  Could not write checkpoint for episode {ep_id}: {e}")
    return scenes, sorted(set(incomplete)), fresh | set(incomplete)


def run_scenes_pipeline(
    episodes: list,
    episodes_list: list,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    output_dir: Path,
    character_info: dict = None,
    state: ProjectState | None = None,
    resume: bool = False,
    prev_episode_exit: dict | None = None,
) -> tuple[list, list, set]:
    """The `scenes` subcommand: chosen episodes through phases 2 and 3; prev_episode_exit is where the episode
    before the first chosen one ends. Returns _scene_phases' (scenes, incomplete, fresh); merge_scenes numbers."""
    return _scene_phases(episodes, episodes_list, prompts, config, llm, output_dir, character_info, state,
                         resume, prev_episode_exit)


# ---------------------------------------------------------------------------
# Scene merge / upsert
# ---------------------------------------------------------------------------
def merge_scenes(old_metadata: dict, new_scenes: list, new_ep_ids: set, output_dir: Path,
                 rewritten: set | None = None, refs: dict | None = None) -> list:
    """Upsert new_scenes (the whole of episodes new_ep_ids) into old_metadata['scenes'], renumbered in story
    order: files of kept scenes follow their new id. Old files of the `rewritten` episodes (default: all of
    new_ep_ids) are set aside; an episode re-read from its checkpoint, or only re-reversed, keeps them."""
    old_scenes = old_metadata.get('scenes', [])
    kept = sorted((s for s in old_scenes if s.get('episode_id') not in new_ep_ids), key=lambda s: s['scene_id'])
    return steady_voices(renumber(old_scenes, kept + list(new_scenes), output_dir,
                                  fresh=new_ep_ids if rewritten is None else rewritten), refs)


_GENDER_TAG = re.compile(r'\((?:(м)(?:уж\w*)?|(ж)(?:ен\w*)?|(m)(?:ale)?|(f)(?:emale)?)\.?\)(?=\s*:)', re.I)


_REF_VOICE = re.compile(r'^\s*(male|female)\b\W*(\d{1,3})\b', re.I)


def ref_voice(info: dict | None) -> dict:
    """{'gender', 'age'} a character ref's `voice` opens with ('male, 34, calm baritone…'); {} without one."""
    m = _REF_VOICE.match(str((info or {}).get('voice') or ''))
    return {'gender': m[1].lower(), 'age': m[2]} if m else {}


def steady_voices(scenes: list, refs: dict | None = None) -> list:
    """One voice per character across episodes, written apart: the ref's own voice (gender, age) when it states one,
    else their first voiceover gender and age stay; a nick and a ref name of one person are one voice (CRAB: Lin was
    21 as 'Lin Wei-min' and 24 as 'L-N-Vey-M-N', the 26-year-old Chen 28 and then 48). Dialogue gender tags
    ('(муж.)', '(male)') shrink to one letter."""
    first: dict[str, dict] = {}
    for scene in scenes:
        for panel in scene.get('panels', []):
            if panel.get('dialogue'):
                panel['dialogue'] = _GENDER_TAG.sub(lambda m: f'({next(filter(None, m.groups())).lower()})',
                                                    panel['dialogue'])
            voice = panel.get('voiceover_settings') or {}
            if not (actor := voice.get('actor')):
                continue
            key = (cast.person(actor, refs) if refs else None) or actor
            if refs and (own := ref_voice(refs.get(key))):
                voice.update(own)  # the cast voice wins, placeholders included: the video prompt reads them
                continue
            # the schema requires every field, so a panel without voiceover carries placeholders, not a voice
            if (panel.get('voiceover') or '').strip():
                voice.update(first.setdefault(key, {k: voice[k] for k in ('gender', 'age') if voice.get(k)}))
    return scenes


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------
def analyze_scenes_master(
    text: str,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    character_info: dict = None,
    output_dir: Path = None,
    state: ProjectState | None = None,
    resume: bool = False,
    episodes_only: bool = False,
) -> dict:
    """
    Full pipeline: episodes → scenes → reversal → save JSONs.
    Returns {'scenes': [...], 'incomplete_episodes': [episode ids that lost a scene],
             'fresh_episodes': [episode ids written anew, not loaded from a checkpoint]}.

    With resume=True and a ProjectState, each completed phase is skipped and
    loaded from its checkpoint file:
      - Phase 1 (episodes):  skipped if state.episodes_done()  → load animation_episodes.json
      - Phase 2 (raw/ep):    skipped if state.episode_raw_done(N) → load animation_episode_scenes_NNN.json
      - Phase 3 (reversal/ep): skipped if state.episode_refined_done(N) → load *_refined.json
    """
    output_dir = output_dir or DEFAULT_OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── Phase 1: episode breakdown ────────────────────────────────────────────
    episodes_path = output_dir / "animation_episodes.json"
    if resume and state and state.episodes_done() and episodes_path.exists():
        try:
            episodes = json.loads(episodes_path.read_text(encoding='utf-8'))
            logger.info("⏭  Phase 1: episode breakdown loaded from checkpoint (skipping LLM)")
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning(f"⚠️  Episode checkpoint unreadable ({exc}), re-generating")
            episodes = None
    else:
        episodes = None

    if episodes is None:
        episodes = analyze_episodes_master(text, prompts, config, llm, character_info=character_info)
        if not episodes:
            raise RuntimeError(
                "analyze_episodes_master returned None or empty — check LLM response and API key"
            )
        episodes_path.write_text(json.dumps(episodes, ensure_ascii=False, indent=2), encoding='utf-8')
        if state:
            state.mark_episodes_done(len(episodes.get('episodes', [])))
    logger.debug(episodes)

    if episodes_only:
        logger.info("✅ animation_episodes.json written — stopping (episodes-only mode).")
        return None

    scenes, incomplete, fresh = _scene_phases(
        episodes.get('episodes', []), episodes.get('episodes', []), prompts, config, llm, output_dir,
        character_info, state, resume)
    if not scenes:
        raise RuntimeError("No scene came through scene analysis — aborting pipeline")
    return {'scenes': scenes, 'incomplete_episodes': incomplete, 'fresh_episodes': sorted(fresh)}
