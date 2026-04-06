"""What a resolved panel contradicts, and the camera anchor that fixes it."""
import functools
import json
import math
import re

from lib.core.utils import ANCHOR, VIEW_CANONICAL
from lib.studio.geometry.blocking.background_lines import _box, _drawn_objects, lens_clear_m
from lib.studio.geometry.blocking.in_frame import _shown
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _hiders
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.panel_props import prop_conflicts
from lib.studio.geometry.blocking.room_model import RoomBlocking, _focus_person, from_text
from lib.studio.geometry.positions.room_solids import _footprint, is_thicket, match_anchor, solid_parts
from lib.studio.geometry.positions.positions import spatial_conflicts
from lib.studio.geometry.render3d.lens_lines import blocks_lens
from lib.studio.geometry.rooms import floor_walk
from lib.studio.geometry.rooms.flights import LEVEL_M, underfoot_m, up_a_level
from lib.studio.geometry.rooms.room_models import is_sloped, walkable_floor_m
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec


@functools.lru_cache(maxsize=64)
def _floor_cells(anchors_key: str) -> tuple[set, float, float] | None:
    """Floor cells a person reaches from inside the entrance door (room_plan's walk check), with the room size."""
    anchors = json.loads(anchors_key)
    spec = build_sketch_spec(anchors, [], {})
    w, d = anchors['room_m']
    door = next((o for o in spec['objects'] if o['category'] == 'door'
                 and floor_walk._on_wall(*o['center_m'][:2], w, d)[0] == 'entrance'), None)
    if not door:
        return None
    obstacles = floor_walk._obstacles(spec)
    return floor_walk._reachable(obstacles, w, d, floor_walk._inside_point(*door['center_m'][:2], w, d)), w, d


def _unreachable(anchors: dict, item: dict) -> bool:
    """No floor cell within reach of the anchor connects to the entrance; one up a level, of a flight's foot."""
    floor = _floor_cells(json.dumps(anchors, sort_keys=True))
    if not floor or not floor[0]:
        return False
    cells, w, d = floor

    def near_floor(obj: dict) -> bool:
        x, y = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
        hx, hy = (s / 2 for s in _footprint(obj, (w, d)))
        near = floor_walk.REACH_M + floor_walk.BODY_M
        return any(max(0.0, abs((i + 0.5) * floor_walk.CELL_M - x) - hx) ** 2
                   + max(0.0, abs((j + 0.5) * floor_walk.CELL_M - y) - hy) ** 2 <= near ** 2 for i, j in cells)

    x, y = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    if walkable_floor_m(item) is not None or up_a_level(item) or underfoot_m(x, y, anchors, (w, d)) > LEVEL_M:
        return not any(near_floor(o) for o in anchors.get('objects', []) if is_sloped(o))
    return not near_floor(item)


# where a motion goes, not what it peers across or passes (Sniper S2P7, S3P2)
_MOVE_TO = re.compile(rf'\b(?:to|onto|into|reach(?:es|ing)?|cross(?:es|ing)?|down|up|along)\s+(?:the\s+)?{ANCHOR.pattern}')

# a fall from a height needs no stairs (Sniper S2P10)
_FALL = re.compile(r'\b(?:fall|falls|fell|falling|tumbl\w*|plung\w*|topples?|crumples?)\b', re.I)


def move_targets(motion: str) -> list[str]:
    return _MOVE_TO.findall(motion or '')


NO_CAMERA = 'but no camera'
UNFRAMED_FOCUS = f'is the focus {NO_CAMERA}'


def _screened(b: RoomBlocking, name: str) -> list[str]:
    """The things of the place across the lines from the lens to both head and chest of someone: the frame shows them
    instead. What the sketch strikes hides nobody, nor does a tree, a trunk under a crown; a thicket does, but whoever is in it."""
    lens, clear = b.camera.position, lens_clear_m(b)
    thickets = {o.get('id') for o in b.anchors.get('objects', []) if is_thicket(o, b.room_m)}
    objects = {o['id']: o for o in _drawn_objects(b.anchors) if o['category'] != 'tree'}
    parts = [p for p in solid_parts(b.anchors, b.room_m, glass=False)
             if p[0] in objects and not blocks_lens(objects[p[0]], lens, b.camera.target, reach=clear)]
    parts += [(i, box[0], box[-1]) for i, o in objects.items() if i in thickets for box in [_box({**o, 'yaw_degrees': 0})]]
    head, chest = (_hiders(lens, _head(b.poses[name], b.room_m, drop), parts) for drop in (0.0, 0.45))
    return sorted(head | chest) if head and chest else []


def conflicts(panel: dict, b: RoomBlocking) -> list[tuple[str, str]]:
    """(person, message) for each intent this camera cannot honour: the focus or a must_show person not frameable,
    the focus covered by another body or a thing of the place, a must_hide person every view shows, a move to an anchor nobody can walk to.
    Pass 1B, which places them and requests the view, retries with these."""
    out = []
    shot = (b.camera, b.note, b.cut_back, b.ots)
    who = _focus_person(panel, b.poses)
    for name in ([who] if who and who not in b.unseen else []) + [
            n for n in (panel.get('state') or {}).get('must_show') or [] if n in b.poses and n != who]:
        if not _shown(shot, b.poses, [name], b.room_m):
            out.append((name, f"{UNFRAMED_FOCUS if name == who else f'is in must_show {NO_CAMERA}'} on "
                              f'{b.location}-{b.suffix} frames them: place them where the view sees them, or name '
                              'another view in camera_position'))
    if who and who not in b.unseen and _shown(shot, b.poses, [who], b.room_m):
        if blockers := _blocked_by(b.camera.position, _head(b.poses[who], b.room_m),
                                     {n: p for n, p in b.poses.items() if n not in b.hidden and n != b.ots},
                                     b.room_m, who):
            out.append((who, f"is the focus but {', '.join(blockers)} covers their head from every camera tried: "
                             'move one of them or name another view in camera_position'))
        elif things := _screened(b, who):
            out.append((who, f"is the focus but {', '.join(f'[{i}]' for i in things)} hides them: move them clear of it "
                             'or name another view in camera_position'))
    out += [(n, 'is in must_hide but every view of the place that frames the shot shows them: place them out of '
                'its sight or behind someone') for n in sorted(b.unseen & set(b.poses))
            if not from_text(panel, b.suffix) and _shown(shot, b.poses, [n], b.room_m)]
    if VIEW_CANONICAL.get(b.suffix, b.suffix) == 'View-From-Entrance':
        for a in (panel.get('state') or {}).get('actors') or []:
            for anchor in move_targets(a.get('motion_action')):
                if (item := match_anchor(anchor, b.anchors, strict=True)) and _unreachable(b.anchors, item):
                    out.append((a.get('name', ''), f'moves to [{anchor}], which no walkable floor reaches'))
    if level := b.anchors.get('station_level_m'):  # no stairs between the levels are modelled
        for a in (panel.get('state') or {}).get('actors') or []:
            if (pose := b.poses.get(a.get('name'))) is None or _FALL.search(a.get('motion_action') or ''):
                continue  # a fall needs no stairs (Sniper S2P10)
            here = 'ground' if pose.floor_m < -level / 2 else 'station'
            for anchor in move_targets(a.get('motion_action')):
                item = match_anchor(anchor, b.anchors, strict=True)
                if item and (item.get('level') or 'station') != here:
                    out.append((a.get('name', ''), f"moves to [{anchor}] {'on the ground' if here == 'station' else 'up on the station'}"
                                                   f', {level:.0f} m from where they stand, with no stairs between'))
    existing = set(out)
    for found in (*spatial_conflicts(panel, b.anchors, b.resolved), *prop_conflicts(panel, b.anchors)):
        if found not in existing:
            existing.add(found)
            out.append(found)
    return out


_LOOKS = {'High-angle': 1, "Bird's-eye": 1, 'Low-angle': -1, "Worm's-eye": -1}  # the lens over the eyes, or under
_TINY_SHARE = 0.1  # a focus person this small a share of the frame's height is a dot on a phone
_SAME_LENS_M = 0.15


def camera_notes(panel: dict, b: RoomBlocking, before: tuple[dict, RoomBlocking] | None = None) -> list[str]:
    """What is odd about a camera the pipeline keeps, logged and never retried: a high or low angle on the wrong side
    of its subject's eyes, a focus person too small to read, anyone else in frame behind a thing of the place, the previous panel's (`before`) camera again."""
    out, camera = [], b.camera
    if (who := _focus_person(panel, b.poses)) in b.framed:
        head = _head(b.poses[who], b.room_m)
        angle = (panel.get('drama_requirements') or {}).get('camera_angle')
        over = camera.position[2] - head[2]
        if angle in _LOOKS and over * _LOOKS[angle] < -_SAME_LENS_M:
            out.append(f"{angle}, but the lens stands {abs(over):.1f} m {'above' if over > 0 else 'below'} {who}'s eyes")
        share = (b.poses[who].head_z - b.poses[who].floor_m) / 2 / math.dist(camera.position, head) \
            / math.tan(math.radians(camera.vfov) / 2)
        if share < _TINY_SHARE:
            out.append(f'{who}, its focus, is {share:.0%} of the frame high')
    out += [f"{n} is behind {', '.join(f'[{i}]' for i in things)}" for n in sorted(b.framed - {who, b.ots} - b.hidden)
            if n in b.poses and (things := _screened(b, n))]
    if before and before[1].location == b.location and _focus_person(before[0], before[1].poses) == who \
            and math.dist(before[1].camera.position, camera.position) < _SAME_LENS_M \
            and math.dist(before[1].camera.target, camera.target) < _SAME_LENS_M \
            and abs(before[1].camera.hfov - camera.hfov) < 1:
        out.append(f"repeats panel {before[0].get('panel_index')}'s camera")
    return out


_CAMERA_ANCHOR_M = 2.5  # an anchor farther than this from the computed camera is not where it stands

_ABOVE_HEAD_M = 2.1  # an anchor hung with its underside this high is over the camera, never where it stands


def _overhead(item: dict, room_h: float) -> bool:
    """A ceiling anchor, or one hung clear above head height that no wall carries (a projector, a pendant)."""
    z, h = item.get('z'), item.get('height_m')
    return item.get('placement') == 'ceiling' or item.get('placement') != 'wall' and isinstance(z, (int, float)) \
        and float(z) * room_h - (float(h) if isinstance(h, (int, float)) else 0.0) / 2 > _ABOVE_HEAD_M


def _anchor_gaps(b: RoomBlocking) -> dict[str, float]:
    """Anchor id → metres from the computed camera to its footprint; overhead anchors are no camera place (Eagan:
    'cam@ceiling-led-panels', the grid over the whole room nearest every camera)."""
    (x, y, _), (w, d) = b.camera.position, b.room_m
    gap = {}
    for item in (*b.anchors.get('objects', []), *b.anchors.get('zones', [])):
        if item.get('id') and not _overhead(item, b.room_h):
            fx, fy = _footprint(item, b.room_m)
            gap[item['id']] = math.hypot(max(0.0, abs(x - float(item.get('x', 0.5)) * w) - fx / 2),
                                         max(0.0, abs(y - float(item.get('y', 0.5)) * d) - fy / 2))
    return gap


# text ending in a gaze clause: the anchor after it is looked at ('looking down from X' stands at X)
_GAZED = re.compile(r'\b(?:toward|towards|facing|looking|watching|aimed|past|beyond|background)\b'
                    r'(?:(?!\bfrom\b)[^,;:])*$', re.I)


def repoint_camera(panel: dict, b: RoomBlocking) -> None:
    """camera_position names the anchor nearest the computed camera, in place, where it named one far from it: a
    turned view kept 'near right-wall-steel-column' with the camera at the left wall (WWIMF S2P7), and the anchor
    block put the lens on a column 5.8 m ahead of it. A gaze target stays."""
    if not (gap := _anchor_gaps(b)):
        return
    near = min(gap, key=gap.get)
    text = panel.get('camera_position') or ''
    flat = text.lower().replace(' ', '-')
    ids = {i['id'] for i in (*b.anchors.get('objects', []), *b.anchors.get('zones', [])) if i.get('id')}
    named = sorted((at, -len(i), i) for i in ids if (at := flat.find(i)) >= 0)
    own = next(((at, i) for at, _, i in named if not _GAZED.search(text[:at])), None)
    if own and gap.get(own[1], math.inf) > _CAMERA_ANCHOR_M:  # an overhead anchor is never where it stands
        at, i = own
        panel['camera_position'] = text[:at] + near + text[at + len(i):]
    elif not named and b.turned:
        panel['camera_position'] = f'near {near}'
