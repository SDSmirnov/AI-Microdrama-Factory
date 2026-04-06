"""Builders of indoor pieces: tables, seats, beds, cabinets, shelves, lamps."""
import math

from lib.studio.geometry.render3d.mesh_prims import (
    CREATED, _box, _chamfer_box, _cone, _cyl, _frame_box, _link_mesh_object, _local, _prism, _prism_geom, _sphere,
    _tube,
)


def _table(obj, mats):
    sx, sy, sz = obj['size_m']
    top_t = min(sz * 0.14, max(0.025, sz * 0.065))
    _chamfer_box(obj, 'top', mats, 'base', 0, 0, sz / 2 - top_t / 2,
                 sx, sy, top_t, bevel=min(0.008, top_t * 0.25))
    if obj.get('enclosed'):
        kick_h = min(0.10, max(0.025, sz * 0.07))
        body_h = max(0.04, sz - kick_h - top_t)
        _box(obj, 'plinth', mats, 'dark', 0, 0, -sz / 2 + kick_h / 2, sx * 0.94, sy * 0.84, kick_h)
        _box(obj, 'body', mats, 'base', 0, 0, -sz / 2 + kick_h + body_h / 2, sx * 0.97, sy * 0.92, body_h)
        return

    # Small square cafe/bistro tables read cleaner with a pedestal & cross base
    if min(sx, sy) < 0.72 and abs(sx - sy) < 0.15 and sz > 0.45:
        base_h = max(0.018, sz * 0.04)
        col_h = max(0.04, sz - top_t - base_h)
        col_r = max(0.02, min(sx, sy) * 0.065)
        span = min(sx, sy) * 0.65
        _cyl(obj, 'pedestal', mats, 'dark', 0, 0, -sz / 2 + base_h + col_h / 2, col_r, col_h)
        _box(obj, 'foot-x', mats, 'dark', 0, 0, -sz / 2 + base_h / 2, span, col_r * 1.4, base_h)
        _box(obj, 'foot-y', mats, 'dark', 0, 0, -sz / 2 + base_h / 2, col_r * 1.4, span, base_h)
        return

    overhang = min(sx * 0.12, sy * 0.12, max(0.018, min(sx, sy) * 0.055))
    leg_top = max(0.026, min(sx, sy) * 0.058)
    leg_bot = leg_top * 0.65
    leg_h = max(0.04, sz - top_t)
    apron_h = min(leg_h * 0.26, max(0.028, sz * 0.09))
    apron_t = max(0.016, leg_top * 0.45)

    lx_off = max(0.01, sx / 2 - overhang - leg_top / 2)
    ly_off = max(0.01, sy / 2 - overhang - leg_top / 2)
    for dx in (-1, 1):
        for dy in (-1, 1):
            _prism(obj, f'leg-{dx}-{dy}', mats, 'dark',
                   dx * lx_off, dy * ly_off, -sz / 2 + leg_h / 2,
                   leg_bot, leg_bot, leg_top, leg_top, leg_h)

    apron_z = sz / 2 - top_t - apron_h / 2
    span_x = max(0.02, 2 * lx_off - leg_top)
    span_y = max(0.02, 2 * ly_off - leg_top)
    for dy in (-1, 1):
        _box(obj, f'apron-y-{dy}', mats, 'dark', 0, dy * ly_off, apron_z, span_x, apron_t, apron_h)
    for dx in (-1, 1):
        _box(obj, f'apron-x-{dx}', mats, 'dark', dx * lx_off, 0, apron_z, apron_t, span_y, apron_h)


SWIVEL_SEAT_M = 0.47  # seat top over the floor: a mannequin sits at 0.45 (mannequins._mannequin)


def _swivel_chair(obj, mats):
    """Office chair: five-star castor base, gas column, seat, tall raked back and armrests inside the footprint."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    seat_top = z0 + min(SWIVEL_SEAT_M, sz * 0.45)
    seat_t, seat_w, seat_d = 0.08, sx * 0.78, sy * 0.72
    hub_z, reach = z0 + 0.09, min(sx, sy) * 0.46
    for i in range(5):
        a = math.radians(-90 + 72 * i)  # one spoke straight forward (-Y)
        tip = (reach * math.cos(a), reach * math.sin(a))
        _tube(obj, f'spoke-{i}', mats, 'dark', (0, 0, hub_z), (*tip, z0 + 0.06), 0.022, 0.015)
        _sphere(obj, f'castor-{i}', mats, 'dark', *tip, z0 + 0.03, 0.03)
    column_h = seat_top - seat_t - hub_z
    _cyl(obj, 'column', mats, 'dark', 0, 0, hub_z + column_h / 2, 0.03, column_h)
    _chamfer_box(obj, 'seat', mats, 'base', 0, -sy * 0.06, seat_top - seat_t / 2,
                 seat_w, seat_d, seat_t, bevel=0.02)

    back_t, back_y = 0.08, sy * 0.28
    back_z0 = seat_top + 0.07
    back_h = max(0.2, sz / 2 - back_z0)
    _box(obj, 'spine', mats, 'dark', 0, back_y, (seat_top + back_z0) / 2, 0.06, 0.03, back_z0 - seat_top + 0.04)
    _chamfer_box(obj, 'back', mats, 'light', 0, back_y, back_z0 + back_h / 2,
                 seat_w * 0.92, back_t, back_h, bevel=0.025, pitch_x=-8.0)

    if sx < 0.5 or obj.get('armless'):  # a task stool-chair or stated armless: no arms
        return
    arm_x, arm_z = sx / 2 - 0.04, seat_top + 0.22
    for dx in (-1, 1):
        _box(obj, f'arm-post-{dx}', mats, 'dark', dx * arm_x, -sy * 0.02, (seat_top + arm_z) / 2, 0.035, 0.05, 0.22)
        _chamfer_box(obj, f'arm-pad-{dx}', mats, 'base', dx * arm_x, -sy * 0.06, arm_z + 0.015,
                     0.06, seat_d * 0.6, 0.03, bevel=0.008)


ROW_SEAT_MAX_M = 0.5  # a row's seat front to back, however far apart the rows stand


def _tiered_seats(obj, mats):
    """A seating block in rows (`tiers`: rows, rise per row): a riser under each row stepping up from the front (-y),
    a bench seat and a back on each tread, armrests marking the seats of all but a bench (pews)."""
    rows, rise = obj['tiers']
    sx, sy, sz = obj['size_m']
    z0, tread = -sz / 2, sy / rows
    seat_h, seat_t, seat_d = 0.45, 0.05, min(tread * 0.45, ROW_SEAT_MAX_M)
    seats = 1 if obj['category'] == 'bench' else max(1, round(sx / 0.55))
    for i in range(rows):
        y, step = -sy / 2 + (i + 0.5) * tread, i * rise
        if step > 0:
            _box(obj, f'riser-{i}', mats, 'dark', 0, y, z0 + step / 2, sx, tread, step)
        _chamfer_box(obj, f'row-seat-{i}', mats, 'base', 0, y, z0 + step + seat_h - seat_t / 2,
                     sx * 0.98, seat_d, seat_t, bevel=0.008)
        _box(obj, f'row-front-{i}', mats, 'dark', 0, y - seat_d * 0.44, z0 + step + (seat_h - seat_t) / 2,
             sx * 0.98, 0.04, seat_h - seat_t)
        _box(obj, f'row-back-{i}', mats, 'base', 0, y + seat_d * 0.58, z0 + step + seat_h + 0.2,
             sx * 0.98, 0.05, 0.4)
        for k in range(1, seats):  # an armrest between seats: the row reads as chairs
            _box(obj, f'arm-{i}-{k}', mats, 'dark', -sx / 2 + k * sx / seats,
                 y + seat_d * 0.04, z0 + step + seat_h + 0.12, 0.04, seat_d * 0.89, 0.05)


def _rake(obj, mats):
    """A raked hall's stepped floor (`tiers`: rows, rise; `tread_m`): a step per row from the front (-y), then the
    landing behind the top row at its height to the wall."""
    rows, rise = obj['tiers']
    sx, sy, sz = obj['size_m']
    tread = obj['tread_m']
    for i in range(1, rows):
        _box(obj, f'step-{i}', mats, 'base', 0, -sy / 2 + (i + 0.5) * tread, -sz / 2 + i * rise / 2, sx, tread, i * rise)
    if (landing := sy - rows * tread) > 0.01:
        _box(obj, 'landing', mats, 'light', 0, sy / 2 - landing / 2, 0, sx, landing, sz)


RING_SEGMENTS = 48  # an oval ring's rows, each in this many turned pieces
RING_AISLE_M = 1.2  # a gangway cut through a ring's rows


def _cut(lo: float, hi: float, gaps: list[float]) -> list[tuple[float, float]]:
    """[lo, hi] less RING_AISLE_M around each gap."""
    out = [(lo, hi)]
    for g in gaps:
        out = [p for a, b in out for p in ((a, min(b, g - RING_AISLE_M / 2)), (max(a, g + RING_AISLE_M / 2), b))
               if p[1] - p[0] > 0.05]
    return out


def ring_boxes(obj) -> list[tuple[str, str, tuple, tuple, float]]:
    """(name, tone, centre, size, yaw) in the object's own metres of a ring's rows (`tiers`; `ring`: the opening's
    shares, oval, aisle directions in facing degrees): per row a riser up to its step and a bench on its tread, from
    the opening out. A rect ring's sides run parallel to the opening's; an oval's rows are RING_SEGMENTS turned pieces
    each. The sketch draws them and the lens meets them: a lens over the arena floor strikes none."""
    (rows, rise), (inner_x, inner_y, oval, aisles) = obj['tiers'], obj['ring']
    sx, sy, sz = obj['size_m']
    hx, hy, z0, seat_h = sx / 2, sy / 2, -sz / 2, 0.45
    ix, iy = hx * inner_x, hy * inner_y
    ways = [(math.sin(math.radians(a)), -math.cos(math.radians(a))) for a in aisles]
    out = []

    def row(i: int, key: str, centre: tuple, size: tuple, yaw: float = 0.0) -> None:  # size: along it, its tread
        (cx, cy), (bx, by) = centre, size
        if (step := i * rise) > 0:
            out.append((f'riser-{i}-{key}', 'dark', (cx, cy, z0 + step / 2), (bx, by, step), yaw))
        out.append((f'bench-{i}-{key}', 'base', (cx, cy, z0 + step + seat_h / 2), (bx * 0.98, by * 0.45, seat_h), yaw))

    for i in range(rows):
        (a0, b0), (a1, b1) = ((ix + k * (hx - ix) / rows, iy + k * (hy - iy) / rows) for k in (i, i + 1))
        if not oval:
            for s in (-1, 1):  # the entrance and far sides run the whole width, the left and right between them
                along_x = [ux / abs(uy) * (b0 + b1) / 2 for ux, uy in ways if uy * s > 0]
                for lo, hi in _cut(-a1, a1, along_x):
                    row(i, f'y{s}-{lo:.1f}', ((lo + hi) / 2, s * (b0 + b1) / 2), (hi - lo, b1 - b0))
                along_y = [uy / abs(ux) * (a0 + a1) / 2 for ux, uy in ways if ux * s > 0]
                for lo, hi in _cut(-b0, b0, along_y):
                    row(i, f'x{s}-{lo:.1f}', (s * (a0 + a1) / 2, (lo + hi) / 2), (hi - lo, a1 - a0), 90.0)
            continue
        for k in range(RING_SEGMENTS):
            phi = 2 * math.pi * (k + 0.5) / RING_SEGMENTS
            c, s_ = math.cos(phi), math.sin(phi)
            near, far = (1 / math.hypot(c / ax, s_ / ay) for ax, ay in ((a0, b0), (a1, b1)))
            mid = (near + far) / 2
            if any(math.hypot(mid * c - ux * mid, mid * s_ - uy * mid) < RING_AISLE_M / 2 + mid * math.pi / RING_SEGMENTS
                   for ux, uy in ways):
                continue
            row(i, f'{k}', (mid * c, mid * s_), (mid * 2 * math.pi / RING_SEGMENTS * 1.04, far - near),
                math.degrees(phi) - 90)
    return out


def _ring_tiers(obj, mats):
    for name, tone, (lx, ly, lz), (bx, by, bz), yaw in ring_boxes(obj):
        verts, faces = _prism_geom(bx, by, bx, by, bz)
        CREATED.setdefault(obj['id'], []).append(_link_mesh_object(
            f"{obj['id']}-{name}", verts, faces, _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz), mats[tone],
            obj['yaw_degrees'] + yaw))


def _chair(obj, mats):
    if obj.get('ring'):
        return _ring_tiers(obj, mats)
    if obj.get('tiers'):
        return _tiered_seats(obj, mats)
    if obj.get('swivel'):
        return _swivel_chair(obj, mats)
    sx, sy, sz = obj['size_m']
    if obj.get('backless'):  # an ottoman or a pouf: a padded block, its top the seat
        _chamfer_box(obj, 'seat', mats, 'base', 0, 0, 0, sx, sy, sz, bevel=min(0.03, sz * 0.1))
        return
    seat_top = -sz / 2 + sz * 0.45
    seat_t = max(0.028, sz * 0.06)
    seat_d = sy * 0.82
    seat_y = -sy * 0.04
    leg_top = max(0.022, min(sx, sy) * 0.06)
    leg_bot = leg_top * 0.72

    _chamfer_box(obj, 'seat', mats, 'base', 0, seat_y, seat_top - seat_t / 2,
                 sx * 0.94, seat_d, seat_t, bevel=min(0.01, seat_t * 0.28))

    x_leg = max(0.01, sx * 0.44 - leg_top / 2)
    y_front = seat_y - seat_d / 2 + leg_top * 0.65
    y_rear_bot = seat_y + seat_d / 2 - leg_top * 0.65
    front_h = max(0.04, sz * 0.45 - seat_t * 0.5)

    for dx in (-1, 1):
        _prism(obj, f'leg-f-{dx}', mats, 'dark',
               dx * x_leg, y_front, -sz / 2 + front_h / 2,
               leg_bot, leg_bot, leg_top, leg_top, front_h, shift_top_y=0.008)
        # Rear stile rises from floor and rakes backward to support the backrest
        rake = max(0.02, sy * 0.08)
        _prism(obj, f'stile-r-{dx}', mats, 'dark',
               dx * x_leg, y_rear_bot, 0,
               leg_bot, leg_bot, leg_top * 0.9, leg_top * 0.9, sz,
               shift_top_y=rake)
        # Side stretcher rung
        rung_y = (y_front + y_rear_bot) / 2
        rung_len = max(0.02, abs(y_rear_bot - y_front))
        _box(obj, f'stretcher-{dx}', mats, 'dark',
             dx * x_leg, rung_y, -sz / 2 + sz * 0.16, leg_bot * 0.7, rung_len, leg_bot * 0.7)

    # Reclined two-rail backrest with open lumbar gap
    back_w = max(0.04, sx * 0.92)
    back_t = max(0.022, sy * 0.065)
    upper_h = sz * 0.22
    lower_h = sz * 0.09
    _chamfer_box(obj, 'back-top', mats, 'base', 0, sy * 0.41, sz / 2 - upper_h / 2 - sz * 0.02,
                 back_w, back_t, upper_h, bevel=0.006, pitch_x=-9.0)
    _box(obj, 'back-lumbar', mats, 'light', 0, sy * 0.38, seat_top + sz * 0.16,
         back_w * 0.94, back_t * 0.85, lower_h, pitch_x=-9.0)


def _sofa(obj, mats):
    sx, sy, sz = obj['size_m']
    leg_h = max(0.03, sz * 0.10)
    base_h = max(0.05, sz * 0.16)
    arm_w = max(0.055, min(0.18, sx * 0.11))
    back_d = max(0.07, sy * 0.22)
    seat_d = max(0.08, sy - back_d)
    inner_w = max(0.08, sx - 2 * arm_w)

    foot_w = max(0.03, min(sx, sy) * 0.06)
    for dx in (-1, 1):
        for dy in (-1, 1):
            _prism(obj, f'foot-{dx}-{dy}', mats, 'dark',
                   dx * (sx * 0.46 - foot_w / 2), dy * (sy * 0.45 - foot_w / 2),
                   -sz / 2 + leg_h / 2,
                   foot_w * 0.65, foot_w * 0.65, foot_w, foot_w, leg_h)

    deck_z = -sz / 2 + leg_h + base_h / 2
    _box(obj, 'deck', mats, 'dark', 0, 0, deck_z, sx * 0.98, sy * 0.96, base_h)

    n_cush = max(1, min(4, round(inner_w / 0.62)))  # one cushion: an armchair
    gap = 0.012
    cush_w = max(0.03, (inner_w - gap * (n_cush - 1)) / n_cush)
    cush_h = max(0.05, sz * 0.17)
    seat_top = -sz / 2 + leg_h + base_h + cush_h
    seat_y = -back_d / 2

    for i in range(n_cush):
        cx = -inner_w / 2 + cush_w / 2 + i * (cush_w + gap)
        _chamfer_box(obj, f'seat-{i}', mats, 'base', cx, seat_y, seat_top - cush_h / 2,
                     cush_w, seat_d * 0.96, cush_h, bevel=0.014)

    back_h = max(0.08, sz - leg_h - base_h)
    _prism(obj, 'back-frame', mats, 'dark',
           0, sy / 2 - back_d / 2, -sz / 2 + leg_h + base_h + back_h / 2,
           sx * 0.98, back_d, sx * 0.96, back_d * 0.78, back_h, shift_top_y=back_d * 0.08)

    pillow_h = max(0.06, sz / 2 - seat_top - 0.01)
    pillow_d = max(0.04, back_d * 0.65)
    for i in range(n_cush):
        cx = -inner_w / 2 + cush_w / 2 + i * (cush_w + gap)
        _chamfer_box(obj, f'pillow-{i}', mats, 'light',
                     cx, sy / 2 - back_d - pillow_d * 0.35, seat_top + pillow_h / 2,
                     cush_w * 0.96, pillow_d, pillow_h, bevel=0.016, pitch_x=-10.0)

    arm_h = max(0.06, min(sz - leg_h - base_h, cush_h + sz * 0.17))
    for dx in (-1, 1):
        _chamfer_box(obj, f'arm-{dx}', mats, 'base',
                     dx * (sx / 2 - arm_w / 2), -back_d * 0.12,
                     -sz / 2 + leg_h + base_h + arm_h / 2,
                     arm_w, sy - back_d * 0.35, arm_h, bevel=0.014)


def _bed(obj, mats):
    sx, sy, sz = obj['size_m']
    leg_h = max(0.025, sz * 0.08)
    rail_h = max(0.05, sz * 0.16)
    matt_h = max(0.07, sz * 0.21)
    hb_t = max(0.035, min(0.09, sy * 0.045))
    fb_t = max(0.028, min(0.06, sy * 0.03))
    post_w = max(0.035, min(sx, sy) * 0.04)

    for dx in (-1, 1):
        for dy in (-1, 1):
            _prism(obj, f'leg-{dx}-{dy}', mats, 'dark',
                   dx * (sx / 2 - post_w / 2), dy * (sy / 2 - post_w / 2),
                   -sz / 2 + leg_h / 2,
                   post_w * 0.7, post_w * 0.7, post_w, post_w, leg_h)

    frame_z = -sz / 2 + leg_h + rail_h / 2
    _box(obj, 'frame', mats, 'dark', 0, 0, frame_z, sx * 0.98, sy * 0.98, rail_h)

    # Headboard (+Y) with posts, cap rail, and recessed panel
    hb_h = max(0.10, sz - leg_h)
    hb_y = sy / 2 - hb_t / 2
    hb_z = -sz / 2 + leg_h + hb_h / 2
    _frame_box(obj, 'headboard-frame', mats, 'dark', 0, hb_y, hb_z,
               sx, hb_t, hb_h, post_w, max(0.03, sz * 0.05))
    _box(obj, 'headboard-panel', mats, 'base', 0, hb_y, hb_z,
         max(0.04, sx - 2 * post_w), hb_t * 0.55, max(0.04, hb_h - sz * 0.10))

    # Low footboard (-Y)
    fb_h = rail_h + matt_h * 0.55
    _box(obj, 'footboard', mats, 'dark', 0, -sy / 2 + fb_t / 2,
         -sz / 2 + leg_h + fb_h / 2, sx, fb_t, fb_h)

    # Mattress & folded duvet
    inner_len = max(0.1, sy - hb_t - fb_t)
    matt_y = (fb_t - hb_t) / 2
    matt_top = -sz / 2 + leg_h + rail_h + matt_h
    _chamfer_box(obj, 'mattress', mats, 'light', 0, matt_y, matt_top - matt_h / 2,
                 sx * 0.94, inner_len * 0.98, matt_h, bevel=0.015)

    duvet_len = inner_len * 0.62
    duvet_y = -sy / 2 + fb_t + duvet_len / 2 + 0.01
    duvet_h = max(0.025, matt_h * 0.22)
    _chamfer_box(obj, 'duvet', mats, 'base', 0, duvet_y, matt_top + duvet_h / 2 - 0.005,
                 sx * 0.96, duvet_len, duvet_h, bevel=0.01)
    # Folded turnover cuff
    cuff_len = max(0.06, inner_len * 0.11)
    _chamfer_box(obj, 'duvet-cuff', mats, 'light',
                 0, duvet_y + duvet_len / 2 - cuff_len / 2, matt_top + duvet_h * 0.85,
                 sx * 0.965, cuff_len, duvet_h * 0.7, bevel=0.008)

    # Pillows at headboard end
    n_pil = 1 if sx < 1.15 else 2
    pil_w = (sx * 0.84) / n_pil - (0.02 if n_pil == 2 else 0.0)
    pil_d = max(0.08, inner_len * 0.18)
    pil_h = max(0.04, matt_h * 0.35)
    pil_y = sy / 2 - hb_t - pil_d * 0.62
    for i in range(n_pil):
        px = 0.0 if n_pil == 1 else (-sx * 0.22 if i == 0 else sx * 0.22)
        _chamfer_box(obj, f'pillow-{i}', mats, 'light',
                     px, pil_y, matt_top + pil_h * 0.45,
                     pil_w, pil_d, pil_h, bevel=0.016, pitch_x=14.0)


def _cabinet(obj, mats):
    sx, sy, sz = obj['size_m']
    kick_h = min(0.10, max(0.025, sz * 0.07))
    top_t = min(0.04, max(0.015, sz * 0.03))
    body_h = max(0.04, sz - kick_h - top_t)
    body_d = sy * 0.92

    _box(obj, 'plinth', mats, 'dark', 0, sy * 0.02, -sz / 2 + kick_h / 2,
         sx * 0.92, body_d * 0.88, kick_h)
    _box(obj, 'carcass', mats, 'base', 0, sy * 0.02, -sz / 2 + kick_h + body_h / 2,
         sx * 0.96, body_d, body_h)
    _chamfer_box(obj, 'top', mats, 'dark', 0, 0, sz / 2 - top_t / 2,
                 sx, sy, top_t, bevel=0.006)

    front_y = -sy * 0.44 - max(0.008, sy * 0.025)
    front_t = max(0.014, sy * 0.045)
    has_drawer = sz >= 0.72
    drawer_h = body_h * 0.20 if has_drawer else 0.0
    doors_h = body_h - drawer_h - (0.014 if has_drawer else 0.0)
    doors_z = -sz / 2 + kick_h + doors_h / 2 + 0.004

    if has_drawer:
        dz = sz / 2 - top_t - drawer_h / 2 - 0.004
        dw = sx * 0.92
        _frame_box(obj, 'drawer-frame', mats, 'dark', 0, front_y, dz,
                   dw, front_t, drawer_h, max(0.02, dw * 0.05), max(0.018, drawer_h * 0.18))
        _box(obj, 'drawer-panel', mats, 'base', 0, front_y + front_t * 0.2, dz,
             dw * 0.90, front_t * 0.5, drawer_h * 0.65)
        _box(obj, 'drawer-pull', mats, 'accent', 0, front_y - front_t * 0.65, dz,
             min(0.16, dw * 0.28), max(0.012, sy * 0.03), max(0.012, drawer_h * 0.12))

    n_doors = 1 if sx < 0.52 else 2
    gap = max(0.012, sx * 0.018)
    door_w = max(0.04, (sx * 0.93 - gap * (n_doors - 1)) / n_doors)
    stile = max(0.022, door_w * 0.14)
    rail = max(0.022, doors_h * 0.07)

    for i in range(n_doors):
        dx = 0.0 if n_doors == 1 else (-1 if i == 0 else 1) * (door_w / 2 + gap / 2)
        _frame_box(obj, f'door-frame-{i}', mats, 'dark', dx, front_y, doors_z,
                   door_w, front_t, doors_h, stile, rail)
        _box(obj, f'door-panel-{i}', mats, 'base', dx, front_y + front_t * 0.2, doors_z,
             max(0.02, door_w - 2 * stile), front_t * 0.5, max(0.02, doors_h - 2 * rail))
        hx = dx + (door_w * 0.34 if n_doors == 1 else (1 if i == 0 else -1) * (door_w / 2 - stile * 0.65))
        _box(obj, f'handle-{i}', mats, 'accent', hx, front_y - front_t * 0.65,
             doors_z + doors_h * 0.12,
             max(0.012, sx * 0.018), max(0.014, sy * 0.035), min(0.18, doors_h * 0.22))


def _counter(obj, mats):
    sx, sy, sz = obj['size_m']
    kick_h = min(0.10, max(0.025, sz * 0.07))
    top_t = min(0.05, max(0.02, sz * 0.04))
    body_h = max(0.04, sz - kick_h - top_t)
    _box(obj, 'plinth', mats, 'dark', 0, 0, -sz / 2 + kick_h / 2, sx * 0.94, sy * 0.80, kick_h)
    _box(obj, 'body', mats, 'base', 0, 0, -sz / 2 + kick_h + body_h / 2, sx * 0.97, sy * 0.88, body_h)
    _chamfer_box(obj, 'top', mats, 'dark', 0, 0, sz / 2 - top_t / 2, sx, sy, top_t, bevel=0.008)


def _shelf(obj, mats):
    sx, sy, sz = obj['size_m']
    post = max(0.026, min(sx, sy) * 0.055)
    shelf_t = max(0.02, sz * 0.024)

    for dx in (-1, 1):
        for dy in (-1, 1):
            _box(obj, f'post-{dx}-{dy}', mats, 'dark',
                 dx * (sx / 2 - post / 2), dy * (sy / 2 - post / 2), 0, post, post, sz)

    # Thin open-friendly back panel
    _box(obj, 'back', mats, 'dark', 0, sy / 2 - 0.008, 0, sx * 0.98, 0.014, sz * 0.98)

    # Bottom plinth shelf, 3 middle shelves, and top cap shelf
    z_levels = [
        -sz / 2 + sz * 0.05,
        -sz / 2 + sz * 0.28,
        -sz / 2 + sz * 0.51,
        -sz / 2 + sz * 0.74,
        sz / 2 - shelf_t / 2,
    ]
    for idx, z in enumerate(z_levels):
        w = sx if idx == len(z_levels) - 1 else max(0.04, sx - post * 0.8)
        d = sy if idx == len(z_levels) - 1 else max(0.04, sy - post * 0.8)
        _box(obj, f'shelf-{idx}', mats, 'base', 0, 0, z, w, d, shelf_t)
        # Side ladder rails keep side profile articulated while remaining see-through
        for dx in (-1, 1):
            _box(obj, f'side-rail-{idx}-{dx}', mats, 'dark',
                 dx * (sx / 2 - post / 2), 0, z, post * 0.7, max(0.04, sy - post), shelf_t * 0.9)

    # Light book/box accents on two middle shelves so it reads immediately as a bookshelf
    if sx >= 0.45 and sz >= 0.8:
        book_h = sz * 0.15
        book_d = sy * 0.65
        for shelf_idx, x_sign in ((1, -1), (2, 1)):
            bz = z_levels[shelf_idx] + shelf_t / 2 + book_h / 2
            bx = x_sign * (sx * 0.24)
            _box(obj, f'books-a-{shelf_idx}', mats, 'light',
                 bx, -sy * 0.05, bz, sx * 0.14, book_d, book_h)
            _box(obj, f'books-b-{shelf_idx}', mats, 'accent',
                 bx + x_sign * (sx * 0.09), -sy * 0.03, bz - book_h * 0.06,
                 sx * 0.06, book_d * 0.92, book_h * 0.88)


def _monitor(obj, mats):
    sx, sy, sz = obj['size_m']
    base_h = max(0.012, sz * 0.04)
    screen_h = sz * 0.68
    screen_z = sz / 2 - screen_h / 2
    head_d = max(0.024, min(0.055, sy * 0.26))
    bezel = max(0.012, min(sx, screen_h) * 0.045)
    chin = bezel * 1.65

    front_y = -sy * 0.12
    _frame_box(obj, 'bezel', mats, 'dark', 0, front_y, screen_z,
               sx, head_d * 0.45, screen_h, bezel, bezel, bottom_border=chin)
    inner_w = max(0.04, sx - 2 * bezel)
    inner_h = max(0.04, screen_h - bezel - chin)
    inner_z = screen_z + (chin - bezel) / 2
    _box(obj, 'screen', mats, 'light', 0, front_y + head_d * 0.08, inner_z,
         inner_w, head_d * 0.25, inner_h)
    # Rear housing tapering away from the screen: pitch_x=-90 turns the prism's z into +y (depth), its y into height
    rear_d = head_d * 0.72
    _prism(obj, 'rear-housing', mats, 'dark',
           0, front_y + head_d * 0.20 + rear_d / 2, screen_z,
           sx * 0.94, screen_h * 0.92, sx * 0.68, screen_h * 0.64, rear_d,
           pitch_x=-90.0)

    stand_h = max(0.04, sz - base_h - screen_h * 0.45)
    _prism(obj, 'stand', mats, 'base',
           0, sy * 0.12, -sz / 2 + base_h + stand_h / 2,
           sx * 0.13, sy * 0.22, sx * 0.10, sy * 0.16, stand_h, shift_top_y=-sy * 0.14)
    _chamfer_box(obj, 'base', mats, 'base', 0, 0, -sz / 2 + base_h / 2,
                 sx * 0.42, sy * 0.86, base_h, bevel=min(0.006, base_h * 0.35))


def _batten(obj, mats):
    sx, sy, sz = obj['size_m']
    cap_w = max(0.02, min(0.06, sx * 0.04))
    spine_h = max(0.012, sz * 0.35)
    tube_h = max(0.014, sz - spine_h)
    _box(obj, 'spine', mats, 'dark', 0, 0, sz / 2 - spine_h / 2,
         sx, max(0.025, sy * 0.42), spine_h)
    _box(obj, 'diffuser', mats, 'light', 0, 0, -sz / 2 + tube_h / 2,
         max(0.04, sx - 2 * cap_w), max(0.02, sy * 0.34), tube_h)
    for dx in (-1, 1):
        _box(obj, f'endcap-{dx}', mats, 'dark',
             dx * (sx / 2 - cap_w / 2), 0, -sz / 2 + tube_h / 2,
             cap_w, max(0.026, sy * 0.44), tube_h)


def _lamp(obj, mats):
    sx, sy, sz = obj['size_m']
    radius = min(sx, sy) / 2
    base_h = max(0.018, sz * 0.065)
    shade_h = sz * 0.34
    pole_h = max(0.04, sz - base_h - shade_h * 0.85)

    _cyl(obj, 'base-lower', mats, 'dark', 0, 0, -sz / 2 + base_h * 0.35,
         radius * 0.68, base_h * 0.7)
    _cyl(obj, 'base-upper', mats, 'base', 0, 0, -sz / 2 + base_h * 0.85,
         radius * 0.45, base_h * 0.3)
    _cyl(obj, 'pole', mats, 'base', 0, 0, -sz / 2 + base_h + pole_h / 2,
         max(0.008, radius * 0.09), pole_h)
    _cyl(obj, 'socket', mats, 'dark', 0, 0, -sz / 2 + base_h + pole_h,
         max(0.014, radius * 0.16), max(0.02, sz * 0.05))

    shade_z = sz / 2 - shade_h / 2
    r_bot = radius * 0.96
    r_top = radius * 0.50
    _cone(obj, 'shade', mats, 'light', 0, 0, shade_z, r_bot, r_top, shade_h)
    rim_h = max(0.008, shade_h * 0.06)
    _cyl(obj, 'rim-bot', mats, 'dark', 0, 0, shade_z - shade_h / 2 + rim_h / 2,
         r_bot * 1.01, rim_h)
    _cyl(obj, 'rim-top', mats, 'dark', 0, 0, shade_z + shade_h / 2 - rim_h / 2,
         r_top * 1.02, rim_h)


def _tray(obj, mats):
    sx, sy, sz = obj['size_m']
    rail_t = max(0.014, min(sx, sz) * 0.14)
    flange_w = max(0.022, min(sx * 0.14, sz * 0.45))
    rail_h = max(0.035, sz)

    # C-channel side rails (web + top & bottom inward flanges)
    for dx in (-1, 1):
        wx = dx * (sx / 2 - rail_t / 2)
        fx = dx * (sx / 2 - flange_w / 2)
        _box(obj, f'web-{dx}', mats, 'dark', wx, 0, 0, rail_t, sy, rail_h)
        _box(obj, f'flange-top-{dx}', mats, 'dark', fx, 0, rail_h / 2 - rail_t / 2,
             flange_w, sy, rail_t)
        _box(obj, f'flange-bot-{dx}', mats, 'dark', fx, 0, -rail_h / 2 + rail_t / 2,
             flange_w, sy, rail_t)

    span = max(0.04, sx - 2 * rail_t)
    count = max(2, min(24, round(sy / 0.32)))
    rung = max(0.018, span * 0.045)
    for index in range(count):
        y = -sy / 2 + sy * (index + 0.5) / count
        _box(obj, f'rung-{index}', mats, 'base', 0, y, -rail_h / 2 + rail_t * 1.4,
             span, rung, max(0.014, rail_h * 0.22))


def _extinguisher(obj, mats):
    sx, sy, sz = obj['size_m']
    radius = min(sx, sy) / 2
    skirt_h = max(0.015, sz * 0.05)
    cyl_h = sz * 0.62
    dome_h = sz * 0.13
    head_h = max(0.03, sz - skirt_h - cyl_h - dome_h)

    _cyl(obj, 'skirt', mats, 'dark', 0, 0, -sz / 2 + skirt_h / 2, radius * 0.88, skirt_h)
    _cyl(obj, 'tank', mats, 'base', 0, 0, -sz / 2 + skirt_h + cyl_h / 2, radius * 0.86, cyl_h)
    _cone(obj, 'shoulder', mats, 'base', 0, 0, -sz / 2 + skirt_h + cyl_h + dome_h / 2,
          radius * 0.86, radius * 0.28, dome_h)

    neck_z = -sz / 2 + skirt_h + cyl_h + dome_h + head_h * 0.4
    _cyl(obj, 'valve', mats, 'dark', 0, 0, neck_z, radius * 0.24, head_h * 0.8)
    _cyl(obj, 'gauge', mats, 'light', 0, -radius * 0.28, neck_z,
         max(0.01, radius * 0.16), 0.012, axis='Y')
    _box(obj, 'lever-top', mats, 'dark', radius * 0.28, 0, sz / 2 - head_h * 0.18,
         radius * 0.95, radius * 0.22, head_h * 0.18, roll_y=-14.0)
    _box(obj, 'lever-bot', mats, 'dark', radius * 0.25, 0, sz / 2 - head_h * 0.42,
         radius * 0.85, radius * 0.20, head_h * 0.16)

    # Vertical side discharge hose & flared horn nozzle
    hose_x = radius * 0.90
    hose_h = cyl_h * 0.72
    _cyl(obj, 'hose', mats, 'dark', hose_x, 0, -sz / 2 + skirt_h + cyl_h * 0.55,
         max(0.008, radius * 0.10), hose_h)
    _cone(obj, 'nozzle', mats, 'dark', hose_x, 0, -sz / 2 + skirt_h + cyl_h * 0.16,
          max(0.015, radius * 0.22), max(0.009, radius * 0.11), cyl_h * 0.18)


def _plant(obj, mats):
    sx, sy, sz = obj['size_m']
    radius = min(sx, sy) / 2
    pot_h = sz * 0.30
    rim_h = max(0.018, pot_h * 0.16)

    _cone(obj, 'pot', mats, 'base', 0, 0, -sz / 2 + pot_h / 2,
          radius * 0.44, radius * 0.62, pot_h)
    _cyl(obj, 'pot-rim', mats, 'dark', 0, 0, -sz / 2 + pot_h - rim_h / 2,
         radius * 0.66, rim_h)
    _cyl(obj, 'soil', mats, 'accent', 0, 0, -sz / 2 + pot_h - rim_h * 0.4,
         radius * 0.58, rim_h * 0.4)

    # Central woody stem + angled branches
    stem_h = sz * 0.38
    _cyl(obj, 'stem', mats, 'dark', 0, 0, -sz / 2 + pot_h + stem_h * 0.4,
         max(0.01, radius * 0.08), stem_h)

    # Multi-tuft organic foliage canopy
    crown_r = radius * 0.46
    _sphere(obj, 'foliage-crown', mats, 'light', 0, 0, sz / 2 - crown_r, crown_r, subdivisions=1)
    tufts = [
        (0.42, 0.22, 0.12, 0.38, 'base'),
        (-0.40, 0.26, 0.08, 0.36, 'light'),
        (0.18, -0.44, 0.10, 0.37, 'light'),
        (-0.32, -0.34, 0.04, 0.35, 'base'),
        (0.05, 0.44, 0.06, 0.34, 'light'),
    ]
    for idx, (ox, oy, oz, tr, mat_key) in enumerate(tufts):
        r_tuft = radius * tr
        z_tuft = min(sz / 2 - r_tuft, sz * oz)
        _sphere(obj, f'foliage-{idx}', mats, mat_key,
                radius * ox, radius * oy, z_tuft, r_tuft, subdivisions=1)


def _generic(obj, mats):
    sx, sy, sz = obj['size_m']
    if min(sx, sy) < 0.08 or sz < 0.1:
        _chamfer_box(obj, 'plate', mats, 'base', 0, 0, 0,
                     sx, sy, max(0.015, sz), bevel=0.005)
    elif abs(sx - sy) < 0.05 and min(sx, sy) < 0.6:
        cap_h = max(0.015, sz * 0.08)
        _cyl(obj, 'cylinder', mats, 'base', 0, 0, 0, sx / 2 * 0.96, sz)
        _cyl(obj, 'cap-bot', mats, 'dark', 0, 0, -sz / 2 + cap_h / 2, sx / 2, cap_h)
        _cyl(obj, 'cap-top', mats, 'dark', 0, 0, sz / 2 - cap_h / 2, sx / 2, cap_h)
    else:
        _chamfer_box(obj, 'mass', mats, 'base', 0, 0, 0, sx, sy, sz, bevel=0.012)


def _wheelchair(obj, mats):
    """A wheelchair silhouette: two large rear wheels, casters, seat, back and push handles."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    rear_r = max(0.12, min(sz * 0.32, sy * 0.28))
    front_r = rear_r * 0.55
    tire = max(0.03, min(0.07, sx * 0.08))
    rear_y = sy * 0.12
    front_y = -sy * 0.32

    for side in (-1, 1):
        x = side * (sx / 2 - tire / 2)
        _cyl(obj, f'wheel-rear-{side}', mats, 'dark', x, rear_y, z0 + rear_r,
             rear_r, tire, axis='X')
        _cyl(obj, f'hub-rear-{side}', mats, 'light', x + side * tire * 0.35, rear_y,
             z0 + rear_r, rear_r * 0.45, 0.012, axis='X')
        _cyl(obj, f'wheel-front-{side}', mats, 'dark', x, front_y, z0 + front_r,
             front_r, tire * 0.8, axis='X')

    seat_z = z0 + rear_r * 1.55
    seat_t = max(0.04, sz * 0.06)
    _chamfer_box(obj, 'seat', mats, 'base', 0, -sy * 0.02, seat_z,
                 sx * 0.72, sy * 0.42, seat_t, bevel=0.008)
    back_z = seat_z + sz * 0.26
    _chamfer_box(obj, 'back', mats, 'base', 0, sy * 0.20, back_z,
                 sx * 0.72, max(0.04, sy * 0.07), sz * 0.46, bevel=0.01, pitch_x=-8.0)

    for side in (-1, 1):
        x = side * sx * 0.32
        _box(obj, f'frame-{side}', mats, 'dark', x, sy * 0.02, (z0 + rear_r + seat_z) / 2,
             0.04, sy * 0.70, 0.04)
        _box(obj, f'push-handle-{side}', mats, 'dark', x, sy * 0.30, back_z + sz * 0.16,
             0.04, 0.04, sz * 0.12)
        _box(obj, f'footrest-{side}', mats, 'dark', side * sx * 0.22, -sy * 0.38,
             z0 + front_r * 0.7, sx * 0.22, sy * 0.18, 0.04)


def _spool(obj, mats):
    sx, sy, sz = obj['size_m']
    radius = min(sy, sz) / 2
    flange_t = max(0.018, sx * 0.08)
    _cyl(obj, 'core', mats, 'light', 0, 0, 0, radius * 0.68, max(0.02, sx - 2 * flange_t), axis='X')
    for dx in (-1, 1):
        fx = dx * (sx / 2 - flange_t / 2)
        _cyl(obj, f'flange-{dx}', mats, 'dark', fx, 0, 0, radius, flange_t, axis='X')
        _cyl(obj, f'hub-{dx}', mats, 'accent',
             dx * (sx / 2 - flange_t * 0.4), 0, 0, radius * 0.24, flange_t * 1.2, axis='X')
