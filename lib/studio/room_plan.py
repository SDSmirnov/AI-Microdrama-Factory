"""Floor plan first: anchors written from the description before any image exists, checked in code.

The plan becomes the View-From-Entrance anchors; its sketch then guides the VFE render and QA,
so the image follows the layout instead of the layout being read back from the image.
"""
import json
import logging
import math
import re
import textwrap
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from PIL import Image, ImageDraw, ImageFont

from lib.core.utils import atomic_write, safe_name
from lib.studio.render3d.shapes import HEADROOM_M, custom_parts
from lib.core.prompts import HALL_SCALE, RAKED_SEATING, ROW_RISE_MAX_M
from lib.studio.room_geometry import (AISLE_STEP_M, CABIN, CABIN_FACE_M, CABIN_INSIDE_M, cabin_at, FRONT_CLEAR_M, FUNCTIONAL_LAYOUT, LEVEL_M, LEVEL_OPENING, LOW_M, SERVICE_COUNTER, STAFF_AISLE_M, STEP_REACH_M, door_sill_m, flight_facing, reaches, resolve_room_height_m, scale_issues,
                                     landmark_issues,
                                     raked_floor_m, ring_share, ringed, seats_in_rows, tier_of, underfoot_m, up_a_level)
from lib.studio.room_models import (CATEGORY_HEX, DEFAULT_HEIGHT_M, FLOOR_STANDING, PARTITION, WALL_TOL_M, ZERO_FOOTPRINT, classify_object,
                                   is_aerial, is_cabin, is_ring, is_sloped, is_spot, tiers, walkable_floor_m)

logger = logging.getLogger(__name__)

VFE = 'View-From-Entrance'
OUTDOOR_PRIMARY = 'View-Primary'
BODY_M = 0.2          # half a person's width: aisles narrower than 0.4 m are walls
OVERLAP_M = 0.05      # interpenetration both ways beyond this is a clash
AISLE_M = 0.6  # floor a person stands in: behind a counter, beside a table
REACH_M = 0.4         # a spot counts as reached from a free cell this close
CELL_M = 0.1
UNSIZED = ('patch', 'panel', 'artwork')  # surfaces and wall decor take their size from the room
NOT_OBSTACLES = {'door', 'window', 'patch', 'panel', 'artwork', 'rake'}  # a rake is floor, walked up its aisles
BEDSIDE_GAP_M = 0.3  # a bedside table stands this close to its bed at most, beside the head half
_BEDSIDE = re.compile(r'\b(?:bedside|night ?stand|night ?table)\b')
SEAT_REACH_M = 0.5  # a seated person works at a desk or console no farther than this past the seat's front edge
SEAT_FACES_M = 2.0  # a desk or console farther ahead than this is across the room, not the one the seat serves
TUCK_M = 0.35  # how far a stool slides under a bar top's overhang; deeper, it stands inside the counter
SEATS = frozenset({'chair', 'sofa', 'bed'})
WORKTOPS = frozenset({'table', 'counter'})
STAFF_END_M = 0.3  # a corner shelf or wall piece this far along from a counter's end leaves its staff aisle open
SERVICE_ISLAND_M = 1.2  # a counter this far from every wall on its staff side is an island
SEATED_SCREEN_M, SCREEN_DIP_M = 0.9, 0.1  # a screen lower than this is watched from a seat, over what stands before it

PLAN_RULES = (
    "\nPLAN MODE — no image of this room exists yet: this layout is the source of truth every view is rendered "
    "from.\n"
    "- Take every size and distance in metres literally: x = metres from the image-left wall / room width, "
    "y = metres from the entrance wall / room depth. Use the stated ROOM SIZE for room_m and room_height_m.\n"
    "- Every NAMED POSITION below appears exactly once with its id verbatim: furniture, fixtures and openings as "
    "objects, standing spots and open floor as zones.\n"
    "- Every piece of furniture gets its real footprint (width_x, depth_y) and height_m; no zero footprints.\n"
    "- Every door gets hinge_side, opens (its mechanism; none for an open doorway) and leaf_state, as described.\n"
    "- Doors and windows sit on a wall (x or y at 0 or 1). Keep the swing of every inward door free of furniture. Keep a walkable path at least 0.6 m wide from the "
    "entrance door to every zone and every other door.\n"
    f"- A chair facing a desk, console or terminal it is worked at stands with its front edge within {SEAT_REACH_M:g} m "
    "of it: people press its buttons from the seat.\n"
    "- If the description puts two objects in the same floor space, or one where it blocks another as below, shorten "
    "or shift the less important one (a side table or lamp to an open corner or a flank) and say so in its notes.\n"
    f"- {FUNCTIONAL_LAYOUT} facing_degrees_y agrees with what the description says each object faces.\n"
    f"- {SERVICE_COUNTER}\n"
    f"- {CABIN}\n"
    "- An entrance above the floor (the head of a stair shaft, a gallery door): set its z so its sill stands at that "
    "height, and let a flight or landing reach the sill. A flight's facing_degrees_y points to its foot, so a flight "
    "running down from the entrance faces away from it (180 when it runs toward the far wall). Spots on the steps "
    "stand inside the flight's footprint.\n"
    "- Seats in rows (a lecture theatre, cinema, church, stand) are one object per seating block, with tiers (its "
    "rows) and tier_rise_m (each row's rise over the one in front; 0 for flat rows), facing what its seats watch; "
    "row 1 is the front; its height_m is one seat (about 0.9 m). The rows' steps, the stepped aisles and the "
    "landing behind the top row are drawn from it: plan no platform, pedestal or flight for them. A seat the "
    "description names stands inside its block, on its row, never in an aisle. "
    f"{RAKED_SEATING} room_height_m counts it; the entrance door's sill stands at the top row's floor.\n"    f"- {HALL_SCALE}\n"
    "- A bed's, gurney's or stretcher's facing_degrees_y points to its foot; its head end is opposite (head end "
    "toward the far wall: 0; headboard against the image-right wall: 270).\n"
    f"- {LEVEL_OPENING} A flight up to another level runs to the ceiling under that opening; no landing, spot or "
    f"object stands above {HEADROOM_M:g} m. A spot on a half landing or a stage stands on a landing object under it, "
    "its height_m the floor height there, and stairs reach it.\n"
)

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


def _num(v) -> float:
    return float(v) if isinstance(v, (int, float)) else 0.0


def _footprint(o: dict) -> tuple[float, float, float, float]:
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    a = math.radians(o.get('yaw_degrees') or 0)
    hx = (abs(sx * math.cos(a)) + abs(sy * math.sin(a))) / 2
    hy = (abs(sx * math.sin(a)) + abs(sy * math.cos(a))) / 2
    return cx - hx, cy - hy, cx + hx, cy + hy


TURN = {'ajar': 30.0, 'open': 90.0, 'folded': 172.0}


def _leaves(o: dict, unknown: str = 'inward') -> list[tuple[tuple, tuple, tuple, float, bool]]:
    """Hinged leaves of a door: (hinge point, toward free end, into the room, width, swings outward)."""
    opens = o.get('opens') or unknown
    if opens not in ('inward', 'outward', 'double-inward', 'double-outward', 'bifold'):
        return []
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    n = tuple(o.get('inward') or ((0, 1) if sx >= sy else (1, 0)))
    u = (1.0, 0.0) if n[1] else (0.0, 1.0)
    run = sx if n[1] else sy
    hs = o.get('hinge_sign') or -1
    out = opens.endswith('outward')
    if opens.startswith('double'):
        return [((cx + e * run / 2 * u[0], cy + e * run / 2 * u[1]), (-e * u[0], -e * u[1]), n, run / 2, out)
                for e in (-1, 1)]
    return [((cx + hs * run / 2 * u[0], cy + hs * run / 2 * u[1]), (-hs * u[0], -hs * u[1]), n,
             run / (2 if opens == 'bifold' else 1), out)]


def _in_swing(box, hinge, free, inward, radius) -> bool:
    x0, y0, x1, y1 = box
    steps = [i / 10 for i in range(11)]
    for fx in steps:
        for fy in steps:
            dx, dy = x0 + (x1 - x0) * fx - hinge[0], y0 + (y1 - y0) * fy - hinge[1]
            if dx * free[0] + dy * free[1] > 0.02 and dx * inward[0] + dy * inward[1] > 0.02 \
                    and math.hypot(dx, dy) < radius - 0.02:
                return True
    return False


def _nests(a: dict, b: dict) -> bool:
    """Chairs tuck under a table on any side; under a counter only across its long side, at most TUCK_M deep
    (a chair group overlapping a counter 0.63 m deep is a clash, not a stool at the bar)."""
    pair = {a['category']: a, b['category']: b}
    if pair.keys() == {'chair', 'table'}:
        return True
    if pair.keys() != {'chair', 'counter'}:
        return False
    (cx0, cy0, cx1, cy1), (sx0, sy0, sx1, sy1) = _footprint(pair['counter']), _footprint(pair['chair'])
    across = min(cx1, sx1) - max(cx0, sx0) if cy1 - cy0 >= cx1 - cx0 else min(cy1, sy1) - max(cy0, sy0)
    return across <= TUCK_M


def _obstacles(spec: dict) -> list[dict]:
    """What stands in people's way on the floor: not openings, flat patches, overhead things or a deck on posts."""
    return [o for o in spec['objects'] if o['category'] not in NOT_OBSTACLES
            and o['size_m'][2] >= 0.3 and o['center_m'][2] - o['size_m'][2] / 2 < 1.0
            and not (o['category'] == 'platform' and o['size_m'][2] > HEADROOM_M)]


def _parted(obstacles: list[dict]) -> list[dict]:
    """Fences drawn by a custom_shape as their parts (shapes.custom_parts) that stand in the way, as _obstacles does:
    a fence round an arena is its walls, and the sand inside it is free floor."""
    out = []
    for o in obstacles:
        if o['category'] != 'fence' or not (parts := custom_parts(o)):
            out.append(o)
            continue
        a = math.radians(o.get('yaw_degrees') or 0)
        (cx, cy, cz), turned = o['center_m'], round(abs(math.sin(a)))  # boxes stay on the room's axes
        out += [{**o, 'center_m': [cx + lx * math.cos(a) - ly * math.sin(a), cy + lx * math.sin(a) + ly * math.cos(a),
                                   cz + lz],
                 'size_m': [sy, sx, sz] if turned else [sx, sy, sz], 'yaw_degrees': 0.0}
                for _, (lx, ly, lz), (sx, sy, sz) in parts if cz + lz + sz / 2 >= 0.3 and cz + lz - sz / 2 < 1.0]
    return out


def _inside(obstacles: list[dict], x: float, y: float) -> str:
    return next((f" (inside {o['id']})" for o in obstacles
                 if (b := _footprint(o))[0] <= x <= b[2] and b[1] <= y <= b[3]), '')


def _clearance(obstacles: list[dict], w: float, d: float, x: float, y: float) -> tuple[float, str, str]:
    """Free floor across the narrower axis through (x, y) and the two things bounding it."""
    best = None
    for axis, pos, other, size, walls in ((0, x, y, w, ('left wall', 'right wall')),
                                          (1, y, x, d, ('entrance wall', 'far wall'))):
        lo, hi = (0.0, walls[0]), (size, walls[1])
        for o in obstacles:
            b = _footprint(o)
            if b[1 - axis] <= other <= b[3 - axis]:
                if b[2 + axis] <= pos:
                    lo = max(lo, (b[2 + axis], o['id']))
                elif b[axis] >= pos:
                    hi = min(hi, (b[axis], o['id']))
        if best is None or hi[0] - lo[0] < best[0]:
            best = (hi[0] - lo[0], lo[1], hi[1])
    return best


def _on_wall(x: float, y: float, w: float, d: float) -> tuple[str, float]:
    return min((x, 'left'), (w - x, 'right'), (y, 'entrance'), (d - y, 'far'), key=lambda t: t[0])[::-1]


def _inside_point(x: float, y: float, w: float, d: float) -> tuple[float, float]:
    """The floor spot just inside an opening; an interior doorway's own floor."""
    wall, gap = _on_wall(x, y, w, d)
    if gap > WALL_TOL_M:
        return x, y
    step = BODY_M + CELL_M
    return {'left': (step, y), 'right': (w - step, y), 'entrance': (x, step), 'far': (x, d - step)}[wall]


def _reachable(obstacles: list[dict], w: float, d: float, start: tuple[float, float]) -> set[tuple[int, int]]:
    nx, ny = int(w / CELL_M), int(d / CELL_M)
    boxes = [_footprint(o) for o in obstacles]

    def free(i, j):
        x, y = (i + 0.5) * CELL_M, (j + 0.5) * CELL_M
        return BODY_M - CELL_M / 2 <= x <= w - BODY_M + CELL_M / 2 and BODY_M - CELL_M / 2 <= y <= d - BODY_M + CELL_M / 2 \
            and not any(x0 - BODY_M < x < x1 + BODY_M and y0 - BODY_M < y < y1 + BODY_M for x0, y0, x1, y1 in boxes)

    first = (min(nx - 1, int(start[0] / CELL_M)), min(ny - 1, int(start[1] / CELL_M)))
    if not free(*first):
        return set()
    seen, todo = {first}, deque([first])
    while todo:
        i, j = todo.popleft()
        for c in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if c not in seen and 0 <= c[0] < nx and 0 <= c[1] < ny and free(*c):
                seen.add(c)
                todo.append(c)
    return seen


def _near(cells: set, x: float, y: float) -> bool:
    return any(math.hypot((i + 0.5) * CELL_M - x, (j + 0.5) * CELL_M - y) <= REACH_M for i, j in cells)


def placeable(vocabulary: list[dict] | None) -> list[dict]:
    """Named positions a plan must place; a room-wide entry (size, light, the room itself) has no spot."""
    return [p for p in vocabulary or [] if p.get('kind') != 'room-wide']


FACING_TOL_DEG = 45  # facing_degrees_y this far from the facing the notes state contradicts them
_FACES = re.compile(r'\b(?:faces|facing|faced|oriented|turned)\s+(?:toward(?:s)?\s+|to\s+)?(?:the\s+)?'
                    r'(entrance|far(?:-|\s)wall|image-left|image-right)', re.I)
_FACING_DEG = {'entrance': 0.0, 'image right': 90.0, 'far wall': 180.0, 'image left': 270.0}


# Learning's gurney: 'Head end toward far wall (facing 180°)' — the plan took a bed's facing for its head's direction
_HEAD_AT = re.compile(r'\bhead(?:board|[- ]end)?\s+(?:is\s+|sits\s+|stands\s+)?(?:toward(?:s)?|against|at|by|to)\s+'
                      r'(?:the\s+)?(entrance|far(?:-|\s)wall|image-left|image-right)', re.I)


def _stated_head(notes: str) -> tuple[str, float] | None:
    """('the far wall', 0) when a bed's notes put its head end at a wall: its facing (its foot) is the opposite."""
    said = {re.sub(r'[-\s]+', ' ', m[1].lower()) for m in _HEAD_AT.finditer(notes)}
    return (f'its head end at the {(name := said.pop())}', (_FACING_DEG[name] + 180) % 360) if len(said) == 1 else None


def _stated_facing(notes: str) -> tuple[str, float] | None:
    """('the entrance', 0) when the notes say what the object faces; None when they say nothing or disagree."""
    said = {re.sub(r'[-\s]+', ' ', m[1].lower()) for m in _FACES.finditer(notes)}
    return (f'the {(name := said.pop())}', _FACING_DEG[name]) if len(said) == 1 else None


def _angle_gap(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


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


def _corners(o: dict) -> list[tuple[float, float]]:
    """An object's footprint as drawn, turned by its yaw."""
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    a = math.radians(o.get('yaw_degrees') or 0)
    c, s = math.cos(a), math.sin(a)
    return [(cx + c * u - s * v, cy + s * u + c * v) for v in (-sy / 2, sy / 2) for u in (-sx / 2, sx / 2)]


def _overlap(p: list, q: list) -> float:
    """How far two convex quads (corners in _corners order) interpenetrate along their least axis; <= 0 apart."""
    depth = math.inf
    for poly in (p, q):
        for (x0, y0), (x1, y1) in ((poly[0], poly[1]), (poly[0], poly[2])):
            n = math.hypot(x1 - x0, y1 - y0) or 1.0
            ax, ay = (y0 - y1) / n, (x1 - x0) / n
            pa, qa = [x * ax + y * ay for x, y in p], [x * ax + y * ay for x, y in q]
            depth = min(depth, min(max(pa), max(qa)) - max(min(pa), min(qa)))
    return depth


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


_RISE_SAID = re.compile(r'\btier_rise_m\W{0,3}(\d+(?:\.\d+)?)|\brising (\d+(?:\.\d+)?) ?m (?:a|per|each) (?:row|tier)\b')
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
    from lib.studio.room_sketch import build_sketch_spec  # room_sketch imports this module's neighbours
    w, d = anchors['room_m'][:2]
    seated = ringed(seats_in_rows(anchors))
    return (_solid_stands(anchors, vocabulary) + _steep_rows(anchors) + _shallow_rows(anchors) + _wire_issues(anchors)
            + _stand_issues(build_sketch_spec(anchors, [], {}), seated, w, d))


def rows_described(anchors: dict, vocabulary: list[dict] | None) -> dict:
    """Each seating block's rows and rise (`tiers`), read from its vocabulary description too: Shekley's Kino planned
    'four rows of cinema seats' with no tiers and came out flat."""
    said = {p['id']: p.get('description') or '' for p in vocabulary or [] if p.get('id')}

    def counted(o: dict) -> dict:
        text = f"{o.get('description') or ''} {said.get(o.get('id'), '')}"
        # a stand its anchors called a generic block, 'ten concrete tiers with benches' (Sevens.07's arena)
        seats = {} if tiers(o)[0] or _OVER.search(o.get('id') or '') or not _SEAT_ROWS.search(text) else {
            'category': 'bench'}
        if stated := _RISE_SAID.search(text):
            seats['tier_rise_m'] = float(stated[1] or stated[2])
        rows, rise = tiers({**o, **seats, 'description': text})
        if not rows:
            return o
        w, d = (anchors.get('room_m') or (0, 0))[:2]
        inner = {k: min(0.95, float(m[1]) / (span * _num(o.get(size)))) for k, span, size in (
            ('inner_x', w, 'width_x'), ('inner_y', d, 'depth_y'))
            if o.get(k) is None and span and _num(o.get(size)) and (m := re.search(rf'\b{k}\W{{0,3}}(\d+(?:\.\d+)?) ?m\b', text))}
        return {**o, 'tiers': rows, 'tier_rise_m': seats.get('tier_rise_m', rise), **inner}

    return {**anchors, 'objects': [counted(o) for o in anchors.get('objects', [])]}


# '18 m tall', '2.5 m wide x 3 m tall', '14 m steel lattice tower': the height a description states
_HEIGHT_SAID = re.compile(r'\b(\d+(?:\.\d+)?) ?m (?:tall|high)\b|\b(\d+(?:\.\d+)?) ?m (?:[\w-]+ ){0,3}?'
                          r'(?:tower|mast|pole|pylon|pillar|column|wall|fence)\b', re.I)


def heights_described(anchors: dict, vocabulary: list[dict] | None) -> dict:
    """Each object's height_m its vocabulary description states, where the anchors left it out: Sevens.07's arena
    anchors gave no object a height, and an 18 m floodlight mast is drawn as a default box."""
    said = {p['id']: p.get('description') or '' for p in vocabulary or [] if p.get('id')}

    def sized(o: dict) -> dict:
        if _num(o.get('height_m')) > 0 or not (m := _HEIGHT_SAID.search(said.get(o.get('id'), ''))):
            return o
        return {**o, 'height_m': float(m[1] or m[2])}

    return {**anchors, 'objects': [sized(o) for o in anchors.get('objects', [])]}


_ABOVE = re.compile(r'\b(\d+(?:\.\d+)?) ?m (?:above|over|up)\b', re.I)
WIRE_LOW_M = 2.0  # a high wire this low has been planned on the ground


def described(anchors: dict, vocabulary: list[dict] | None) -> dict:
    """An outdoor plan as its vocabulary states it where a weak anchor reading drifted (Sevens.07's arena): rows,
    rises and openings (rows_described), heights (heights_described), a wire's stated height over the ground, z in
    metres back to a share of the height, and
    no room-wide entry (the place, its ground) drawn as one object over all of it."""
    anchors = heights_described(rows_described(anchors, vocabulary), vocabulary)
    said = {p['id']: p.get('description') or '' for p in vocabulary or [] if p.get('id')}
    room_h = _num(anchors.get('room_height_m'))
    up = {o['id']: float(m[1]) / room_h for o in anchors.get('objects', []) if room_h and is_aerial(o)
          and (m := _ABOVE.search(said.get(o['id'], '')))}  # 'a steel cable 14 m above the sand'
    anchors = {**anchors, 'objects': [{**o, 'z': up[o['id']]} if o.get('id') in up else o
                                      for o in anchors.get('objects', [])]}
    wide = {p['id'] for p in vocabulary or [] if p.get('kind') == 'room-wide'}
    metres = room_h > 1 and any(_num(o.get('z')) > 1 for o in anchors.get('objects', []))
    return {**anchors, 'objects': [
        {**o, 'z': _num(o.get('z')) / room_h} if metres else o
        for o in anchors.get('objects', []) if o.get('id') not in wide or o.get('tiers')]}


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
    issues += _steep_rows(anchors) + _shallow_rows(anchors) + _wire_issues(anchors)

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

    issues += _level_issues(seated, w, d)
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


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def render_plan_png(spec: dict, anchors: dict, path, title: str = '', issues=()) -> None:
    """Top-down plan for people: far wall at the top, image-left on the left, ids as labels, camera wedge."""
    w, d, _ = spec['room_m']
    scale = 800 / max(w, d)
    m, chars = 60, round(w * scale / 7)  # the default font lacks dashes and Cyrillic; long issues wrap
    lines = [line for i in issues for line in textwrap.wrap('! ' + i.replace('–', '-').encode('ascii', 'replace')
                                                             .decode(), chars, subsequent_indent='  ')]
    footer = 22 * (len(lines) + 1)
    img = Image.new('RGB', (round(w * scale) + 2 * m, round(d * scale) + 2 * m + footer), 'white')
    draw = ImageDraw.Draw(img)
    small, big = _font(13), _font(16)

    def px(x, y):
        return m + x * scale, m + (d - y) * scale

    placed = []

    def label(x, y, text, colour, anchor):
        box = draw.textbbox((x, y), text, font=small, anchor=anchor)
        while any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in placed):
            y += 15
            box = draw.textbbox((x, y), text, font=small, anchor=anchor)
        placed.append(box)
        labels.append(((x, y), text, colour, anchor))

    labels = []


    draw.rectangle([*px(0, d), *px(w, 0)], outline='black', width=4)
    for o in sorted(spec['objects'], key=lambda o: o['category'] in NOT_OBSTACLES):
        x0, y0, x1, y1 = _footprint(o)
        (ax, ay), (bx, by) = px(x0, y1), px(x1, y0)
        colour = CATEGORY_HEX.get(o['category'], '#999999')
        if o['category'] == 'door':
            draw.rectangle([ax, ay, bx, by], fill='white', outline=colour, width=3)
            _plan_door(draw, o, px, scale, colour)
        else:
            draw.rectangle([ax, ay, bx, by], fill=colour if o['category'] not in NOT_OBSTACLES else None,
                           outline=colour, width=2)
        label((ax + bx) / 2, (ay + by) / 2, o['id'], 'black', 'mm')
    for z in anchors.get('zones', []):
        cx, cy = px(_num(z.get('x')) * w, _num(z.get('y')) * d)
        draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill='#d35400')
        label(cx, cy + 9, z.get('id', ''), '#a04000', 'ma')
    for view in spec['views']:
        (cx, cy), fx, fy = px(*view['position_m'][:2]), *view['forward']
        half = math.radians(view['hfov_degrees'] / 2)
        for s in (-1, 1):
            dx = fx * math.cos(half) - s * fy * math.sin(half)
            dy = fy * math.cos(half) + s * fx * math.sin(half)
            draw.line([cx, cy, cx + dx * 0.25 * d * scale, cy - dy * 0.25 * d * scale], fill='#2c3e50', width=2)
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill='#2c3e50')
    for xy, text, colour, anchor in labels:  # last, so no shape paints over them
        draw.text(xy, text, fill=colour, font=small, anchor=anchor, stroke_width=2, stroke_fill='white')
    draw.line([m, m - 25, m + scale, m - 25], fill='black', width=3)
    draw.text((m + scale + 8, m - 25), '1 m', fill='black', font=small, anchor='lm')
    draw.text((m + 70 + scale, m - 25), f"{title}  {w:g} x {d:g} m, far wall at top", fill='black', font=big, anchor='lm')
    y = round(d * scale) + 2 * m - 10
    for line in lines or ['OK: plan checks passed']:
        draw.text((m, y), line, fill='#c0392b' if issues else '#1e8449', font=small)
        y += 22
    img.save(path)


def _plan_door(draw, o, px, scale, colour) -> None:
    """Swing arcs and leaves at their state for hinged doors; track, pocket, garage and revolving symbols otherwise."""
    opens, state = o.get('opens') or 'inward', o.get('leaf_state') or 'closed'
    for hinge, free, inward, width, out in _leaves(o):
        n = (-inward[0], -inward[1]) if out else inward
        (hx, hy), r = px(*hinge), width * scale
        a, b = (math.degrees(math.atan2(-v[1], v[0])) for v in (free, n))
        if round((b - a) % 360) != 90:
            a, b = b, a
        draw.arc([hx - r, hy - r, hx + r, hy + r], a, b, fill=colour, width=1)
        t = math.radians(min(TURN.get(state, 0.0), 85.0 if opens == 'bifold' else 180.0))
        lx, ly = free[0] * math.cos(t) + n[0] * math.sin(t), free[1] * math.cos(t) + n[1] * math.sin(t)
        draw.line([hx, hy, hx + lx * r, hy - ly * r], fill=colour, width=3)
    if _leaves(o) or opens == 'none':
        return
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    n = tuple(o.get('inward') or ((0, 1) if sx >= sy else (1, 0)))
    u = (1.0, 0.0) if n[1] else (0.0, 1.0)
    run, hs = (sx if n[1] else sy), o.get('hinge_sign') or -1
    shown = {'ajar': 0.5, 'open': 0.0, 'folded': 0.0}.get(state, 1.0)

    def seg(u0, u1, v, **kw):
        draw.line([*px(cx + u0 * u[0] + v * n[0], cy + u0 * u[1] + v * n[1]),
                   *px(cx + u1 * u[0] + v * n[0], cy + u1 * u[1] + v * n[1])], fill=colour, **kw)

    if opens == 'sliding':
        shift = hs * run * (1 - shown)
        seg(shift - run / 2, shift + run / 2, 0.08, width=4)
    elif opens == 'pocket':
        seg(hs * run / 2, hs * run * 1.5, 0, width=1)              # the pocket in the wall
        if shown:
            seg(-hs * run / 2, -hs * run / 2 + hs * run * shown, 0, width=4)
    elif opens in ('roll-up', 'up-and-over'):
        for k in range(8):
            seg(-run / 2 + k * run / 8, -run / 2 + (k + 0.5) * run / 8, 0.06, width=2)
    elif opens == 'revolving':
        c, r = px(cx, cy), run / 2 * scale
        draw.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], outline=colour, width=2)
        draw.line([c[0] - r * 0.7, c[1] - r * 0.7, c[0] + r * 0.7, c[1] + r * 0.7], fill=colour, width=2)
        draw.line([c[0] - r * 0.7, c[1] + r * 0.7, c[0] + r * 0.7, c[1] - r * 0.7], fill=colour, width=2)


def plan_path(ref_dir, vfe_name: str):
    return ref_dir / f"{safe_name(vfe_name)}.plan.png"


def _plan_room(project, llm, config: dict, name: str, info: dict, attempts: int):
    """One room's checked plan, saved into its VFE → its issues, or None when no usable plan came back."""
    from lib.studio.artist.room_anchors import _generate_room_anchors
    from lib.studio.room_sketch import build_sketch_spec

    base = name[: -len(VFE) - 1]
    vocabulary = info.get('room_vocabulary') or []
    places = placeable(vocabulary)
    named, context = (''.join(f"  [{p.get('id')}] {p.get('description', '')}\n" for p in vocabulary
                              if (p in places) == placed) for placed in (True, False))
    rules = (PLAN_RULES + (f"\nNAMED POSITIONS:\n{named}" if named else '')
             + (f"\nROOM-WIDE (size, light and atmosphere for the whole room; no object or zone):\n{context}"
                if context else ''))
    extra, best = rules, None
    for attempt in range(1, attempts + 1):
        anchors = _generate_room_anchors(info, llm, extra=extra)
        if anchors:
            from lib.studio.shape_classifier import classify_anchor_shapes
            anchors = classify_anchor_shapes(
                anchors, llm, ref_dir=project.ref_dir,
                room_vocabulary=vocabulary, visual_desc=info.get('visual_desc', ''),
            )
            anchors = rows_described(anchors, vocabulary)
        try:
            spec = build_sketch_spec(anchors, [name], config, info.get('visual_desc', '')) if anchors else None
        except ValueError as exc:
            anchors, spec, issues = None, None, [str(exc)]
        else:
            issues = validate_plan(anchors, spec, vocabulary) if spec else ['no layout returned']
        logger.info(f"  📐 {base}: plan attempt {attempt} — {len(issues)} issue(s)")
        if spec and (best is None or len(issues) < len(best[2])):
            best = (anchors, spec, issues)
        if not issues:
            break
        previous = f"\nYOUR PREVIOUS LAYOUT:\n{json.dumps(anchors, separators=(',', ':'), ensure_ascii=False)}\n" if anchors else '\n'
        extra = (rules + previous + "IT FAILED THESE CHECKS — return it corrected: fix every one, keep everything "
                 "else unchanged:\n" + ''.join(f"- {i}\n" for i in issues))
    if best is None:
        logger.warning(f"  ⚠️  {base}: no usable plan")
        return None
    anchors, spec, issues = best
    render_plan_png(spec, anchors, plan_path(project.ref_dir, name), base, issues)
    json_path = project.ref_dir / f"{safe_name(name)}.json"
    data = json.loads(json_path.read_text(encoding='utf-8'))
    data['anchor_points'] = anchors
    data['floor_plan'] = {'issues': issues, 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    if (project.ref_dir / f"{safe_name(name)}.png").exists():
        data['needs_regenerate'] = True  # the image predates its layout
    atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
    project.character_info[name] = data
    for issue in issues:
        logger.warning(f"  ⚠️  {base} plan: {issue}")
    return issues


def _unplaced(anchors: dict, vocabulary: list[dict] | None) -> list[str]:
    """detail-rooms positions the outdoor anchors left out."""
    ids = {a.get('id') for key in ('objects', 'zones') for a in anchors.get(key, [])}
    missing = [p['id'] for p in vocabulary or [] if p.get('kind') in ('object', 'zone') and p['id'] not in ids]
    return [f"named positions missing from objects and zones: {', '.join(missing)}"] if missing else []


def _plan_outdoor(project, llm, name: str, info: dict, attempts: int):
    """Text-first anchors for a grounded Outdoor View-Primary ref so screenplay can run before image QA."""
    from lib.core.utils import rooftop
    from lib.studio.artist.room_anchors import _generate_outdoor_anchors

    base = name[: -len(OUTDOOR_PRIMARY) - 1]
    extra, best = '', None
    for attempt in range(1, attempts + 1):
        anchors = _generate_outdoor_anchors(info, llm, extra=extra)
        anchors = anchors and described(anchors, info.get('room_vocabulary'))
        issues = ([] if rooftop(name) else _unplaced(anchors, info.get('room_vocabulary')) + landmark_issues(anchors)
                  + stand_checks(anchors, info.get('room_vocabulary'))) if anchors else ['no layout returned']
        logger.info(f"  📐 {base} (outdoor): plan attempt {attempt} — {len(issues)} issue(s)")
        if anchors and (best is None or len(issues) < len(best[1])):
            best = (anchors, issues)
        if anchors and not issues:
            break
        prev = f"\nYOUR PREVIOUS ANCHORS:\n{json.dumps(anchors, separators=(',', ':'), ensure_ascii=False)}\n" if anchors else '\n'
        extra = prev + "THEY FAILED THESE CHECKS — return them corrected:\n" + ''.join(f"- {i}\n" for i in issues)
    if best is None:
        logger.warning(f"  ⚠️  {base}: no usable outdoor plan")
        return None
    anchors, issues = best
    json_path = project.ref_dir / f"{safe_name(name)}.json"
    data = json.loads(json_path.read_text(encoding='utf-8'))
    data['anchor_points'] = anchors
    data['floor_plan'] = {'issues': issues, 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    if (project.ref_dir / f"{safe_name(name)}.png").exists():
        data['needs_regenerate'] = True
    atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
    project.character_info[name] = data
    for issue in issues:
        logger.warning(f"  ⚠️  {base} outdoor plan: {issue}")
    return issues


def run_room_plans(project, llm, config: dict, rooms=None, force: bool = False, attempts: int = 2,
                   include_outdoor: bool = True) -> dict:
    """Write a checked text-first layout plan into Room VFE (and grounded Outdoor View-Primary) anchors,
    AI_CONCURRENCY places at a time, unblocking `screenplay` before any image rendering or vision QA.

    Rooms that already carry anchor_points (a plan, or anchors read from rendered views) are kept unless force.
    A plan that still fails its checks after `attempts` is saved with its issues and reported; a room whose
    calls raise is logged and counted failed, the others go on.
    """
    from lib.studio.artist import load_character_refs, remake_room_refs

    remake_room_refs(llm, project)
    load_character_refs(project)
    wanted = {r.lower() for r in rooms} if rooms else None
    summary = {'planned': [], 'with_issues': {}, 'failed': [], 'skipped': []}
    todo = []
    for name, info in sorted(project.character_info.items()):
        kind = info.get('type')
        suffix = VFE if kind == 'Room' else (OUTDOOR_PRIMARY if include_outdoor and kind == 'Outdoor' and info.get('ground') is not False else None)
        if not suffix or not name.endswith(f'-{suffix}'):
            continue
        base = name[: -len(suffix) - 1]
        if wanted and base.lower() not in wanted and name.lower() not in wanted:
            continue
        if info.get('anchor_points') and not force:
            summary['skipped'].append(base)
        else:
            todo.append((kind, base, name, info))

    def plan(item):
        kind, _base, name, info = item
        try:
            if kind == 'Outdoor':
                return _plan_outdoor(project, llm, name, info, attempts)
            return _plan_room(project, llm, config, name, info, attempts)
        except Exception:  # one room's failure leaves the others' plans saved
            logger.exception(f"  ❌ {name}: planning failed")
            return None

    with ThreadPoolExecutor(max_workers=max(1, min(len(todo), project.max_workers))) as ex:
        results = list(ex.map(plan, todo))
    for (_kind, base, _name, _), issues in zip(todo, results):
        if issues is None:
            summary['failed'].append(base)
            continue
        summary['planned'].append(base)
        if issues:
            summary['with_issues'][base] = issues
    return summary
