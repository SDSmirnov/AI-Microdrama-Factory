#!/usr/bin/env python3
"""Generate web/server-info.json for the development web viewer.
Run via: python3 web/gen_server_info.py [STYLE]  (from project root)

STYLE (optional, default vertical_9_16_long_arc) names the active style preset so the
viewer can show its base prompts from lib/prompting/<style>/ alongside custom_prompts/.
`make webserver` passes $(STYLE).
"""
import json, os, re, sys

cr = 'cinematic_render'
style = sys.argv[1] if len(sys.argv) > 1 else 'vertical_9_16_long_arc'

novels = sorted(f for f in os.listdir('.') if re.match(r's\d+e\d+\.txt', f))

episodes: dict[int, dict] = {}
for f in (os.listdir(cr) if os.path.isdir(cr) else []):
    if m := re.fullmatch(r'animation_episode_scenes_(\d+)(_refined)?\.json', f):
        e = episodes.setdefault(int(m[1]), {'episode': int(m[1]), 'has_refined': False, 'has_raw': False})
        e['has_refined' if m[2] else 'has_raw'] = True
scene_files = [episodes[i] for i in sorted(episodes)]

sb: dict[int, dict] = {}
for f in (os.listdir(cr) if os.path.isdir(cr) else []):
    m = re.match(r'scene_(\d{3})_grid_combined\.png$', f)
    if m:
        sb.setdefault(int(m.group(1)), {})['current'] = f'{cr}/{f}'
        continue
    m = re.match(r'scene_(\d{3})_grid_combined_backup.*\.png$', f)
    if m:
        sid = int(m.group(1))
        sb.setdefault(sid, {}).setdefault('backups', []).append(f'{cr}/{f}')

storyboards = []
for sid in sorted(sb):
    entry: dict = {'scene': sid}
    if 'current' in sb[sid]:
        entry['current'] = sb[sid]['current']
    backups = sorted(sb[sid].get('backups', []))
    if backups:
        entry['backups'] = backups
    storyboards.append(entry)


def md_list(d: str) -> list[str]:
    """Markdown files in a prompt directory, sorted; [] when the dir is absent."""
    return sorted(f for f in os.listdir(d) if f.endswith('.md')) if os.path.isdir(d) else []


style_dir = f'lib/prompting/{style}'
info = {
    'novels':       novels,
    'scene_files':  scene_files,
    'has_metadata': os.path.exists(f'{cr}/animation_metadata.json'),
    'storyboards':  storyboards,
    'prompts': {
        'style':  style,
        'custom': md_list('custom_prompts'),
        'base':   md_list(style_dir),
        'base_dir': style_dir if os.path.isdir(style_dir) else None,
    },
    'story_bible': {
        'md':   os.path.exists('story_bible/story_bible.md'),
        'json': os.path.exists('story_bible/story_bible.json'),
    },
}

os.makedirs('web', exist_ok=True)
with open('web/server-info.json', 'w') as fh:
    json.dump(info, fh, indent=2)
print('web/server-info.json written')
