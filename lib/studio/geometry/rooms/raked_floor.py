"""Raked floors and stands: the floor under a point, rings round an arena, seats in rows."""
import logging
import math

from lib.core.prompts import RAKE_RISE_M
from lib.studio.geometry.rooms.room_models import classify_object, is_oval, is_ring, tiers, walkable_floor_m

logger = logging.getLogger(__name__)

AISLE_STEP_M = 0.6  # an aisle beside a raked block steps up with its rows this far out (Eagan's martin-seat: 0.4 m)


def tier_of(obj: dict, x: float, y: float, room_m, aisle: float = 0.0) -> int | None:
    """The row (0 = the front) of a seating block in rows a point lies in, or beside it in the aisle up to `aisle`
    metres out along its rows; None elsewhere and for any other object."""
    rows, _ = tiers(obj)
    if not rows:
        return None
    if is_ring(obj):
        share = ring_share(obj, x, y, room_m)
        return None if share is None or share > 1 else min(rows - 1, int(share * rows))
    w, d = room_m
    bx, by = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    hx, hy = max(0.0, float(obj.get('width_x') or 0)) * w / 2, max(0.0, float(obj.get('depth_y') or 0)) * d / 2
    deg = obj.get('facing_degrees_y')
    if not isinstance(deg, (int, float)) or deg < 0:
        return None
    fx, fy = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
    if abs(x - bx) > hx + aisle * abs(fy) or abs(y - by) > hy + aisle * abs(fx):
        return None
    depth = abs(fx) * hx * 2 + abs(fy) * hy * 2
    back = depth / 2 - (x - bx) * fx - (y - by) * fy  # from the front edge
    return min(rows - 1, max(0, int(back / depth * rows))) if depth else 0


RAKE_LANDING_MAX_M = 4.0  # a landing behind the top row reaches a wall this near, or no farther than the rows run


def rake_floor_m(obj: dict, x: float, y: float, room_m) -> float | None:
    """Floor under a point of a raked block's rows, across the room's width (its aisles step with them), and of the
    landing behind its top row up to the wall it rises toward; None in front of it and for anything not raked."""
    rows, rise = tiers(obj)
    deg = obj.get('facing_degrees_y')
    if rise and is_ring(obj):  # around an arena: up from the opening's edge, none on the arena floor, the top row's
        # beyond its outer edge
        return None if (share := ring_share(obj, x, y, room_m)) is None else min(rows - 1, int(share * rows)) * rise
    if not rise or not isinstance(deg, (int, float)) or deg < 0:
        return None
    w, d = room_m
    fx, fy = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
    bx, by = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    depth = abs(fx) * float(obj.get('width_x') or 0) * w + abs(fy) * float(obj.get('depth_y') or 0) * d
    back = depth / 2 - (x - bx) * fx - (y - by) * fy  # from its front edge
    if back < 0 or not depth:
        return None
    # behind the top row: a hall's landing runs to the wall the rows rise toward, a stand's ends at its back edge
    # when that wall is far (Sevens S5: the arena's 'rear-grandstand', rising toward the field, put a 10.75 m floor
    # under the whole arena and sat the couple at the far stands on it)
    ex, ey = bx - fx * depth / 2, by - fy * depth / 2  # its back edge
    gap = min([*([w - ex] if fx < -1e-6 else [ex] if fx > 1e-6 else []),
               *([d - ey] if fy < -1e-6 else [ey] if fy > 1e-6 else [])], default=0.0)
    if back > depth and gap > max(RAKE_LANDING_MAX_M, depth):
        return None
    return min(rows - 1, int(back / depth * rows)) * rise


def ring_share(obj: dict, x: float, y: float, room_m) -> float | None:
    """How far out through a ring's rows (room_models.is_ring) a point in metres lies: 0 at the opening's edge, 1 at
    the block's, more beyond it (the landing behind the top row, to the walls); None on the arena floor. A rect ring's
    rows run parallel to its sides, an oval's (is_oval) around the ellipses between the opening's and the block's."""
    w, d = room_m
    u, v = abs(x - float(obj.get('x', 0.5)) * w), abs(y - float(obj.get('y', 0.5)) * d)
    hx, hy = float(obj.get('width_x') or 0) * w / 2, float(obj.get('depth_y') or 0) * d / 2
    ix, iy = hx * obj['inner_x'], hy * obj['inner_y']
    if not is_oval(obj):
        return None if u <= ix and v <= iy else max((u - ix) / (hx - ix), (v - iy) / (hy - iy))
    if math.hypot(u / ix, v / iy) <= 1:
        return None
    rho = math.hypot(u, v)
    inner, outer = (1 / math.hypot(u / rho / ax, v / rho / ay) for ax, ay in ((ix, iy), (hx, hy)))
    return (rho - inner) / (outer - inner)


_RING_CENTRED = 0.1  # an arena floor this share of the stands' size off their centre lies in their middle
_WARNED_RINGS: set = set()

RING_TREAD_M = 0.85  # a stand's row front to back: bench and the gangway behind it
RING_OPENING_MIN_M = 5.0  # an arena floor at least this wide is left when its rows are measured off the block


def ringed(anchors: dict) -> dict:
    """Stands facing -1 around an arena (`tiers`) given their opening (`inner_x`, `inner_y`) when the plan left it
    out: the largest patch (the arena floor), else fence, centred inside them, else the rows' depth (RING_TREAD_M a
    row) off each side. One too small for that stays a block, flat, warned once (Shekley's gladiatorium stands drew one rake across the hall, the sand under it)."""
    if not (room_m := anchors.get('room_m')):
        return anchors
    w, d = room_m

    def box(o: dict) -> tuple[float, float, float, float]:
        return (float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d,
                float(o.get('width_x') or 0) * w, float(o.get('depth_y') or 0) * d)

    def opened(o: dict) -> dict:
        deg = o.get('facing_degrees_y')
        if not tiers(o)[0] or (isinstance(deg, (int, float)) and deg >= 0) or is_ring(o):
            return o
        bx, by, bw, bd = box(o)
        metres = {k: v / span for k, span in (('inner_x', bw), ('inner_y', bd))
                  if isinstance(v := o.get(k), (int, float)) and 1 < v < span}  # 'inner_x': 40, Sevens.07's sand
        if len(metres) == 2:
            return {**o, **metres}
        floors = [(classify_object(p) == 'patch', pw * pd, pw / bw, pd / bd)
                  for p in anchors.get('objects', []) if p is not o and classify_object(p) in ('patch', 'fence')
                  for px, py, pw, pd in [box(p)]
                  if abs(px - bx) <= _RING_CENTRED * bw and abs(py - by) <= _RING_CENTRED * bd and 0 < pw < bw
                  and 0 < pd < bd]
        if floors:
            _, _, ix, iy = max(floors)
            return {**o, 'inner_x': ix, 'inner_y': iy}
        band = 2 * tiers(o)[0] * RING_TREAD_M  # no floor drawn (Sevens.07 made its sand a zone): open by the rows' depth
        if min(bw, bd) - band >= RING_OPENING_MIN_M:
            return {**o, 'inner_x': 1 - band / bw, 'inner_y': 1 - band / bd}
        if isinstance(deg, (int, float)) and o.get('id') not in _WARNED_RINGS:
            _WARNED_RINGS.add(o.get('id'))
            logger.warning(f"  ⚠️  {o.get('id')}: rows facing -1 with no inner_x/inner_y and no arena floor inside "
                           f"them: drawn as one block")
        return o

    objects = [opened(o) for o in anchors.get('objects', [])]
    return {**anchors, 'objects': objects} if objects != anchors.get('objects', []) else anchors


def raked_floor_m(anchors: dict | None, x: float, y: float) -> float:
    """The rake's floor at a point (rake_floor_m), the point held inside the room; 0 without one."""
    w, d = (anchors or {}).get('room_m') or (1.0, 1.0)
    x, y = min(max(x, 0.01), w - 0.01), min(max(y, 0.01), d - 0.01)
    return max((f for o in (anchors or {}).get('objects', []) if (f := rake_floor_m(o, x, y, (w, d))) is not None),
               default=0.0)


_RAIL_M = 0.6  # the entrance view's lens stands this far behind the landing's edge, at its rail


def rake_rail_m(anchors: dict | None) -> float | None:
    """y in metres where the entrance view's lens stands over a rake rising toward the entrance: at the rail of the
    landing behind its top row, from where the rows are seen going down (Eagan's 4.3 m deep landing hid them all
    from the entrance wall); None without such a rake."""
    w, d = (anchors or {}).get('room_m') or (1.0, 1.0)
    edges = [float(o.get('y', 0.5)) * d - float(o.get('depth_y') or 0) * d / 2
             for o in (anchors or {}).get('objects', []) if tiers(o)[1]
             and isinstance(deg := o.get('facing_degrees_y'), (int, float)) and abs(deg % 360 - 180) <= 45]
    return max(0.0, min(edges) - _RAIL_M) if edges else None


def rake_top_m(anchors: dict | None) -> float:
    """Floor of the highest raked row; 0 without one."""
    return max(((rows - 1) * rise for o in (anchors or {}).get('objects', []) for rows, rise in [tiers(o)] if rows),
               default=0.0)


def stepped_by_rake(obj: dict, anchors: dict, room_m) -> bool:
    """A landing, pedestal or flight standing over a rake no higher than its top row (University-Lecture-Hall's
    stepped aisles and the 2.5 m block under martin-seat): the rake steps that floor, so it is neither drawn nor
    stood on."""
    if tiers(obj)[0] or (top := walkable_floor_m(obj, 1.0)) is None:
        return False
    x, y = float(obj.get('x', 0.5)) * room_m[0], float(obj.get('y', 0.5)) * room_m[1]
    return (top <= rake_top_m(anchors) + RAKE_RISE_M
            and any(rake_floor_m(o, x, y, room_m) is not None for o in anchors.get('objects', [])))


_HALF_SEAT_M = 0.3
_SEATS = ('chair', 'bench', 'sofa')


def seats_in_rows(anchors: dict) -> dict:
    """A block the plan gave tiers is a chair block one seat high, whatever it called it: University-Lecture-Hall's
    two 4.5 m 'platform' blocks, the rake in their height, drew stepped masses with no seats."""
    def seats(o: dict) -> dict:
        if not (isinstance(o.get('tiers'), int) and o['tiers'] >= 2):
            return o
        o = o if classify_object(o) in _SEATS else {**o, 'category': 'chair'}
        rows, rise = tiers(o)
        h = o.get('height_m')
        return ({k: v for k, v in o.items() if k != 'height_m'}
                if rise and isinstance(h, (int, float)) and h >= (rows - 1) * rise else o)

    objects = [seats(o) for o in anchors.get('objects', [])]
    return {**anchors, 'objects': objects} if objects != anchors.get('objects', []) else anchors


def seated_in_blocks(anchors: dict) -> dict:
    """A single seat planned in the aisle beside a raked block (Eagan's martin-seat, 0.4 m out) moved into the block's
    end seat on its row: the screenplay is placed on its id, so the plan cannot be redone."""
    room_m = anchors.get('room_m')
    blocks = [o for o in anchors.get('objects', []) if tiers(o)[0]] if room_m else []
    if not blocks:
        return anchors
    w, d = room_m

    def moved(o: dict) -> dict:
        x, y = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        if classify_object(o) != 'chair' or tiers(o)[0] or any(tier_of(b, x, y, room_m) is not None for b in blocks):
            return o
        b = next((b for b in blocks if tier_of(b, x, y, room_m, AISLE_STEP_M) is not None), None)
        if b is None:
            return o
        bx, by = float(b['x']) * w, float(b['y']) * d
        hx, hy = float(b.get('width_x') or 0) * w / 2, float(b.get('depth_y') or 0) * d / 2
        x = min(max(x, bx - hx + _HALF_SEAT_M), bx + hx - _HALF_SEAT_M)
        y = min(max(y, by - hy + _HALF_SEAT_M), by + hy - _HALF_SEAT_M)
        return {**o, 'x': x / w, 'y': y / d}

    return {**anchors, 'objects': [moved(o) for o in anchors['objects']]}
