"""Screenplay commands: screenplay, scenes, consistency, summary, split-book."""
import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

from lib.commands.common import _make_llm, _make_vision_llm
from lib.core.project import Project, load_project
from lib.core.prompts import resolve_style_file
from lib.core.state import ProjectState
from lib.core.utils import atomic_write, canonical_ref_name
from lib.studio.archivist import load_bible
from lib.studio.artist import export_image_prompt, load_character_refs
from lib.studio.screenwriter import cast
from lib.studio.director import run_continuity_pass
from lib.studio.room_blocking import has_blocking
from lib.studio.room_qa import places_without_anchors
from lib.studio.screenwriter import (
    analyze_scenes_master, apply_spatial_disposition_pass, apply_spatial_rewrite_pass,
    merge_scenes, process_single_scene, run_scenes_pipeline, _write_episode_checkpoint,
)
from lib.studio.screenwriter.episodes import _extract_episode_exit
from lib.studio.screenwriter.renumber import renumber

logger = logging.getLogger(__name__)


def _require_anchors(project, args) -> None:
    """Exit 2 when a place has no anchors: its scenes would be written with no blocking, which a passing
    run hides (the screenplay only logs a warning per scene). --allow-missing-anchors accepts that."""
    if missing := places_without_anchors(project):
        if getattr(args, 'allow_missing_anchors', False):
            logger.warning(f"⚠️  No anchor_points for {missing}; their scenes get no blocking")
            return
        logger.error(f"❌ No anchor_points for {missing}. Run room-views (or room-anchors), "
                     "or pass --allow-missing-anchors to write those scenes without blocking.")
        sys.exit(2)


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
        _require_anchors(project, args)
    text = Path(args.novel).read_text(encoding='utf-8')
    sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
    bible = load_bible(project.bible_dir)
    cast.annotate(project.character_info, bible, cast.chapter_of(bible, Path(args.novel).stem, sha))
    state = ProjectState.load(project.state_path())
    state.bind_source(sha)
    data = analyze_scenes_master(
        text, prompts, config, llm,
        character_info=project.character_info,
        output_dir=project.output_dir,
        state=state,
        resume=resume,
        episodes_only=episodes_only,
    )
    if episodes_only:
        return
    if not data or 'scenes' not in data:
        logger.error("❌ Failed to generate screenplay.")
        sys.exit(1)

    incomplete, fresh = data.pop('incomplete_episodes', []), set(data.pop('fresh_episodes', []))
    meta_path = project.output_dir / "animation_metadata.json"
    data['scenes'] = renumber(_read_metadata(meta_path).get('scenes', []), data['scenes'], project.output_dir,
                              fresh)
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
    _require_anchors(project, args)

    episodes_path = project.output_dir / "animation_episodes.json"
    if not episodes_path.exists():
        logger.error("❌ animation_episodes.json not found. Run 'screenplay' first.")
        sys.exit(1)

    episodes_data = json.loads(episodes_path.read_text(encoding='utf-8'))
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
        metadata['scenes'] = merge_scenes(metadata, all_scenes, new_ep_ids, project.output_dir, rewritten=fresh)
        metadata.setdefault('config', config)
        atomic_write(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))
        logger.info(f"✅ animation_metadata.json updated: {len(metadata['scenes'])} total scene(s)")
    _exit_if_incomplete(incomplete)


def cmd_consistency(args):
    project = Project()
    project.ensure_dirs()
    llm = _make_vision_llm(args.llm, project)
    dry_run = args.dry_run
    if dry_run:
        logger.info("ℹ️  Dry-run mode: ref JSONs will be enriched but PNGs will NOT be regenerated. Run `make refs` to render.")
    out = run_continuity_pass(llm, ref_dir=project.ref_dir, max_workers=project.max_workers, output_dir=project.output_dir, dry_run=dry_run)
    logger.info(f"✅ animation_metadata.json updated in-place: {out}")


def cmd_summary(args):
    project, _, _ = load_project(style=args.style)
    llm = _make_llm(args.llm, project)

    novel_text = Path(args.novel).read_text(encoding='utf-8')

    meta_path = project.output_dir / "animation_metadata.json"
    scenes_block = ""
    cliffhanger_info = ""
    if meta_path.exists():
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
        for rj in sorted(ref_dir.glob("*.json")):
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

Be precise, concise, and production-ready. Write in Russian.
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

RETURN JSON, CONTENTS IN RUSSIAN:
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

    prompt = f"""Need single Suno Instrumental prompt for this episode, for full 90 seconds.
{episodes_raw}

Generate ONE Suno AI music prompt (instrumental only, no vocals) that:
- Fits the overall tone, locations, and emotional arc of the full episode
- Is 90 seconds long (specify tempo, structure, and dynamic arc)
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


def cmd_reverse_refine(args):
    """Reversal pass on an already-generated raw episode JSON, then upsert into metadata."""
    try:
        ep_num = int(args.scene)
    except (ValueError, TypeError):
        logger.error("❌ SCENE must be an integer episode number.")
        sys.exit(1)

    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    load_character_refs(project)

    raw_path = project.output_dir / f"animation_episode_scenes_{ep_num:03d}.json"
    if not raw_path.exists():
        logger.error(f"❌ {raw_path} not found. Run 'make scenes SCENE={ep_num}' first.")
        sys.exit(1)

    raw = json.loads(raw_path.read_text(encoding='utf-8'))
    scenes = raw.get('scenes', [])
    if not scenes:
        logger.error(f"❌ No scenes found in {raw_path}.")
        sys.exit(1)

    all_scenes: list = []
    for idx, scene in enumerate(scenes, 1):
        process_single_scene(
            ep_num, idx, scene, prompts, config, llm, all_scenes,
            output_dir=project.output_dir,
        )

    _write_episode_checkpoint(ep_num, all_scenes, project.output_dir)
    state = ProjectState.load(project.state_path())
    state.mark_episode_refined_done(ep_num)
    logger.info(f"✅ Wrote animation_episode_scenes_{ep_num:03d}_refined.json")

    meta_path = project.output_dir / "animation_metadata.json"
    metadata = _read_metadata(meta_path)

    new_ep_ids = {s.get('episode_id') for s in all_scenes if s.get('episode_id')}
    metadata['scenes'] = merge_scenes(metadata, all_scenes, new_ep_ids, project.output_dir, rewritten=set())
    metadata.setdefault('config', config)
    atomic_write(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))
    logger.info(f"✅ animation_metadata.json updated: {len(metadata['scenes'])} total scene(s)")



def _anchors_by_ref(project) -> dict:
    """anchor_points by canonical room/outdoor view name (scene['location'] is free text: never match on it)."""
    return {name: info['anchor_points'] for name, info in project.character_info.items()
            if info.get('type') in ('Room', 'Outdoor')
            and name.endswith(('-View-From-Entrance', '-View-Primary'))
            and info.get('anchor_points')}


def _resolve_anchor_ref(panel: dict, anchors_by_ref: dict) -> str | None:
    """The first location ref whose canonical view carries anchor_points."""
    return next((c for c in map(canonical_ref_name, panel.get('location_references', []))
                 if c in anchors_by_ref), None)

def _unblocked(panels: list[dict], sid, anchor_ref) -> list[dict]:
    """Panels without code-computed positions: the only ones the LLM disposition and rewrite passes still touch."""
    todo = [p for p in panels if not has_blocking(p)]
    if len(todo) < len(panels):
        logger.info(f"  ⏭  Scene {sid} anchor={anchor_ref}: {len(panels) - len(todo)} panel(s) placed by code — skipped")
    return todo


def cmd_disposition(args):
    """Spatial disposition pass: assign visual_disposition to panels using room anchor_points."""
    scene_arg = args.scene
    scene_filter = None
    if scene_arg != 'all':
        try:
            scene_filter = int(scene_arg)
        except (ValueError, TypeError):
            logger.error("❌ SCENE must be an integer scene_id or 'all'.")
            sys.exit(1)

    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    load_character_refs(project)

    meta_path = project.output_dir / "animation_metadata.json"
    if not meta_path.exists():
        logger.error("❌ animation_metadata.json not found. Run 'make scenes' first.")
        sys.exit(1)
    try:
        metadata = json.loads(meta_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e:
        logger.error(f"❌ Corrupt animation_metadata.json: {e}.")
        sys.exit(1)

    all_scenes = metadata.get('scenes', [])
    scenes = all_scenes if scene_filter is None else [s for s in all_scenes if s.get('scene_id') == scene_filter]
    if not scenes:
        target = 'any scene' if scene_filter is None else f"scene {scene_filter}"
        logger.error(f"❌ No {target} found in animation_metadata.json.")
        sys.exit(1)

    anchors_by_ref = _anchors_by_ref(project)
    if not anchors_by_ref:
        logger.error("❌ No room/outdoor refs with anchor_points found. Run 'make room-anchors' first.")
        sys.exit(1)

    processed = 0
    available_refs = frozenset(project.character_info.keys())
    prev_terminal_disposition = ''
    prev_anchor_ref = None
    for scene in scenes:
        sid = scene.get('scene_id', '?')
        panels = scene.get('panels', [])
        if not panels or scene.get('transition_in', 'continuous') != 'continuous':
            prev_terminal_disposition = ''
            prev_anchor_ref = None
        if not panels:
            continue

        # Resolve anchor per panel. Panels in a scene may reference different rooms.
        # Group consecutive panels that share the same canonical primary-view anchor ref.
        # Build ordered groups of (anchor_ref, [panel, ...]) preserving sequence
        groups: list[tuple[str | None, list[dict]]] = []
        for panel in panels:
            ref = _resolve_anchor_ref(panel, anchors_by_ref)
            if groups and groups[-1][0] == ref:
                groups[-1][1].append(panel)
            else:
                groups.append((ref, [panel]))

        any_processed = False
        for anchor_ref, group_panels in groups:
            anchor_points = anchors_by_ref.get(anchor_ref) if anchor_ref else None
            if not anchor_points:
                logger.warning(
                    f"  ⚠️  Scene {sid} panels "
                    f"{[p.get('panel_index') for p in group_panels]}: "
                    f"no anchor_points — skipping group. "
                    f"Refs: {[r for p in group_panels for r in p.get('location_references', [])]}"
                )
                prev_terminal_disposition = ''
                prev_anchor_ref = None
                continue

            terminal_ctx = prev_terminal_disposition if anchor_ref == prev_anchor_ref else ''
            todo = _unblocked(group_panels, sid, anchor_ref)
            if todo:
                logger.info(
                    f"  📐 Scene {sid} [{scene.get('location', '')}] "
                    f"anchor={anchor_ref} panels={[p.get('panel_index') for p in todo]} ..."
                )
                # panels are dicts shared with the scene: the pass updates them in place
                apply_spatial_disposition_pass({**scene, 'panels': todo}, anchor_points, llm, terminal_ctx, available_refs)
                any_processed = True

            last_panel = max(group_panels, key=lambda p: p.get('panel_index', 0))
            prev_terminal_disposition = last_panel.get('visual_disposition', '')
            prev_anchor_ref = anchor_ref

        if any_processed:
            processed += 1

    if not processed:
        logger.warning("  ⚠️  No scenes processed — every panel is placed by code, or room-anchors are missing.")
        return

    atomic_write(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))
    logger.info(f"✅ animation_metadata.json updated: {processed} scene(s) with visual_disposition")


def cmd_spatial_rewrite(args):
    """Spatial rewrite pass: fix visual_start / motion_prompt contradictions using visual_disposition."""
    scene_arg = args.scene
    scene_filter = None
    if scene_arg != 'all':
        try:
            scene_filter = int(scene_arg)
        except (ValueError, TypeError):
            logger.error("❌ SCENE must be an integer scene_id or 'all'.")
            sys.exit(1)

    project, prompts, config = load_project(style=args.style)
    llm = _make_llm(args.llm, project, system_prompt=prompts['screenplay'])
    load_character_refs(project)

    meta_path = project.output_dir / "animation_metadata.json"
    if not meta_path.exists():
        logger.error("❌ animation_metadata.json not found. Run 'make disposition' first.")
        sys.exit(1)
    try:
        metadata = json.loads(meta_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as e:
        logger.error(f"❌ Corrupt animation_metadata.json: {e}.")
        sys.exit(1)

    all_scenes = metadata.get('scenes', [])
    scenes = all_scenes if scene_filter is None else [s for s in all_scenes if s.get('scene_id') == scene_filter]
    if not scenes:
        target = 'any scene' if scene_filter is None else f"scene {scene_filter}"
        logger.error(f"❌ No {target} found in animation_metadata.json.")
        sys.exit(1)

    anchors_by_ref = _anchors_by_ref(project)
    if not anchors_by_ref:
        logger.error("❌ No room/outdoor refs with anchor_points found. Run 'make room-anchors' first.")
        sys.exit(1)


    processed = 0
    for scene in scenes:
        sid = scene.get('scene_id', '?')
        panels = scene.get('panels', [])
        if not panels:
            continue

        # Group consecutive panels by anchor ref (same grouping logic as disposition).
        groups: list[tuple[str | None, list[dict]]] = []
        for panel in panels:
            ref = _resolve_anchor_ref(panel, anchors_by_ref)
            if groups and groups[-1][0] == ref:
                groups[-1][1].append(panel)
            else:
                groups.append((ref, [panel]))

        any_processed = False
        for anchor_ref, group_panels in groups:
            anchor_points = anchors_by_ref.get(anchor_ref) if anchor_ref else None
            if not anchor_points:
                logger.warning(
                    f"  ⚠️  Scene {sid} panels "
                    f"{[p.get('panel_index') for p in group_panels]}: "
                    f"no anchor_points — skipping group."
                )
                continue
            # Check that at least one panel in group has visual_disposition set.
            if not any(p.get('visual_disposition') for p in group_panels):
                logger.info(
                    f"  ⏭  Scene {sid} anchor={anchor_ref}: no visual_disposition — run 'make disposition' first"
                )
                continue

            todo = _unblocked(group_panels, sid, anchor_ref)
            if not todo:
                continue
            logger.info(f"  ✏️  Scene {sid} [{scene.get('location', '')}] "
                        f"anchor={anchor_ref} panels={[p.get('panel_index') for p in todo]} ...")
            # panels are dicts shared with the scene: the pass updates them in place
            apply_spatial_rewrite_pass({**scene, 'panels': todo}, anchor_points, llm)
            any_processed = True

        if any_processed:
            processed += 1

    if not processed:
        logger.warning("  ⚠️  No scenes processed — check that disposition pass has been run.")
        return

    atomic_write(meta_path, json.dumps(metadata, ensure_ascii=False, indent=2))
    logger.info(f"✅ animation_metadata.json updated: {processed} scene(s) with spatial rewrites")


def cmd_split_book(args):
    from lib.studio.bookbinder import split_book

    project, _, _ = load_project(style=args.style)

    shrinker_prompt = resolve_style_file(args.style, "book-shrinker")
    if shrinker_prompt is None:
        logger.error(f"❌ book-shrinker.md not found for style '{args.style}'")
        sys.exit(1)

    llm = _make_llm(args.llm, project)
    text = Path(args.novel).read_text(encoding="utf-8")
    out_dir = Path(args.output_dir)

    try:
        files = split_book(text, llm, shrinker_prompt, out_dir, season=args.season)
    except RuntimeError as e:
        logger.error(f"❌ {e}")
        sys.exit(1)
    logger.info(f"✅ Split into {len(files)} episode file(s) in {out_dir}/")


def cmd_continuity_check(args):
    from lib.studio.artist.render_utils import _load_scenes
    from lib.studio.ledger import check, screenplay_issues, vehicle_names
    from lib.studio.room_blocking import annotate

    project, _, config = load_project(style=args.style)
    load_character_refs(project)
    issues = []
    episodes_path = project.output_dir / 'animation_episodes.json'
    if episodes_path.exists():
        issues += screenplay_issues(json.loads(episodes_path.read_text(encoding='utf-8')))
    scenes = _load_scenes(project)
    annotate(scenes, project.character_info.get, config['image_generation'].get('aspect_ratio', '9:16'))  # moves in metres
    issues += check(scenes, vehicle_names(project.character_info))
    if args.scene != 'all':
        issues = [i for i in issues if str(i.scene_id) == args.scene]
    for issue in issues:
        logger.warning(f"  ⚠️  {issue}")
    logger.info(f"{'❌' if issues else '✅'} {len(issues)} continuity issue(s)")
    if issues and args.strict:
        sys.exit(1)


def cmd_positions(args):
    from lib.studio.artist.render_utils import _load_scenes
    from lib.studio.room_blocking import annotate, outsized

    project, _, config = load_project(style=args.style)
    load_character_refs(project)
    scenes = _load_scenes(project)
    if args.scene != 'all':
        scenes = [s for s in scenes if str(s.get('scene_id')) == args.scene]
    stats = annotate(scenes, project.character_info.get, config['image_generation'].get('aspect_ratio', '9:16'))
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


def register(sub):
    p = sub.add_parser('screenplay', help='Full screenplay + keyframe pipeline')
    p.add_argument('novel', help='Novel text file')
    p.add_argument('--resume', action='store_true', default=False,
                   help='Skip already-completed phases (episodes/raw/refined) using pipeline_state.json')
    p.add_argument('--episodes-only', action='store_true', default=False,
                   help='Stop after writing animation_episodes.json (skip scene keyframe generation)')
    p.add_argument('--allow-missing-anchors', action='store_true',
                   help='Write scenes in places without anchor_points (no blocking) instead of exiting 2')
    p.set_defaults(func=cmd_screenplay)

    p = sub.add_parser('continuity-check', help='Unexplained moves, seat swaps and wardrobe changes across panels and scenes')
    p.add_argument('scene', nargs='?', default='all', help='Scene number (checks its entry from the previous one) or "all"')
    p.add_argument('--strict', action='store_true', help='Exit 1 when issues are found')
    p.set_defaults(func=cmd_continuity_check)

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
    p.set_defaults(func=cmd_scenes)

    p = sub.add_parser('reverse-refine', help='Reversal pass on existing raw episode JSON')
    p.add_argument('scene', type=int, help='Episode number (e.g. 2 → reads animation_episode_scenes_002.json)')
    p.set_defaults(func=cmd_reverse_refine)

    p = sub.add_parser(
        'disposition',
        help='Spatial disposition pass: write visual_disposition per panel using room anchor_points',
    )
    p.add_argument('scene', nargs='?', default='all', help='Episode number or "all" (default: all)')
    p.set_defaults(func=cmd_disposition)

    p = sub.add_parser(
        'spatial-rewrite',
        help='Fix visual_start/motion_prompt spatial contradictions using visual_disposition (run after disposition)',
    )
    p.add_argument('scene', nargs='?', default='all', help='Scene number or "all" (default: all)')
    p.set_defaults(func=cmd_spatial_rewrite)

    p = sub.add_parser('consistency', help='Run continuity enforcer')
    p.add_argument('--dry-run', action=argparse.BooleanOptionalAction, default=True,
                   help='Skip image regeneration (default: on); use --no-dry-run to render refs')
    p.set_defaults(func=cmd_consistency)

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
