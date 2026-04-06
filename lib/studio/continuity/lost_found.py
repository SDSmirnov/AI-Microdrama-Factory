"""Lost and found: props and bodies left lying at a place stay there across panels and scenes until someone takes them.

Abandoned things are out of the action's focus, so a later panel's state forgets them and the video loses a crashed
bike between two shots of the same street. `positions --write` collects every prop with a ref that lies at an anchor
(`panel_props.resting_props`) into `<ref_dir>/.lost_and_found/<Place>.json`, from the panel that drops it to the one
that picks it up; renders `dress` the panels in between with it. A record whose drop panel no longer lists the prop
(the screenplay rewritten since) is skipped. The anchor is the truth; x, y, z are its coordinates,
for reading. A record may be edited by hand: delete it, or set `picked_at`.

Picked up: someone holds it (`prop_holders.prop_holder`), it lies at another anchor, or a panel elsewhere lists it. A
panel that lists it here with no anchor keeps it lying. Detour scenes (another time) neither drop nor see anything.

A body (`_down`: lying, and the text says dead, limp, motionless, unconscious) is recorded at the spot it first lies at,
its resolved `pos`: placements name the living ('1.5 m behind Dzhoshua'), so a body written by them walked with him
(Oldie S4P6-P9). Later panels at the place pin it there (`room_blocking.PINNED`) or, when they forget it, add it as an
actor nobody aims the camera at: drawn, and its wardrobe ref given, only when the shot catches it. It is picked up
when the actor is listed alive or at another place.
"""
import json
import logging
import re
from pathlib import Path

from lib.core.utils import atomic_write, safe_name
from lib.studio.continuity.ledger import area_of, location_anchors, panel_place
from lib.studio.geometry.positions.people_names import _own_words, without_ids
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.geometry.blocking.room_blocking import CARRIED, PINNED, SPOT, panel_blocking
from lib.studio.geometry.blocking.resting_spots import carried_label, clear_spot, prop_seen
from lib.studio.geometry.blocking.street_cars import panel_view
from lib.studio.geometry.blocking.panel_props import resting_props

logger = logging.getLogger(__name__)

FOLDER = '.lost_and_found'
# a body's own state words; 'limp' only of the whole body ('right forearm hanging limp' is a wounded man)
_DEAD = re.compile(r'\b(?:dead|lifeless|corpse|motionless|unconscious|out cold|knocked out|(?:lies|lying|goes|gone|went) limp)\b',
                   re.I)
# a line naming a carried thing with one of these: it is gone (Sniper S2P3: 'Armored-Car-Exterior small in the far
# street, accelerating away' in a PROP line, while the state no longer listed it). Not 'leaves': 'leaves a trail of oil'
_GONE = re.compile(r'\b(?:accelerat\w*|(?:speed|drive|driv|pull|roll|move|mov|carri|carry|drag|haul|tow)(?:s|es|ed|ing|ies)?'
                   r'\s+(?:\w+\s+)?(?:away|off)|depart\w*|disappear\w*|vanish\w*|out of sight|taken away|towed)\b', re.I)
_LIES_DEAD = re.compile(r'\b(?:lies|lying|lay)\s+(?:dead|still|motionless|lifeless|limp|unconscious)\b', re.I)  # its action


def _present(scene: dict) -> bool:
    return (scene.get('detour') or 'none') == 'none'


def _at(scene: dict, panel: dict) -> dict:
    return {'episode_id': scene.get('episode_id'), 'scene_id': scene.get('scene_id'),
            'panel_index': panel.get('panel_index')}


def label(at: dict | None) -> str:
    return f"S{at['scene_id']}P{at['panel_index']}" if at else 'the end'


def _own(panel: dict, field: str = 'props') -> list[dict]:
    return [p for p in (panel.get('state') or {}).get(field) or [] if p.get('name') and not p.get(CARRIED)]


def _down(actor: dict, names: list[str]) -> bool:
    """Lying dead or senseless: a body. Words about someone else do not count: the man who turns a limp body over
    lies beside it alive (Sniper S4P5)."""
    posture = (actor.get('pos') or {}).get('posture') or (actor.get('placement') or {}).get('posture')
    return posture == 'lying' and bool(_DEAD.search(without_ids(_own_words(actor, names)))
                                       or _LIES_DEAD.search(actor.get('motion_action') or ''))


def _names(panel: dict) -> list[str]:
    return [a['name'] for a in (panel.get('state') or {}).get('actors') or [] if a.get('name')]


def departure(panel: dict, name: str) -> str:
    """The line of the panel's state, visuals or motion that has this carried thing go away, else ''."""
    state = panel.get('state') or {}
    texts = [f"{name} {p.get('position') or ''} {p.get('prop_change') or ''}" for p in state.get('props') or []
             if p.get('name') == name]
    texts += [f"{name} {a.get('position') or ''} {a.get('motion_action') or ''}" for a in state.get('actors') or []
              if a.get('name') == name]
    texts += [line for field in ('visual_start', 'visual_end', 'motion_prompt', 'motion_action')
              for line in re.split(r'(?<=[.!?])\s+|\n', panel.get(field) or '')]
    named = re.compile(rf"(?<![\w-]){'|'.join(re.escape(n) for n in dict.fromkeys([name, area_of(name)]))}(?![\w-])", re.I)
    return next((line.strip() for line in texts if named.search(line) and _GONE.search(line)), '')


def _spot(r: dict) -> dict:
    return {k: r[k] for k in ('x', 'y', 'facing_deg', 'face_down')}


def collect(scenes: list[dict], lookup) -> dict[str, list[dict]]:
    """{place: [record]} of props with a ref that lie at an anchor and of bodies (`kind` prop | body), in story order."""
    found, lying, bodies = {}, {}, {}
    for scene in filter(_present, scenes):
        for panel in scene.get('panels', []):
            place = area_of(panel_place(panel, scene))
            anchors = location_anchors(panel_view(panel, scene, lookup), lookup)
            for open_ in (lying, bodies):  # driven away, carried off: gone, whether or not the state lists it
                for name, rec in list(open_.items()):
                    if rec['_place'] == place and (line := departure(panel, name)):
                        rec['picked_at'] = {**_at(scene, panel), 'note': line[:200]}
                        del open_[name]
            state = {**(panel.get('state') or {}), 'props': _own(panel)}
            resting = dict(resting_props(state, anchors)) if anchors else {}
            for prop in state['props']:
                name = prop['name']
                if rec := lying.get(name):
                    gone = rec['_place'] != place or prop_holder(state, name) or name in resting
                    if not gone or (rec['_place'] == place and resting.get(name) == rec['anchor']):
                        continue
                    rec['picked_at'] = {**_at(scene, panel), 'note': prop.get('prop_change') or prop.get('position') or ''}
                    del lying[name]
                if (anchor := resting.get(name)) and lookup(name):
                    item = next(o for o in [*anchors.get('objects', []), *anchors.get('zones', [])] if o.get('id') == anchor)
                    lying[name] = rec = {'kind': 'prop', 'ref': name, 'anchor': anchor, 'x': item.get('x'), 'y': item.get('y'),
                                         'z': item.get('z', 0.0), 'visual_state': prop.get('position') or '',
                                         'dropped_at': {**_at(scene, panel), 'note': prop.get('prop_change') or ''},
                                         'picked_at': None, '_place': place}
                    found.setdefault(place, []).append(rec)
            for actor in _own(panel, 'actors'):
                name, down = actor['name'], _down(actor, _names(panel))
                if rec := bodies.get(name):
                    if rec['_place'] == place and down:
                        continue
                    rec['picked_at'] = {**_at(scene, panel), 'note': actor.get('motion_action') or actor.get('pose') or ''}
                    del bodies[name]
                if down and (pos := actor.get('pos')):
                    bodies[name] = rec = {'kind': 'body', 'ref': name, 'visual_ref': actor.get('visual_ref') or name,
                                          'x': pos['x'], 'y': pos['y'], 'facing_deg': pos.get('facing_deg', 0),
                                          'face_down': bool(pos.get('face_down')), 'visual_state': actor.get('pose') or '',
                                          'dropped_at': {**_at(scene, panel), 'note': actor.get('motion_action') or ''},
                                          'picked_at': None, '_place': place}
                    found.setdefault(place, []).append(rec)
    return {place: [{k: v for k, v in r.items() if k != '_place'} for r in recs] for place, recs in found.items()}


def write(ref_dir: Path, found: dict[str, list[dict]]) -> None:
    """The folder holds exactly these places: a place nothing lies at any more loses its file."""
    folder = Path(ref_dir) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob('*.json'):
        old.unlink()
    for place, recs in found.items():
        atomic_write(folder / f'{safe_name(place)}.json', json.dumps({'place': place, 'items': recs}, indent=2,
                                                                      ensure_ascii=False))


def load(ref_dir: Path) -> dict[str, list[dict]]:
    out = {}
    for path in sorted((Path(ref_dir) / FOLDER).glob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            out[data['place']] = data['items']
        except (OSError, ValueError, KeyError) as e:
            logger.warning(f"  ⚠️  {path.name}: unreadable lost-and-found record ({e}) — ignored")
    return out


def dress(scenes: list[dict], ref_dir: Path, lookup, aspect: str = '9:16') -> int:
    """Put what lies at each panel's place, dropped before it and not yet picked up, into its state props, in place;
    its ref joins the panel's references only when the shot shows it. Bodies: see the module doc. → records put."""
    found = load(ref_dir)
    if not found:
        return 0
    order = {k: i for i, k in enumerate((s.get('scene_id'), p.get('panel_index')) for s in scenes
                                        for p in s.get('panels', []))}

    def when(at: dict | None, default: float) -> float:
        return default if at is None else order.get((at.get('scene_id'), at.get('panel_index')), default)

    panels = {(s.get('scene_id'), p.get('panel_index')): p for s in scenes for p in s.get('panels', [])}

    def dropped(r: dict) -> bool:
        panel = panels.get((r['dropped_at'].get('scene_id'), r['dropped_at'].get('panel_index'))) or {}
        if r.get('kind') == 'body':
            return any(a['name'] == r['ref'] and _down(a, _names(panel)) for a in _own(panel, 'actors'))
        return r['ref'] in {p['name'] for p in _own(panel)}

    for place, recs in found.items():  # a screenplay rewritten since positions: its panels mean other shots now
        if stale := [r for r in recs if not dropped(r)]:
            logger.warning(f"  ⚠️  {place}: {', '.join(f'{r["ref"]} ({label(r["dropped_at"])})' for r in stale)} "
                           f"no longer dropped there — skipped; re-run positions")
            found[place] = [r for r in recs if r not in stale]

    put, dressed = 0, []
    for scene in scenes:
        for panel in scene.get('panels', []):
            state = panel.setdefault('state', {})
            state['props'], state['actors'] = _own(panel), _own(panel, 'actors')
            for actor in state['actors']:
                actor.pop(PINNED, None)
            added = panel.pop(CARRIED, [])
            panel['references'] = [r for r in panel.get('references') or [] if r not in added]
            if not _present(scene):
                continue
            here = order[(scene.get('scene_id'), panel.get('panel_index'))]
            listed = {a['name']: a for a in state['actors']}
            lying_here = [r for r in found.get(area_of(panel_place(panel, scene)), [])
                          if when(r['dropped_at'], -1) < here < when(r.get('picked_at'), float('inf'))]
            carried = [r for r in lying_here if r.get('kind', 'prop') == 'prop'
                       and r['ref'] not in {p['name'] for p in state['props']}]
            bodies = [r for r in lying_here if r.get('kind') == 'body'
                      and (r['ref'] not in listed or _down(listed[r['ref']], list(listed)))]
            if not carried and not bodies:
                continue
            state['props'] += [{'name': r['ref'], 'position': r['visual_state'], 'prop_change': '', CARRIED: True}
                               for r in carried]
            for r in bodies:  # pinned where it fell; one the text forgot comes back, aimed at by nobody
                if actor := listed.get(r['ref']):
                    actor[PINNED] = _spot(r)
                else:
                    state['actors'].append({'name': r['ref'], 'visual_ref': r['visual_ref'], 'in_frame': False,
                                            'position': 'lies dead where they fell', 'pose': r['visual_state'],
                                            'motion_action': 'lies still', PINNED: _spot(r), CARRIED: True})
            put += len(carried) + len(bodies)
            dressed.append((panel, panel_blocking(panel, scene, lookup, aspect), carried, bodies, listed))
    # one spot per carried thing for all its panels, clear of everyone in them: the people were placed by the story
    crowds = {}
    for panel, b, carried, _, _ in dressed:
        for r in carried:
            crowds.setdefault(id(r), (r, b.anchors if b else None, []))[2].append(b.poses if b else {})
    spots = {key: clear_spot(anchors, r['anchor'], carried_label(r['ref'], lookup), poses) if anchors else None
             for key, (r, anchors, poses) in crowds.items()}
    for panel, b, carried, bodies, listed in dressed:
        for prop in panel['state']['props']:
            if prop.get(CARRIED) and (spot := spots.get(next((id(r) for r in carried if r['ref'] == prop['name']), None))):
                prop[SPOT] = spot
        at = {n: a for n, a in (b.props if b else ())}
        seen = [r['ref'] for r in carried if r['ref'] in at and prop_seen(b, at[r['ref']], spots.get(id(r))) is not None]
        seen += [r['visual_ref'] for r in bodies if b and r['ref'] in b.framed and r['ref'] not in listed]
        if added := [n for n in seen if lookup(n) and n not in panel.get('references', [])]:
            panel['references'] = [*panel.get('references', []), *added]
            panel[CARRIED] = added
    return put
