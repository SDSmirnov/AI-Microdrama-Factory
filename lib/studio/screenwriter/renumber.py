"""Global scene ids in story order, and the per-scene files on disk that follow them.

A scene's id is its position in the film: episodes in order, each episode's scenes in order. When an episode
gains or loses scenes, every later scene shifts, so the files named by scene id (panels, grids, clips, …) are
renamed with it. A regenerated episode's old files show scenes that no longer exist (and `--skip-existing`
trusts any panel that passed QA), so they go to `<dir>/orphaned/` rather than onto the new scenes.
"""
import json
import logging
import re
from itertools import groupby
from pathlib import Path

logger = logging.getLogger(__name__)

# (subdir of the output dir, filename pattern: scene id then the rest, new-name template)
SCENE_FILES = (
    ('panels', r'(\d{3})(_\d{2}_.+)', '{:03d}{}'),        # NNN_PP_static.png, .qa.json, start/end
    ('refined', r'(\d{3})(_\d{2}_.+)', '{:03d}{}'),
    ('full_frames', r'(\d{3})(_\d{2}_.+)', '{:03d}{}'),
    ('extra_panels', r'(\d{3})(_\d+_.+)', '{:03d}{}'),
    ('.', r'scene_(\d{3})(_.+)', 'scene_{:03d}{}'),       # scene_NNN_grid_combined.png and its backups
    ('image_prompts', r'scene_(\d{3})(\.md)', 'scene_{:03d}{}'),
    ('voiceover', r'scene_(\d{3})(_\d{2}_.+)', 'scene_{:03d}{}'),
    ('clips', r'clip_(\d{2,})(_\d{3}\..+)', 'clip_{:02d}{}'),   # clip_SS_PPP.mp4, .prompt.txt
    ('clips', r'master_(\d{3})(\.mp4)', 'master_{:03d}{}'),
    ('cut', r'clip_(\d+)(_\d{3}_cut\..+)', 'clip_{}{}'),
)
SKETCH_INDEX = 'blocking_sketches.json'  # S{sid:03d}_P{pid:02d} → sketch path


def story_order(scenes: list[dict]) -> list[dict]:
    """Stable sort by episode: within an episode the list order stands."""
    return sorted(scenes, key=lambda s: s.get('episode_id') or 0)


def renumber(old_scenes: list[dict], scenes: list[dict], output_dir: Path, fresh: set = frozenset()) -> list[dict]:
    """Assign scene_id 1..N in story order. The k-th scene of a kept episode takes the files of the old k-th;
    the old files of `fresh` episodes (written anew) and of scenes no longer there are set aside."""
    old = {}
    for ep, group in groupby(sorted(old_scenes, key=lambda s: (s.get('episode_id') or 0, s['scene_id'])),
                             key=lambda s: s.get('episode_id') or 0):
        old |= {(ep, k): s['scene_id'] for k, s in enumerate(group)}
    ordered, moves, kept = story_order(scenes), {}, set()
    for sid, (scene, slot) in enumerate(zip(ordered, _slots(ordered)), 1):
        scene['scene_id'] = sid
        if slot[0] not in fresh and (was := old.get(slot)) is not None:
            kept.add(was)
            if was != sid:
                moves[was] = sid
    orphans = set(old.values()) - kept
    if moves or orphans:
        logger.info(f"  🔢 Scene ids: {', '.join(f'{a}→{b}' for a, b in sorted(moves.items())) or 'unchanged'}"
                    f"{f'; dropped {sorted(orphans)}' if orphans else ''}")
        rename_scene_files(output_dir, moves, orphans)
    return ordered


def _slots(ordered: list[dict]) -> list[tuple]:
    return [(ep, k) for ep, group in groupby(ordered, key=lambda s: s.get('episode_id') or 0)
            for k, _ in enumerate(group)]


def rename_scene_files(output_dir: Path, moves: dict[int, int], orphans: set[int] = frozenset()) -> None:
    """Rename every file of scene `a` to scene `b` for a→b in moves; files of `orphans` go to orphaned/.
    Two steps through temporary names, so a chain of shifts (2→3, 3→4) never overwrites a file."""
    staged = []
    for sub, pattern, template in SCENE_FILES:
        folder = output_dir / sub
        if not folder.is_dir():
            continue
        for path in sorted(p for p in folder.iterdir() if p.is_file()):
            if not (m := re.fullmatch(pattern, path.name)):
                continue
            sid = int(m[1])
            if sid in orphans:
                _set_aside(path)
            elif sid in moves:
                tmp = path.with_name(f'.renumber-{len(staged)}-{path.name}')
                path.rename(tmp)
                staged.append((tmp, path.with_name(template.format(moves[sid], m[2]))))
    for tmp, target in staged:
        if target.exists():  # a stray file of a scene id the old metadata did not know
            _set_aside(target)
        tmp.rename(target)
    _renumber_sketch_index(output_dir / SKETCH_INDEX, moves, orphans)


def _set_aside(path: Path) -> None:
    folder = path.parent / 'orphaned'
    folder.mkdir(exist_ok=True)
    target, n = folder / path.name, 1
    while target.exists():
        target, n = folder / f'{path.stem}.{n}{path.suffix}', n + 1
    path.rename(target)
    logger.warning(f"  🗃  {path.name} → {target.relative_to(path.parent.parent)} (its scene is gone)")


def _renumber_sketch_index(path: Path, moves: dict[int, int], orphans: set[int]) -> None:
    """The viewer's panel → sketch map; blocking-sketches rewrites it, this keeps it right until then."""
    if not path.exists():
        return
    index = {}
    for key, value in json.loads(path.read_text(encoding='utf-8')).items():
        m = re.fullmatch(r'S(\d+)(_P\d+)', key)
        sid = int(m[1]) if m else None
        if sid in orphans:
            continue
        index[f'S{moves[sid]:03d}{m[2]}' if sid in moves else key] = value
    path.write_text(json.dumps(index, indent=2, sort_keys=True), encoding='utf-8')
