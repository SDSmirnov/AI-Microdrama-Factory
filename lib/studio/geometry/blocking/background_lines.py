"""Prompt lines of what stands behind and over the people, and what the frame leaves out."""
import functools
import json
import math
import re

from lib.core.utils import VIEW_CANONICAL
from lib.studio.geometry.blocking.blocking import PART_SCALES, project
from lib.studio.geometry.blocking.in_frame import _area, _clipped
from lib.studio.geometry.blocking.lens_clearance import _crossed
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.render3d import lens_lines
from lib.studio.geometry.rooms.room_geometry import WALL_NAMES
from lib.studio.geometry.rooms.room_models import FLOOR_STANDING, WALKABLE_CATEGORIES, classify_object, is_mound
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.qa.qa_gate import EXTRAS

_ON_WALL_M = 0.8
_NEAR_AXIS_M = 1.5
_OVERHEAD_M = 3.0  # outdoors, an anchor whose underside is higher is not background
_HANGING_M = 2.2  # an underside above this hangs over the heads

_SEAT_Z_M = 0.45  # seat height a chair is seen at
_SEAT_TAKEN_M = 0.45  # a seated person this near a chair's centre sits in it


def _frame_side(u: float) -> str:
    return ('at the frame-left edge' if u < 0.08 else 'frame-left' if u < 1 / 3 else 'frame-center' if u < 2 / 3
            else 'frame-right' if u < 0.92 else 'at the frame-right edge')


# objects standing in a frame, listed one by one: stairs, platforms, curbs and sidewalks are ground, not objects
_INVENTORIED = FLOOR_STANDING - WALKABLE_CATEGORIES

_CLEAR_BEFORE_M = 0.8  # the line the sketch clears stops this short of the nearest framed person: their own chair stays


@functools.lru_cache(maxsize=64)
def _built(anchors_key: str) -> tuple[dict, ...]:
    return tuple(build_sketch_spec(json.loads(anchors_key), [], {})['objects'])


def _drawn_objects(anchors: dict) -> tuple[dict, ...]:
    """A place's objects as the sketch builds them, once a place (a third of a second for a hotel terrace); read only."""
    return _built(json.dumps(anchors, sort_keys=True))


def lens_clear_m(b: RoomBlocking) -> float:
    """How far along its line the sketch strikes furniture (lens_lines.blocks_lens): up to _CLEAR_BEFORE_M short of the
    nearest person the frame shows, never less than the lens's own space (Learning S10P2: the therapist's monitor,
    0.7 m from a right-wall camera, stood between Martin and the therapist in the middle of their two-shot)."""
    people = [p for n, pose in b.poses.items() if n not in b.hidden
              for p in [project(b.camera, (*pose.metres(b.room_m), pose.head_z))] if p[2] > 0 and 0 <= p[0] <= 1]
    return max(lens_lines.LENS_CLEAR_M, min((z for *_, z in people), default=0.0) - _CLEAR_BEFORE_M)


def _inventory(b: RoomBlocking) -> list[tuple[float, float, str, bool]]:
    """(frame u, metres from the lens, anchor id, empty chair) of each standing object on the frame, one per seat of
    a chair row, by its seat or top, not a footprint corner: a corner named a chair the frame does not show, and the
    render sat Meta in it (Lincor S1P9)."""
    if b.screen or b.scale in PART_SCALES:
        return []
    seated = [p.metres(b.room_m) for p in b.poses.values() if p.posture == 'seated']
    found, clear = [], lens_clear_m(b)
    for o in _drawn_objects(b.anchors):
        (cx, cy, _), (sx, sy, sz) = o['center_m'], o['size_m']
        if (o['category'] not in _INVENTORIED or sx >= 0.9 * b.room_m[0] and sy >= 0.9 * b.room_m[1]
                or lens_lines.blocks_lens(o, b.camera.position, b.camera.target, reach=clear)):  # struck from the sketch
            continue
        seen = [(u, z) for pz in (min(_SEAT_Z_M, sz), sz) for u, v, z in [project(b.camera, (cx, cy, pz))]
                if z > 0 and 0 <= u <= 1 and 0 <= v <= 1]
        if seen:
            empty = o['category'] == 'chair' and all(math.dist((cx, cy), q) > _SEAT_TAKEN_M for q in seated)
            found.append((sum(u for u, _ in seen) / len(seen), sum(z for _, z in seen) / len(seen), o['id'], empty))
    return sorted(found)


def off_frame_fixtures(panel: dict, b: RoomBlocking) -> list[str]:
    """Furniture and openings the panel's text names that this camera does not see. The video model builds what the
    motion names: an off-frame door got a doorway in the wall by the bed, an off-frame window melted the wall with
    the poster into glass (Learning S1P5/P6). The ground is no fixture."""
    text = ' '.join(str(panel.get(k) or '') for k in ('motion_prompt', 'visual_start', 'visual_end'))
    held = {p.anchor for p in b.poses.values()}  # what someone sits or lies on runs on below a close frame's edge
    named = {o['id'] for o in b.anchors.get('objects', []) if o.get('id') and o['id'] not in held
             and classify_object(o) != 'patch' and not is_mound(o)
             and re.search(rf'(?<![\w-]){re.escape(o["id"])}(?![\w-])', text)}
    return sorted(named - _in_view(b, named))


_NEAR_M = 0.05
_SLIVER = 0.002  # share of the frame under which a thing is not in it


def _in_view(b: RoomBlocking, ids: set[str]) -> set[str]:
    """The anchors with a corner in the frame, or a face across it (an altar crossing a close shot's top edge has no
    corner in it) that is not struck from the sketch."""
    seen = {i for i, points in _projected(b, ids).items()
            if any(w > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, w in points)}
    clear = lens_clear_m(b)
    for o in _drawn_objects(b.anchors) if ids - seen else ():
        if o['id'] not in ids - seen or lens_lines.blocks_lens(o, b.camera.position, b.camera.target, reach=clear):
            continue
        corners = _box(o)
        if any(_covers(b.camera, [corners[i] for i in face]) > _SLIVER for face in _FACES):
            seen.add(o['id'])
    return seen


# corner (i, j, k) of a box, each −1 or 1, at index 4·i + 2·j + k
_FACES = ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))


def _box(o: dict) -> list[tuple]:
    """The eight corners of a sketch object's box, in metres."""
    (cx, cy, cz), (sx, sy, sz), a = o['center_m'], o['size_m'], math.radians(o.get('yaw_degrees') or 0)
    return [(cx + (i * sx * math.cos(a) - j * sy * math.sin(a)) / 2, cy + (i * sx * math.sin(a) + j * sy * math.cos(a)) / 2,
             cz + k * sz / 2) for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]


def _covers(camera, face: list[tuple]) -> float:
    """Share of the frame a flat face covers, its part behind the lens cut off."""
    ahead, depths = [], [project(camera, p)[2] - _NEAR_M for p in face]
    for p, q, dp, dq in zip(face, face[1:] + face[:1], depths, depths[1:] + depths[:1]):
        if dp >= 0:
            ahead.append(p)
        if dp * dq < 0:
            ahead.append(tuple(a + (c - a) * dp / (dp - dq) for a, c in zip(p, q)))
    return _area(_clipped([project(camera, p)[:2] for p in ahead])) if ahead else 0.0


def _projected(b: RoomBlocking, ids: set[str]) -> dict[str, list[tuple]]:
    """Anchor id → its box's corners, edge midpoints and centre through the panel camera, (u, v, depth) each."""
    out = {}
    for o in _drawn_objects(b.anchors):
        if o['id'] not in ids:
            continue
        (cx, cy, cz), (sx, sy, sz) = o['center_m'], o['size_m']
        a = math.radians(o.get('yaw_degrees') or 0)
        ux, uy = math.cos(a) * sx / 2, math.sin(a) * sx / 2
        vx, vy = -math.sin(a) * sy / 2, math.cos(a) * sy / 2
        out[o['id']] = [project(b.camera, (cx + i * ux + j * vx, cy + i * uy + j * vy, z))
                        for i in (-1, 0, 1) for j in (-1, 0, 1) for z in (cz - sz / 2, cz, cz + sz / 2)]
    return out


_BG_LINE = re.compile(r'^BG:.*\n?', re.M)


def stale_background(text: str, b: RoomBlocking) -> str:
    """The text without a BG: line naming an anchor wholly behind the camera: Pass 2 wrote it for a view code turned
    away from, and the render drew that background, the shot from the other side and whom it should show gone (Learning
    S3P6: a To-Entrance CU turned From-Entrance kept 'entrance-door, built-in-oak-bookshelf' and lost Mother). The
    block's 'Background behind the subject' stands."""
    def keep(m: re.Match) -> str:
        ids = {o['id'] for o in b.anchors.get('objects', []) if o.get('id')
               and re.search(rf'(?<![\w-]){re.escape(o["id"])}(?![\w-])', m[0])}
        behind = sorted(i for i, seen in _projected(b, ids).items() if all(w <= 0 for _, _, w in seen))
        return '' if behind else m[0]
    return _BG_LINE.sub(keep, text).rstrip('\n')


def inventory_line(b: RoomBlocking) -> str | None:
    """Every person and standing object this frame holds: the location reference shows them, a crop drops or moves
    them, and a seat a character left reads as a continuity break when it vanishes (Lincor S1P6 lost Yason's empty
    chair at the frame edge). The panel QA judge fails a frame that adds, drops or moves one."""
    items = _inventory(b)
    if not items:
        return None
    people = sum(b.heads(n) for n in b.framed - b.hidden)
    who = (f"{people} {'person' if people == 1 else 'people'} (the lines below)" if people else 'nobody') + \
        f' besides {EXTRAS}'
    things = '; '.join(f"[{i}] {_frame_side(u)}, {z:.1f} m{', empty' if empty else ''}" for u, z, i, empty in items)
    return (f'Frame inventory: {who}, and these standing objects, left to right, one entry each (a row of seats seat '
            f'by seat): {things}. Draw each one where it stands, nobody in an empty seat; add no other seat.')


def _outdoor_background(b: RoomBlocking, end: tuple[float, float]) -> str | None:
    """Anchors the axis crosses past its target to the edge of the place, minus underfoot and overhead ones: the
    nearest three and the farthest."""
    w, d = b.room_m
    (tx, ty, _), objects = b.camera.target, {o.get('id'): o for o in b.anchors.get('objects', [])}

    def out_of_line(o: dict) -> bool:
        ox, oy = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        under = abs(tx - ox) <= float(o.get('width_x') or 0) * w / 2 and abs(ty - oy) <= float(o.get('depth_y') or 0) * d / 2 \
            and o.get('level') != 'ground'
        z, h = o.get('z'), o.get('height_m')
        overhead = (classify_object(o) not in FLOOR_STANDING and isinstance(z, (int, float)) and isinstance(h, (int, float))
                    and z * b.room_h - h / 2 > _OVERHEAD_M and o.get('level') != 'ground')
        return under or overhead

    listed = {i for *_, i, _ in _inventory(b)}
    behind = [i for _, i in sorted(_crossed(b.anchors, (tx, ty), end, w, d, standing_only=False))
              if i not in listed and not (i in objects and out_of_line(objects[i]))]
    if not behind:
        return None
    shown = [*behind[:3], *behind[-1:]] if len(behind) > 3 else behind
    level = b.anchors.get('station_level_m') or 0.0
    below = level and b.camera.position[2] > -level / 2
    return "Background behind the subject: " + ', then '.join(
        f'[{i}]' + (f', below, {level:.0f} m down' if below and objects.get(i, {}).get('level') == 'ground' else '')
        for i in shown) + '.'


def background_line(b: RoomBlocking) -> str | None:
    """Rooms: the wall the camera axis meets past its target and the anchors on it near that point. Outdoors:
    _outdoor_background."""
    family = VIEW_CANONICAL.get(b.suffix, b.suffix)
    if family not in ('View-From-Entrance', 'View-Primary'):
        return None
    (cx, cy, _), (tx, ty, _) = b.camera.position, b.camera.target
    dx, dy = tx - cx, ty - cy
    w, d = b.room_m
    hits = {wall: t for wall, t in (('x0', -tx / dx if dx < 0 else None), ('x1', (w - tx) / dx if dx > 0 else None),
                                    ('y0', -ty / dy if dy < 0 else None), ('y1', (d - ty) / dy if dy > 0 else None))
            if t is not None}
    if not hits:
        return None
    wall = min(hits, key=hits.get)
    t = max(hits[wall], 0.0)
    hx, hy = tx + t * dx, ty + t * dy
    if family == 'View-Primary':
        return _outdoor_background(b, (hx, hy))

    def gaps(o):
        ox, oy = o.get('x', 0.5) * w, o.get('y', 0.5) * d
        to_wall = {'x0': ox, 'x1': w - ox, 'y0': oy, 'y1': d - oy}[wall]
        return to_wall, math.hypot(ox - hx, oy - hy)

    listed = {i for *_, i, _ in _inventory(b)}  # the inventory line places them: one line per object
    near = sorted((g[1], i) for o in b.anchors.get('objects', []) if (i := o.get('id') or o.get('label', '')) not in listed
                  and (g := gaps(o))[0] <= _ON_WALL_M and g[1] <= _NEAR_AXIS_M)
    objects = f" — on it near the camera axis: {', '.join(f'[{i}]' for _, i in near[:3])}" if near else ''
    between = [f'[{i}]' for _, i in sorted(_crossed(b.anchors, (tx, ty), (hx, hy), w, d)) if i not in listed][:2]
    far = f'the {WALL_NAMES[wall]}, {math.hypot(hx - tx, hy - ty):.0f} m behind the subject'
    return f"Background behind the subject: {', then '.join([*between, far])}{objects}."


def overhead_line(b: RoomBlocking) -> str | None:
    """Rooms: ceiling height and hanging objects in or out of frame; image models pull a chandelier down to the heads."""
    if VIEW_CANONICAL.get(b.suffix, b.suffix) != 'View-From-Entrance':
        return None

    def in_frame(points) -> bool:
        return any(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, z in (project(b.camera, p) for p in points))

    shown, out = [], []
    for o in _drawn_objects(b.anchors):
        (x, y, z), low = o['center_m'], o['center_m'][2] - o['size_m'][2] / 2
        if low > _HANGING_M and not (o['size_m'][0] >= 0.9 * b.room_m[0] and o['size_m'][1] >= 0.9 * b.room_m[1]):
            (shown if in_frame([(x, y, z), (x, y, low)]) else out).append((o['id'], low))
    if not shown and not out:
        return None
    parts = [f'ceiling {b.room_h:g} m high, heads at about 1.7 m',
             *([f"in frame, far above the heads: {', '.join(f'[{i}] (underside {low:.1f} m)' for i, low in shown)}"]
               if shown else []),
             *([f"outside this frame, do not draw: {', '.join(f'[{i}]' for i, _ in out)}"] if out else [])]
    return f"Overhead: {'; '.join(parts)}."
