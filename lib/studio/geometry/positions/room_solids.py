"""What stands in a room as boxes, and the floor under a point."""
import functools
import json
import math
import re
from dataclasses import dataclass

from lib.studio.geometry.render3d.custom_shapes import custom_parts, slope_at
from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.flights import flight_facing, underfoot_m, up_a_level
from lib.studio.geometry.rooms.room_geometry import on_level
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_models import (
    WALL_TOL_M,
    DEFAULT_CATEGORY, DEFAULT_HEIGHT_M, FLOOR_STANDING, classify_object, is_aerial, is_mound, tiers, walkable_floor_m,
)
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

_STOP = {'the', 'a', 'an', 'of', 'on', 'at', 'in', 'to', 'by', 'near', 'and', 'with', 'his', 'her', 'its', 'their'}


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r'[^a-z0-9]+', (text or '').lower()) if t and t not in _STOP}


def match_anchor(text: str, anchors: dict, strict: bool = False) -> dict | None:
    """Exact id, else the anchor whose id words best cover the text ('chair on street side of key table')."""
    items = [*anchors.get('objects', []), *anchors.get('zones', [])]
    key = re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-')
    exact = next((i for i in items if i.get('id') == key), None)
    if exact:
        return exact
    words = _tokens(text)
    best, best_score = None, 0.75 if strict else 0.6
    for item in items:
        target = _tokens(item.get('id', '')) or _tokens(item.get('label', ''))
        score = len(words & target) / len(target) if target else 0
        if score > best_score or (best and score == best_score and len(target) > len(_tokens(best.get('id', '')))):
            best, best_score = item, score
    return best


def _unit(vx: float, vy: float) -> tuple[float, float]:
    n = math.hypot(vx, vy) or 1.0
    return vx / n, vy / n


def _footprint(obj: dict, room_m) -> tuple[float, float]:
    return max(0.0, float(obj.get('width_x') or 0)) * room_m[0], max(0.0, float(obj.get('depth_y') or 0)) * room_m[1]


def within(obj: dict, x: float, y: float) -> bool:
    """A point (fractions of the place) inside an object's footprint."""
    return (abs(x - float(obj.get('x', 0.5))) < float(obj.get('width_x') or 0) / 2
            and abs(y - float(obj.get('y', 0.5))) < float(obj.get('depth_y') or 0) / 2)


GREENERY = frozenset({'tree', 'hedge', 'plant'})
_STAND_M2 = 40.0  # greenery over more ground than one crown or clipped hedge


def is_thicket(obj: dict, room_m) -> bool:
    """A wood or a thicket: people stand in it and lenses see into it (Prize S2: underbrush filling a ravine threw the
    man hiding in it out of its far end)."""
    fw, fd = _footprint(obj, room_m)
    return classify_object(obj) in GREENERY and fw * fd >= _STAND_M2


def _flush_side(obj: dict) -> tuple[float, float] | None:
    """Into the place, for a thin thing flush with one of its sides (a facade, a wall panel): it can face nothing
    else. Sevens.07's street planned its right facades at 180°, along the street; 'in front of' one slid along the
    wall and three people stood in a line at the kerb of the buildings."""
    x, y, wx, dy = (float(d if obj.get(k) is None else obj[k]) for k, d in
                    (('x', .5), ('y', .5), ('width_x', 0), ('depth_y', 0)))
    sides = (((1, 0), x - wx / 2 <= .01 and dy > wx), ((-1, 0), x + wx / 2 >= .99 and dy > wx),
             ((0, 1), y - dy / 2 <= .01 and wx > dy), ((0, -1), y + dy / 2 >= .99 and wx > dy))
    return next((v for v, flush in sides if flush), None)


def _facing_vec(obj: dict, toward_centre: tuple[float, float], anchors: dict | None = None) -> tuple[float, float]:
    if inward := _flush_side(obj):
        return inward
    deg = flight_facing(obj, anchors) if anchors is not None else obj.get('facing_degrees_y')
    if isinstance(deg, (int, float)) and deg >= 0:
        rad = math.radians(deg)
        return math.sin(rad), -math.cos(rad)
    return toward_centre


_underfoot = underfoot_m


def _up_there(anchor_id: str | None, anchors: dict) -> bool:
    """Placed at a structure or a spot named for a floor above: under a deck, on it, not on the ground beneath. A zone
    is never a structure ('Ground Passage Foot of Stairs' stood Sniper's hero on the attic deck)."""
    item = match_anchor(anchor_id, anchors) if anchor_id else None
    structure = any(item is o for o in anchors.get('objects', ())) and walkable_floor_m(item) is not None
    return bool(item) and (structure or up_a_level(item))


def _level(anchor_id: str | None, anchors: dict) -> str:
    item = match_anchor(anchor_id, anchors) if anchor_id and anchors.get('station_level_m') else None
    return (item or {}).get('level') or 'station'


def _floor(x: float, y: float, anchor_id: str | None, anchors: dict, room_m) -> float:
    level = _level(anchor_id, anchors)
    drop = anchors.get('station_level_m', 0.0) if level == 'ground' else 0.0
    ground = on_level(anchors, level)
    return max(_underfoot(x, y, ground, room_m, upper=_up_there(anchor_id, anchors)),
               mound_at(x, y, ground, room_m)[0]) - drop


def mound_at(x: float, y: float, anchors: dict, room_m) -> tuple[float, str]:
    """(height, id) of the raised ground (`is_mound`) under a point, its slope as the sketch draws it; (0, '') off it."""
    top = 0.0, ''
    for o in anchors.get('objects', []):
        if within(o, x / room_m[0], y / room_m[1]) and is_mound(o):
            obj = _drawn_alone(o, anchors, room_m)
            a = math.radians(obj['yaw_degrees'])
            dx, dy = x - obj['center_m'][0], y - obj['center_m'][1]
            height = slope_at(obj, dx * math.cos(a) + dy * math.sin(a), dy * math.cos(a) - dx * math.sin(a))
            top = max(top, (height, o['id']))
    return top


def _drawn_alone(item: dict, anchors: dict, room_m) -> dict:
    return _drawn(json.dumps({**anchors, 'room_m': list(room_m), 'objects': [item], 'zones': []}, sort_keys=True, default=str))


@functools.lru_cache(maxsize=64)
def _drawn(place: str) -> dict:
    return build_sketch_spec(json.loads(place), [], {})['objects'][0]


SILL_M = 1.0  # a window's sill over the floor behind it


def top_m(item: dict, anchors: dict) -> float:
    """Height over its ground of a thing's top as the sketch draws it."""
    obj = _drawn_alone(item, {k: v for k, v in anchors.items() if k != 'station_level_m'}, anchors['room_m'])
    return obj['center_m'][2] + obj['size_m'][2] / 2


def upper_sill_m(item: dict | None, anchors: dict) -> float:
    """Height of the sill of a window up a facade, over anyone's head on the ground; 0 for any other anchor."""
    if not item or anchors.get('indoor') or classify_object(item) != 'window':
        return 0.0
    sill = float(item.get('z') or 0) * resolve_room_height_m(anchors)[0] - float(item.get('height_m') or 0) / 2
    return sill if sill > HEADROOM_M else 0.0


_BUILT = re.compile(r'\b(?:facade|façade|wall|partition|building)\b')
_WALL_THICK_M = 1.0  # thicker 'wall' anchors are cladding spanning the room

OVERHEAD_M = 2.0  # a part whose foot stands this far over its object's is walked and filmed under (a tightrope)
KERB_M = 0.2  # a part no taller over its object's foot is stepped onto (a ditch's floor slab)
Part = tuple[str, tuple[float, float, float], tuple[float, float, float]]  # id, low corner, high corner (metres)


@dataclass(frozen=True)
class Opening:
    """A window in a room's outer wall: its box as the sketch draws it, and the way out through it."""
    id: str
    lo: tuple[float, float, float]
    hi: tuple[float, float, float]
    out: tuple[float, float]


def wall_window(item: dict | None, anchors: dict) -> Opening | None:
    """The opening of a window anchor in an outer wall of a room (`indoor`, ledger.location_anchors); a street's
    facade window has the street on this side of it."""
    if not item or not anchors.get('indoor') or classify_object(item) != 'window':
        return None
    drawn = next((o for o in build_sketch_spec({**anchors, 'objects': [item], 'zones': []}, [], {})['objects']
                  if o['id'] == item.get('id')), None)
    if not drawn:
        return None
    (x, y, _), (w, d) = drawn['center_m'], anchors['room_m']
    gap, out = min((x, (-1.0, 0.0)), (w - x, (1.0, 0.0)), (y, (0.0, -1.0)), (d - y, (0.0, 1.0)))
    if gap > WALL_TOL_M:
        return None
    lo, hi = (tuple(c + sign * s / 2 for c, s in zip(drawn['center_m'], drawn['size_m'])) for sign in (-1, 1))
    return Opening(item['id'], lo, hi, out)


def solid_parts(anchors: dict, room_m, level: str = 'station', glass: bool = True) -> list[Part]:
    """What people and cameras keep out of: floor-standing furniture and walls with a footprint, not stairs, landings,
    doors, raked seating (sat and walked in: `tiers`) or a wood (`is_thicket`); on one level of a raised station. An object with a
    custom_shape is its parts as the sketch draws them (`custom_shapes.custom_parts`: a hollow fence, a booth's walls and
    glass), none OVERHEAD_M up or under KERB_M; glass=False leaves out the glass a lens sees through."""
    w, d = room_m
    shaped = _shaped_parts({'room_m': list(room_m), **anchors})
    out = []
    for obj in on_level(anchors, level).get('objects', []):
        fw, fd = _footprint(obj, room_m)
        category = classify_object(obj)
        built = category in ('panel', DEFAULT_CATEGORY) and min(fw, fd) <= _WALL_THICK_M and bool(_BUILT.search(
            f"{obj.get('id') or ''} {obj.get('label') or ''}".lower().replace('-', ' ')))
        floor_solid = category != 'parasol' and (  # a parasol or awning: its canopy is overhead, sat under
            category in FLOOR_STANDING - {'door'} or obj.get('placement') == 'floor'
            and category not in ('door', 'window', 'patch', 'curb', 'sidewalk', 'pool', 'skip'))
        # a wire is walked up on it; its posts stand in the way below
        if not ((built or floor_solid) and (walkable_floor_m(obj) is None or is_aerial(obj)) and not tiers(obj)[0]
                and fw > 0.1 and fd > 0.1 and not is_thicket(obj, room_m)):
            continue
        oid = obj.get('id')
        if oid in shaped:
            out += [(oid, lo, hi) for tone, lo, hi, foot, top in shaped[oid]
                    if foot < OVERHEAD_M and top > KERB_M and (glass or tone != 'glass')]
            continue
        h = obj.get('height_m')
        height = float(h) if isinstance(h, (int, float)) and h > 0 else DEFAULT_HEIGHT_M.get(category, 3.0)
        x, y = float(obj.get('x', 0)) * w, float(obj.get('y', 0)) * d
        out.append((oid, (x - fw / 2, y - fd / 2, 0.0), (x + fw / 2, y + fd / 2, height)))
    return out


def solids(anchors: dict, room_m, level: str = 'station', glass: bool = True) -> list[tuple[str, float, float, float, float, float]]:
    """(id, x, y, half width, half depth, top) in metres of each solid part (solid_parts), for walking and standing;
    glass=False for a lens, which sees through glass."""
    return [(oid, (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (hi[0] - lo[0]) / 2, (hi[1] - lo[1]) / 2, hi[2])
            for oid, lo, hi in solid_parts(anchors, room_m, level, glass)]


def _shaped_parts(anchors: dict) -> dict[str, list]:
    """Object id → its custom_shape parts as (tone, low corner, high corner, foot and top over the object's foot)."""
    if not any((o.get('custom_shape') or {}).get('operations') for o in anchors.get('objects', [])
               if isinstance(o.get('custom_shape'), dict)):
        return {}
    return _shaped_from_spec(json.dumps(anchors, sort_keys=True, default=str))


@functools.lru_cache(maxsize=64)  # positions asks per panel and per camera move; the spec takes up to ~30 ms
def _shaped_from_spec(key: str) -> dict[str, list]:
    out = {}
    for obj in build_sketch_spec(json.loads(key), [], {})['objects']:
        (cx, cy, cz), foot = obj['center_m'], obj['center_m'][2] - obj['size_m'][2] / 2
        a = math.radians(obj['yaw_degrees'])
        c, s = math.cos(a), math.sin(a)
        for tone, (lx, ly, lz), (sx, sy, sz) in custom_parts(obj):
            x, y = cx + lx * c - ly * s, cy + lx * s + ly * c
            hx, hy = (abs(c) * sx + abs(s) * sy) / 2, (abs(s) * sx + abs(c) * sy) / 2
            lo = (x - hx, y - hy, cz + lz - sz / 2)
            hi = (x + hx, y + hy, cz + lz + sz / 2)
            out.setdefault(obj['id'], []).append((tone, lo, hi, lo[2] - foot, hi[2] - foot))
    return out
