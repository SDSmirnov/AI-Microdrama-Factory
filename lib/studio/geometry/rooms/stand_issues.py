"""Checks of raised decks, stands in rows and rope or wire."""
import re

from lib.core.prompts import ROW_RISE_MAX_M
from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.floor_walk import BODY_M, NOT_OBSTACLES, _footprint
from lib.studio.geometry.rooms.plan_shapes import _angle_gap, _num
from lib.studio.geometry.rooms.flights import (
    LEVEL_M, STEP_REACH_M, door_sill_m, flight_facing, reaches, underfoot_m, up_a_level,
)
from lib.studio.geometry.rooms.furnishing_rules import LOW_M
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.raked_floor import RING_TREAD_M, raked_floor_m, ring_share, ringed, seats_in_rows
from lib.studio.geometry.rooms.room_models import (
    DEFAULT_HEIGHT_M, FLOOR_STANDING, PARTITION, classify_object, is_aerial, is_ring, is_sloped, tiers,
    walkable_floor_m,
)
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

_ON_STEPS = re.compile(r'\b(?:steps?|stairs?|treads?|flight)\b')
_UNLIFTED = frozenset({'door', 'column', 'shelf'})  # stand on the floor, or hang: no foot to hold up


def _level_issues(anchors: dict, w: float, d: float) -> list[str]:
    """An entrance above the floor that no flight or landing reaches, a flight that climbs away from it, a spot on
    the steps off every flight or landing, a spot or object a level up that nothing holds up (Sniper's attic ladder
    stood on the hall floor)."""
    issues = []
    objects = anchors.get('objects', [])
    flights = [o for o in objects if is_sloped(o)]
    walks = [o for o in objects if walkable_floor_m(o) is not None]
    if (sill := door_sill_m(anchors)) > LEVEL_M:
        reach = [o for o in objects if reaches(o, sill)]
        if not reach and abs(raked_floor_m(anchors, w / 2, 0.0) - sill) > STEP_REACH_M:  # nor the rows' top landing
            issues.append(f"the entrance's sill stands {sill:.1f} m above the floor and no stairs or landing reach it: "
                          "nobody can step in. Lower its z to the floor, or let a flight or landing reach the sill")
        for o in reach:
            if o in flights and (facing := flight_facing(o, anchors)) is not None and _angle_gap(facing, 0) < 45:
                issues.append(f"{o['id']} faces the entrance (facing_degrees_y={facing:g}): its foot is at the entrance "
                              f"wall and it climbs away, but the entrance is {sill:.1f} m up; it runs down from it")

    def on_structure(z: dict) -> bool:
        x, y = _num(z.get('x')) * w, _num(z.get('y')) * d
        return any(abs(x - _num(o.get('x')) * w) <= _num(o.get('width_x')) * w / 2 + BODY_M
                   and abs(y - _num(o.get('y')) * d) <= _num(o.get('depth_y')) * d / 2 + BODY_M for o in walks)

    def words(o: dict) -> str:
        return f"{o.get('id')} {o.get('label') or ''}".lower().replace('-', ' ')

    zones = [z for z in anchors.get('zones', []) if z.get('id')]
    off = [z['id'] for z in zones if flights and _ON_STEPS.search(words(z)) and not on_structure(z)]
    if off:
        issues.append(f"spots on the steps stand off every flight and landing, move them onto one: {', '.join(off)}")
    floating = [z['id'] for z in zones if z['id'] not in off and up_a_level(z)
                and underfoot_m(_num(z.get('x')) * w, _num(z.get('y')) * d, anchors, (w, d)) <= LEVEL_M]
    if floating:
        issues.append(f"spots a level up with nothing under them: {', '.join(floating)}; add a landing object under "
                      f"each (id ending in -platform, its footprint covering the spot, height_m its floor height) "
                      f"and let the stairs reach it")
    if upper := [o['id'] for o in walks if not is_sloped(o) and walkable_floor_m(o) > HEADROOM_M]:
        issues.append(f"{', '.join(upper)}: a floor above {HEADROOM_M:g} m is another level, so another room. Drop it, "
                      "and whatever stands on it; let the flight run to an opening at the ceiling")
    room_h, _ = resolve_room_height_m(anchors)
    for o in objects:
        if ((category := classify_object(o)) not in FLOOR_STANDING - _UNLIFTED or walkable_floor_m(o) is not None
                or tiers(o)[0]):  # rows stand on their own rake
            continue
        foot = _num(o.get('z')) * room_h - (_num(o.get('height_m')) or DEFAULT_HEIGHT_M[category]) / 2
        x, y = _num(o.get('x')) * w, _num(o.get('y')) * d
        if foot > STEP_REACH_M and underfoot_m(x, y, anchors, (w, d), up_to=foot + STEP_REACH_M) < foot - STEP_REACH_M:
            issues.append(f"{o['id']}'s z puts its foot {foot:.1f} m up, but nothing under it holds it there: it "
                          f"would stand on the floor. Put a landing under it (its footprint covering the object, height_m "
                          f"the floor height), or lower its z to the floor")
    return issues


HALL_DECK_SHARE, HALL_DECK_M = 0.5, 2.0  # a deck this much of the floor and this high is stands drawn as one slab


def _slab_stands(anchors: dict) -> list[str]:
    """A walkable platform over most of the room and well above its floor, not rows: stands drawn as one slab over
    the arena (RAKED_SEATING)."""
    return [f"{o.get('id')} is a {top:g} m platform over {share:.0%} of the floor: stands are a seating block with "
            f"tiers (around an arena: facing_degrees_y -1, inner_x and inner_y the arena floor), a gallery a "
            f"platform along the walls only"
            for o in anchors.get('objects', []) if not o.get('tiers') and not is_sloped(o)
            and (top := walkable_floor_m(o)) is not None and top > HALL_DECK_M
            and (share := _num(o.get('width_x')) * _num(o.get('depth_y'))) > HALL_DECK_SHARE]


STAND_EDGE_M = 0.5  # a wall this far into a block's edge, and no further, fronts its rows (an arena's retaining wall)
IN_ROWS = {'chair', 'bench', 'sofa', 'stairs', 'railing', 'fence', PARTITION}  # what rows are built of and with


def _stand_issues(spec: dict, seated: dict, w: float, d: float) -> list[str]:
    """Something standing on raked rows below the top row (a mast or a box up at their back is fine, an awning is
    over them): the rows are sat in, never an obstacle (NOT_OBSTACLES
    'rake'), so the clash check misses a booth or a mast planned into them, and the people seated there are pushed off
    their row (Sevens.07's arena put an announcer booth and a floodlight tower inside its stands)."""
    rings = {o.get('id'): o for o in seated.get('objects', []) if is_ring(o)}
    blocks = [o for o in spec['objects'] if o.get('tiers') and o['category'] != 'rake']
    issues = []
    for o in spec['objects']:
        if o['category'] in NOT_OBSTACLES | IN_ROWS or o.get('tiers') or o['size_m'][2] < LOW_M or _OVER.search(o['id']):
            continue
        x0, y0, x1, y1 = _footprint(o)
        foot = o['center_m'][2] - o['size_m'][2] / 2
        for b in blocks:
            rows, rise = b['tiers']
            if foot >= rows * rise:  # a roof or a booth over the top row
                continue
            if ring := rings.get(b['id']):  # its middle in the rows, reaching no further back than below the top row
                shares = [ring_share(ring, x, y, (w, d)) for x, y in ((x0, y0), (x0, y1), (x1, y0), (x1, y1))]
                if ring_share(ring, (x0 + x1) / 2, (y0 + y1) / 2, (w, d)) is None \
                        or max(s or 0 for s in shares) >= (rows - 1) / rows:
                    continue
            else:
                bx0, by0, bx1, by1 = _below_top(b, rows)
                if min(x1, bx1) - max(x0, bx0) <= min(STAND_EDGE_M, 0.9 * (x1 - x0)) \
                        or min(y1, by1) - max(y0, by0) <= min(STAND_EDGE_M, 0.9 * (y1 - y0)):  # its edge, or all of it
                    continue
            issues.append(f"{o['id']} stands inside the rows of {b['id']} (x {x0:.2f}–{x1:.2f} m, y {y0:.2f}–{y1:.2f} m):"
                          f" rows are sat in; move it in front of the first row, into a gap between blocks, or behind "
                          f"the top row")
    return issues


def _below_top(block: dict, rows: int) -> tuple[float, float, float, float]:
    """A block's footprint less its top row, the strip at its back away from what it faces."""
    x0, y0, x1, y1 = _footprint(block)
    back = round((block.get('yaw_degrees') or 0) / 90) % 4  # 0: faces the entrance, its back at the far side
    tread = ((y1 - y0) if back % 2 == 0 else (x1 - x0)) / rows
    return (x0 + tread * (back == 1), y0 + tread * (back == 2), x1 - tread * (back == 3), y1 - tread * (back == 0))


def _steep_rows(anchors: dict) -> list[str]:
    """Rows rising more than a person can step: Sevens.07's arena built its stands as 1.8 m steps, 13 m high."""
    return [f"{o.get('id')} rises {rise:g} m a row ({rows} rows, {rows * rise:g} m high): a row rises "
            f"0.3–{ROW_RISE_MAX_M:g} m; set tier_rise_m, and dz of its custom_shape steps, to that"
            for o in anchors.get('objects', []) if (rows := tiers(o)[0]) and (rise := tiers(o)[1]) > ROW_RISE_MAX_M]


def _solid_stands(anchors: dict, vocabulary: list[dict] | None) -> list[str]:
    """Stands described as rows of seats but planned with no tiers: Sevens.07's open-air arena drew each stand as a
    12 m solid -facade, and its spectators had nothing to sit on. A block given tiers is seats (seats_in_rows)."""
    said = {p['id']: p.get('description') or '' for p in vocabulary or [] if p.get('id')}
    out = []
    for o in seats_in_rows(anchors).get('objects', []):
        text = f"{o.get('label') or ''}. {o.get('notes') or ''}. {said.get(o.get('id'), '')}"
        if tiers(o)[0] or _OVER.search(o.get('id') or '') or not (m := _SEAT_ROWS.search(text)):
            continue
        rows = tiers({'category': 'bench', 'notes': m[0]})[0]
        out.append(f"{o.get('id')} is described as {rows} rows of seats but planned as a solid block: give it tiers "
                   f"{rows} and tier_rise_m (0.3–{ROW_RISE_MAX_M:g}), facing_degrees_y toward what it watches (stands "
                   f"all around an arena: one block, facing_degrees_y -1, inner_x and inner_y the arena floor)")
    return out


_OVER = re.compile(r'awning|canopy|roof', re.I)  # over the rows, never them
# 'twelve tiered rows of weathered brown wooden benches'; not 'two rows of flip panels' on a scoreboard by a grandstand
_SEAT_ROWS = re.compile(r'\b(?:\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)'
                        r'(?:\s+[\w-]+){0,2}?\s+(?:tiers|rows)\b[^.;]{0,60}?\b(?:seats?|benches|bleachers|seating)\b',
                        re.I)

WIRE_WIDE_M = 1.0  # a wire's footprint across its run: wider both ways, it was planned corner to corner

ROW_TREAD_MIN_M = 0.7  # a bench and the knees of the row behind


def _shallow_rows(anchors: dict) -> list[str]:
    """Rows too shallow to sit in: Sevens.07 put ten rows round a 40 x 60 m sand in a 50 x 65 m block, 0.25 m each."""
    out = []
    for o in ringed(seats_in_rows(anchors)).get('objects', []):
        rows = tiers(o)[0]
        w, d = _num(o.get('width_x')) * anchors['room_m'][0], _num(o.get('depth_y')) * anchors['room_m'][1]
        if not rows:
            continue
        if is_ring(o):
            depth = min(w * (1 - o['inner_x']), d * (1 - o['inner_y'])) / 2
        else:
            deg = o.get('facing_degrees_y')
            depth = (w if isinstance(deg, (int, float)) and round(deg / 90) % 2 else d)
        if depth / rows < ROW_TREAD_MIN_M:
            out.append(f"{o.get('id')} fits {rows} rows in {depth:.1f} m ({depth / rows:.2f} m a row): a row is at least "
                       f"{ROW_TREAD_MIN_M:g} m deep; widen the block round its arena floor or give it fewer tiers")
    return out


def _rows_said(p: dict) -> int:
    """Rows of seats an entry's description counts; 0 for anything else."""
    text = p.get('description') or ''
    return tiers({'category': 'bench', 'description': text})[0] if _SEAT_ROWS.search(text) and not _OVER.search(
        p.get('id') or '') else 0


def _fewer_rows(anchors: dict, vocabulary: list[dict] | None) -> list[str]:
    """A block planned with other rows than its description counts: the render is told one, the sketch draws the other."""
    said = {p.get('id'): _rows_said(p) for p in vocabulary or []}
    return [f"{o['id']} has {rows} rows, its description {said[o['id']]}: plan as many as it says"
            for o in anchors.get('objects', []) if said.get(o.get('id')) and (rows := tiers(o)[0])
            and rows != said[o['id']]]


_LANDING_M = 1.0  # behind the last row
_STAGE = re.compile(r'\b(?:stage|platform|podium|dais)\b')
_DEEP = re.compile(r'\b(\d+(?:\.\d+)?) ?m deep\b')


def row_fit_issues(vocabulary: list[dict], room_m) -> list[str]:
    """Rows, the landing behind them and the stage before them longer than the room (RAKED_SEATING): twelve rows and an
    8 m stage in 18 m were planned as eight rows under a door hung for twelve."""
    if not room_m or not (rows := max(map(_rows_said, vocabulary), default=0)):
        return []
    stage = max((float(m[1]) for p in vocabulary if p.get('kind') == 'object'
                 and _STAGE.search((p.get('id') or '').replace('-', ' '))
                 and (m := _DEEP.search(p.get('description') or ''))), default=0.0)
    need = rows * RING_TREAD_M + _LANDING_M + stage
    return [f"{rows} rows of seats ({RING_TREAD_M:g} m each), the landing behind them and a {stage:g} m deep stage take "
            f"{need:.0f} m of a {room_m[1]:g} m long room: give it fewer rows, a shallower stage or its real length"
            ] if need > room_m[1] else []


def _wire_issues(anchors: dict) -> list[str]:
    """A high wire planned diagonally: its box spans both ways, the sketch draws it down the middle, away from its
    towers, and the people walked along it stand in mid-air (Sevens.07: towers at opposite corners of the sand)."""
    w, d = anchors['room_m'][:2]
    room_h = _num(anchors.get('room_height_m'))
    low = [f"{o['id']} hangs {_num(o.get('z')) * room_h:.1f} m up: a high wire runs between its towers' tops; set its z "
           f"to that height as a share of room_height_m" for o in anchors.get('objects', [])
           if is_aerial(o) and room_h and _num(o.get('z')) * room_h < WIRE_LOW_M]
    return low + [f"{o['id']} runs corner to corner ({fw:.0f} x {fd:.0f} m): a wire runs straight along x or y; put the "
            f"towers at its two ends on one line (the same x, or the same y) and give it width_x or depth_y 0"
            for o in anchors.get('objects', []) if is_aerial(o)
            and min(fw := _num(o.get('width_x')) * w, fd := _num(o.get('depth_y')) * d) > WIRE_WIDE_M]


def stand_checks(anchors: dict, vocabulary: list[dict] | None) -> list[str]:
    """The checks of rows of seats an outdoor plan gets too: rows planned, none steeper than a step, nothing in them."""
    w, d = anchors['room_m'][:2]
    seated = ringed(seats_in_rows(anchors))
    return (_solid_stands(anchors, vocabulary) + _fewer_rows(anchors, vocabulary) + _steep_rows(anchors) + _shallow_rows(anchors) + _wire_issues(anchors)
            + _stand_issues(build_sketch_spec(anchors, [], {}), seated, w, d))


WIRE_LOW_M = 2.0  # a high wire this low has been planned on the ground
