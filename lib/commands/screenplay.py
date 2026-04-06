"""Screenplay commands: screenplay, scenes, positions, summary, suno-prompt, split-book."""
import hashlib
import json
import logging
import os
import sys
from pathlib import Path

from lib.commands.common import _make_llm
from lib.core.project import load_project
from lib.core.prompts import resolve_style_file
from lib.core.source_reader import read_source
from lib.core.state import ProjectState
from lib.core.utils import REQUESTED_DIR, atomic_write, ref_jsons, safe_name
from lib.studio.bible.bible_query import load_bible
from lib.studio.artist.image_prompt import export_image_prompt
from lib.studio.artist.render_utils import _load_scenes
from lib.studio.bible.bookbinder import split_book
from lib.studio.continuity import lost_found
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.room_blocking import outsized
from lib.studio.geometry.positions.positions import active_stations
from lib.studio.geometry.rooms.room_plan import run_room_plans
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.screenwriter import cast, previously
from lib.studio.screenwriter.episodes import canonical_people
from lib.studio.geometry.rooms.room_qa import places_without_anchors
from lib.studio.screenwriter.pipeline import analyze_scenes_master, merge_scenes, run_scenes_pipeline
from lib.studio.screenwriter.episodes import _extract_episode_exit
from lib.studio.screenwriter.pipeline import steady_voices
from lib.studio.screenwriter.renumber import renumber

logger = logging.getLogger(__name__)


def _require_anchors(project, args, llm=None, config: dict | None = None) -> None:
    """Exit 2 when a place has no anchors: its scenes would be written with no blocking, which a passing
    run hides (the screenplay only logs a warning per scene). --allow-missing-anchors accepts that."""
    if missing := places_without_anchors(project):
        auto_plan = getattr(args, 'plan_missing_anchors', False) or os.getenv('AI_AUTO_PLAN_ANCHORS', '').strip() == '1'
        if auto_plan and llm is not None:
            logger.info(f"📐 Planning missing text-first anchors before screenplay: {missing}")
            run_room_plans(project, llm, config or {}, force=False, include_outdoor=True)
            missing = places_without_anchors(project)
            if not missing:
                return
        if getattr(args, 'allow_missing_anchors', False):
            logger.warning(f"⚠️  No anchor_points for {missing}; their scenes get no blocking")
            return
        logger.error(f"❌ No anchor_points for {missing}. Run `room-plan` (fast text-only anchors), "
                     "pass `--plan-missing-anchors` (`AI_AUTO_PLAN_ANCHORS=1`), run `room-views`, "
                     "or pass `--allow-missing-anchors` to write those scenes without blocking.")
        sys.exit(2)


NEEDS_CASTING = 3  # an exit code of its own: make runs cast-requested, then resumes the screenplay


def _cast_gate(project, bible, chapter):
    """After the plan: a blank card in ref_thriller/.requested/ for each person or place it features with no ref, then
    exit NEEDS_CASTING. A resumed run reads the same plan; a name cast since then no longer stops it."""
    def gate(episodes: dict) -> None:
        if not (cards := cast.requested_casting(episodes, bible, project.character_info, chapter)):
            return
        folder = project.ref_dir / REQUESTED_DIR
        folder.mkdir(parents=True, exist_ok=True)
        for name, card in cards.items():
            atomic_write(folder / f"{safe_name(name)}.json", json.dumps(card, indent=2, ensure_ascii=False))
        logger.error(f"❌ Needs casting: {', '.join(cards)}. Run `make cast-requested`, then `screenplay RESUME=1`.")
        sys.exit(NEEDS_CASTING)
    return gate


def _read_metadata(meta_path: Path) -> dict:
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e:
        logger.error(f"❌ Corrupt animation_metadata.json: {e}. Back up and delete the file before retrying.")
        sys.exit(1)


def _exit_if_incomplete(incomplete: list) -> None:
    """Exit 2 (stopping make chains) when an episode lost a scene: its film would play with a hole."""
    if incomplete:
        logger.error(f"❌ Episode(s) {incomplete} incomplete — rerun (RESUME=1 redoes only those)")
        sys.exit(2)


def _exit_before(episodes: list, episodes_list: list, metadata: dict) -> dict | None:
    """Where the episode before the first chosen one ends, from the metadata: the chosen one continues it."""
    ids = [e['episode_id'] for e in episodes_list]
    first = ids.index(episodes[0]['episode_id']) if episodes else 0
    if not first:
        return None
    prev = sorted((s for s in metadata.get('scenes', []) if s.get('episode_id') == ids[first - 1]),
                  key=lambda s: s['scene_id'])
    if not prev:
        logger.warning(f"⚠️  Episode {ids[first - 1]} is not in animation_metadata.json: "
                       f"episode {ids[first]} starts without its ending")
    return _extract_episode_exit({'scenes': prev})


def cmd_screenplay(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    load_character_refs(project)

    resume = getattr(args, 'resume', False)
    episodes_only = getattr(args, 'episodes_only', False)
    if not episodes_only:
        _require_anchors(project, args, llm=llm, config=config)
    text = read_source(args.novel)
    sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
    bible = load_bible(project.bible_dir)
    chapter = cast.chapter_of(bible, Path(args.novel).stem, sha)
    cast.annotate(project.character_info, bible, chapter)
    try:
        scope = cast.story_scope(bible, chapter, project.character_info) | {
            'previously': previously.load(config, bible, chapter, sha)}
    except ValueError as e:
        logger.error(f"❌ {e}")
        sys.exit(2)
    state = ProjectState.load(project.state_path())
    state.bind_source(sha)
    data = analyze_scenes_master(
        text, prompts, config, llm,
        character_info=project.character_info,
        output_dir=project.output_dir,
        state=state,
        resume=resume,
        episodes_only=episodes_only,
        review_script=not getattr(args, 'no_review', False),
        scope=scope,
        gate=_cast_gate(project, bible, chapter),
    )
    if episodes_only:
        return
    if not data or 'scenes' not in data:
        logger.error("❌ Failed to generate screenplay.")
        sys.exit(1)

    incomplete, fresh = data.pop('incomplete_episodes', []), set(data.pop('fresh_episodes', []))
    meta_path = project.output_dir / "animation_metadata.json"
    data['scenes'] = steady_voices(renumber(_read_metadata(meta_path).get('scenes', []), data['scenes'],
                                            project.output_dir, fresh), project.character_info)
    data.setdefault('config', config)
    atomic_write(meta_path, json.dumps(data, ensure_ascii=False, indent=2))
    for scene in data['scenes']:
        export_image_prompt(scene, scene['scene_id'], prompts, config, project)
    logger.info(f"\n✅ Done. JSONs in {project.output_dir}/, prompts in {project.image_prompts_dir}/")
    _exit_if_incomplete(incomplete)


def cmd_scenes(args):
    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    load_character_refs(project)
    _require_anchors(project, args, llm=llm, config=config)

    episodes_path = project.output_dir / "animation_episodes.json"
    if not episodes_path.exists():
        logger.error("❌ animation_episodes.json not found. Run 'screenplay' first.")
        sys.exit(1)

    # a plan written before a contract rule (seats as the text says, Sevens.07) gets it here too
    episodes_data = canonical_people(json.loads(episodes_path.read_text(encoding='utf-8')), project.character_info)
    episodes_list = episodes_data.get('episodes', [])

    scene_arg = args.scene if hasattr(args, 'scene') else 'all'
    if scene_arg != 'all':
        try:
            target = int(scene_arg)
        except ValueError:
            logger.error(f"❌ Invalid scene number: {scene_arg!r}. Expected an integer.")
            sys.exit(1)
        episodes = [e for e in episodes_list if e.get('episode_id') == target]
    else:
        episodes = episodes_list

    resume = getattr(args, 'resume', False)
    state = ProjectState.load(project.state_path())
    bible = load_bible(project.bible_dir)
    cast.annotate(project.character_info, bible, cast.chapter_of(bible, sha=state.source_sha256))

    meta_path = project.output_dir / "animation_metadata.json"
    metadata = _read_metadata(meta_path)
    all_scenes, incomplete, fresh = run_scenes_pipeline(
        episodes, episodes_list, prompts, config, llm,
        output_dir=project.output_dir,
        character_info=project.character_info,
        state=state,
        resume=resume,
        prev_episode_exit=_exit_before(episodes, episodes_list, metadata),
    )
    logger.info(f"\n✅ Done. {len(all_scenes)} scene(s) processed.")
    if all_scenes:
        new_ep_ids = {s.get('episode_id') for s in all_scenes if s.get('episode_id')}
        metadata['scenes'] = merge_scenes(metadata, all_scenes, new_ep_ids, project.output_dir, rewritten=fresh,
                                         refs=project.character_info)
        metadata.setdefault('config', config)
        atomic_write(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))
        logger.info(f"✅ animation_metadata.json updated: {len(metadata['scenes'])} total scene(s)")
    _exit_if_incomplete(incomplete)


def cmd_summary(args):
    project, _, _ = load_project(style=args.style)
    llm = _make_llm(args.llm, project)

    novel_text = read_source(args.novel)
    sha = hashlib.sha256(novel_text.encode('utf-8')).hexdigest()

    meta_path = project.output_dir / "animation_metadata.json"
    scenes_block = ""
    cliffhanger_info = ""
    produced = ProjectState.load(project.state_path()).source_sha256
    if meta_path.exists() and produced not in (None, sha):
        logger.warning(f"⚠️  {meta_path} was made from another source: summarising {args.novel} from its text alone")
    elif meta_path.exists():
        metadata = json.loads(meta_path.read_text(encoding='utf-8'))
        scenes = metadata.get('scenes', [])
        scene_summaries = []
        for scene in scenes:
            panels = scene.get('panels', [])
            panel_texts = []
            for p in panels:
                hook = p.get('hook_type', '')
                parts = [f"[{hook}]" if hook else "", p.get('visual_start', ''), p.get('visual_end', '')]
                dlg = p.get('dialogue', '') or p.get('voiceover', '') or p.get('caption', '')
                if dlg:
                    parts.append(f"[{dlg}]")
                panel_texts.append(" → ".join(t for t in parts if t))
            scene_summaries.append(
                f"Scene {scene['scene_id']} [{scene.get('location', '')}]:\n"
                + "\n".join(f"  {i+1}. {t}" for i, t in enumerate(panel_texts))
            )
        scenes_block = "\n\n".join(scene_summaries)
        # Extract cliffhanger info from the final panel of the last scene
        if scenes:
            last_p = (scenes[-1].get('panels', [None]))[-1]
            if last_p:
                cliffhanger_info = (
                    f"hook_type: {last_p.get('hook_type', 'unknown')}\n"
                    f"visual_end: {last_p.get('visual_end', '')}\n"
                    f"emotional_beat: {last_p.get('emotional_beat', '')}"
                )

    refs_block = ""
    ref_dir = project.ref_dir
    if ref_dir.exists():
        refs = []
        for rj in ref_jsons(ref_dir):
            try:
                d = json.loads(rj.read_text(encoding='utf-8'))
                name = d.get('name') or rj.stem
                desc = d.get('visual_description') or d.get('description') or ''
                state = d.get('state') or d.get('current_state') or ''
                refs.append(f"- {name}: {desc}" + (f" [{state}]" if state else ""))
            except Exception as e:
                logger.warning(f"⚠️  Unreadable ref {rj.name}: {e}")
        refs_block = "\n".join(refs)

    prompt = f"""You are a production continuity writer.
Given the source text of the current chapter and the visual scenes produced for it,
write a **Chapter Summary** that will be used as context when generating the NEXT chapter.

The summary must cover:
1. **Plot state** — what happened, key events, unresolved conflicts
2. **Character states** — who is where, what changed for each character, emotional arc
3. **Visual continuity** — established looks, key locations, lighting/color palette, camera style
4. **Narrative thread** — the cliffhanger or setup that carries into the next chapter
5. **Production notes** — any visual motifs, recurring symbols, tone to maintain
6. **Cliffhanger chain** — classify the episode-ending cliffhanger by type and recommend what type to use NEXT to avoid audience fatigue. Types: physical_threat (use sparingly — fatigue risk), revelation (needs logical setup), emotional_rupture (betrayal/unexpected silence), interrupted_action (lowest intensity, safest for routine transitions). Rotate — never repeat the same type twice in a row.

Be precise, concise, and production-ready. Write in English, whatever the language of the source; call people and places by their
CHARACTER REFERENCES names, and quote a line of dialogue only in its own words.
This summary will be injected verbatim into the next chapter prompt.

---
## SOURCE TEXT (current chapter)

{novel_text}

---
## PRODUCED SCENES

{scenes_block or "(no scenes data available)"}

---
## EPISODE-ENDING CLIFFHANGER (final panel)

{cliffhanger_info or "(no cliffhanger data available)"}

---
## CHARACTER REFERENCES

{refs_block or "(no character refs available)"}

RETURN JSON, CONTENTS IN ENGLISH:
{{
    "current_logline": "logline state from the start to the moment",
    "plot_state": "what happened, key events, unresolved conflicts",
    "character_states": "who is where, what changed for each character, emotional arc",
    "visual_continuity": "established looks, key locations, lighting/color palette, camera style",
    "narrative_thread": "the cliffhanger or setup that carries into the next chapter",
    "production_notes": "any visual motifs, recurring symbols, tone to maintain",
    "cliffhanger_chain": {{
        "last_type": "one of: physical_threat | revelation | emotional_rupture | interrupted_action",
        "last_description": "one sentence: what exactly the cliffhanger showed",
        "avoid_next": "the type(s) to avoid in the next episode to prevent fatigue",
        "recommend_next": "the recommended cliffhanger type for the next episode and why"
    }},
    "summary_notes": "detailed summary for context"
}}
"""

    result = llm.make_json(prompt)
    if not result:
        logger.error("❌ LLM returned empty summary")
        sys.exit(1)

    result |= {'source': Path(args.novel).name, 'source_sha256': sha}  # checked by previously.load
    out_path = Path(args.output)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    logger.info(f"✅ Summary written to {out_path}")


def cmd_suno_prompt(args):
    project, _, _ = load_project(style=args.style)
    llm = _make_llm(args.llm, project)

    episodes_path = project.output_dir / "animation_episodes.json"
    if not episodes_path.exists():
        logger.error("❌ animation_episodes.json not found — run 'make screenplay' first")
        sys.exit(1)

    episodes_raw = episodes_path.read_text(encoding='utf-8')
    meta_path = project.output_dir / "animation_metadata.json"
    scenes = json.loads(meta_path.read_text(encoding='utf-8'))['scenes'] if meta_path.exists() else []
    seconds = sum(p.get('duration') or 0 for s in scenes for p in s['panels']) or 90

    prompt = f"""Need single Suno Instrumental prompt for this episode, for full {seconds:g} seconds.
{episodes_raw}

Generate ONE Suno AI music prompt (instrumental only, no vocals) that:
- Fits the overall tone, locations, and emotional arc of the full episode
- Is {seconds:g} seconds long (specify tempo, structure, and dynamic arc)
- Uses Suno-compatible style tags: genre, instruments, mood, tempo, energy progression
- Starts with a hook, builds through the episode, ends with a resolution or cliffhanger sting
- Is concise: 1-3 sentences or a comma-separated tag list that Suno understands

RETURN JSON:
{{"suno_prompt": "the complete Suno prompt string"}}
"""

    result = llm.make_json(prompt)
    if not result or 'suno_prompt' not in result:
        logger.error("❌ LLM returned empty or invalid response")
        sys.exit(1)

    suno = result['suno_prompt']
    out_path = Path(args.output)
    out_path.write_text(suno, encoding='utf-8')
    print(suno)
    logger.info(f"✅ Suno prompt written to {out_path}")


def cmd_split_book(args):

    project, _, _ = load_project(style=args.style)

    shrinker_prompt = resolve_style_file(args.style, "book-shrinker")
    if shrinker_prompt is None:
        logger.error(f"❌ book-shrinker.md not found for style '{args.style}'")
        sys.exit(1)

    llm = _make_llm(args.llm, project)
    text = read_source(args.novel)
    out_dir = Path(args.output_dir)

    try:
        files = split_book(text, llm, shrinker_prompt, out_dir, season=args.season)
    except RuntimeError as e:
        logger.error(f"❌ {e}")
        sys.exit(1)
    logger.info(f"✅ Split into {len(files)} episode file(s) in {out_dir}/")


def cmd_positions(args):

    project, _, config = load_project(style=args.style)
    load_character_refs(project)
    story = scenes = _load_scenes(project)
    if args.scene != 'all':
        scenes = [s for s in scenes if str(s.get('scene_id')) == args.scene]
    _place_stations(project, story, args.write)
    stats = annotate(scenes, project.character_info.get, config['image_generation'].get('aspect_ratio', '9:16'),
                     project.character_info, story)
    # after annotate: a body's spot is its fresh pos. The whole story: a scene filter cuts no record
    found = lost_found.collect(story, project.character_info.get)
    lost_found.write(project.ref_dir, found)  # a side file renders read, not the metadata: written without --write
    logger.info(f"🧳 Lost and found: {sum(map(len, found.values()))} record(s) at {len(found)} place(s) in "
                f"{project.ref_dir / lost_found.FOLDER}")
    for place, recs in found.items():
        for r in recs:
            at = f"[{r['anchor']}]" if r['kind'] == 'prop' else f"({r['x']}, {r['y']})"
            logger.info(f"  🧳 {place}: {r['kind']} {r['ref']} at {at} from {lost_found.label(r['dropped_at'])} "
                        f"to {lost_found.label(r['picked_at'])}")
    for scene in scenes:
        for panel in scene.get('panels', []):
            for a in panel.get('state', {}).get('actors', []):
                pos = a.get('pos')
                if outsized(project.character_info.get(a.get('visual_ref') or '')
                            or project.character_info.get(a.get('name', ''))):
                    logger.debug(f"  S{scene.get('scene_id')} P{panel.get('panel_index')} {a.get('name')}: outsized, text-placed")
                elif a.get('in_frame') and not pos and panel.get('camera_hfov'):
                    logger.warning(f"  ⚠️  S{scene.get('scene_id')} P{panel.get('panel_index')} {a.get('name')}: unplaced — {a.get('position', '')[:80]}")
                elif pos:
                    logger.debug(f"  S{scene.get('scene_id')} P{panel.get('panel_index')} {a.get('name')}: {pos}")
    for sid, pid, note in stats['camera_fixed']:
        logger.warning(f"  ⚠️  S{sid} P{pid}: {note}")
    for sid, pid, note in stats['notes']:
        logger.warning(f"  ⚠️  S{sid} P{pid} camera: {note}")
    for sid, pid, who, message in stats['conflicts']:
        logger.warning(f"  ⚠️  S{sid} P{pid} {who} {message}")
    logger.info(f"📍 {stats['placed']}/{stats['in_frame']} in-frame actors placed on {stats['panels']} anchored panel(s); "
                f"{len(stats['camera_fixed'])} camera(s) corrected")
    if args.write:
        path = project.output_dir / 'animation_metadata.json'
        if not path.exists():
            logger.error(f"❌ {path} not found; --write updates only animation_metadata.json")
            sys.exit(1)
        data = json.loads(path.read_text(encoding='utf-8'))
        by_id = {s.get('scene_id'): s for s in scenes}
        data['scenes'] = [by_id.get(s.get('scene_id'), s) for s in data['scenes']]
        path.with_name('animation_metadata_before_positions.json').write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
        atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))
        logger.info(f"💾 Positions and cameras written to {path} (backup: animation_metadata_before_positions.json)")



def _place_stations(project, story: list[dict], write: bool) -> None:
    """Outdoor derived views not yet rendered stand where the story's people are (positions.active_stations): set in
    memory before the cameras are solved, saved to the truth view's anchor_points.custom_stations only with --write.
    A station set by hand is kept: only the views listed in anchor_points.auto_stations are the code's to replace."""

    def rendered(name: str) -> bool:
        return ((project.ref_dir / f'{safe_name(name)}.png').exists()
                and not (project.character_info.get(name) or {}).get('needs_regenerate'))

    for base, views in active_stations(story, project.character_info.get, rendered).items():
        name = f'{base}-View-Primary'
        info = project.character_info[name]
        custom, auto = dict(info['anchor_points'].get('custom_stations') or {}), set(
            info['anchor_points'].get('auto_stations') or [])
        for s, v in views.items():
            if s in custom and s not in auto:
                logger.info(f"  📐 {base}-{s}: its station set by hand is kept")
                continue
            custom.pop(s, None)
            auto.discard(s)
            if v:
                custom[s] = v
                auto.add(s)
            logger.info(f"  📐 {base}-{s}: " + (f"station ({v[0]:.2f}, {v[1]:.2f}) on the active area" if v
                                                 else "the default station frames the active area"))
        stations = ({'custom_stations': custom} if custom else {}) | ({'auto_stations': sorted(auto)} if auto else {})

        def placed(anchors: dict) -> dict:
            return {k: v for k, v in anchors.items() if k not in ('custom_stations', 'auto_stations')} | stations

        if (anchors := placed(info['anchor_points'])) == info['anchor_points']:
            continue
        project.character_info[name] = {**info, 'anchor_points': anchors}
        if write:
            path = project.ref_dir / f'{safe_name(name)}.json'
            data = json.loads(path.read_text(encoding='utf-8'))
            data['anchor_points'] = placed(data['anchor_points'])
            atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False))
            logger.info(f"  💾 {name}: custom_stations saved")


def register(sub):
    p = sub.add_parser('screenplay', help='Full screenplay + keyframe pipeline')
    p.add_argument('novel', help='Novel text file')
    p.add_argument('--resume', action='store_true', default=False,
                   help='Skip already-completed phases (episodes/raw/refined) using pipeline_state.json')
    p.add_argument('--episodes-only', action='store_true', default=False,
                   help='Stop after writing animation_episodes.json (skip scene keyframe generation)')
    p.add_argument('--no-review', action='store_true',
                   help='Skip the script critic and editor between the episode breakdown and the scenes')
    p.add_argument('--allow-missing-anchors', action='store_true',
                   help='Write scenes in places without anchor_points (no blocking) instead of exiting 2')
    p.add_argument('--plan-missing-anchors', action='store_true',
                   help='Generate text-first anchor_points on the fly for any Room/Outdoor place lacking them')
    p.set_defaults(func=cmd_screenplay)

    p = sub.add_parser('positions', help='Resolve actor positions and panel cameras from anchors (rooms and outdoor)')
    p.add_argument('scene', nargs='?', default='all', help='Scene number or "all"')
    p.add_argument('--write', action='store_true', help='Save pos / camera fields into animation_metadata.json (backup kept)')
    p.set_defaults(func=cmd_positions)

    p = sub.add_parser('scenes', help='Generate keyframes for episode(s)')
    p.add_argument('scene', nargs='?', default='all', help='Episode number or "all"')
    p.add_argument('--resume', action='store_true', default=False,
                   help='Skip episodes whose refined checkpoint is already done')
    p.add_argument('--allow-missing-anchors', action='store_true',
                   help='Write scenes in places without anchor_points (no blocking) instead of exiting 2')
    p.add_argument('--plan-missing-anchors', action='store_true',
                   help='Generate text-first anchor_points on the fly for any Room/Outdoor place lacking them')
    p.set_defaults(func=cmd_scenes)

    p = sub.add_parser('suno-prompt', help='Generate a Suno instrumental prompt for the current episode')
    p.add_argument('--output', default='suno_prompt.txt',
                   help='Output path (default: suno_prompt.txt)')
    p.set_defaults(func=cmd_suno_prompt)

    p = sub.add_parser('summary', help='Generate context summary for the next chapter')
    p.add_argument('novel', help='Path to the current chapter text file (e.g. s01e01.txt)')
    p.add_argument('--output', default='chapter_summary.txt',
                   help='Output path for the summary (default: chapter_summary.txt)')
    p.set_defaults(func=cmd_summary)

    p = sub.add_parser(
        'split-book',
        help='Split a full novel into filmable episode chunks for 3-POV vertical microdrama',
    )
    p.add_argument('novel', help='Path to the full novel text file')
    p.add_argument(
        '--output-dir', default='book-split',
        help='Output directory for episode files (default: book-split)',
    )
    p.add_argument(
        '--season', type=int, default=1,
        help='Season number for output filename prefix, e.g. 1 → s01eNNN.txt (default: 1)',
    )
    p.set_defaults(func=cmd_split_book)
