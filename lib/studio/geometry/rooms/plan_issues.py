"""Checks of a floor plan: overlaps, aisles, reach, fronts, service counters, cabins."""
import math
import re

from lib.studio.geometry.rooms.floor_walk import BODY_M, _footprint, _inside_point, _obstacles, _on_wall, _reachable
from lib.studio.geometry.rooms.plan_shapes import (
    _angle_gap, _clearance, _corners, _in_swing, _inside, _leaves, _near, _nests, _num, _overlap, _parted,
)
from lib.studio.geometry.rooms.plan_wording import _stated_facing, _stated_head
from lib.studio.geometry.rooms.raked_floor import AISLE_STEP_M, ring_share, ringed, seats_in_rows, tier_of
from lib.studio.geometry.rooms.furnishing_rules import (
    CABIN_FACE_M, CABIN_INSIDE_M, FRONT_CLEAR_M, LOW_M, STAFF_AISLE_M, WAIST_M, WIDE_M, built_round, cabin_at,
    hall_scale, scale_issues,
)
from lib.studio.geometry.rooms.room_geometry import raked_up
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.flights import underfoot_m, up_a_level
from lib.studio.geometry.rooms.room_models import (
    PARTITION, WALL_TOL_M, ZERO_FOOTPRINT, classify_object, is_cabin, is_ring, is_spot, tiers,
)
from lib.studio.geometry.rooms.stand_issues import (
    _fewer_rows, _level_issues, _shallow_rows, _slab_stands, _stand_issues, _steep_rows, _wire_issues,
)

OVERLAP_M = 0.05      # interpenetration both ways beyond this is a clash
AISLE_M = 0.6  # floor a person stands in: behind a counter, beside a table
UNSIZED = ('patch', 'panel', 'artwork')  # surfaces and wall decor take their size from the room
BEDSIDE_GAP_M = 0.3  # a bedside table stands this close to its bed at most, beside the head half
_BEDSIDE = re.compile(r'\b(?:bedside|night ?stand|night ?table)\b')
SEAT_REACH_M = 0.5  # a seated person works at a desk or console no farther than this past the seat's front edge
SEAT_FACES_M = 2.0  # a desk or console farther ahead than this is across the room, not the one the seat serves
SEATS = frozenset({'chair', 'sofa', 'bed'})
WORKTOPS = frozenset({'table', 'counter'})
STAFF_END_M = 0.3  # a corner shelf or wall piece this far along from a counter's end leaves its staff aisle open
SERVICE_ISLAND_M = 1.2  # a counter this far from every wall on its staff side is an island
SEATED_SCREEN_M, SCREEN_DIP_M = 0.9, 0.1  # a screen lower than this is watched from a seat, over what stands before it


def placeable(vocabulary: list[dict] | None) -> list[dict]:
    """Named positions a plan must place; a room-wide entry (size, light, the room itself) has no spot."""
    return [p for p in vocabulary or [] if p.get('kind') != 'room-wide']


FACING_TOL_DEG = 45  # facing_degrees_y this far from the facing the notes state contradicts them


def _out_of_reach(anchors: dict, w: float, d: float) -> list[str]:
    """Chairs facing a desk or console too far ahead to work at from the seat (Lincor: operator chairs 0.8 m from the
    console their pilots press buttons on)."""
    def box(o: dict) -> tuple[float, float, float, float]:
        return _num(o.get('x')) * w, _num(o.get('y')) * d, _num(o.get('width_x')) * w / 2, _num(o.get('depth_y')) * d / 2

    objects = anchors.get('objects', [])
    surfaces = [o for o in objects if classify_object(o) == 'table']
    issues = []
    for seat in objects:
        deg = seat.get('facing_degrees_y')
        if classify_object(seat) != 'chair' or not isinstance(deg, (int, float)) or deg < 0:
            continue
        fx, fy = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
        sx, sy, shw, shd = box(seat)
        gaps = []
        for o in surfaces:
            tx, ty, thw, thd = box(o)
            along, across = (tx - sx) * fx + (ty - sy) * fy, abs((tx - sx) * fy - (ty - sy) * fx)
            if along > 0 and across < abs(fy) * (thw + shw) + abs(fx) * (thd + shd):
                gaps.append((along - abs(fx) * (shw + thw) - abs(fy) * (shd + thd), o['id']))
        gap, surface = min(gaps, default=(0.0, ''))
        if SEAT_REACH_M < gap <= SEAT_FACES_M:
            issues.append(f"{seat['id']} faces {surface} with {gap:.2f} m of floor between them: from the seat nobody "
                          f"reaches it; bring its front edge within {SEAT_REACH_M:g} m or turn it away")
    return issues


_MIDDLE = 0.25  # the middle of a room: past this share of its width and depth from the walls
_OFF_WALL_M = 0.4  # nearer a wall than this it stands against it
_MAY_STAND = SEATS | WORKTOPS | {'bench', 'column', 'staircase', 'platform', 'fence', 'railing', PARTITION}


def _center_issues(anchors: dict, spec: dict, vocabulary: list[dict] | None) -> list[str]:
    """Something taller than WAIST_M and wider than WIDE_M in the middle of the room, off its walls: every view and
    walk goes round it (furnishing_rules.OPEN_CENTER). A hall of its own kind (an arena, a cinema) is not a room."""
    w, d, _ = spec['room_m']
    said = {v.get('id'): v.get('description') or '' for v in vocabulary or []}
    room = ' '.join(v.get('description') or '' for v in vocabulary or [] if v.get('kind') == 'room-wide')
    cabins = {o.get('id') for o in anchors.get('objects', []) if is_cabin(o)}
    if hall_scale(room):
        return []
    room = ' '.join([room, *(v['name'].replace('-', ' ') for v in spec['views'])])  # 'Corner-Drugstore-View-…'
    issues = []
    for o in _obstacles(spec):
        (x0, y0, x1, y1), top = _footprint(o), o['center_m'][2] + o['size_m'][2] / 2
        if (o['category'] in _MAY_STAND or o['id'] in cabins or top <= WAIST_M or max(x1 - x0, y1 - y0) <= WIDE_M
                or min(x0, y0, w - x1, d - y1) < _OFF_WALL_M
                or min(x1, w * (1 - _MIDDLE)) <= max(x0, w * _MIDDLE) or min(y1, d * (1 - _MIDDLE)) <= max(y0, d * _MIDDLE)
                or built_round(o['category'], said.get(o['id'], ''), room)):
            continue
        issues.append(f"{o['id']}, {top:.1f} m high and {max(x1 - x0, y1 - y0):.1f} m wide, stands in the middle of the "
                      f"room and hides it from every view: put its back against a wall; in the middle nothing wider "
                      f"than {WIDE_M:g} m is taller than {WAIST_M:g} m")
    return issues


def _bedside_issues(anchors: dict, spec: dict) -> list[str]:
    """A bedside table off its bed (Learning: 1.5 m away by the door, so the father crossed the room to the lamp): it
    stands against the bed, beside the half its headboard is at (the bed as drawn: its foot along its facing)."""
    beds = [o for o in spec['objects'] if o['category'] == 'bed']
    drawn = {o['id']: o for o in spec['objects']}
    issues = []
    for a in anchors.get('objects', []):
        if not beds or a.get('id') not in drawn or not _BEDSIDE.search(
                f"{a.get('id') or ''} {a.get('label') or ''}".lower().replace('-', ' ')):
            continue
        t = drawn[a['id']]
        tx0, ty0, tx1, ty1 = _footprint(t)

        def gap(bed: dict) -> float:
            bx0, by0, bx1, by1 = _footprint(bed)
            return math.hypot(max(0.0, bx0 - tx1, tx0 - bx1), max(0.0, by0 - ty1, ty0 - by1))

        bed = min(beds, key=gap)
        (bx, by, _), (tx, ty, _) = bed['center_m'], t['center_m']
        rad = math.radians(bed.get('yaw_degrees') or 0)
        foot = (tx - bx) * math.sin(rad) - (ty - by) * math.cos(rad)  # along the bed toward its foot
        if (g := gap(bed)) > BEDSIDE_GAP_M or foot > 0:
            where = f'{g:.1f} m from {bed["id"]}' if g > BEDSIDE_GAP_M else f'beside the foot of {bed["id"]}'
            issues.append(f"{a['id']} stands {where}: a bedside table stands against the bed, beside its headboard "
                          f"(within {BEDSIDE_GAP_M:g} m)")
    return issues


def _front_strip(o: dict, w: float, d: float, reach: float) -> list[tuple[float, float]] | None:
    """The floor `reach` deep before the face of an object against a wall: the side away from that wall, whatever
    its facing says (a credenza along the right wall 'facing the left wall' carried facing 0); in a corner, the wall
    behind its facing. None off every wall: no side is its front."""
    x0, y0, x1, y1 = _footprint(o)
    a = math.radians(o.get('yaw_degrees') or 0)
    walls = [((1, 0), x0), ((-1, 0), w - x1), ((0, 1), y0), ((0, -1), d - y1)]  # into the room, gap to the wall
    against = [n for n, gap in walls if gap < WALL_TOL_M]
    if len(against) > 1:
        against = sorted(against, key=lambda n: -(n[0] * math.sin(a) - n[1] * math.cos(a)))[:1]
    if len(against) != 1:
        return None
    (nx, ny), = against
    lo, hi = ((x1, x1 + reach) if nx > 0 else (x0 - reach, x0)) if nx else ((y1, y1 + reach) if ny > 0 else (y0 - reach, y0))
    box = (lo, y0, hi, y1) if nx else (x0, lo, x1, hi)
    return [(box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])]


def _front_issues(spec: dict, vocabulary: list[dict] | None) -> list[str]:
    """Something standing within FRONT_CLEAR_M before a screen, cabinet or shelf against a wall, taller than LOW_M:
    it hides the screen or bars the doors. It counts only above the face's lower edge (a bench under a luggage rack, a
    sink under a wall cabinet is reached over), and for a screen low on furniture above that edge less SCREEN_DIP_M (a
    lamp on a side table hides it); before a cabinet or shelf a table or counter is where it is worked at. Seats use it, its support or load is part of it, and an object
    whose vocabulary puts it in front of that one is the story's."""
    w, d, _ = spec['room_m']
    said = {v.get('id'): (v.get('description') or '').lower() for v in vocabulary or []}
    issues = []
    for f in spec['objects']:
        reach = FRONT_CLEAR_M.get(f['category'])
        if reach is None or not (strip := _front_strip(f, w, d, reach)):
            continue
        screen = f['category'] == 'monitor'
        bottom = f['center_m'][2] - f['size_m'][2] / 2
        limit = max(LOW_M, bottom - SCREEN_DIP_M * (screen and bottom < SEATED_SCREEN_M))  # under a wall shelf: reached over
        fx0, fy0, fx1, fy1 = _footprint(f)
        for o in _obstacles(spec):
            ox0, oy0, ox1, oy1 = _footprint(o)
            if (o is f or o['category'] in SEATS or not screen and o['category'] in WORKTOPS
                    or o['center_m'][2] + o['size_m'][2] / 2 <= limit
                    or ox0 <= f['center_m'][0] <= ox1 and oy0 <= f['center_m'][1] <= oy1
                    or fx0 <= o['center_m'][0] <= fx1 and fy0 <= o['center_m'][1] <= fy1
                    or re.search(rf"\bin front of\b[^.]*\b{re.escape(f['id'])}\b", said.get(o['id'], ''))):
                continue
            if _overlap(strip, _corners(o)) > OVERLAP_M:
                what = 'screen, to be watched' if screen else f"{f['category']}, to be opened"
                issues.append(f"{o['id']} stands in front of {f['id']}, blocking that {what}: keep {reach:g} m "
                              f"before it free of anything taller than {limit:.2f} m; move {o['id']} beside it")
    return issues


_SERVED = re.compile(r'\b(?:bar|pub|tavern|saloon|checkout|till|cash(?:ier)?|register|reception|front desk|ticket|kiosk|'
                     r'shop|store|grocery|market|deli|bakery|pharmacy|caf[eé]|coffee|serv(?:ice|ing)|sales|newsstand)\b')
_SERVED_DESK = re.compile(r'\b(?:reception|front desk|checkout|cash desk|ticket)\b')  # a desk served across
_WORKTOP = re.compile(r'\b(?:kitchen|galley|worktop|vanity|sink|bathroom|lab\w*|workbench|wet bar)\b')


def _service_issues(anchors: dict, spec: dict, vocabulary: list[dict] | None) -> list[str]:
    """A counter served across (SERVICE_COUNTER) with under STAFF_AISLE_M of floor between its long side nearer a wall
    and that wall or what stands before it: the barman or cashier has nowhere to stand. Seats and what sits on the
    counter are no obstacle; corner pieces within STAFF_END_M of its ends leave the aisle open. A counter with a zone
    behind it is left to that zone's aisle check."""
    w, d, _ = spec['room_m']
    said = {v.get('id'): (v.get('description') or '') for v in vocabulary or []}
    label = {o.get('id'): o.get('label') or '' for o in anchors.get('objects', [])}
    issues = []
    for c in spec['objects']:
        text = f"{c['id']} {label.get(c['id'], '')} {said.get(c['id'], '')}".lower().replace('-', ' ')
        if not (c['category'] == 'counter' and _SERVED.search(text) or c['category'] == 'table' and _SERVED_DESK.search(text)) \
                or _WORKTOP.search(text):
            continue
        x0, y0, x1, y1 = _footprint(c)
        along_x = x1 - x0 >= y1 - y0  # its long sides face the entrance and far walls
        lo, hi = (x0, x1) if along_x else (y0, y1)
        lo, hi = lo + STAFF_END_M, hi - STAFF_END_M
        sides = [(y0, -1), (d - y1, 1)] if along_x else [(x0, -1), (w - x1, 1)]
        gap, sign = min(sides)  # the staff side: the long side nearer a wall
        if gap > 2 * SERVICE_ISLAND_M:
            continue  # an island, served from wherever
        edge = (y0 if sign < 0 else y1) if along_x else (x0 if sign < 0 else x1)
        spots = [(_num(z.get('x')) * w, _num(z.get('y')) * d) for z in anchors.get('zones', [])]
        if any(lo <= (zx if along_x else zy) <= hi and 0 < ((zy if along_x else zx) - edge) * sign < 2 * SERVICE_ISLAND_M
               for zx, zy in spots):
            continue  # its staff spot is a zone: the zone's own aisle check measures it
        for o in _obstacles(spec):
            ox0, oy0, ox1, oy1 = _footprint(o)
            olo, ohi, near, far = (ox0, ox1, oy0, oy1) if along_x else (oy0, oy1, ox0, ox1)
            if o is c or o['category'] in SEATS or min(ohi, hi) - max(olo, lo) <= OVERLAP_M:
                continue
            if sign > 0 and near >= edge - OVERLAP_M:
                gap = min(gap, near - edge)
            elif sign < 0 and far <= edge + OVERLAP_M:
                gap = min(gap, edge - far)
        if gap < STAFF_AISLE_M:
            issues.append(f"{c['id']} leaves {max(gap, 0.0):.2f} m behind it for the barman or cashier, who needs "
                          f"{STAFF_AISLE_M:g} m: pull it out from the wall and add a zone behind it")
    return issues


def _aisle_seats(anchors: dict) -> list[str]:
    """A single seat beside a raked block (in its aisle) rather than in it: its sitter is drawn in the aisle."""
    room_m = anchors.get('room_m') or (1, 1)
    blocks = [o for o in anchors.get('objects', []) if tiers(o)[0]]
    issues = []
    for o in anchors.get('objects', []):
        if classify_object(o) != 'chair' or tiers(o)[0]:
            continue
        x, y = float(o.get('x', 0.5)) * room_m[0], float(o.get('y', 0.5)) * room_m[1]
        if any(tier_of(b, x, y, room_m) is not None for b in blocks):
            continue
        if beside := next((b for b in blocks if tier_of(b, x, y, room_m, AISLE_STEP_M) is not None), None):
            issues.append(f"{o.get('id')} stands in the aisle beside {beside.get('id')}: move it inside the block, "
                          "onto its row")
    return issues


_CABIN_STEM = re.compile(r'\b(booth|box|cabin|cubicle|stall|kiosk|confessional|car)(?:e?s)?\b')  # its noun


def _cabin_issues(anchors: dict, spec: dict, w: float, d: float) -> list[str]:
    """A cabin (CABIN) without drawn walls, too shallow to stand in, or with its own zone or door off it: the man
    stood outside the booth he phoned from, and the close shot filmed him through its back panel (Shekley)."""
    issues = []
    drawn = {o['id']: o for o in spec['objects']}
    for cabin in (o for o in anchors.get('objects', []) if is_cabin(o) and o.get('id') in drawn):
        oid = cabin['id']
        x0, y0, x1, y1 = _footprint(drawn[oid])
        if not (cabin.get('custom_shape') or {}).get('operations'):
            issues.append(f"{oid} is a cabin: draw its walls, roof and door with custom_shape operations")
        if min(x1 - x0, y1 - y0) < CABIN_INSIDE_M:
            issues.append(f"{oid} is {min(x1 - x0, y1 - y0):.2f} m deep: a person stands in at least "
                          f"{CABIN_INSIDE_M:g} m each way")
        if not (stem := _CABIN_STEM.search(oid.replace('-', ' '))):
            continue
        for item in [*anchors.get('objects', []), *anchors.get('zones', [])]:
            iid = item.get('id') or ''
            if iid == oid or not {stem[1], f'{stem[1]}s', f'{stem[1]}es'} & set(iid.split('-')):
                continue
            x, y = _num(item.get('x')) * w, _num(item.get('y')) * d
            if not (x0 - CABIN_FACE_M <= x <= x1 + CABIN_FACE_M and y0 - CABIN_FACE_M <= y <= y1 + CABIN_FACE_M):
                issues.append(f"{iid} stands at x={x:.2f} m, y={y:.2f} m, off {oid} (x {x0:.2f}–{x1:.2f} m, "
                              f"y {y0:.2f}–{y1:.2f} m): put it inside the cabin or on its front face")
    return issues


def validate_plan(anchors: dict, spec: dict, vocabulary: list[dict] | None = None) -> list[str]:
    """Plain-language problems a renderer cannot fix: clashes, blocked spots, openings off walls, missing ids."""
    w, d, _ = spec['room_m']
    seated = ringed(seats_in_rows(anchors))  # as the sketch reads them: blocks in rows are seats, rings open
    rings = [o for o in seated.get('objects', []) if is_ring(o)]
    issues = []
    ids = {o.get('id') for o in anchors.get('objects', [])} | {z.get('id') for z in anchors.get('zones', [])}
    missing = [p['id'] for p in placeable(vocabulary) if p.get('id') and p['id'] not in ids]
    if missing:
        issues.append(f"named positions missing from objects and zones: {', '.join(missing)}")

    spots = [o.get('id') for o in anchors.get('objects', []) if is_spot(o)]
    if spots:
        issues.append(f"standing spots listed as objects, move them to zones: {', '.join(spots)}")

    if room := ' '.join(p.get('description') or '' for p in vocabulary or [] if p.get('kind') == 'room-wide'):
        issues += scale_issues(room, (w, d), resolve_room_height_m(anchors)[0])
    category = {o['id']: o['category'] for o in spec['objects']}
    issues += _aisle_seats(anchors)
    issues += _slab_stands(anchors)
    issues += _stand_issues(spec, seated, w, d)
    issues += _fewer_rows(anchors, vocabulary) + _steep_rows(anchors) + _shallow_rows(anchors) + _wire_issues(anchors)

    def sizeless(o: dict) -> bool:
        w_, d_, h_ = _num(o.get('width_x')), _num(o.get('depth_y')), _num(o.get('height_m'))
        if category[o['id']] in ('door', 'window'):
            return max(w_, d_) <= 0
        return min(w_, d_, h_) <= 0 or max(w_, d_) < ZERO_FOOTPRINT  # the sketch would draw it at a default size

    unsized = [o.get('id') for o in anchors.get('objects', [])
               if category.get(o.get('id')) not in (None, *UNSIZED) and sizeless(o)]
    if unsized:
        issues.append(f"no real size (width_x, depth_y, height_m): {', '.join(unsized)}")
    for o in spec['objects']:  # as drawn: a near-square prop is turned to its facing
        if o['category'] in ('door', 'window'):  # openings straddle their wall; checked below
            continue
        x0, y0, x1, y1 = _footprint(o)
        if x0 < -OVERLAP_M or y0 < -OVERLAP_M or x1 > w + OVERLAP_M or y1 > d + OVERLAP_M:
            issues.append(f"{o['id']} extends outside the {w:g} x {d:g} m room "
                          f"(x {x0:.2f}–{x1:.2f} m, y {y0:.2f}–{y1:.2f} m)")

    openings = [o for o in spec['objects'] if o['category'] in ('door', 'window')]
    in_partitions = {o['doorway'] for o in spec['objects'] if o['category'] == PARTITION}
    for o in openings:
        if o['id'] in in_partitions or cabin_at(*o['center_m'][:2], anchors, (w, d)):  # in a wall the sketch builds
            continue
        wall, gap = _on_wall(*o['center_m'][:2], w, d)
        if gap > WALL_TOL_M:
            issues.append(f"{o['id']} ({o['category']}) stands {gap:.2f} m from the nearest wall ({wall}); "
                          "openings belong in a wall")
        u, length = (o['center_m'][0], w) if wall in ('entrance', 'far') else (o['center_m'][1], d)
        half = max(o['size_m'][:2]) / 2
        if u - half < -OVERLAP_M or u + half > length + OVERLAP_M:
            issues.append(f"{o['id']} ({o['category']}) runs past the corner of the {wall} wall "
                          f"({u - half:.2f}–{u + half:.2f} m along a {length:g} m wall)")

    for o in anchors.get('objects', []):
        notes, deg = o.get('notes') or '', o.get('facing_degrees_y')
        bed = classify_object(o) == 'bed'
        said = (bed and _stated_head(notes)) or _stated_facing(notes)
        if said and isinstance(deg, (int, float)) and deg >= 0 and _angle_gap(deg, said[1]) > FACING_TOL_DEG:
            issues.append(f"{o.get('id')} has facing_degrees_y={deg:g} but its notes say "
                          f"{said[0] if bed and said[0].startswith('its head') else f'it faces {said[0]}'} "
                          f"(facing {said[1]:g}); make them agree (0 = toward the entrance, 180 = toward the far wall"
                          f"{'; a bed faces its foot' if bed else ''})")

    issues += _out_of_reach(anchors, w, d)
    issues += _bedside_issues(anchors, spec)
    issues += _front_issues(spec, vocabulary)
    issues += _center_issues(anchors, spec, vocabulary)
    issues += _service_issues(anchors, spec, vocabulary)
    issues += _cabin_issues(anchors, spec, w, d)

    obstacles = _parted(_obstacles(spec))

    def held(a: dict, b: dict) -> bool:  # a seat in a block in rows, or anything on a ring's arena floor
        return any(r.get('tiers') and o['category'] in ('chair', 'bench', 'sofa') or any(
            ring['id'] == r['id'] and ring_share(ring, *o['center_m'][:2], (w, d)) is None for ring in rings)
            for r, o in ((a, b), (b, a)))

    clashed = set()  # a fence's parts: one clash a pair
    for i, a in enumerate(obstacles):
        for b in obstacles[i + 1:]:
            if a['id'] == b['id'] or (a['id'], b['id']) in clashed or _nests(a, b) or held(a, b):
                continue
            ax0, ay0, ax1, ay1 = _footprint(a)
            bx0, by0, bx1, by1 = _footprint(b)
            ox, oy = min(ax1, bx1) - max(ax0, bx0), min(ay1, by1) - max(ay0, by0)
            if ox > OVERLAP_M and oy > OVERLAP_M:
                clashed.add((a['id'], b['id']))
                issues.append(f"{a['id']} and {b['id']} occupy the same floor: {ox:.2f} x {oy:.2f} m around "
                              f"x={(max(ax0, bx0) + ox / 2):.2f} m, y={(max(ay0, by0) + oy / 2):.2f} m")

    for door in openings:
        for hinge, free, inward, width, out in _leaves(door, unknown=''):  # only a stated mechanism is checked
            for o in obstacles if not out else ():
                if _in_swing(_footprint(o), hinge, free, inward, width):
                    issues.append(f"{o['id']} stands in the swing of {door['id']} ({width:.2f} m leaf opening inward)")

    issues += _level_issues(raked_up(seated), w, d)  # doors on the rake, as the sketch hangs them
    entrances = [o for o in openings if o['category'] == 'door' and _on_wall(*o['center_m'][:2], w, d)[0] == 'entrance']
    if not entrances:
        issues.append("no door on the entrance wall (y=0): the camera of View-From-Entrance stands in it")
        return issues
    entrance = entrances[0]
    entered = {o.get('id') for o in anchors.get('objects', []) if is_cabin(o)} | {o['id'] for o in rings}
    obstacles = [o for o in obstacles if o['id'] not in entered]  # stood in (CABIN), walked down (a ring's gangways)
    cells = _reachable(obstacles, w, d, _inside_point(*entrance['center_m'][:2], w, d))
    if not cells:
        issues.append(f"the floor inside {entrance['id']} is blocked")
        return issues
    zones = [(z.get('id'), x, y) for z in anchors.get('zones', [])  # a spot on stairs or a landing is reached up them
             if not underfoot_m(x := _num(z.get('x')) * w, y := _num(z.get('y')) * d, anchors, (w, d),
                                upper=up_a_level(z))]
    if on_furniture := [t + inside for t, x, y in zones if (inside := _inside(obstacles, x, y))]:
        issues.append(f"zones stand on furniture, move each to the free floor beside it: {', '.join(on_furniture)}")
    zones = [z for z in zones if not _inside(obstacles, *z[1:])]
    targets = zones + [(o['id'], *_inside_point(*o['center_m'][:2], w, d)) for o in openings
                       if o['category'] == 'door' and o is not entrance]
    blocked = [t + _inside(obstacles, x, y) for t, x, y in targets if not _near(cells, x, y)]
    for t, x, y in zones:
        gap, a, b = _clearance(obstacles, w, d, x, y)
        if gap < AISLE_M:
            issues.append(f"{t} stands inside {a}: move it to the free floor beside it" if a == b else
                          f"{t} has {gap:.2f} m of floor between {a} and {b}; a person needs {AISLE_M:g} m")
    if blocked:
        issues.append(f"no walkable path ({2 * BODY_M:.1f} m wide) from {entrance['id']} to: {', '.join(blocked)}")
    return issues
