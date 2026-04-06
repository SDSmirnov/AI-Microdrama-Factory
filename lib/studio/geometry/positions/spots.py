"""The floor spot a claim resolves to: beside, across, seated, lying, clear of solids and people."""
import logging
import math
from dataclasses import dataclass

from lib.studio.geometry.positions import seating
from lib.studio.geometry.positions.room_solids import (
    SILL_M, Opening, _facing_vec, _footprint, _unit, is_thicket, match_anchor, solids, top_m, upper_sill_m, within,
)
from lib.studio.geometry.positions.spatial_claims import RELATIONS, _SITTABLE, _WORKTOPS
from lib.studio.geometry.rooms.room_models import (
    classify_object, is_backless, is_mound, is_perch, is_sloped, is_aerial, is_spot, row_count, tiers, walkable_floor_m,
)

log = logging.getLogger(__name__)

_SURFACES = frozenset({'sidewalk', 'curb', 'patch'})  # ground one stands on: 'at [right-sidewalk]' is on it, not beside it
_ACROSS_M = 0.25  # a sitter's hips beyond the table's edge
_GAP_M = 0.35        # standing clearance from furniture
_PERSONAL_M = 0.45   # minimum distance between two people
_MARGIN_M = 0.25     # distance kept from the location bounds
_BODY_CLEAR_M = 0.3  # a body's half depth: its spot keeps this far from a solid (Sniper S1P5 crouched 0.12 m off a
_SEAT_M = 0.6  # one seat of a bench, sofa or row of chairs: 'the left seat' is the end seat's centre
_SEAT_GAP_M = 0.25  # a chair pulled in: its sitter's centre this far off the table edge
_SEAT_INSET_M = 0.2  # a body sharing a seat sits this far inside its edge
_HEAD_INSET_M = 0.3  # a head lying on a bed or sofa: this far in from its head end (the body runs back from it)
_SIDE_M = 0.6  # 'on Martin's left': one seat's width from him
_TRAIL_M, _PATH_M = 2.0, 3.0  # following someone from this far; a path at most this wide leads whoever is on it
_FOLLOW_M, _STAGGER_M = 0.9, 0.5  # behind or ahead of someone from this far: this far to one side of their line
_ABREAST_M = 1.5
_ASIDE_M = 0.2  # off someone's line by more than this: on that side of them
_SEATED_HIP_M = 0.45  # a seated body's hips over its floor
_RUNG_M = 0.2  # a climber's body off the ladder
_HANG_M = 2.1  # from the hands of someone hanging to their feet


def _offset(relation: str, base: tuple[float, float], extent: tuple[float, float], front: tuple[float, float],
            centre: tuple[float, float], distance: float | None) -> tuple[float, float]:
    """Point at `relation` of a base with half-extents (along x, along y)."""
    bx, by = base
    if relation in ('left-of', 'right-of', 'beside'):
        sign = -1 if relation == 'left-of' else 1 if relation == 'right-of' else (1 if centre[0] >= bx else -1)
        return bx + sign * (extent[0] + (distance or 0.5)), by
    if relation in ('in-front-of', 'behind'):
        fx, fy = front if relation == 'in-front-of' else (-front[0], -front[1])
        reach = abs(fx) * extent[0] + abs(fy) * extent[1]
        return bx + fx * (reach + (distance or 0.6)), by + fy * (reach + (distance or 0.6))
    cx, cy = _unit(centre[0] - bx, centre[1] - by)  # 'at': the side facing the open floor
    # to the footprint's edge along that way: the sum of both half-extents put a seat at a long table 2 m out in the
    # road, off its corner (Shekley S2P2)
    reach = min((e / abs(c) for e, c in zip(extent, (cx, cy)) if abs(c) > 1e-9), default=0.0)
    return bx + cx * (reach + (distance or _GAP_M)), by + cy * (reach + (distance or _GAP_M))


@dataclass
class _Spot:
    x: float
    y: float
    anchor: str | None
    face: tuple[float, float]
    sits: bool           # on the anchor's seat: furniture does not push them off
    floor_m: float = 0.0
    seat: tuple[float, float] | None = None  # the seat's facing: a seated body turns from it by _SEAT_TURN_DEG at most
    edge: bool = False   # the seat is a bed's edge, its facing code's: no stated facing to blame
    body: tuple[float, float] | None = None  # lying on furniture: toward the head end; the face turns on its own
    past: Opening | None = None  # out of the room, seen through this window: no bound or solid of the room holds them
    chest: tuple[float, float] | None = None  # the stated way of the body when not the gaze's: 'behind' and a side go by it
    aloft: str = ''  # 'window' (in one up a facade), 'hanging' (from its sill): its place holds them; 'air', height_m
    up_m: float = 0.0  # over the floor there: on top of a boulder, up a ladder


def _way(s: _Spot, distance: float | None, anchors: dict, room_m) -> tuple[float, float]:
    """Ahead of someone: the way their body points, else their gaze; at _TRAIL_M or more from them on a path or sidewalk,
    along it (Prize-v2 S1P3: 15 m behind a man running at a pole beside the path stood 4 m off it)."""
    front = s.chest or s.face
    for o in anchors.get('objects', []) if (distance or 0) >= _TRAIL_M else ():
        across, along = sorted(_footprint(o, room_m))
        if classify_object(o) in _SURFACES and across <= _PATH_M and along >= 5 * across > 0 \
                and within(o, s.x / room_m[0], s.y / room_m[1]):
            axis = (0.0, 1.0) if _footprint(o, room_m)[1] == along else (1.0, 0.0)
            if abs(dot := front[0] * axis[0] + front[1] * axis[1]) > 0.5:
                sign = math.copysign(1.0, dot)
                return axis[0] * sign, axis[1] * sign
    return front


def _staggered(point, way: tuple[float, float], target: _Spot, placed: dict[str, _Spot],
               aside: list[float] | None = None) -> tuple[float, float]:
    """A step aside for whoever follows or leads someone, to the side farther from everyone's line: people behind each other, a
    chase or a queue, are never in single file, and one filmed from behind hid the rest. Where they were off this
    line before (`aside`, positions.keep_sides) stays theirs, up to _ABREAST_M and half the way behind them."""
    ax, ay = way[1], -way[0]
    lines = [(s.x - target.x) * ax + (s.y - target.y) * ay for s in placed.values()]
    was = aside[0] * ax + aside[1] * ay if aside else 0.0
    reach = max(_STAGGER_M, min(_ABREAST_M, math.hypot(point[0] - target.x, point[1] - target.y) / 2))
    side = math.copysign(min(max(abs(was), _STAGGER_M), reach), was) if abs(was) > _ASIDE_M else \
        max((_STAGGER_M, -_STAGGER_M), key=lambda off: min(abs(off - line) for line in lines))
    return point[0] + ax * side, point[1] + ay * side


def _on_top_m(item: dict, posture: str | None, anchors: dict) -> float:
    """How far over the ground the feet of someone on a boulder or ledge are: a sitter's hang over its edge."""
    return max(0.0, top_m(item, anchors) - (_SEATED_HIP_M if posture == 'seated' else 0.0))


def _place(p: dict, anchors: dict, room_m, placed: dict[str, _Spot]) -> _Spot | None:
    """Where a placement puts a person; None when its anchor/target is unknown. A zone is a standing spot: 'at' or
    'on' it is its point. 'on' stairs, a landing or a stage stands on it, raised; 'at' them stands beside."""
    w, d = room_m
    if past := p.get('past'):
        x, y = ((lo + hi) / 2 + out * p['distance_m'] for lo, hi, out in zip(past.lo, past.hi, past.out))
        return _Spot(x, y, past.id, (-past.out[0], -past.out[1]), False, past=past)
    centre = (w / 2, d / 2)
    relation = p.get('relation') if p.get('relation') in RELATIONS else 'at'
    distance = p.get('distance_m') if isinstance(p.get('distance_m'), (int, float)) and p['distance_m'] > 0 else None
    target = placed.get(p.get('target') or '')
    if target and (table := match_anchor(p.get('across') or '', anchors, strict=True)):
        # across the table from them (Sevens S3P4: 'on the street side of [f-janets-table], across the table' read as
        # sitting on it, inside its top)
        tx, ty = float(table.get('x', 0.5)) * w, float(table.get('y', 0.5)) * d
        out = _unit(tx - target.x, ty - target.y)
        fw, fd = _footprint(table, room_m)
        reach = abs(out[0]) * fw / 2 + abs(out[1]) * fd / 2 + _ACROSS_M
        return _Spot(tx + out[0] * reach, ty + out[1] * reach, table['id'], (-out[0], -out[1]), False, target.floor_m)
    if target:
        if toward := p.get('toward'):
            face = _unit(toward[0] - target.x, toward[1] - target.y)
            reach = abs(face[0]) * 0.2 + abs(face[1]) * 0.2
            point = (target.x + face[0] * (reach + (distance or 0.6)),
                     target.y + face[1] * (reach + (distance or 0.6)))
        elif side := p.get('side'):  # on the target's own left or right (prompts.NEAR_SIDE)
            r = seating.right_of(target.seat or target.chest or target.face)
            point = (target.x + r[0] * side * (distance or _SIDE_M), target.y + r[1] * side * (distance or _SIDE_M))
        else:
            if relation == 'beside' and p.get('aside') and abs(p['aside'][0]) > _ASIDE_M:  # the side they were on
                relation = 'left-of' if p['aside'][0] < 0 else 'right-of'
            way = _way(target, distance, anchors, room_m)
            point = _offset(relation, (target.x, target.y), (0.2, 0.2), way, centre, distance)
            if p.get('file') and (distance or 0) >= _FOLLOW_M and not target.sits:
                point = _staggered(point, way, target, placed, p.get('aside'))
        face = _unit(target.x - point[0], target.y - point[1])
        bed = match_anchor(target.anchor, anchors, strict=True) if target.sits and not target.up_m and target.anchor \
            and p.get('posture') in ('seated', 'lying') else None
        fw, fd = _footprint(bed, room_m) if bed else (0.0, 0.0)
        if max(fw, fd) >= 2 * _SEAT_M:  # sat beside someone on a bed or a sofa: on it, not pushed off it by _settle
            bx, by = float(bed.get('x', 0.5)) * w, float(bed.get('y', 0.5)) * d  # (Learning S1P1); an armchair seats one
            k = 0 if fw >= fd else 1  # along its length: 'beside' on a sofa along the depth sat across its cushion,
            off = (point[0] - target.x, point[1] - target.y)  # in front of him (Learning S3P8)
            end = p.get('end')
            if abs(off[k]) < abs(off[1 - k]) or end:
                mid, half, at = (bx, by)[k], (fw, fd)[k] / 2, (target.x, target.y)[k]
                sign = (seating.toward((1.0, 0.0) if k == 0 else (0.0, 1.0), (target.x, target.y), end) if end
                        else 0) or (1 if mid + half - at >= at - mid + half else -1)  # the stated end, else more room
                step = (math.hypot(*off) or _SIDE_M) * sign
                point = (target.x + step, target.y) if k == 0 else (target.x, target.y + step)
            mid, half, at = (bx, by)[k], max(0.0, (fw, fd)[k] / 2 - _SEAT_INSET_M), (target.x, target.y)[k]
            if abs(point[k] - mid) > half >= abs(2 * at - point[k] - mid):  # no cushion on that side of him: the other
                point = (2 * at - point[0], point[1]) if k == 0 else (point[0], 2 * at - point[1])  # (Sevens S7P6)
            point = tuple(min(c + max(0.0, half - _SEAT_INSET_M), max(c - max(0.0, half - _SEAT_INSET_M), v))
                          for v, c, half in zip(point, (bx, by), (fw / 2, fd / 2)))
            return _Spot(*point, target.anchor, face, True, target.floor_m, seat=target.seat)  # turned to them, as on a bed
        on = match_anchor(target.anchor, anchors, strict=True) if target.anchor else None
        fw, fd = _footprint(on, room_m) if on else (0.0, 0.0)
        if on and is_aerial(on) and (p.get('anchor') == on['id'] or (
                abs(point[0] - float(on.get('x', 0.5)) * w) <= fw / 2 + _BODY_CLEAR_M
                and abs(point[1] - float(on.get('y', 0.5)) * d) <= fd / 2)):
            # along the same wire, not under it; a side step off a wire their own placement is on goes along it
            # (Sevens S6P11: 'right-of' him 5 m on [high-wire-cable] dropped the second duelist 14 m to the sand)
            k = 1 if fd >= fw else 0
            mid, half, at = (float(on.get('x', 0.5)) * w, float(on.get('y', 0.5)) * d)[k], (fw, fd)[k] / 2, (target.x, target.y)[k]
            step = point[k] - at or math.hypot(point[0] - target.x, point[1] - target.y) * (1 if at <= mid else -1)
            along = min(mid + half, max(mid - half, at + step))
            spot = (float(on.get('x', 0.5)) * w, along) if k else (along, float(on.get('y', 0.5)) * d)
            return _Spot(*spot, on['id'], _unit(target.x - spot[0], target.y - spot[1]), True, target.floor_m)
        if on and target.up_m and within(on, point[0] / w, point[1] / d):  # beside them on the same rock
            return _Spot(*point, on['id'], face, True, up_m=_on_top_m(on, p.get('posture'), anchors))
        return _Spot(*point, None, face, False, target.floor_m)
    item = match_anchor(p.get('anchor', ''), anchors)
    if not item:
        return None
    base = (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d)
    to_centre = _unit(centre[0] - base[0], centre[1] - base[1])
    fw, fd = _footprint(item, room_m)
    if (sill := upper_sill_m(item, anchors)) and relation in ('at', 'on'):
        out = _facing_vec(item, to_centre)
        gap = (abs(out[0]) * fw + abs(out[1]) * fd) / 2 + (_BODY_CLEAR_M if p.get('hangs') else 0.0)
        return _Spot(base[0] + out[0] * gap, base[1] + out[1] * gap, item['id'],
                     (-out[0], -out[1]) if p.get('hangs') else out, False,
                     sill - (_HANG_M if p.get('hangs') else SILL_M), aloft='hanging' if p.get('hangs') else 'window')
    zone = any(item is z for z in anchors.get('zones', [])) or is_spot(item)
    if zone and relation in ('at', 'on'):
        return _Spot(*(p.get('walked') or base), item['id'], to_centre, False)
    if (classify_object(item) in _SURFACES or is_thicket(item, room_m)) and relation in ('at', 'on') \
            or is_mound(item) and relation == 'on':  # on it: where the text walks them, else mid
        x, y = p.get('walked') or base
        hx, hy = (max(0.0, half - _BODY_CLEAR_M) for half in (fw / 2, fd / 2))
        return _Spot(min(base[0] + hx, max(base[0] - hx, x)), min(base[1] + hy, max(base[1] - hy, y)), item['id'],
                     to_centre, False)
    if relation == 'on' and is_perch(item):
        return _Spot(*base, item['id'], to_centre, True, up_m=_on_top_m(item, p.get('posture'), anchors))
    if relation == 'on' and classify_object(item) == 'ladder':  # facing the rungs, distance_m climbed, else halfway
        out, top = _facing_vec(item, to_centre), top_m(item, anchors)
        off = (abs(out[0]) * fw + abs(out[1]) * fd) / 2 + _RUNG_M
        return _Spot(base[0] + out[0] * off, base[1] + out[1] * off, item['id'], (-out[0], -out[1]), True,
                     up_m=min(distance or p.get('height_m') or top / 2, top))
    if (faces := p.get('faces')) and p.get('posture') == 'seated' and classify_object(item) in _WORKTOPS \
            and relation in ('at', 'on', 'beside'):  # facing [roadway] at a table: on its far side, the table before them
        k = 0 if abs(faces[0] - base[0]) * fd >= abs(faces[1] - base[1]) * fw else 1
        sign = -1 if (faces[k] - base[k]) > 0 else 1
        half = (fw, fd)[k] / 2
        walls = [s for s in solids(anchors, room_m) if s[0] != item['id']]

        def walled(sg: int, reach: float) -> bool:
            c = base[k] + sg * reach
            return any(abs(c - (s[1], s[2])[k]) < (s[3], s[4])[k] and abs(base[1 - k] - (s[2], s[1])[k]) < (s[4], s[3])[k]
                       for s in walls)

        # a chair pulled in against a wall (Sevens.07: Janet's back to the cafe facade, 0.46 m behind the table); no
        # room even so (the Shekley terrace's tables ran into the cafe facade): the near side, never a wall
        reach = next((half + g for g in dict.fromkeys((distance or 0.5, _SEAT_GAP_M)) if not walled(sign, half + g)),
                     None)
        if reach is None:
            reach = half + (distance or 0.5)
            sign = -sign if not walled(-sign, reach) else sign
        point = list(base)
        point[k] += sign * reach
        return _Spot(*point, item['id'], _unit(base[0] - point[0], base[1] - point[1]), True)
    if relation == 'on' and walkable_floor_m(item) is not None:  # height: _underfoot
        front = _facing_vec(item, to_centre, anchors)  # a flight's foot is its front
        if not is_sloped(item):  # where the text walks them on it ('10m from [near-tower] along a wire'), else mid
            x, y = p.get('walked') or base
            return _Spot(min(base[0] + fw / 2, max(base[0] - fw / 2, x)), min(base[1] + fd / 2, max(base[1] - fd / 2, y)),
                         item['id'], front, True)
        run = abs(front[0]) * fw + abs(front[1]) * fd
        back = run / 2 - (min(distance, run) if distance else run / 2)
        face = (-front[0], -front[1]) if p.get('climbs') else front
        return _Spot(base[0] + front[0] * back, base[1] + front[1] * back, item['id'], face, True)
    sit = classify_object(item) in _SITTABLE and (relation == 'on' or relation in ('at', 'left-of', 'right-of')
                                                  and p.get('posture') in ('seated', 'lying'))
    if sit:  # left/right on a sofa, a bench or a row of chairs: its end seat; lying on a bed or sofa: that half
        seat = _facing_vec(item, to_centre)
        if classify_object(item) == 'bed' and p.get('posture') != 'lying':
            # sat on a bed: on the edge of its open long side, feet on the floor, not mid-mattress facing its foot
            # with the headboard at the back (Learning S1P3: a CU from the foot turned him 90° off the edge)
            out = max((-seat[1], seat[0]), (seat[1], -seat[0]), key=lambda n: n[0] * to_centre[0] + n[1] * to_centre[1])
            inset = (abs(out[0]) * fw + abs(out[1]) * fd) / 2 - _SEAT_INSET_M
            return _Spot(base[0] + out[0] * inset, base[1] + out[1] * inset, item['id'], out, True, seat=out, edge=True)
        if rows := tiers(item)[0]:  # a raked block: onto the named row, else its middle one
            depth = abs(seat[0]) * fw + abs(seat[1]) * fd
            back = depth / 2 - ((rows // 2 if p.get('row') is None else p['row']) + 0.5) * depth / rows
            base = (base[0] + seat[0] * back, base[1] + seat[1] * back)
            fw, fd = (fw, depth / rows) if abs(seat[1]) >= abs(seat[0]) else (depth / rows, fd)
        row = seating.row(seat)  # along the seats, toward image-right (else the far wall)
        # 'the end toward [entrance-door]' holds whichever way the seat runs; image left/right only along x (Learning
        # S5: a sofa along the left wall sat Martin and Daphne both at its centre)
        side = (seating.toward(row, base, p['end']) if p.get('end') else 0) or (
            ({'left-of': -1, 'right-of': 1}.get(relation) or p.get('seat_side', 0)) if abs(row[0]) >= 0.5 else 0)
        if p.get('posture') == 'lying':
            return _lying(item, base, seat, row, side, p.get('lies'), (fw, fd))
        length = abs(row[0]) * fw + abs(row[1]) * fd
        seats = row_count(item) or max(1, round(length / _SEAT_M))
        shift = side * (length / 2 - length / (2 * seats))
        return _Spot(base[0] + row[0] * shift, base[1] + row[1] * shift, item['id'], seat, True,
                     seat=None if is_backless(item) else seat)
    # a zone has no front: in front of it is toward the entrance
    front = _facing_vec(item, (0.0, -1.0) if zone else to_centre)
    point = _offset(relation, base, (fw / 2, fd / 2), front, centre, distance)
    return _Spot(*point, item['id'], _unit(base[0] - point[0], base[1] - point[1]), False)


def _lying(item: dict, base, front, row, side: int, lies, extent) -> _Spot:
    """On a bed, gurney or sofa: the head near its head end — a bed's headboard, else the end the text puts the head
    or feet toward — the body back along it; on a bed, `side` takes that half of its width. Learning S13 laid the
    head at the foot, the axis along the bed's facing (its foot)."""
    head = seating.head_end(item) or row
    axis = front if classify_object(item) == 'bed' else row
    if lies and (sign := seating.toward(axis, base, lies[0]) * lies[1]):
        stated = (axis[0] * sign, axis[1] * sign)
        if classify_object(item) == 'bed' and stated != head:
            log.warning('[%s] the text lays the head at its foot: check its facing_degrees_y (its foot)', item.get('id'))
        head = stated
    across = (-head[1], head[0])
    length = abs(head[0]) * extent[0] + abs(head[1]) * extent[1]
    width = abs(across[0]) * extent[0] + abs(across[1]) * extent[1]
    reach = max(0.0, length / 2 - _HEAD_INSET_M)
    lateral = side * width / 4 * seating.toward(across, (0.0, 0.0), row) if classify_object(item) == 'bed' else 0.0
    return _Spot(base[0] + head[0] * reach + across[0] * lateral, base[1] + head[1] * reach + across[1] * lateral,
                 item['id'], head, True, body=head)


def _settle(points: dict[str, list], anchors: dict, room_m, seated_on: dict[str, str],
            levels: dict[str, str] | None = None, up=frozenset()) -> None:
    """Keep people inside the bounds, out of the solids of their level, and apart (a later name gives way). up: those on
    a deck, which the tree holding it does not push off (Prize S6: children in a tree house stood on the lawn)."""
    w, d = room_m
    trees = {o.get('id') for o in anchors.get('objects', []) if classify_object(o) == 'tree'}
    blocks = {lv: solids(anchors, room_m, lv) for lv in ('station', 'ground')}
    # a raked block's rows are its floor: a wall or mast the plan stands in it pushed Janet, sat beside Frelaine, two
    # rows up (Sevens.07 S5P1)
    raked = {n for n, s in seated_on.items() if (item := match_anchor(s or '', anchors, strict=True)) and tiers(item)[0]}
    mounds = {o.get('id') for o in anchors.get('objects', []) if is_mound(o)}
    for name, pt in points.items():
        clear = 0.0 if name in seated_on else _BODY_CLEAR_M  # a seat, not the spot, places a seated body
        held_by = trees | mounds if name in up else mounds
        for oid, ox, oy, hx, hy, _ in () if name in raked else blocks[(levels or {}).get(name, 'station')]:
            if oid == seated_on.get(name) or oid in held_by or abs(pt[0] - ox) >= hx + clear or abs(pt[1] - oy) >= hy + clear:
                continue
            gaps = [(hx - (pt[0] - ox), (1, 0)), (hx + (pt[0] - ox), (-1, 0)), (hy - (pt[1] - oy), (0, 1)), (hy + (pt[1] - oy), (0, -1))]
            # the nearest side inside the place: nothing is behind a facade at its edge
            gap, (dx, dy) = min((g for g in gaps if _MARGIN_M <= pt[0] + g[1][0] * (g[0] + _BODY_CLEAR_M) <= w - _MARGIN_M
                                 and _MARGIN_M <= pt[1] + g[1][1] * (g[0] + _BODY_CLEAR_M) <= d - _MARGIN_M), default=min(gaps))
            pt[0] += dx * (gap + _BODY_CLEAR_M)
            pt[1] += dy * (gap + _BODY_CLEAR_M)
        pt[0] = min(w - _MARGIN_M, max(_MARGIN_M, pt[0]))
        pt[1] = min(d - _MARGIN_M, max(_MARGIN_M, pt[1]))
    names = list(points)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            pa, pb = points[a], points[b]
            dist = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            if dist < _PERSONAL_M:
                u = _unit(pb[0] - pa[0], pb[1] - pa[1]) if dist > 1e-6 else (1.0, 0.0)
                # away from them, else sideways when a bound stops it (Sevens.07 S4P1: the Waiter 'behind' Janet at
                # the cafe facade was pushed into the bound and stayed on her)
                spots = [(min(w - _MARGIN_M, max(_MARGIN_M, pa[0] + vx * _PERSONAL_M)),
                          min(d - _MARGIN_M, max(_MARGIN_M, pa[1] + vy * _PERSONAL_M)))
                         for vx, vy in (u, (-u[1], u[0]), (u[1], -u[0]))]
                pb[0], pb[1] = max(spots, key=lambda s: math.hypot(s[0] - pa[0], s[1] - pa[1]) >= _PERSONAL_M - 1e-6)


def _beside(face_deg: float) -> float:
    """The axis of a body lying beside someone (the bearing to them): across the line to them, the head toward the far
    wall (a tie: image-right). Two lying together share it, side by side; the head end at each other laid them head
    to head, legs apart (Learning S4P1-P3, P9)."""
    return min(((face_deg + 90) % 360, (face_deg - 90) % 360),
               key=lambda d: (abs(d - 180), -math.sin(math.radians(d))))
