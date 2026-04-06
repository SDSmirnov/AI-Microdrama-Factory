"""Footprint maths of a floor plan: overlaps, clearances, door leaves, facings."""
import math

from lib.studio.geometry.render3d.custom_shapes import custom_parts
from lib.studio.geometry.rooms.floor_walk import CELL_M, REACH_M, _footprint

TUCK_M = 0.35  # how far a stool slides under a bar top's overhang; deeper, it stands inside the counter


def _num(v) -> float:
    return float(v) if isinstance(v, (int, float)) else 0.0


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


def _parted(obstacles: list[dict]) -> list[dict]:
    """Fences drawn by a custom_shape as their parts (custom_shapes.custom_parts) that stand in the way, as _obstacles does:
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


def _near(cells: set, x: float, y: float) -> bool:
    return any(math.hypot((i + 0.5) * CELL_M - x, (j + 0.5) * CELL_M - y) <= REACH_M for i, j in cells)


def _angle_gap(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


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
