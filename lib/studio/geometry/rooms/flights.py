"""Stairs and the entrance floor: door sills, flights and the floor under an object."""
import math
import re

from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.raked_floor import rake_floor_m, raked_floor_m, stepped_by_rake
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_models import (
    DEFAULT_HEIGHT_M, classify_object, is_aerial, is_sloped, walkable_floor_m,
)

# A sill higher than this is another level (a gallery, the head of a stair shaft), not a step.
LEVEL_M = 0.5
_ENTRANCE_Y = 0.05   # door y (fraction of depth) on the entrance wall
_WALK_IN_M = 1.6     # an opening people walk through is at least this tall (not an intercom, a hatch or a lamp)


def door_sill_m(anchor_points: dict | None) -> float:
    """Sill height of the entrance-wall door nearest the wall's middle, as its z states it; 0 without one. Older
    anchors wrote z for a 3 m room, so in a tall hall this alone is no proof of a raised entrance."""
    anchor_points = anchor_points or {}
    room_h, _ = resolve_room_height_m(anchor_points)
    sills = []
    for o in anchor_points.get('objects', []):
        h = o.get('height_m') if isinstance(o.get('height_m'), (int, float)) and o['height_m'] > 0 else DEFAULT_HEIGHT_M['door']
        if classify_object(o) == 'door' and h >= _WALK_IN_M and float(o.get('y', 0.5)) <= _ENTRANCE_Y:
            sills.append((abs(float(o.get('x', 0.5)) - 0.5), float(o.get('z') or 0.0) * room_h - h / 2))
    return max(0.0, min(sills)[1]) if sills else 0.0


STEP_REACH_M = 1.0  # a floor this far from a height reaches it: a step up or down


def reaches(obj: dict, height: float) -> bool:
    """Stairs or a landing whose top is within a step's reach (1 m) of this height."""
    top = walkable_floor_m(obj, 1.0)
    return top is not None and abs(top - height) <= STEP_REACH_M


def entrance_floor_m(anchor_points: dict | None) -> float:
    """Height of the floor the View-From-Entrance camera stands on: the landing behind a rake rising toward the
    entrance (raked_floor_m), or the entrance door's sill when it is more than LEVEL_M above the room's floor and
    stairs or a landing reach it (the head of a stair shaft); else 0."""
    sill = door_sill_m(anchor_points)
    stair = sill if sill > LEVEL_M and any(reaches(o, sill) for o in (anchor_points or {}).get('objects', [])) else 0.0
    w, d = (anchor_points or {}).get('room_m') or (0.0, 0.0)
    rake = raked_floor_m(anchor_points, w / 2, 0.0) if w else 0.0
    return max(stair, rake if rake > LEVEL_M else 0.0)


def flight_facing(obj: dict, anchor_points: dict | None) -> float | None:
    """facing_degrees_y of stairs or a ramp (its foot's side): the stated one, else, for a flight whose top reaches
    an entrance above the floor, the one that runs it down from that entrance (the head of a stair shaft); else None."""
    deg = obj.get('facing_degrees_y')
    if isinstance(deg, (int, float)) and deg >= 0:
        return float(deg)
    sill = entrance_floor_m(anchor_points)
    if not sill or not is_sloped(obj) or not reaches(obj, sill):
        return None
    room_m = (anchor_points or {}).get('room_m') or [1.0, 1.0]
    if float(obj.get('depth_y', 0)) * room_m[1] >= float(obj.get('width_x', 0)) * room_m[0]:
        return 180.0  # along the depth: foot toward the far wall
    return 90.0 if float(obj.get('x', 0.5)) >= 0.5 else 270.0  # across: foot at the end away from the entrance


# A spot named for a floor above: under a deck it stands on the deck, not on the ground beneath it.
_UP_A_LEVEL = re.compile(r'\b(?:attic|loft|mezzanine|upstairs|upper|balcony|catwalk|half landing|top landing)\b')
_TREE_HOUSE = re.compile(r'^(?!.*\b(?:foot|base|below|under|beneath|beside|near|by|ladder|path)\b).*\btree (?:house|platform)\b')
_OFF_THE_FOOT_M = 0.3  # the landing a flight's foot steps off lies within this of its bottom tread


def up_a_level(anchor: dict | None) -> bool:
    """An anchor named for a floor above: an attic, loft, mezzanine, tree house, upper or half landing."""
    if not anchor:
        return False
    name, label = (str(anchor.get(k) or '').lower().replace('-', ' ') for k in ('id', 'label'))
    return bool(_UP_A_LEVEL.search(f'{name} {label}') or _TREE_HOUSE.search(name))


def _flight(obj: dict, anchors: dict, room_m) -> tuple[float, float, float, float, tuple[float, float]]:
    """(centre x, centre y, half width, half depth, toward the foot) in metres of a walkable structure."""
    w, d = room_m
    fw, fd = max(0.0, float(obj.get('width_x') or 0)) * w, max(0.0, float(obj.get('depth_y') or 0)) * d
    bx, by = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    deg = flight_facing(obj, anchors)
    if deg is None:
        n = math.hypot(w / 2 - bx, d / 2 - by) or 1.0
        front = (w / 2 - bx) / n, (d / 2 - by) / n
    else:
        front = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
    return bx, by, fw / 2, fd / 2, front


def flight_base_m(obj: dict, anchors: dict, room_m) -> float:
    """Height in metres a flight starts from: the landing its foot steps off when its stated foot (z) is up a level
    (Sniper's upper flight from the half-landing to the attic); a wire, its stated z (Sevens.07 S5P10: a high-wire duel
    drawn on the sand); 0 for a flight from the floor and anything else."""
    if is_aerial(obj):
        return max(0.0, float(obj.get('z') or 0) * resolve_room_height_m(anchors)[0] - (walkable_floor_m(obj) or 0.0) / 2)
    if not is_sloped(obj):
        return 0.0
    room_h, _ = resolve_room_height_m(anchors)
    stated = float(obj.get('z') or 0) * room_h - (walkable_floor_m(obj, 1.0) or 0.0) / 2
    if stated <= LEVEL_M:
        return 0.0
    bx, by, hx, hy, (fx, fy) = _flight(obj, anchors, room_m)
    reach = abs(fx) * hx + abs(fy) * hy + _OFF_THE_FOOT_M
    landings = [o for o in anchors.get('objects', []) if walkable_floor_m(o) is not None and not is_sloped(o)]
    return underfoot_m(bx + fx * reach, by + fy * reach, {'objects': landings}, room_m,
                       up_to=stated + STEP_REACH_M)


def underfoot_m(x: float, y: float, anchors: dict, room_m, up_to: float = math.inf, upper: bool = True) -> float:
    """Height in metres of the highest stairs, landing, stage or raked floor (`rake_floor_m`) under a point (metres from the image-left and entrance
    walls) whose floor there is no higher than up_to; 0 on the ground. A flight's floor rises from its foot, and from
    the landing it starts on. upper=False: on the ground under a deck people walk beneath (higher than HEADROOM_M)."""
    best = 0.0
    for obj in anchors.get('objects', []):
        if (floor := rake_floor_m(obj, x, y, room_m)) is not None:  # a raked row, its aisle or the landing behind
            best = max(best, floor) if floor <= up_to else best
            continue
        if walkable_floor_m(obj) is None or stepped_by_rake(obj, anchors, room_m):
            continue
        bx, by, hx, hy, front = _flight(obj, anchors, room_m)
        if abs(x - bx) > hx or abs(y - by) > hy:
            continue
        along, base = 0.5, flight_base_m(obj, anchors, room_m)
        if is_sloped(obj):
            run = abs(front[0]) * hx * 2 + abs(front[1]) * hy * 2
            along = (run / 2 - (x - bx) * front[0] - (y - by) * front[1]) / run if run else 0.5
        floor = base + walkable_floor_m(obj, along)
        if floor <= up_to and (upper or base + walkable_floor_m(obj, 0.0) <= HEADROOM_M):
            best = max(best, floor)
    return best
