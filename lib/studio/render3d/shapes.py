"""Engine-neutral sketch geometry: room objects, car cabin and mannequins as world-space meshes.

Builders draw through _link_mesh_object, which records Mesh objects; engines only render the result.
Materials are plain linear RGB tuples. Groups name the anchor object a mesh belongs to, for culling.
"""
import functools
import math
import threading
from contextlib import contextmanager

from lib.studio.render3d.scene import Mesh, Scene, View

_SINK: list[Mesh] | None = None
_LOCK = threading.Lock()


@contextmanager
def _collect():
    """Gather every mesh the builders link while the block runs; one builder at a time."""
    global _SINK
    with _LOCK:
        _SINK = []
        try:
            yield _SINK
        finally:
            _SINK = None


def _make_material(name, rgb):
    return tuple(rgb)


TONES = ('base', 'dark', 'light', 'accent', 'glass')  # an object's materials (_build_objects)
GLASS_OPACITY = 0.3  # window panes: the room beyond shows through (a panoramic window drew as a solid wall)


def _link_mesh_object(name, verts, faces, location, material, yaw_degrees=0.0):
    a = math.radians(yaw_degrees)
    c, s = math.cos(a), math.sin(a)
    mesh = Mesh(name, [(location[0] + x * c - y * s, location[1] + x * s + y * c, location[2] + z) for x, y, z in verts],
                [tuple(f) for f in faces], tuple(material[:3]), opacity=material[3] if len(material) > 3 else 1.0)
    _SINK.append(mesh)
    return mesh


CREATED: dict[str, list] = {}


def _shade(rgb, factor):
    return tuple(min(1.0, max(0.0, c * factor)) for c in rgb)


def _local(center, yaw_degrees, lx, ly, lz):
    angle = math.radians(yaw_degrees)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    return (center[0] + lx * cos_a - ly * sin_a,
            center[1] + lx * sin_a + ly * cos_a,
            center[2] + lz)


def _rotate_xyz(x, y, z, pitch_x=0.0, roll_y=0.0):
    if pitch_x:
        ax = math.radians(pitch_x)
        ca, sa = math.cos(ax), math.sin(ax)
        y, z = y * ca - z * sa, y * sa + z * ca
    if roll_y:
        ay = math.radians(roll_y)
        cb, sb = math.cos(ay), math.sin(ay)
        x, z = x * cb + z * sb, -x * sb + z * cb
    return (x, y, z)


def _prism_geom(sx_bot, sy_bot, sx_top, sy_top, sz,
                shift_top_x=0.0, shift_top_y=0.0, pitch_x=0.0, roll_y=0.0):
    bx, by = max(0.004, sx_bot) / 2, max(0.004, sy_bot) / 2
    tx, ty = max(0.004, sx_top) / 2, max(0.004, sy_top) / 2
    hz = max(0.004, sz) / 2
    raw = [
        (-bx, -by, -hz),
        (bx, -by, -hz),
        (bx, by, -hz),
        (-bx, by, -hz),
        (-tx + shift_top_x, -ty + shift_top_y, hz),
        (tx + shift_top_x, -ty + shift_top_y, hz),
        (tx + shift_top_x, ty + shift_top_y, hz),
        (-tx + shift_top_x, ty + shift_top_y, hz),
    ]
    verts = [_rotate_xyz(x, y, z, pitch_x, roll_y) for (x, y, z) in raw]
    faces = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return verts, faces


def _chamfer_geom(sx, sy, sz, bevel=0.012, pitch_x=0.0, roll_y=0.0):
    sx, sy, sz = max(0.004, sx), max(0.004, sy), max(0.004, sz)
    b = min(bevel, sx * 0.22, sy * 0.22, sz * 0.28)
    if b < 0.002:
        return _prism_geom(sx, sy, sx, sy, sz, pitch_x=pitch_x, roll_y=roll_y)

    hx, hy, hz = sx / 2, sy / 2, sz / 2
    ix, iy, iz = hx - b, hy - b, hz - b
    raw = [
        (-ix, -iy, -hz), (ix, -iy, -hz), (ix, iy, -hz), (-ix, iy, -hz),
        (-hx, -hy, -iz), (hx, -hy, -iz), (hx, hy, -iz), (-hx, hy, -iz),
        (-hx, -hy, iz), (hx, -hy, iz), (hx, hy, iz), (-hx, hy, iz),
        (-ix, -iy, hz), (ix, -iy, hz), (ix, iy, hz), (-ix, iy, hz),
    ]
    verts = [_rotate_xyz(x, y, z, pitch_x, roll_y) for (x, y, z) in raw]
    faces = [
        (0, 3, 2, 1),
        (12, 13, 14, 15),
        (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        (4, 5, 9, 8), (5, 6, 10, 9), (6, 7, 11, 10), (7, 4, 8, 11),
        (8, 9, 13, 12), (9, 10, 14, 13), (10, 11, 15, 14), (11, 8, 12, 15),
    ]
    return verts, faces


def _frustum_geom(radius1, radius2, depth, segments=20, axis='Z'):
    r1 = max(0.0, radius1)
    r2 = max(0.0, radius2)
    hz = max(0.004, depth) / 2
    n = max(6, segments)

    def _orient(px, py, pz):
        if axis == 'X':
            return (pz, py, -px)
        if axis == 'Y':
            return (px, pz, -py)
        return (px, py, pz)

    verts = []
    faces = []
    if r1 > 1e-5 and r2 > 1e-5:
        for i in range(n):
            a = 2 * math.pi * i / n
            ca, sa = math.cos(a), math.sin(a)
            verts.append(_orient(ca * r1, sa * r1, -hz))
        for i in range(n):
            a = 2 * math.pi * i / n
            ca, sa = math.cos(a), math.sin(a)
            verts.append(_orient(ca * r2, sa * r2, hz))
        faces.append(tuple(range(n - 1, -1, -1)))
        faces.append(tuple(range(n, 2 * n)))
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, n + j, n + i))
    elif r1 > 1e-5:
        for i in range(n):
            a = 2 * math.pi * i / n
            verts.append(_orient(math.cos(a) * r1, math.sin(a) * r1, -hz))
        verts.append(_orient(0.0, 0.0, hz))
        apex = n
        faces.append(tuple(range(n - 1, -1, -1)))
        for i in range(n):
            j = (i + 1) % n
            faces.append((i, j, apex))
    else:
        verts.append(_orient(0.0, 0.0, -hz))
        for i in range(n):
            a = 2 * math.pi * i / n
            verts.append(_orient(math.cos(a) * r2, math.sin(a) * r2, hz))
        faces.append(tuple(range(1, n + 1)))
        for i in range(n):
            j = (i + 1) % n
            faces.append((0, 1 + j, 1 + i))
    return verts, faces


def _icosphere_geom(radius, subdivisions=1):
    r = max(0.005, radius)
    t = (1.0 + math.sqrt(5.0)) / 2.0
    raw_verts = [
        (-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0),
        (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
        (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1),
    ]
    verts = []
    for x, y, z in raw_verts:
        length = math.sqrt(x * x + y * y + z * z)
        verts.append((x / length, y / length, z / length))

    faces = [
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11),
        (1, 5, 9), (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8),
        (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9),
        (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1),
    ]
    for _ in range(subdivisions):
        mid_cache = {}
        new_faces = []

        def _mid(i1, i2):
            key = (min(i1, i2), max(i1, i2))
            if key not in mid_cache:
                v1, v2 = verts[i1], verts[i2]
                mx, my, mz = (v1[0] + v2[0]) / 2, (v1[1] + v2[1]) / 2, (v1[2] + v2[2]) / 2
                length = math.sqrt(mx * mx + my * my + mz * mz)
                mid_cache[key] = len(verts)
                verts.append((mx / length, my / length, mz / length))
            return mid_cache[key]

        for a, b, c in faces:
            ab = _mid(a, b)
            bc = _mid(b, c)
            ca = _mid(c, a)
            new_faces.extend([(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)])
        faces = new_faces

    scaled = [(x * r, y * r, z * r) for (x, y, z) in verts]
    return scaled, faces


def _limb_geom(p0, p1, r0, r1, segments=12):
    """Closed tapered tube from p0 (radius r0) to p1 (radius r1), outward-wound; ([], []) for a zero length."""
    w = [b - a for a, b in zip(p0, p1)]
    length = math.hypot(*w)
    if length < 1e-5:
        return [], []
    w = [c / length for c in w]
    ref = (0.0, 0.0, 1.0) if abs(w[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = (ref[1] * w[2] - ref[2] * w[1], ref[2] * w[0] - ref[0] * w[2], ref[0] * w[1] - ref[1] * w[0])
    u = [c / math.hypot(*u) for c in u]
    v = (w[1] * u[2] - w[2] * u[1], w[2] * u[0] - w[0] * u[2], w[0] * u[1] - w[1] * u[0])  # u, v, w right-handed
    n = max(6, segments)
    verts = [tuple(b + r * (math.cos(a) * uc + math.sin(a) * vc) for b, uc, vc in zip(base, u, v))
             for base, r in ((p0, max(0.003, r0)), (p1, max(0.003, r1)))
             for a in (2 * math.pi * i / n for i in range(n))]
    return verts, [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n)),
                   *((i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n))]


def _add_box(name, center, size, material, yaw_degrees=0.0):
    verts, faces = _prism_geom(size[0], size[1], size[0], size[1], size[2])
    return _link_mesh_object(name, verts, faces, center, material, yaw_degrees)


def _box(obj, name, mats, mat, lx, ly, lz, sx, sy, sz, pitch_x=0.0, roll_y=0.0):
    verts, faces = _prism_geom(sx, sy, sx, sy, sz, pitch_x=pitch_x, roll_y=roll_y)
    created = _link_mesh_object(
        f"{obj['id']}-{name}",
        verts,
        faces,
        _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz),
        mats[mat],
        obj['yaw_degrees'],
    )
    CREATED.setdefault(obj['id'], []).append(created)
    return created


def _chamfer_box(obj, name, mats, mat, lx, ly, lz, sx, sy, sz,
                 bevel=0.012, pitch_x=0.0, roll_y=0.0):
    verts, faces = _chamfer_geom(sx, sy, sz, bevel=bevel, pitch_x=pitch_x, roll_y=roll_y)
    created = _link_mesh_object(
        f"{obj['id']}-{name}",
        verts,
        faces,
        _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz),
        mats[mat],
        obj['yaw_degrees'],
    )
    CREATED.setdefault(obj['id'], []).append(created)
    return created


def _prism(obj, name, mats, mat, lx, ly, lz, sx_bot, sy_bot, sx_top, sy_top, sz,
           shift_top_x=0.0, shift_top_y=0.0, pitch_x=0.0, roll_y=0.0):
    verts, faces = _prism_geom(
        sx_bot, sy_bot, sx_top, sy_top, sz,
        shift_top_x=shift_top_x, shift_top_y=shift_top_y,
        pitch_x=pitch_x, roll_y=roll_y,
    )
    created = _link_mesh_object(
        f"{obj['id']}-{name}",
        verts,
        faces,
        _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz),
        mats[mat],
        obj['yaw_degrees'],
    )
    CREATED.setdefault(obj['id'], []).append(created)
    return created


def _cyl(obj, name, mats, mat, lx, ly, lz, radius, depth, axis='Z', segments=20):
    r = max(0.005, radius)
    verts, faces = _frustum_geom(r, r, depth, segments=segments, axis=axis)
    created = _link_mesh_object(
        f"{obj['id']}-{name}",
        verts,
        faces,
        _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz),
        mats[mat],
        obj['yaw_degrees'],
    )
    CREATED.setdefault(obj['id'], []).append(created)
    return created


def _cone(obj, name, mats, mat, lx, ly, lz, radius1, radius2, depth,
          axis='Z', segments=20):
    verts, faces = _frustum_geom(radius1, radius2, depth, segments=segments, axis=axis)
    created = _link_mesh_object(
        f"{obj['id']}-{name}",
        verts,
        faces,
        _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz),
        mats[mat],
        obj['yaw_degrees'],
    )
    CREATED.setdefault(obj['id'], []).append(created)
    return created


def _sphere(obj, name, mats, mat, lx, ly, lz, radius, subdivisions=1):
    verts, faces = _icosphere_geom(radius, subdivisions=subdivisions)
    created = _link_mesh_object(
        f"{obj['id']}-{name}",
        verts,
        faces,
        _local(obj['center_m'], obj['yaw_degrees'], lx, ly, lz),
        mats[mat],
        obj['yaw_degrees'],
    )
    CREATED.setdefault(obj['id'], []).append(created)
    return created


def _frame_box(obj, name, mats, mat, lx, ly, lz, sx, sy, sz,
               border_x, border_z, bottom_border=None):
    """4-bar perimeter frame in the X-Z plane with clean stepped joints."""
    bx = min(sx * 0.42, max(0.008, border_x))
    bz_top = min(sz * 0.42, max(0.008, border_z))
    bz_bot = min(sz * 0.42, max(0.008, bottom_border if bottom_border is not None else border_z))
    inner_h = max(0.006, sz - bz_top - bz_bot)
    inner_z = lz + (bz_bot - bz_top) / 2
    _box(obj, f'{name}-top', mats, mat, lx, ly, lz + sz / 2 - bz_top / 2, sx, sy, bz_top)
    _box(obj, f'{name}-bot', mats, mat, lx, ly, lz - sz / 2 + bz_bot / 2, sx, sy, bz_bot)
    _box(obj, f'{name}-left', mats, mat, lx - sx / 2 + bx / 2, ly, inner_z, bx, sy, inner_h)
    _box(obj, f'{name}-right', mats, mat, lx + sx / 2 - bx / 2, ly, inner_z, bx, sy, inner_h)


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


def _tube(obj, name, mats, mat, p0, p1, r0, r1, segments=10):
    verts, faces = _limb_geom(p0, p1, r0, r1, segments)
    created = _link_mesh_object(f"{obj['id']}-{name}", verts, faces, obj['center_m'], mats[mat], obj['yaw_degrees'])
    CREATED.setdefault(obj['id'], []).append(created)
    return created


SWIVEL_SEAT_M = 0.47  # seat top over the floor: a mannequin sits at 0.45 (room_blocking._mannequin)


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


def _tiered_seats(obj, mats):
    """A seating block in rows (`tiers`: rows, rise per row): a riser under each row stepping up from the front (-y),
    a bench seat and a back on each tread, armrests marking the seats."""
    rows, rise = obj['tiers']
    sx, sy, sz = obj['size_m']
    z0, tread = -sz / 2, sy / rows
    seat_h, seat_t = 0.45, 0.05
    for i in range(rows):
        y0, step = -sy / 2 + i * tread, i * rise
        if step > 0:
            _box(obj, f'riser-{i}', mats, 'dark', 0, y0 + tread / 2, z0 + step / 2, sx, tread, step)
        _chamfer_box(obj, f'row-seat-{i}', mats, 'base', 0, y0 + tread * 0.5, z0 + step + seat_h - seat_t / 2,
                     sx * 0.98, tread * 0.45, seat_t, bevel=0.008)
        _box(obj, f'row-front-{i}', mats, 'dark', 0, y0 + tread * 0.3, z0 + step + (seat_h - seat_t) / 2,
             sx * 0.98, 0.04, seat_h - seat_t)
        _box(obj, f'row-back-{i}', mats, 'base', 0, y0 + tread * 0.76, z0 + step + seat_h + 0.2,
             sx * 0.98, 0.05, 0.4)
        for k in range(1, max(1, round(sx / 0.55))):  # an armrest between seats: the row reads as chairs
            _box(obj, f'arm-{i}-{k}', mats, 'dark', -sx / 2 + k * sx / max(1, round(sx / 0.55)),
                 y0 + tread * 0.52, z0 + step + seat_h + 0.12, 0.04, tread * 0.4, 0.05)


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


def _window(obj, mats):
    sx, sy, sz = obj['size_m']
    sill_h = max(0.022, sz * 0.045)
    frame = max(0.035, min(sx, sz) * 0.055)
    sash = max(0.022, frame * 0.65)
    win_h = max(0.06, sz - sill_h)
    win_z = -sz / 2 + sill_h + win_h / 2

    _chamfer_box(obj, 'sill', mats, 'dark', 0, 0, -sz / 2 + sill_h / 2,
                 sx, sy, sill_h, bevel=min(0.006, sill_h * 0.25))
    _frame_box(obj, 'casing', mats, 'dark', 0, 0, win_z,
               sx * 0.96, sy * 0.84, win_h, frame, frame)
    inner_w = max(0.04, sx * 0.96 - 2 * frame)
    inner_h = max(0.04, win_h - 2 * frame)
    _frame_box(obj, 'sash', mats, 'base', 0, 0, win_z,
               inner_w, sy * 0.55, inner_h, sash, sash)

    glass_w = max(0.02, inner_w - 2 * sash)
    glass_h = max(0.02, inner_h - 2 * sash)
    _box(obj, 'glass', mats, 'glass', 0, 0, win_z,
         glass_w, max(0.008, sy * 0.16), glass_h)
    _box(obj, 'mullion-v', mats, 'dark', 0, 0, win_z,
         max(0.015, frame * 0.45), sy * 0.45, glass_h)
    _box(obj, 'mullion-h', mats, 'dark', 0, 0, win_z + glass_h * 0.12,
         glass_w, sy * 0.42, max(0.015, frame * 0.4))


DOOR_TURN = {'ajar': 30.0, 'open': 90.0, 'folded': 172.0}  # hinged leaf, degrees from closed
DOOR_SHOWN = {'ajar': 0.5, 'open': 0.0, 'folded': 0.0}       # pocket/roll-up: share of the opening still covered


def _door(obj, mats):
    """Frame plus the leaf its mechanism (`opens`) and `leaf_state` put there.

    Built along the wall (u, hinge_sign end = +/-) and into the room (v, `inward`); an open or missing
    leaf shows a dark void, so a doorway reads as an opening, not a closed door; an interior doorway shows the room
    beyond it.
    """
    sx, sy, sz = obj['size_m']
    nx, ny = obj.get('inward') or ((0, 1) if sx >= sy else (1, 0))
    ux, uy = (1.0, 0.0) if ny else (0.0, 1.0)
    run, thick = (sx, sy) if ny else (sy, sx)
    s = -uy * nx + ux * ny                       # +1 when the frame's local +y points into the room
    cx, cy, cz = obj['center_m']
    frame_obj = {'id': obj['id'], 'center_m': obj['center_m'], 'yaw_degrees': math.degrees(math.atan2(uy, ux))}
    opens, state = obj.get('opens') or 'inward', obj.get('leaf_state') or 'closed'
    hs = obj.get('hinge_sign') or -1

    frame = max(0.045, min(run, sz) * 0.055)
    thresh_h = max(0.012, sz * 0.012)
    leaf_w, leaf_h = max(0.06, run - 2 * frame), max(0.08, sz - frame - thresh_h)
    leaf_z = -sz / 2 + thresh_h + leaf_h / 2
    leaf_d = max(0.024, min(0.06, thick * 0.48))
    top = sz / 2 - frame

    def part(name, mat, u, v, z, wu, wv, h, **kw):
        _box(frame_obj, name, mats, mat, u, s * v, z, wu, wv, h, **kw)

    def leaf(name, width, u0, free, turn=0.0, out=False, v0=0.0, start=None, hinges=True):
        """A leaf from (u0, v0) or world `start`, toward its free end `free` (+/-u), turned into the room (away if out)."""
        t = math.radians(turn)
        du, dv = free * math.cos(t), (-1 if out else 1) * math.sin(t)
        wx, wy = du * ux + dv * nx, du * uy + dv * ny
        bx, by = start or (cx + u0 * ux + v0 * nx, cy + u0 * uy + v0 * ny)
        lo = {'id': obj['id'], 'center_m': (bx + wx * width / 2, by + wy * width / 2, cz),
              'yaw_degrees': math.degrees(math.atan2(wy, wx))}
        if obj.get('glazed'):  # a pane in a stile frame: who stands behind it shows through
            stile = max(0.04, width * 0.08)
            _frame_box(lo, f'{name}-stiles', mats, 'base', 0, 0, leaf_z, width, leaf_d, leaf_h, stile, stile)
            _box(lo, f'{name}-pane', mats, 'glass', 0, 0, leaf_z, width - 2 * stile, leaf_d * 0.3, leaf_h - 2 * stile)
        else:
            _box(lo, f'{name}-panel', mats, 'base', 0, 0, leaf_z, width, leaf_d, leaf_h)
            _frame_box(lo, f'{name}-molding', mats, 'light', 0, 0, leaf_z + leaf_h * 0.05, width * 0.64,
                       leaf_d + 0.012, leaf_h * 0.7, max(0.018, width * 0.04), max(0.018, leaf_h * 0.02))
        lever_x = width / 2 - min(0.09, width * 0.2)
        _box(lo, f'{name}-lever', mats, 'accent', lever_x, 0, leaf_z - leaf_h * 0.04, min(0.11, width * 0.3),
             leaf_d + 0.05, 0.02)
        for i, fz in enumerate((0.38, 0.0, -0.38) if hinges else ()):
            _box(lo, f'{name}-hinge-{i}', mats, 'accent', -width / 2 + 0.02, 0, leaf_z + leaf_h * fz,
                 0.04, leaf_d + 0.04, max(0.1, leaf_h * 0.07))
        return bx + wx * width, by + wy * width

    part('threshold', 'dark', 0, 0, -sz / 2 + thresh_h / 2, run, thick, thresh_h)
    part('frame-top', 'dark', 0, 0, sz / 2 - frame / 2, run, thick, frame)
    for side in (-1, 1):
        part(f'frame-{side}', 'dark', side * (run / 2 - frame / 2), 0, 0, frame, thick, sz)

    turn = DOOR_TURN.get(state, 0.0)
    shown = DOOR_SHOWN.get(state, 1.0)
    if (opens in ('none', 'revolving') or state != 'closed') and not obj.get('interior'):  # one sees through it
        part('void', 'accent', 0, -thick * 0.2, leaf_z, leaf_w, max(0.01, thick * 0.4), leaf_h)

    if opens in ('inward', 'outward'):
        leaf('leaf', leaf_w, hs * leaf_w / 2, -hs, turn, opens == 'outward')
    elif opens in ('double-inward', 'double-outward'):
        for side in (-1, 1):
            leaf(f'leaf-{side}', leaf_w / 2, side * leaf_w / 2, -side, turn, opens == 'double-outward')
    elif opens == 'bifold':
        fold = min(turn, 85.0)
        end = leaf('fold-a', leaf_w / 2, hs * leaf_w / 2, -hs, fold)
        leaf('fold-b', leaf_w / 2, 0, -hs, fold, out=True, start=end, hinges=False)
    elif opens == 'sliding':
        shift = hs * leaf_w * (1 - shown)
        face = thick / 2 + leaf_d / 2 + 0.01
        part('track', 'dark', hs * leaf_w / 2, face, top + frame / 2, 2 * leaf_w + 2 * frame, 0.05, 0.05)
        leaf('leaf', leaf_w, shift - leaf_w / 2, 1, v0=face, hinges=False)
    elif opens == 'pocket' and shown:
        leaf('leaf', leaf_w * shown, -hs * leaf_w / 2, hs, hinges=False)
    elif opens == 'roll-up':
        h = leaf_h * shown
        if h:
            part('curtain', 'base', 0, 0, top - h / 2, leaf_w, leaf_d, h)
            for i in range(1, int(h / 0.12)):
                part(f'slat-{i}', 'dark', 0, leaf_d / 2, top - i * 0.12, leaf_w, 0.01, 0.012)
        part('drum', 'dark', 0, thick / 2 + 0.14, sz / 2 + 0.12, run, 0.26, 0.26)
    elif opens == 'up-and-over':
        a = {'closed': 0.0, 'ajar': 45.0}.get(state, 90.0)
        r = math.radians(a)
        part('panel', 'base', 0, leaf_h / 2 * math.sin(r), top - leaf_h / 2 * math.cos(r), leaf_w, leaf_d, leaf_h,
             pitch_x=s * a)
    elif opens == 'revolving':
        radius = leaf_w / 2
        _cyl(frame_obj, 'canopy', mats, 'dark', 0, 0, top + frame / 2, radius, frame)
        for wing in (45.0, 135.0):
            wo = {**frame_obj, 'yaw_degrees': frame_obj['yaw_degrees'] + wing}
            _box(wo, f'wing-{int(wing)}', mats, 'base', 0, 0, leaf_z, 2 * radius - 0.04, leaf_d, leaf_h)


def _pipe(obj, mats):
    sx, sy, sz = obj['size_m']
    r = min(sx, sz) / 2
    _cyl(obj, 'pipe', mats, 'base', 0, 0, 0, r * 0.84, sy, axis='Y')
    flange_t = max(0.018, min(0.05, sy * 0.04))
    n_joints = max(2, min(8, round(sy / 1.4) + 1))
    for i in range(n_joints):
        fy = -sy / 2 + flange_t / 2 + i * (sy - flange_t) / (n_joints - 1)
        _cyl(obj, f'flange-{i}', mats, 'dark', 0, fy, 0, r, flange_t, axis='Y')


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


def _column(obj, mats):
    sx, sy, sz = obj['size_m']
    r = min(sx, sy) / 2
    plinth_h = max(0.03, sz * 0.06)
    cap_h = max(0.03, sz * 0.05)
    collar_h = max(0.018, sz * 0.025)
    shaft_h = max(0.06, sz - plinth_h - cap_h - 2 * collar_h)

    _chamfer_box(obj, 'plinth', mats, 'dark', 0, 0, -sz / 2 + plinth_h / 2,
                 sx * 0.98, sy * 0.98, plinth_h, bevel=0.008)
    _cyl(obj, 'base-collar', mats, 'dark', 0, 0, -sz / 2 + plinth_h + collar_h / 2,
         r * 0.90, collar_h)
    _cyl(obj, 'shaft', mats, 'base', 0, 0, 0, r * 0.78, shaft_h)
    _cyl(obj, 'neck-collar', mats, 'dark', 0, 0, sz / 2 - cap_h - collar_h / 2,
         r * 0.88, collar_h)
    _chamfer_box(obj, 'capital', mats, 'dark', 0, 0, sz / 2 - cap_h / 2,
                 sx, sy, cap_h, bevel=0.008)


def _vehicle(obj, mats):
    sx, sy, sz = obj['size_m']
    wheel_r = max(0.05, min(sz * 0.21, sy * 0.11))
    clearance = wheel_r * 0.42
    body_h = max(0.08, (sz - clearance) * 0.52)
    cabin_h = max(0.06, sz - clearance - body_h)
    body_z = -sz / 2 + clearance + body_h / 2

    # Tapered lower chassis (slightly narrower at the front nose -Y)
    _prism(obj, 'body', mats, 'base', 0, 0, body_z,
           sx * 0.94, sy * 0.94, sx * 0.90, sy * 0.92, body_h)

    # Front & rear bumpers + headlights
    bumper_h = max(0.03, body_h * 0.24)
    bumper_z = -sz / 2 + clearance + bumper_h * 0.6
    _chamfer_box(obj, 'bumper-f', mats, 'dark', 0, -sy / 2 + sy * 0.03, bumper_z,
                 sx * 0.95, max(0.03, sy * 0.06), bumper_h, bevel=0.008)
    _chamfer_box(obj, 'bumper-r', mats, 'dark', 0, sy / 2 - sy * 0.03, bumper_z,
                 sx * 0.95, max(0.03, sy * 0.06), bumper_h, bevel=0.008)
    for dx in (-1, 1):
        _box(obj, f'headlight-{dx}', mats, 'light',
             dx * (sx * 0.32), -sy * 0.47, body_z + body_h * 0.12,
             sx * 0.16, max(0.015, sy * 0.02), body_h * 0.20)

    # Sloped trapezoidal cabin greenhouse (windshield at -Y, roof, rear window at +Y)
    cabin_z = -sz / 2 + clearance + body_h + cabin_h / 2
    _prism(obj, 'cabin', mats, 'glass', 0, sy * 0.06, cabin_z,  # glass: riders show through it (room_blocking.riders)
           sx * 0.86, sy * 0.58, sx * 0.74, sy * 0.34, cabin_h, shift_top_y=sy * 0.05)

    # 4 Wheels with hubcaps
    tire_w = max(0.035, sx * 0.11)
    for dx in (-1, 1):
        for dy in (-1, 1):
            wx = dx * (sx / 2 - tire_w / 2)
            wy = dy * (sy * 0.31)
            wz = -sz / 2 + wheel_r
            _cyl(obj, f'wheel-{dx}-{dy}', mats, 'dark', wx, wy, wz, wheel_r, tire_w, axis='X')
            _cyl(obj, f'rim-{dx}-{dy}', mats, 'light',
                 wx + dx * (tire_w * 0.52), wy, wz, wheel_r * 0.55, 0.01, axis='X')


def _crate(obj, mats):
    sx, sy, sz = obj['size_m']
    batten = max(0.022, min(sx, sy, sz) * 0.08)
    relief = max(0.008, min(sx, sy) * 0.02)

    # Recessed core box
    _box(obj, 'core', mats, 'base', 0, 0, 0,
         max(0.02, sx - 2 * relief), max(0.02, sy - 2 * relief), max(0.02, sz - 2 * relief))

    # Top, bottom, and corner framing battens
    _frame_box(obj, 'face-f', mats, 'dark', 0, -sy / 2 + batten / 2, 0, sx, batten, sz, batten, batten)
    _frame_box(obj, 'face-b', mats, 'dark', 0, sy / 2 - batten / 2, 0, sx, batten, sz, batten, batten)
    for dx in (-1, 1):
        _box(obj, f'side-top-{dx}', mats, 'dark', dx * (sx / 2 - batten / 2), 0, sz / 2 - batten / 2,
             batten, sy, batten)
        _box(obj, f'side-bot-{dx}', mats, 'dark', dx * (sx / 2 - batten / 2), 0, -sz / 2 + batten / 2,
             batten, sy, batten)

    # Diagonal cross-brace slat on front & back faces
    diag_len = math.hypot(max(0.02, sx - 2 * batten), max(0.02, sz - 2 * batten)) * 0.92
    diag_ang = math.degrees(math.atan2(max(0.02, sx - 2 * batten), max(0.02, sz - 2 * batten)))
    for dy in (-1, 1):
        _box(obj, f'diag-{dy}', mats, 'dark',
             0, dy * (sy / 2 - batten * 0.45), 0,
             batten * 0.9, batten * 0.85, diag_len, roll_y=diag_ang)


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


def _patch(obj, mats):
    sx, sy, sz = obj['size_m']
    _chamfer_box(obj, 'patch', mats, 'base', 0, 0, 0, sx, sy, max(0.015, sz), bevel=0.005)


def _artwork(obj, mats):
    sx, sy, sz = obj['size_m']
    frame = max(0.025, min(sx, sz) * 0.07)
    mat_b = max(0.02, min(sx, sz) * 0.06)
    _frame_box(obj, 'frame', mats, 'dark', 0, 0, 0, sx, sy, sz, frame, frame)
    inner_w = max(0.04, sx - 2 * frame)
    inner_h = max(0.04, sz - 2 * frame)
    _frame_box(obj, 'matboard', mats, 'light', 0, 0, 0,
               inner_w, sy * 0.65, inner_h, mat_b, mat_b)
    _box(obj, 'canvas', mats, 'base', 0, 0, 0,
         max(0.02, inner_w - 2 * mat_b), sy * 0.45, max(0.02, inner_h - 2 * mat_b))


def _panel(obj, mats):
    sx, sy, sz = obj['size_m']
    _box(obj, 'enclosure', mats, 'dark', 0, sy * 0.08, 0, sx * 0.96, sy * 0.84, sz * 0.98)
    _chamfer_box(obj, 'door', mats, 'base', 0, -sy * 0.35, 0,
                 sx, max(0.012, sy * 0.30), sz, bevel=0.005)
    _box(obj, 'latch', mats, 'accent', sx * 0.38, -sy * 0.48, 0,
         max(0.015, sx * 0.04), max(0.01, sy * 0.12), max(0.04, sz * 0.12))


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


# Clear height under a raised floor people walk beneath (an attic landing over the hall): drawn on posts, no obstacle.
HEADROOM_M = 2.2


def _platform(obj, mats):
    """A flat landing, stage or terrace: a solid slab with a deck inset and a front approach step. One higher than
    HEADROOM_M is a floor above (an attic landing over the hall): a deck on corner posts, open underneath."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    if sz > HEADROOM_M:
        deck, post = min(0.25, sz * 0.1), max(0.08, min(0.14, sx * 0.08, sy * 0.08))
        _chamfer_box(obj, 'slab', mats, 'base', 0, 0, sz / 2 - deck / 2, sx, sy, deck, bevel=0.01)
        _box(obj, 'deck', mats, 'light', 0, 0, sz / 2 - 0.006, max(0.05, sx * 0.94), max(0.05, sy * 0.94), 0.012)
        for i, (ex, ey) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            _box(obj, f'post-{i}', mats, 'dark', ex * (sx - post) / 2, ey * (sy - post) / 2, -deck / 2,
                 post, post, sz - deck)
        return
    bevel = max(0.004, min(0.03, sz * 0.12, sx * 0.05, sy * 0.05))

    _chamfer_box(obj, 'slab', mats, 'base', 0, 0, 0, sx, sy, sz, bevel=bevel)
    _box(obj, 'deck', mats, 'light', 0, 0, sz / 2 - 0.006,
         max(0.05, sx * 0.94), max(0.05, sy * 0.94), 0.012)
    _box(obj, 'nosing', mats, 'dark', 0, -sy / 2 + bevel * 0.5, sz / 2 - 0.02,
         max(0.05, sx * 0.98), max(0.01, bevel), 0.02)

    if sz > 0.35:
        # One shallow approach step centred on the front edge reads the height in a flat view.
        step_h = min(0.18, sz * 0.3)
        step_d = min(0.35, sy * 0.18)
        _box(obj, 'approach-step', mats, 'base', 0, -sy / 2 - step_d / 2 + 0.01,
             z0 + step_h / 2, max(0.1, sx * 0.5), step_d, step_h)


def _staircase(obj, mats):
    """A straight flight rising toward local +y: stepped treads, side stringers, newels and handrails."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    run = max(0.3, sy)
    rise = max(0.2, sz)
    n_steps = max(3, min(24, round(rise / 0.18)))
    step_d = run / n_steps
    step_h = rise / n_steps
    tread_w = sx * 0.96

    for i in range(n_steps):
        h = step_h * (i + 1)
        y = -run / 2 + step_d * (i + 0.5)
        _box(obj, f'step-{i}', mats, 'base', 0, y, z0 + h / 2, tread_w, step_d + 0.02, h)
        _box(obj, f'nose-{i}', mats, 'dark', 0, y - step_d / 2 + 0.02, z0 + h - 0.012,  # the tread's front lip
             tread_w, 0.04, 0.024)

    rail_t = max(0.035, min(0.09, sx * 0.06))
    post_w = max(0.045, rail_t * 1.25)
    bottom_z = z0 + min(0.9, rise * 0.65)
    top_z = z0 + rise - max(0.04, rail_t * 0.8)
    if top_z < bottom_z:
        bottom_z, top_z = top_z, bottom_z
    pitch = math.degrees(math.atan2(top_z - bottom_z, run))
    rail_center_z = (top_z + bottom_z) / 2

    for side in (-1, 1):
        x = side * (sx / 2 - rail_t / 2)
        _box(obj, f'handrail-{side}', mats, 'dark', x, 0, rail_center_z,
             rail_t, run, rail_t, pitch_x=pitch)
        for k in (0.15, 0.5, 0.85):
            y = -run / 2 + run * k
            step_i = min(n_steps - 1, int(k * n_steps))
            foot_z = z0 + step_h * (step_i + 1)
            post_h = max(0.05, rail_center_z - foot_z)
            _box(obj, f'rail-post-{side}-{k}', mats, 'dark', x, y, foot_z + post_h / 2,
                 post_w, post_w, post_h)
        for end, y in (('foot', -run / 2 + post_w / 2), ('head', run / 2 - post_w / 2)):
            _chamfer_box(obj, f'newel-{side}-{end}', mats, 'base', x, y, z0 + rise / 2,
                         post_w, post_w, rise, bevel=0.008)


def _ladder(obj, mats):
    """Two rails and evenly spaced rungs, standing on the floor."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    rail_w = max(0.03, min(0.09, sx * 0.12))
    rail_d = max(0.03, min(0.09, sy * 0.5))
    for side in (-1, 1):
        _box(obj, f'rail-{side}', mats, 'dark', side * (sx / 2 - rail_w / 2), 0, 0,
             rail_w, rail_d, sz)
    rung_r = max(0.012, min(0.028, sy * 0.3))
    n_rungs = max(2, min(20, round(sz / 0.3)))
    for i in range(n_rungs):
        z = z0 + (i + 0.5) * sz / n_rungs
        _cyl(obj, f'rung-{i}', mats, 'base', 0, 0, z, rung_r,
             max(0.05, sx - 2 * rail_w), axis='X')
    for side in (-1, 1):
        _box(obj, f'foot-{side}', mats, 'dark', side * (sx / 2 - rail_w / 2), 0, z0 + 0.02,
             rail_w * 1.2, rail_d * 1.1, 0.04)


def _parapet(obj, mats):
    """A solid low wall under a coping that overhangs it by 3 cm a side."""
    sx, sy, sz = obj['size_m']
    cap = max(0.04, min(0.12, sz * 0.1))
    _box(obj, 'wall', mats, 'base', 0, 0, -cap / 2, sx, sy, sz - cap)
    _box(obj, 'coping', mats, 'light', 0, 0, sz / 2 - cap / 2, sx, sy + 0.06, cap)


def _pitched_roof(obj, mats):
    """A gable: slopes rising from both long eaves to a ridge along its width."""
    sx, sy, sz = obj['size_m']
    _prism(obj, 'gable', mats, 'base', 0, 0, 0, sx, sy, sx, 0.0, sz)


def _balustrade(obj, mats):
    """A turned-baluster run with a top rail, base rail and end posts."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    rail_t = max(0.04, min(0.1, sz * 0.08))
    base_h = max(0.04, min(0.12, sz * 0.10))
    post_w = max(0.05, min(0.12, sx * 0.035))
    depth = max(0.05, sy)
    top_z = sz / 2 - rail_t / 2

    _box(obj, 'top-rail', mats, 'base', 0, 0, top_z, sx, depth, rail_t)
    _box(obj, 'bottom-rail', mats, 'dark', 0, 0, z0 + base_h / 2, sx * 0.98, depth, base_h)

    inner = max(0.1, sx - 2 * post_w)
    n_bal = max(2, min(24, round(inner / 0.14)))
    bal_h = max(0.05, top_z - rail_t / 2 - (z0 + base_h))
    bal_r = max(0.012, min(0.035, inner / (n_bal * 5)))
    for i in range(n_bal):
        x = -inner / 2 + (i + 0.5) * inner / n_bal
        _cyl(obj, f'baluster-{i}', mats, 'base', x, 0, z0 + base_h + bal_h / 2, bal_r, bal_h)

    for side in (-1, 1):
        x = side * (sx / 2 - post_w / 2)
        _chamfer_box(obj, f'post-{side}', mats, 'dark', x, 0, z0 + sz / 2,
                     post_w, depth * 1.1, sz, bevel=0.01)
        _sphere(obj, f'finial-{side}', mats, 'base', x, 0, sz / 2, post_w * 0.65, subdivisions=1)


def _balcony(obj, mats):
    """A projecting slab with a railing around its front and sides."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    slab_h = max(0.06, min(0.18, sz * 0.14))
    rail_h = max(0.04, min(0.09, sz * 0.07))
    post_w = max(0.05, min(0.12, min(sx, sy) * 0.05))
    rail_z = sz / 2 - rail_h / 2
    bal_h = max(0.05, rail_z - rail_h / 2 - (z0 + slab_h))

    _chamfer_box(obj, 'slab', mats, 'dark', 0, 0, z0 + slab_h / 2, sx, sy, slab_h, bevel=0.01)
    _box(obj, 'rail-front', mats, 'base', 0, -sy / 2 + rail_h / 2, rail_z, sx, rail_h, rail_h)
    _box(obj, 'rail-back', mats, 'base', 0, sy / 2 - rail_h / 2, rail_z, sx, rail_h, rail_h)
    for side in (-1, 1):
        _box(obj, f'rail-side-{side}', mats, 'base', side * (sx / 2 - rail_h / 2), 0, rail_z,
             rail_h, sy, rail_h)

    n_x = max(2, min(16, round(sx / 0.18)))
    for i in range(n_x):
        x = -sx / 2 + (i + 0.5) * sx / n_x
        _cyl(obj, f'baluster-front-{i}', mats, 'base', x, -sy / 2 + rail_h / 2,
             z0 + slab_h + bal_h / 2, max(0.012, rail_h * 0.18), bal_h)
    n_y = max(2, min(12, round(sy / 0.18)))
    for side in (-1, 1):
        for i in range(n_y):
            y = -sy / 2 + (i + 0.5) * sy / n_y
            _cyl(obj, f'baluster-side-{side}-{i}', mats, 'base', side * (sx / 2 - rail_h / 2), y,
                 z0 + slab_h + bal_h / 2, max(0.012, rail_h * 0.18), bal_h)
    for sx_sign in (-1, 1):
        for sy_sign in (-1, 1):
            _chamfer_box(obj, f'corner-post-{sx_sign}-{sy_sign}', mats, 'dark',
                         sx_sign * (sx / 2 - post_w / 2), sy_sign * (sy / 2 - post_w / 2),
                         z0 + sz / 2, post_w, post_w, sz, bevel=0.008)


TRUNK_MAX_R_M = 0.25


def _tree(obj, mats):
    """A trunk up into a multi-lobed canopy, sized by the anchor's height and spread. A tall tree on a narrow footprint
    (a palm's anchor is its trunk) gets a crown for its height: a 9 m palm drew a 0.3 m ball floating 4 m over a stump."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    trunk_r = min(TRUNK_MAX_R_M, max(0.03, min(sx, sy) * 0.06))  # a grove's footprint is no trunk
    canopy_r = min(sz / 3, max(0.12, min(sx, sy) * 0.30, sz * 0.12))
    canopy_z = sz / 2 - canopy_r
    trunk_h = canopy_z - z0

    _cyl(obj, 'trunk', mats, 'dark', 0, 0, z0 + trunk_h / 2, trunk_r, trunk_h)
    flare_h = min(0.18, sz * 0.12)
    _cone(obj, 'root-flare', mats, 'dark', 0, 0, z0 + flare_h / 2,
          trunk_r * 1.8, trunk_r, flare_h)

    _sphere(obj, 'canopy', mats, 'base', 0, 0, canopy_z, canopy_r, subdivisions=1)
    tufts = (
        (0.46, 0.16, 0.10, 0.55, 'light'),
        (-0.42, 0.26, 0.04, 0.52, 'base'),
        (0.12, -0.46, 0.08, 0.50, 'light'),
        (-0.30, -0.32, -0.04, 0.46, 'base'),
        (0.04, 0.40, -0.02, 0.44, 'light'),
    )
    for idx, (ox, oy, oz, spread, mat) in enumerate(tufts):
        r = canopy_r * spread
        _sphere(obj, f'canopy-{idx}', mats, mat, canopy_r * ox, canopy_r * oy,
                min(sz / 2 - r, canopy_z + canopy_r * oz), r, subdivisions=1)


POOL_DEPTH_SHOWN_M = 0.06  # water a little below its coping: a pool is read from above, never as a block
COPING_M = 0.3


def _pool(obj, mats):
    """A pool at ground level whatever height its anchor states: coping round a sunken water sheet."""
    sx, sy, sz = obj['size_m']
    z0, c = -sz / 2, min(COPING_M, sx / 4, sy / 4)
    _box(obj, 'water', mats, 'base', 0, 0, z0 + 0.01, sx - 2 * c, sy - 2 * c, 0.02)
    for name, x, y, w, d in (('coping-n', 0, sy / 2 - c / 2, sx, c), ('coping-s', 0, -sy / 2 + c / 2, sx, c),
                             ('coping-e', sx / 2 - c / 2, 0, c, sy - 2 * c), ('coping-w', -sx / 2 + c / 2, 0, c, sy - 2 * c)):
        _box(obj, name, mats, 'light', x, y, z0 + POOL_DEPTH_SHOWN_M / 2, w, d, POOL_DEPTH_SHOWN_M)


def _parasol(obj, mats):
    """A parasol: weighted base, pole, and a shallow canopy at the anchor's height; open beneath."""
    sx, sy, sz = obj['size_m']
    z0, r = -sz / 2, max(0.5, min(sx, sy, 3.0) / 2)
    canopy_h = min(0.5, sz * 0.2)
    _cyl(obj, 'base', mats, 'dark', 0, 0, z0 + 0.04, 0.22, 0.08)
    _cyl(obj, 'pole', mats, 'dark', 0, 0, z0 + (sz - canopy_h) / 2, 0.025, sz - canopy_h)
    _cone(obj, 'canopy', mats, 'base', 0, 0, sz / 2 - canopy_h / 2, r, 0.05, canopy_h)


def _hedge(obj, mats):
    """A clipped hedge: a solid base with rounded foliage tufts along its top."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    body_h = sz * 0.78
    _chamfer_box(obj, 'body', mats, 'base', 0, 0, z0 + body_h / 2,
                 sx * 0.98, sy, body_h, bevel=min(0.08, sy * 0.2))
    n_tufts = max(2, min(14, round(sx / 0.5)))
    r = max(0.06, min(sy * 0.55, sz * 0.22, sx / n_tufts * 0.6))
    for i in range(n_tufts):
        x = -sx / 2 + (i + 0.5) * sx / n_tufts
        _sphere(obj, f'tuft-{i}', mats, 'light', x, 0, z0 + body_h, r, subdivisions=1)


def _lamppost(obj, mats):
    """A street lamp: stepped base, slim pole, lantern head and a glowing globe."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    radius = min(sx, sy) / 2
    base_h = max(0.05, sz * 0.08)
    head_h = max(0.12, sz * 0.18)
    head_z = sz / 2 - head_h / 2
    pole_top = head_z - head_h / 2
    pole_h = max(0.1, pole_top - (z0 + base_h))

    _cyl(obj, 'base', mats, 'dark', 0, 0, z0 + base_h / 2, radius * 0.95, base_h)
    _cyl(obj, 'pole', mats, 'base', 0, 0, z0 + base_h + pole_h / 2,
         max(0.018, radius * 0.12), pole_h)
    _cone(obj, 'lantern', mats, 'light', 0, 0, head_z, radius * 0.50, radius * 0.32, head_h)
    _cyl(obj, 'cap', mats, 'dark', 0, 0, sz / 2 - max(0.01, sz * 0.01),
         radius * 0.36, max(0.02, sz * 0.02))
    _sphere(obj, 'glow', mats, 'light', 0, 0, head_z, radius * 0.22, subdivisions=1)


def _bench(obj, mats):
    """A slatted seat and back on end frames."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    seat_h = sz * 0.50
    seat_t = max(0.04, sz * 0.08)
    leg_w = max(0.05, min(0.12, sx * 0.05))
    depth = max(0.1, sy)

    for side in (-1, 1):
        x = side * (sx / 2 - leg_w / 2)
        _chamfer_box(obj, f'leg-{side}', mats, 'dark', x, 0, z0 + (seat_h - seat_t) / 2,
                     leg_w, depth * 0.82, seat_h - seat_t, bevel=0.008)
        _chamfer_box(obj, f'arm-{side}', mats, 'dark', x, -depth * 0.02,
                     z0 + seat_h + (sz - seat_h) * 0.32,
                     leg_w, depth * 0.9, max(0.04, sz * 0.05), bevel=0.008)

    n_slats = max(3, min(6, round(depth / 0.12)))
    for i in range(n_slats):
        y = -depth / 2 + (i + 0.5) * depth / n_slats
        _chamfer_box(obj, f'seat-slat-{i}', mats, 'base', 0, y,
                     z0 + seat_h - seat_t / 2, sx * 0.98, depth / n_slats * 0.85,
                     seat_t, bevel=0.006)

    back_h = max(0.08, sz - seat_h)
    n_back = max(2, min(4, round(back_h / 0.16)))
    for i in range(n_back):
        z = z0 + seat_h + (i + 0.5) * back_h / n_back
        _box(obj, f'back-slat-{i}', mats, 'base', 0, depth / 2 - 0.04, z,
             sx * 0.98, max(0.03, depth * 0.08), back_h / n_back * 0.8)


def _fence(obj, mats):
    """Posts and rails with pickets, or an iron gate with vertical bars and a brace."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    thick = max(0.05, min(0.14, sy))
    post_w = max(0.06, min(0.14, sx * 0.04))
    n_posts = max(2, min(12, round(sx / 1.6) + 1))
    gate = obj.get('category') == 'gate'

    for i in range(n_posts):
        x = -sx / 2 + post_w / 2 + i * (sx - post_w) / (n_posts - 1)
        _chamfer_box(obj, f'post-{i}', mats, 'dark', x, 0, z0 + sz / 2,
                     post_w, thick, sz, bevel=0.008)
        cap_h = post_w * 0.8
        _cone(obj, f'post-cap-{i}', mats, 'dark', x, 0, sz / 2 - cap_h / 2,
              post_w * 0.72, 0.004, cap_h)

    rail_h = max(0.03, min(0.08, sz * 0.07))
    for frac in (0.22, 0.55, 0.90):
        _box(obj, f'rail-{int(frac * 100)}', mats, 'base', 0, 0, z0 + sz * frac,
             sx, thick * 0.7, rail_h)

    inner = max(0.05, sx - 2 * post_w)
    if gate:
        n_bars = max(3, min(12, round(inner / 0.22)))
        bar_w = max(0.02, min(0.05, inner / (n_bars * 4)))
        for i in range(n_bars):
            x = -inner / 2 + (i + 0.5) * inner / n_bars
            _box(obj, f'bar-{i}', mats, 'base', x, 0, z0 + sz * 0.55,
                 bar_w, thick * 0.45, sz * 0.86)
        diag = math.hypot(inner, sz * 0.8)
        _box(obj, 'brace', mats, 'dark', 0, 0, z0 + sz * 0.55,
             max(0.03, thick * 0.5), thick * 0.5, diag * 0.9,
             roll_y=math.degrees(math.atan2(sz * 0.8, inner)))
    else:
        n_pickets = max(4, min(40, round(inner / 0.18)))
        pick_w = max(0.02, min(0.06, inner / (n_pickets * 3)))
        for i in range(n_pickets):
            x = -inner / 2 + (i + 0.5) * inner / n_pickets
            _prism(obj, f'picket-{i}', mats, 'base', x, 0, z0 + sz * 0.55,
                   pick_w, thick * 0.4, pick_w * 0.55, thick * 0.4, sz * 0.88)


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


def _curb(obj, mats):
    """A raised kerb edge along the front of a paved strip, with expansion joints."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    lip = max(0.06, min(0.25, sy * 0.3))
    _chamfer_box(obj, 'slab', mats, 'base', 0, 0, z0 + sz / 2,
                 sx, sy, sz, bevel=min(0.015, sz * 0.15))
    _chamfer_box(obj, 'lip', mats, 'light', 0, -sy / 2 + lip / 2, z0 + sz * 0.85,
                 sx, lip, sz * 0.3, bevel=min(0.01, sz * 0.1))
    n_joints = max(2, min(14, round(sx / 1.2)))
    for i in range(1, n_joints):
        x = -sx / 2 + i * sx / n_joints
        _box(obj, f'joint-{i}', mats, 'dark', x, 0, sz / 2 + 0.002,
             max(0.01, sx / n_joints * 0.03), sy * 0.9, 0.008)


def _sidewalk(obj, mats):
    """A paved sidewalk: the kerb slab plus a paving grid."""
    _curb(obj, mats)
    sx, sy, sz = obj['size_m']
    _box(obj, 'seam-long', mats, 'dark', 0, 0, sz / 2 + 0.003, sx, 0.02, 0.008)
    n_rows = max(2, min(8, round(sy / 1.2)))
    for i in range(1, n_rows):
        y = -sy / 2 + i * sy / n_rows
        _box(obj, f'seam-row-{i}', mats, 'dark', 0, y, sz / 2 + 0.003, sx * 0.9, 0.02, 0.008)


def _quadruped(obj, mats):
    """A four-legged animal: body, head, neck, legs, ears and tail; keyword sizes set the proportions."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    leg_h = sz * 0.42
    body_h = sz * 0.30
    body_w = sx * 0.70
    body_len = sy * 0.55
    body_z = z0 + leg_h + body_h / 2
    body_y = sy * 0.05

    _chamfer_box(obj, 'body', mats, 'base', 0, body_y, body_z,
                 body_w, body_len, body_h, bevel=min(0.04, body_h * 0.3))
    _sphere(obj, 'chest', mats, 'base', 0, body_y - body_len * 0.38, body_z,
            body_w * 0.42, subdivisions=1)
    _sphere(obj, 'haunch', mats, 'base', 0, body_y + body_len * 0.38, body_z,
            body_w * 0.45, subdivisions=1)

    leg_w = max(0.03, min(sx * 0.13, body_w * 0.22))
    for side in (-1, 1):
        for end, y in (('front', -body_len * 0.34), ('rear', body_len * 0.34)):
            _box(obj, f'leg-{end}-{side}', mats, 'dark', side * (body_w / 2 - leg_w / 2),
                 body_y + y, z0 + leg_h / 2, leg_w, leg_w * 1.1, leg_h)
            _box(obj, f'paw-{end}-{side}', mats, 'dark', side * (body_w / 2 - leg_w / 2),
                 body_y + y - leg_w * 0.2, z0 + 0.02, leg_w * 1.15, leg_w * 1.5, 0.04)

    head_r = max(0.05, min(sx * 0.30, sz * 0.18))
    head_y = -sy / 2 + head_r * 0.9
    head_z = z0 + sz - head_r * 0.95
    neck_base_y = body_y - body_len * 0.35
    dy = max(0.02, neck_base_y - head_y)
    dz = head_z - body_z
    neck_len = math.hypot(dy, dz)
    neck_pitch = -math.degrees(math.atan2(dz, dy))
    _box(obj, 'neck', mats, 'base', 0, (head_y + neck_base_y) / 2, (head_z + body_z) / 2,
         body_w * 0.35, neck_len, body_w * 0.32, pitch_x=neck_pitch)
    _sphere(obj, 'head', mats, 'base', 0, head_y, head_z, head_r, subdivisions=1)
    _sphere(obj, 'muzzle', mats, 'dark', 0, head_y - head_r * 0.8, head_z - head_r * 0.15,
            head_r * 0.55, subdivisions=1)
    for side in (-1, 1):
        _cone(obj, f'ear-{side}', mats, 'dark', side * head_r * 0.55, head_y + head_r * 0.1,
              head_z + head_r * 0.85, head_r * 0.22, 0.004, head_r * 0.5)
    _cyl(obj, 'tail', mats, 'dark', 0, sy / 2 - 0.02, z0 + sz * 0.62,
         max(0.015, sx * 0.05), sy * 0.18, axis='Y')


def _crowd_cluster(obj, mats):
    """A soft group of grey silhouettes for a crowd zone; no faces, only heads and shoulders."""
    sx, sy, sz = obj['size_m']
    z0 = -sz / 2
    n_figures = max(3, min(9, round(sx * sy / 1.2) + 2))
    offsets = ((-0.30, -0.18), (0.05, -0.32), (0.32, -0.08), (-0.15, 0.12),
               (0.20, 0.22), (-0.38, 0.30), (0.38, 0.35), (-0.02, 0.02), (0.12, -0.02))
    for i in range(n_figures):
        ox, oy = offsets[i % len(offsets)]
        px, py = ox * sx * 0.8, oy * sy * 0.8
        h = sz * (0.78 + 0.08 * ((i * 37) % 5) / 4)
        w = max(0.16, min(0.34, h * 0.16))
        d = max(0.12, min(0.28, h * 0.12))
        _sphere(obj, f'head-{i}', mats, 'dark', px, py, z0 + h - w * 0.35,
                w * 0.28, subdivisions=1)
        body_h = h * 0.78
        _prism(obj, f'body-{i}', mats, 'base', px, py, z0 + body_h / 2,
               w * 0.8, d * 0.8, w, d, body_h)


BUILDERS = {
    'table': _table,
    'counter': _counter,
    'chair': _chair,
    'shelf': _shelf,
    'cabinet': _cabinet,
    'monitor': _monitor,
    'batten': _batten,
    'lamp': _lamp,
    'window': _window,
    'door': _door,
    'pipe': _pipe,
    'tray': _tray,
    'column': _column,
    'vehicle': _vehicle,
    'crate': _crate,
    'extinguisher': _extinguisher,
    'bed': _bed,
    'sofa': _sofa,
    'plant': _plant,
    'artwork': _artwork,
    'patch': _patch,
    'panel': _panel,
    'staircase': _staircase,
    'platform': _platform,
    'ladder': _ladder,
    'balustrade': _balustrade,
    'parapet': _parapet,
    'pitched_roof': _pitched_roof,
    'balcony': _balcony,
    'tree': _tree,
    'parasol': _parasol,
    'pool': _pool,
    'hedge': _hedge,
    'lamppost': _lamppost,
    'bench': _bench,
    'fence': _fence,
    'gate': _fence,
    'wheelchair': _wheelchair,
    'curb': _curb,
    'sidewalk': _sidewalk,
    'quadruped': _quadruped,
    'crowd_cluster': _crowd_cluster,
    'rake': _rake,
}
# Common aliases so direct category names (and older anchor ids) reach the same builders.
BUILDERS |= {
    'stairs': _staircase, 'stair': _staircase, 'stairway': _staircase,
    'landing': _platform, 'stage': _platform, 'terrace': _platform,
    'railing': _balustrade, 'banister': _balustrade,
    'kerb': _curb, 'pavement': _sidewalk,
    'dog': _quadruped, 'cat': _quadruped, 'horse': _quadruped,
    'crowd': _crowd_cluster,
}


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


BUILDERS['spool'] = _spool


def _offset(origin, yaw, pitch, lx, ly, lz):
    """origin + R_z(yaw)·R_x(pitch)·(lx, ly, lz), angles in degrees."""
    x, y, z = _rotate_xyz(lx, ly, lz, pitch_x=pitch)
    a = math.radians(yaw)
    return (origin[0] + x * math.cos(a) - y * math.sin(a),
            origin[1] + x * math.sin(a) + y * math.cos(a),
            origin[2] + z)


# Occlusion proxy parts per posture: (name, (lx, ly, lz), (sx, sy, sz), material, pitch); +y is forward.
def _seated(c):
    return [('pelvis', (0, -0.02, c + 0.08), (0.36, 0.30, 0.16), 'base', 0),
            ('torso', (0, -0.07, c + 0.40), (0.40, 0.22, 0.50), 'base', 12),
            *[part for s in (-1, 1) for part in (
                (f'thigh-{s}', (s * 0.1, 0.2, c + 0.07), (0.15, 0.46, 0.14), 'base', 0),
                (f'shin-{s}', (s * 0.1, 0.43, c / 2), (0.12, 0.12, c + 0.04), 'dark', 0),
                (f'upper-arm-{s}', (s * 0.24, -0.08, c + 0.42), (0.09, 0.10, 0.30), 'base', 10),
                (f'forearm-{s}', (s * 0.2, 0.1, c + 0.24), (0.08, 0.30, 0.08), 'dark', 0))]]


def _upright(hip):
    """Standing (hip 0.95 m) or kneeling/crouching (hip ~0.55 m); torso and arms scale with the hip height."""
    return [('pelvis', (0, 0, hip), (0.36, 0.24, 0.18), 'base', 0),
            ('torso', (0, 0, hip + 0.32), (0.40, 0.22, 0.52), 'base', 0),
            *[part for s in (-1, 1) for part in (
                (f'leg-{s}', (s * 0.1, 0, (hip - 0.09) / 2), (0.13, 0.14, hip - 0.09), 'dark', 0),
                (f'arm-{s}', (s * 0.25, 0, hip + 0.23), (0.09, 0.10, 0.62), 'base', 0))]]


def _lying(z):
    return [('torso', (0, -0.4, z), (0.40, 0.55, 0.22), 'base', 0),
            *[(f'leg-{s}', (s * 0.1, -1.05, z - 0.03), (0.14, 0.85, 0.14), 'dark', 0) for s in (-1, 1)]]


def _gauss(*u):
    return math.exp(-sum(v * v for v in u))


def _head_surface(d):
    """Unit direction (x right, y forward, z up) → head surface point in metres, head centre at the origin.
    An egg skull (15 × 19 × 22 cm) with a narrowing jaw; nose, brow, eye sockets, lips and chin are smooth
    bumps on the front half that fade to zero at the ear plane, so the shape is C1 everywhere."""
    dx, dy, dz = d
    x, y, z = dx * 0.076, dy * 0.097, dz * 0.112
    if dy < 0:  # fuller occiput
        y *= 1 + 0.06 * dy * dy
    if dz < 0:  # jaw narrows towards the chin
        jaw = (-dz) ** 1.6
        x *= 1 - 0.38 * jaw
        if dy < 0:
            y *= 1 - 0.12 * jaw * -dy
    if dy > 0:
        f = dy * dy
        y *= 1 - 0.20 * f  # flatter face plane
        sockets = _gauss((dx - 0.33) / 0.13, (dz - 0.10) / 0.08) + _gauss((dx + 0.33) / 0.13, (dz - 0.10) / 0.08)
        y += f * (0.024 * _gauss(dx / 0.10, (dz + 0.10) / 0.20)     # nose
                  + 0.007 * _gauss(dx / 0.45, (dz - 0.24) / 0.07)   # brow ridge
                  - 0.011 * sockets
                  + 0.008 * _gauss(dx / 0.22, (dz + 0.66) / 0.12)   # chin
                  + 0.004 * _gauss(dx / 0.25, (dz + 0.42) / 0.06))  # lips
        z -= f * 0.010 * _gauss(dx / 0.10, (dz + 0.18) / 0.10)      # nose tip hangs down
    return x, y, z


def _hairline(theta):
    """Polar angle from the crown where hair ends, for azimuth theta (0 = forehead, pi = nape)."""
    return math.radians(50 + 66 * ((1 - math.cos(theta)) / 2) ** 0.8)


def _lat_long(n_th, n_ph, phi_max=None):
    """Unit directions on a lat-long grid (pole +z, theta 0 on +y), outward CCW triangles. Mirror-symmetric in x,
    so features on the face get symmetric creases. phi_max=None closes onto one south-pole vertex; a callable
    leaves an open cap whose last ring is at phi_max(theta)."""
    closed = phi_max is None
    rings = n_ph - 1 if closed else n_ph
    dirs = [(0.0, 0.0, 1.0)]
    for j in range(1, rings + 1):
        for i in range(n_th):
            th = 2 * math.pi * i / n_th
            ph = (math.pi if closed else phi_max(th)) * j / n_ph
            dirs.append((math.sin(th) * math.sin(ph), math.cos(th) * math.sin(ph), math.cos(ph)))
    idx = lambda j, i: 1 + (j - 1) * n_th + i % n_th  # noqa: E731
    faces = []
    for i in range(n_th):
        faces.append((0, idx(1, i + 1), idx(1, i)))
        for j in range(1, rings):
            a, b, c, d = idx(j, i), idx(j, i + 1), idx(j + 1, i + 1), idx(j + 1, i)
            faces += [(a, b, c), (a, c, d)]
    if closed:
        dirs.append((0.0, 0.0, -1.0))
        faces += [(idx(rings, i), idx(rings, i + 1), len(dirs) - 1) for i in range(n_th)]
    return dirs, faces


def _blob(radii, centre):
    dirs, faces = _lat_long(16, 10)
    return [tuple(c + d * r for c, d, r in zip(centre, v, radii)) for v in dirs], faces


def _on_face(d):
    n = math.dist(d, (0, 0, 0))
    return _head_surface(tuple(v / n for v in d))


@functools.cache
def _head_template():
    """Local head parts, centre at the origin, +y forward: (suffix, verts, faces, material key). Built once;
    material keys: base / dark (actor colours), hair / ear / mouth (shades of base), sclera / iris (fixed)."""
    dirs, faces = _lat_long(48, 32)
    parts = [('head', [_head_surface(d) for d in dirs], faces, 'base')]
    hair, faces = _lat_long(48, 16, _hairline)
    verts = [tuple(v * (1.03 + 0.07 * max(0.0, d[2]) ** 2) for v in _head_surface(d)) for d in hair]
    outer, rim = len(hair) - 48, len(verts)  # tuck the hairline onto the scalp so no gap shows at grazing angles
    verts += [tuple(v * 0.996 for v in _head_surface(d)) for d in hair[outer:]]
    for i in range(48):
        o0, o1, r0, r1 = outer + i, outer + (i + 1) % 48, rim + i, rim + (i + 1) % 48
        faces += [(o0, o1, r1), (o0, r1, r0)]
    parts.append(('hair', verts, faces, 'hair'))
    for s in (-1, 1):
        x, y, z = _on_face((s * 0.34, 0.92, 0.10))
        parts += [(f'sclera-{s}', *_blob((0.0125, 0.008, 0.008), (x, y - 0.002, z)), 'sclera'),
                  (f'iris-{s}', *_blob((0.0055, 0.002, 0.0055), (x, y + 0.0058, z)), 'iris'),
                  (f'ear-{s}', *_blob((0.012, 0.022, 0.032), (s * 0.074, -0.008, 0.0)), 'ear')]
    x, y, z = _on_face((0, 0.9, -0.42))
    parts.append(('mouth', *_blob((0.019, 0.003, 0.0022), (x, y + 0.0005, z)), 'mouth'))
    return tuple(parts)


def _skeleton(posture, seat_z, head_z):
    """Articulated body, local to the hip spot (+y forward): torso prisms (name, centre, bottom w/d/h, top w/d,
    top shift y, pitch), the right side's joints (mirrored for the left) and the collar. A neutral default pose:
    the sketch fixes where a body is, its posture and facing, not gestures."""
    if posture == 'lying':  # on the back, head towards +y; pitch -90 lays a prism's top towards the head
        z = head_z
        torso = [('pelvis', (0, -0.66, z - 0.01), (0.34, 0.18, 0.19), (0.30, 0.18), 0.0, -90),
                 ('torso', (0, -0.38, z), (0.30, 0.20, 0.42), (0.39, 0.21), 0.0, -90)]
        return torso, {'hip': (0.10, -0.70, z - 0.02), 'knee': (0.10, -1.10, z - 0.02),
                       'ankle': (0.10, -1.48, z - 0.03), 'heel': (0.10, -1.48, z - 0.03),
                       'toe': (0.10, -1.52, z + 0.11), 'shoulder': (0.17, -0.25, z - 0.01),
                       'elbow': (0.25, -0.49, z - 0.02), 'wrist': (0.22, -0.76, z - 0.03)}, (0.0, -0.17, z)
    if posture == 'seated':
        c = seat_z
        torso = [('pelvis', (0, -0.02, c + 0.08), (0.34, 0.26, 0.15), (0.31, 0.22), 0.0, 0),
                 ('torso', (0, -0.07, c + 0.37), (0.30, 0.20, 0.44), (0.39, 0.22), -0.04, 10)]
        j = {'hip': (0.10, 0.0, c + 0.07), 'knee': (0.10, 0.42, c + 0.07), 'ankle': (0.10, 0.44, 0.06),
             'heel': (0.10, 0.41, 0.035), 'toe': (0.10, 0.60, 0.035), 'shoulder': (0.17, -0.10, c + 0.51)}
        collar = (0.0, -0.11, c + 0.57)
    else:  # standing, kneeling (on the heels), crouching (squat): the body hangs from the head height
        h = head_z - 0.65
        torso = [('pelvis', (0, 0, h), (0.34, 0.22, 0.16), (0.30, 0.20), 0.0, 0),
                 ('torso', (0, 0, h + 0.30), (0.30, 0.20, 0.46), (0.39, 0.22), 0.0, 0)]
        j = {'hip': (0.10, 0.0, h - 0.04), 'shoulder': (0.17, 0.0, h + 0.45)} | {
            'standing': {'knee': (0.10, 0.02, h * 0.52), 'ankle': (0.10, 0.0, 0.06),
                         'heel': (0.10, -0.03, 0.035), 'toe': (0.10, 0.17, 0.035)},
            'kneeling': {'knee': (0.10, 0.40, 0.06), 'ankle': (0.10, -0.05, 0.06),
                         'heel': (0.10, -0.05, 0.06), 'toe': (0.10, -0.20, 0.03)},
        }.get(posture, {'knee': (0.11, 0.30, 0.50), 'ankle': (0.10, 0.05, 0.06),
                        'heel': (0.10, 0.0, 0.035), 'toe': (0.10, 0.20, 0.035)})
        collar = (0.0, 0.0, h + 0.52)
    if posture == 'standing':  # arms hang
        j['wrist'] = (0.21, 0.04, j['hip'][2] - 0.04)
    else:  # hands rest on the thighs, below the shoulders, so no stray gesture reads near the face
        _, hy, hz = (a + 0.35 * (b - a) for a, b in zip(j['hip'], j['knee']))
        j['wrist'] = (0.16, hy, hz + 0.09)
    j['elbow'] = tuple((a + b) / 2 + d for a, b, d in zip(j['shoulder'], j['wrist'], (0.03, -0.04, 0.0)))
    return torso, j, collar


_LIMBS = (('thigh', 'hip', 'knee', 0.075, 0.056), ('shin', 'knee', 'ankle', 0.054, 0.038),
          ('foot', 'heel', 'toe', 0.042, 0.034), ('upper-arm', 'shoulder', 'elbow', 0.047, 0.038),
          ('forearm', 'elbow', 'wrist', 0.037, 0.028))
_JOINTS = (('elbow', 'elbow', 0.038, 'base'),  # no shoulder ball: up close it reads as a raised fist
           ('hand', 'wrist', 0.034, 'dark'), ('knee', 'knee', 0.055, 'dark'))


def _articulated_body(key, origin, body_yaw, posture, seat_z, head, mats):
    torso, joints, collar = _skeleton(posture, seat_z, head[2] - origin[2])
    made = []
    for name, local, (bw, bd, bh), (tw, td), shift_y, pitch in torso:
        verts, faces = _prism_geom(bw, bd, tw, td, bh, shift_top_y=shift_y, pitch_x=pitch)
        made.append(_link_mesh_object(f'{key}-{name}', verts, faces, _offset(origin, body_yaw, 0, *local),
                                      mats['base'], body_yaw))
    for s in (-1, 1):
        side = {k: (s * x, y, z) for k, (x, y, z) in joints.items()}
        for name, a, b, r0, r1 in _LIMBS:
            mat = 'base' if name == 'upper-arm' or (name == 'thigh' and posture == 'seated') else 'dark'
            verts, faces = _limb_geom(side[a], side[b], r0, r1)
            if verts:
                made.append(_link_mesh_object(f'{key}-{name}-{s}', verts, faces, origin, mats[mat], body_yaw))
        for name, at, r, mat in _JOINTS:
            verts, faces = _icosphere_geom(r, subdivisions=1)
            made.append(_link_mesh_object(f'{key}-{name}-{s}', verts, faces, _offset(origin, body_yaw, 0, *side[at]),
                                          mats[mat]))
    collar_w = _offset(origin, body_yaw, 0, *collar)
    skull = head if posture == 'lying' else (head[0], head[1], head[2] - 0.075)
    if math.dist(collar_w, skull) <= 0.35:
        verts, faces = _limb_geom(collar_w, skull, 0.052, 0.046, segments=16)
        made.append(_link_mesh_object(f'{key}-neck', verts, faces, (0.0, 0.0, 0.0), mats['base']))
    return made


def _proxy_body(key, origin, body_yaw, posture, seat_z, head, mats):
    """Box body: the occlusion stand-in (room_blocking), solid between arms and torso where the drawn body has gaps
    a camera could slip through."""
    parts = (_seated(seat_z) if posture == 'seated' else _lying(head[2] - origin[2]) if posture == 'lying'
             else _upright(0.95 if posture == 'standing' else 0.55))
    made = []
    for name, local, size, mat, pitch in parts:
        verts, faces = _chamfer_geom(*size, bevel=0.012, pitch_x=pitch)
        made.append(_link_mesh_object(f'{key}-{name}', verts, faces, _offset(origin, body_yaw, 0, *local),
                                      mats[mat], body_yaw))
    if posture != 'lying':
        verts, faces = _frustum_geom(0.05, 0.05, 0.10, segments=24)
        seated = posture == 'seated'
        neck = _offset(origin, body_yaw, 0, 0, -0.11 if seated else 0, seat_z + 0.60 if seated else head[2] - origin[2] - 0.12)
        made.append(_link_mesh_object(f'{key}-neck', verts, faces, neck, mats['base']))
    return made


def build_mannequin(occ, seat_z=0.45, proxy=False):
    """Coloured stand-in for an actor; returns the created objects. occ: id/seat, color (linear rgb), hip [x, y],
    head [x, y, z], yaw_pitch (head; yaw 0 = +y, pitch > 0 looks up), body_yaw, posture, hidden, floor_z (what
    they stand on: stairs, a landing; head z includes it).
    proxy: the box body occlusion tests use instead of the drawn articulated one; the head is the same."""
    if occ.get('hidden'):
        return []
    key = occ.get('id') or occ['seat']
    rgb = tuple(occ['color'])
    mats = {'base': _make_material(f'm-{key}', rgb), 'dark': _make_material(f'm-{key}-dark', _shade(rgb, 0.45))}
    head = tuple(occ['head'])
    origin = (*occ['hip'], occ.get('floor_z', 0.0))
    if size := occ.get('animal'):  # an animal actor: four-legged, its head (-y in the model) toward body_yaw
        _quadruped({'id': key, 'size_m': size, 'center_m': (*origin[:2], origin[2] + size[2] / 2),
                    'yaw_degrees': occ.get('body_yaw', 0.0) + 180}, mats)
        return CREATED.pop(key, [])
    made = (_proxy_body if proxy else _articulated_body)(key, origin, occ.get('body_yaw', 0.0),
                                                         occ.get('posture', 'seated'), seat_z, head, mats)
    yaw, pitch = occ['yaw_pitch']
    mats |= {'hair': _shade(rgb, 0.35), 'ear': _shade(rgb, 0.8), 'mouth': _shade(rgb, 0.3),
             'sclera': (0.80, 0.79, 0.76), 'iris': (0.02, 0.02, 0.025)}
    for name, verts, faces, mat in _head_template():
        made.append(_link_mesh_object(f'{key}-{name}', [_rotate_xyz(*v, pitch_x=pitch) for v in verts], faces,
                                      head, mats[mat], yaw))
    return made


def _arch_prim(obj, name, mats, mat, lx, ly, z0, sx, sy, sz, border):
    """Open architectural arch in the X-Z plane: two vertical piers + 7 semicircular voussoir wedges."""
    b = min(sx * 0.36, max(0.025, border))
    inner_w = max(0.04, sx - 2 * b)
    r_in = inner_w / 2
    r_out = min(sz * 0.65, r_in + b)
    pier_h = max(0.04, sz - r_out)
    for side in (-1, 1):
        _box(obj, f'{name}-pier-{side}', mats, mat,
             lx + side * (sx / 2 - b / 2), ly, z0 + pier_h / 2, b, sy, pier_h)
    n_wedges = 7
    r_mid = (r_in + r_out) / 2
    thick = max(0.02, r_out - r_in)
    arc_len = 2 * r_out * math.sin(math.pi / (2 * n_wedges)) * 1.06
    for k in range(n_wedges):
        amid = math.pi * (k + 0.5) / n_wedges
        wx = lx - r_mid * math.cos(amid)
        wz = z0 + pier_h + r_mid * math.sin(amid)
        _box(obj, f'{name}-voussoir-{k}', mats, mat,
             wx, ly, wz, thick, sy, arc_len, roll_y=math.degrees(amid))


def _expand_custom_ops(ops: list) -> list[dict]:
    out = []
    for raw in ops or []:
        if not isinstance(raw, dict):
            continue
        rep = raw.get('repeat') if isinstance(raw.get('repeat'), dict) else {}
        count = max(1, min(12, int(raw.get('count') or rep.get('count') or 1)))
        dx = float(raw.get('dx') if raw.get('dx') is not None else (rep.get('dx') or 0.0))
        dy = float(raw.get('dy') if raw.get('dy') is not None else (rep.get('dy') or 0.0))
        dz = float(raw.get('dz') if raw.get('dz') is not None else (rep.get('dz') or 0.0))
        bx, by, bz = float(raw.get('x') or 0.0), float(raw.get('y') or 0.0), float(raw.get('z') or 0.0)
        for i in range(count):
            if len(out) >= 24:
                break
            out.append({**raw, 'x': bx + i * dx, 'y': by + i * dy, 'z': bz + i * dz})
    return out


def _custom_layout(obj) -> tuple[list, tuple] | None:
    """(parsed primitives, (kx, ky, kz, kr, min_z) scale into the object's box) of its LLM-generated (metric `dims_m`)
    or hand-written ([0..1]) custom_shape; None without operations."""
    sx, sy, sz = obj['size_m']
    cs = obj.get('custom_shape') or {}
    ops = _expand_custom_ops(cs.get('operations') or [])
    if not ops:
        return None

    dims = cs.get('dims_m')
    has_dims = isinstance(dims, (list, tuple)) and len(dims) == 3 and min(float(v) for v in dims) > 0
    rw, rd, rh = (float(dims[0]), float(dims[1]), float(dims[2])) if has_dims else (sx, sy, sz)
    unit_mode = not has_dims and cs.get('units') != 'meters'

    raw_xs = [float(p.get('x') or 0.0) for p in ops]
    raw_ys = [float(p.get('y') or 0.0) for p in ops]
    z01_x = unit_mode and min(raw_xs) >= -0.05 and max(raw_xs) > 0.5
    z01_y = unit_mode and min(raw_ys) >= -0.05 and max(raw_ys) > 0.5

    parsed = []
    all_x, all_y, all_z = [], [], []
    for p in ops:
        kind = str(p.get('type') or p.get('op') or 'box').lower()
        axis = str(p.get('axis') or 'Z').upper()
        axis = axis if axis in ('X', 'Y', 'Z') else 'Z'
        tone = p.get('tone') if p.get('tone') in TONES else 'base'
        xr, yr, zr = float(p.get('x') or 0.0), float(p.get('y') or 0.0), float(p.get('z') or 0.0)
        if unit_mode:
            wu = float(p.get('w') if p.get('w') is not None else 1.0)
            du = float(p.get('d') if p.get('d') is not None else 1.0)
            hu = float(p.get('h') if p.get('h') is not None else 0.2)
            ru = float(p.get('r') if p.get('r') is not None else 0.1)
            if z01_x and kind in ('box', 'prism', 'frame', 'arch') and xr == 0.0 and wu >= 0.8:
                xr = 0.5  # hand-written [0..1] full-width box at x=0 -> centred at 0.5
            xm = ((xr - 0.5) if z01_x else xr) * rw
            ym = ((yr - 0.5) if z01_y else yr) * rd
            zm = zr * rh
            rs = min(rw, max(rd, rw * 0.25))
            wm, dm, hm = wu * rw, du * rd, hu * rh
            rm = ru * rs
            rtm = float(p.get('r_top') if p.get('r_top') is not None else ru * 0.5) * rs
            wtm = float(p.get('w_top') if p.get('w_top') is not None else wu) * rw
            dtm = float(p.get('d_top') if p.get('d_top') is not None else du) * rd
            sym = float(p.get('shift_y') or 0.0) * rd
            bm = float(p.get('border') if p.get('border') is not None else 0.12) * rs
        else:
            xm, ym, zm = xr, yr, zr
            rm = float(p.get('r') if p.get('r') is not None else min(rw, rd) * 0.2)
            wm = float(p.get('w') if p.get('w') is not None else (2 * rm if kind in ('cyl', 'cone', 'sphere') else rw * 0.8))
            dm = float(p.get('d') if p.get('d') is not None else (2 * rm if kind in ('cyl', 'cone', 'sphere') else rd * 0.8))
            hm = float(p.get('h') if p.get('h') is not None else (2 * rm if kind == 'sphere' else rh * 0.5))
            rtm = float(p.get('r_top') if p.get('r_top') is not None else rm * 0.5)
            wtm = float(p.get('w_top') if p.get('w_top') is not None else wm)
            dtm = float(p.get('d_top') if p.get('d_top') is not None else dm)
            sym = float(p.get('shift_y') or 0.0)
            bm = float(p.get('border') if p.get('border') is not None else min(wm, hm) * 0.14)

        rmax = max(0.01, rm, rtm if kind == 'cone' else rm)
        hm = max(0.015, hm)
        if kind == 'sphere':
            ex, ey, ez = 2 * max(0.01, rm), 2 * max(0.01, rm), 2 * max(0.01, rm)
        elif kind in ('cyl', 'cone'):
            ex, ey, ez = ((hm, 2 * rmax, 2 * rmax) if axis == 'X' else
                          (2 * rmax, hm, 2 * rmax) if axis == 'Y' else
                          (2 * rmax, 2 * rmax, hm))
        elif kind == 'prism':
            ex, ey, ez = max(0.02, wm, wtm), max(0.02, dm, dtm) + abs(sym), hm
        else:
            ex, ey, ez = max(0.02, wm), max(0.02, dm), hm

        all_x += [xm - ex / 2, xm + ex / 2]
        all_y += [ym - ey / 2, ym + ey / 2]
        all_z += [zm, zm + ez]
        parsed.append((kind, tone, axis, xm, ym, zm, wm, dm, hm, rm, rtm, wtm, dtm, sym, bm, ez,
                       float(p.get('pitch') or 0.0), float(p.get('roll') or 0.0), ex, ey))

    span_x = max(rw, max(abs(v) for v in all_x) * 2, 1e-3)
    span_y = max(rd, max(abs(v) for v in all_y) * 2, 1e-3)
    min_z = min(0.0, min(all_z))
    span_z = max(rh, max(all_z) - min_z, 1e-3)
    kx, ky, kz = sx / span_x, sy / span_y, sz / span_z
    return parsed, (kx, ky, kz, min(kx, ky), min_z)


def _placed(prim: tuple, scale: tuple, sz: float) -> tuple[float, float, float, float]:
    """(x, y, bottom z, height) of a parsed primitive in its object's own metres."""
    xm, ym, zm, ez = prim[3], prim[4], prim[5], prim[15]
    kx, ky, kz, _, min_z = scale
    return xm * kx, ym * ky, -sz / 2 + (zm - min_z) * kz, max(0.012, ez * kz)


def custom_parts(obj) -> list[tuple[str, tuple, tuple]]:
    """(tone, centre, size) of each custom_shape primitive's box in the object's own metres (origin its centre, yaw
    unturned): the parts people and lenses meet, as the sketch draws them (a hollow fence, a booth's glass door)."""
    if not (layout := _custom_layout(obj)):
        return []
    parsed, scale = layout
    out = []
    for prim in parsed:
        lx, ly, z_bot, ez_s = _placed(prim, scale, obj['size_m'][2])
        out.append((prim[1], (lx, ly, z_bot + ez_s / 2),
                    (max(0.015, prim[18] * scale[0]), max(0.015, prim[19] * scale[1]), ez_s)))
    return out


def _custom_shape(obj, mats):
    """Build a compound 3D silhouette from the object's custom_shape primitives (_custom_layout)."""
    if not (layout := _custom_layout(obj)):
        return _generic(obj, mats)
    parsed, scale = layout
    kx, ky, kz, kr, _ = scale
    sz = obj['size_m'][2]
    for idx, prim in enumerate(parsed):
        kind, tone, axis, xm, ym, zm, wm, dm, hm, rm, rtm, wtm, dtm, sym, bm, ez, pitch, roll = prim[:18]
        lx, ly, z_bot, ez_s = _placed(prim, scale, sz)
        lz = z_bot + ez_s / 2
        if kind == 'cyl':
            len_s = hm * (kx if axis == 'X' else ky if axis == 'Y' else kz)
            _cyl(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.008, rm * kr), max(0.012, len_s), axis=axis)
        elif kind == 'cone':
            len_s = hm * (kx if axis == 'X' else ky if axis == 'Y' else kz)
            _cone(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.0, rm * kr), max(0.0, rtm * kr), max(0.012, len_s), axis=axis)
        elif kind == 'sphere':
            _sphere(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.01, rm * min(kr, kz)))
        elif kind == 'prism':
            _prism(obj, f'cs-{idx}', mats, tone, lx, ly, lz,
                   max(0.015, wm * kx), max(0.015, dm * ky), max(0.01, wtm * kx), max(0.01, dtm * ky),
                   ez_s, shift_top_y=sym * ky, pitch_x=pitch, roll_y=roll)
        elif kind == 'frame':
            b_s = max(0.015, bm * min(kr, kz))
            _frame_box(obj, f'cs-{idx}', mats, tone, lx, ly, lz, max(0.03, wm * kx), max(0.015, dm * ky), ez_s, b_s, b_s)
        elif kind == 'arch':
            _arch_prim(obj, f'cs-{idx}', mats, tone, lx, ly, z_bot, max(0.06, wm * kx), max(0.015, dm * ky), ez_s, bm * kr)
        else:
            _chamfer_box(obj, f'cs-{idx}', mats, tone, lx, ly, lz,
                         max(0.015, wm * kx), max(0.015, dm * ky), ez_s, pitch_x=pitch, roll_y=roll)

def _build_objects(spec):
    CREATED.clear()
    materials = {}
    for obj in spec['objects']:
        category = obj['category']
        if category not in materials:
            rgb = obj['color']
            materials[category] = {  # TONES
                'base': _make_material(f'{category}-base', rgb),
                'dark': _make_material(f'{category}-dark', _shade(rgb, 0.56)),
                'light': _make_material(f'{category}-light', _shade(rgb, 1.32)),
                'accent': _make_material(f'{category}-accent', _shade(rgb, 0.36)),
                'glass': (*_shade(rgb, 1.32), GLASS_OPACITY),
            }
    for obj in spec['objects']:
        builder = _custom_shape if (obj.get('custom_shape') or {}).get('operations') else BUILDERS.get(obj['category'], _generic)
        builder(obj, materials[obj['category']])


def _build_room(spec):
    width, depth, height = spec['room_m']
    wall_mat = _make_material('room-wall', (0.64, 0.63, 0.60))
    floor_mat = _make_material('room-floor', (0.48, 0.47, 0.44))
    wall = 0.06
    if spec.get('outdoor'):
        level = spec.get('station_level_m') or 0.0
        _add_box('ground', (width / 2, depth / 2, -level - wall / 2), (width + 40, depth + 40, wall), floor_mat)
        for i, mass in enumerate(spec.get('station_mass') or ()):
            _add_box(f'station-mass-{i}', mass['center_m'], mass['size_m'], wall_mat)
        return
    _add_box('floor', (width / 2, depth / 2, -wall / 2), (width, depth, wall), floor_mat)
    _add_box('ceiling', (width / 2, depth / 2, height + wall / 2),
             (width, depth, wall), wall_mat)
    _add_box('left-wall', (-wall / 2, depth / 2, height / 2),
             (wall, depth, height), wall_mat)
    _add_box('right-wall', (width + wall / 2, depth / 2, height / 2),
             (wall, depth, height), wall_mat)
    _add_box('far-wall', (width / 2, depth + wall / 2, height / 2),
             (width, wall, height), wall_mat)

    # The doorway is cut where the entrance door stands (a centred hole beside it drew a second, open doorway
    # in View-To-Entrance), centred without one; a closed leaf fills it, so the wall stays whole behind it.
    door = min((o for o in spec.get('objects', ()) if o['category'] == 'door' and o['center_m'][1] <= ENTRANCE_DOOR_M),
               key=lambda o: o['center_m'][1], default=None)
    if door and door.get('opens') not in ('', 'none') and door.get('leaf_state') in ('', 'closed'):
        _add_box('entrance-wall', (width / 2, -wall / 2, height / 2), (width, wall, height), wall_mat)
        return
    if door:
        (door_x, _, door_z), (door_width, _, door_height) = door['center_m'], door['size_m']
        bottom, top = max(0.0, door_z - door_height / 2), min(height, door_z + door_height / 2)
    else:
        door_x, door_width, bottom, top = width / 2, min(0.9, width * 0.6), 0.0, min(2.1, height * 0.8)
    left, right = max(0.0, door_x - door_width / 2), min(width, door_x + door_width / 2)
    for name, x0, x1, z0, z1 in (('entrance-wall-left', 0.0, left, 0.0, height),
                                 ('entrance-wall-right', right, width, 0.0, height),
                                 ('entrance-wall-lintel', left, right, top, height),
                                 ('entrance-wall-sill', left, right, 0.0, bottom)):
        if x1 > x0 and z1 > z0:
            _add_box(name, ((x0 + x1) / 2, -wall / 2, (z0 + z1) / 2), (x1 - x0, wall, z1 - z0), wall_mat)


ENTRANCE_DOOR_M = 0.3  # a door centred this close to the entrance wall stands in it


LENS_CLEAR_M = 0.5  # the camera's own space: its body and this much of its sight line hold no object
SUBJECT_GAP_M = 0.15  # the cleared line stops this short of the target: the table under a prop insert stays


# struck only in the lens's own space: a doorway frames the shot through it; a car carries the riders the shot is on
_FRAMING = ('door', 'window', 'vehicle')


def blocks_lens(obj, position, target, pad=0.02, reach=LENS_CLEAR_M):
    """True when the object stands in the camera's own space: around the lens or across the first `reach` metres of
    its line to the target (LENS_CLEAR_M, or up to the people a panel frames: blocking.lens_clear_m). The sketch drops
    it, as a crew strikes what the camera stands in (Doppelganger S3P4: a window wall pressed to the far wall filled a
    close shot cut from behind that wall). A custom shape is met by its parts: a lens inside a hollow fence's box or
    over a ring's arena (ring_boxes) stands in none of them."""
    d = [t - p for p, t in zip(position, target)]
    length = math.hypot(*d)
    reach = min(LENS_CLEAR_M if obj.get('category') in _FRAMING else reach, max(0.0, length - SUBJECT_GAP_M))
    start = _unturned([p - c for p, c in zip(position, obj['center_m'])], obj['yaw_degrees'])
    step = _unturned([c * reach / length for c in d], obj['yaw_degrees']) if length > 1e-9 else (0.0, 0.0, 0.0)
    boxes = ([(centre, size, yaw) for _, _, centre, size, yaw in ring_boxes(obj)] if obj.get('ring') else
             [(centre, size, 0.0) for _, centre, size in custom_parts(obj)]) or [((0.0, 0.0, 0.0), obj['size_m'], 0.0)]
    return any(_segment_in_box(_unturned([s0 - c for s0, c in zip(start, centre)], yaw), _unturned(step, yaw), size, pad)
               for centre, size, yaw in boxes) or walls_in(obj, position, target)


def walls_in(obj, position, target) -> bool:
    """A hollow custom shape (a booth) holding the target, an opaque part of it across the line to the target: struck
    as a set's wild wall, so the lens sees who stands inside (Shekley S2: a close shot of the face at a booth's phone
    came from behind the back panel)."""
    if obj.get('ring') or not (parts := custom_parts(obj)):
        return False
    inner = _unturned([t - c for t, c in zip(target, obj['center_m'])], obj['yaw_degrees'])
    if any(abs(v) > e / 2 for v, e in zip(inner, obj['size_m'])):
        return False
    d = [t - p for p, t in zip(position, target)]
    length = math.hypot(*d)
    if length <= SUBJECT_GAP_M:
        return False
    start = _unturned([p - c for p, c in zip(position, obj['center_m'])], obj['yaw_degrees'])
    step = _unturned([c * (1 - SUBJECT_GAP_M / length) for c in d], obj['yaw_degrees'])
    return any(_segment_in_box([s0 - c for s0, c in zip(start, centre)], step, size, 0.0)
               for tone, centre, size in parts if tone != 'glass')


def _unturned(v, yaw_degrees: float) -> tuple[float, float, float]:
    """A vector into the frame of a box turned yaw_degrees about z."""
    a = math.radians(yaw_degrees)
    return v[0] * math.cos(a) + v[1] * math.sin(a), -v[0] * math.sin(a) + v[1] * math.cos(a), v[2]


def _segment_in_box(start, step, size, pad) -> bool:
    """Slab test of the segment start → start + step against a box centred at the origin, grown by pad."""
    lo, hi = 0.0, 1.0
    for s0, ds, extent in zip(start, step, size):
        half = extent / 2 + pad
        if abs(ds) < 1e-12:
            if abs(s0) > half:
                return False
            continue
        t0, t1 = sorted(((-half - s0) / ds, (half - s0) / ds))
        lo, hi = max(lo, t0), min(hi, t1)
        if lo > hi:
            return False
    return True


GREYS = {
    'shell': 0.58, 'trim': 0.46, 'seat': 0.34, 'dash': 0.27, 'wheel': 0.12, 'ground': 0.80,
}


def _car_materials():
    return {name: (v, v, v) for name, v in GREYS.items()}


def _car_box(name, center, size, mat, pitch=0.0, yaw=0.0, bevel=0.012):
    verts, faces = _chamfer_geom(*size, bevel=bevel, pitch_x=pitch)
    return _link_mesh_object(name, verts, faces, center, mat, yaw)


def _car_slanted(name, bottom, top, x, width, depth, mat):
    (y0, z0), (y1, z1) = bottom, top
    length = math.hypot(y1 - y0, z1 - z0)
    pitch = math.degrees(math.atan2(y0 - y1, z1 - z0))  # +pitch leans the top toward −y
    return _car_box(name, (x, (y0 + y1) / 2, (z0 + z1) / 2), (width, depth, length), mat, pitch=pitch, bevel=0.006)


def _car_cylinder(name, center, radius, depth, axis, mat, pitch=0.0):
    verts, faces = _frustum_geom(radius, radius, depth, segments=24, axis=axis)
    if pitch:
        verts = [_rotate_xyz(*v, pitch_x=pitch) for v in verts]
    return _link_mesh_object(name, verts, faces, center, mat)


OPEN_DOOR_DEG = 65.0     # an open car door's swing on its front hinges (vehicle_geometry.outsiders)
C_PILLAR_RAKE_M = 0.45   # a sedan's C-pillar reaches the roof this far forward of the rear wall
C_PILLAR_DEPTH_M = 0.22  # its thickness across the slant
C_PILLAR_INSET_M = 0.03  # its centre inside the cabin side


def _build_cabin(spec, mats):
    b = spec['body']
    hw = b['half_width'] + 0.06
    front = b['dash_y'] + 0.25           # windshield base / firewall
    ws_top = b['dash_y'] - 0.35          # windshield top edge on the roof
    rear = b['rear_wall_y']
    sedan = b['trunk_len'] > 0 and not b['open_bed']  # a pickup's cab ends in a vertical wall
    roof_end = rear + (C_PILLAR_RAKE_M if sedan else 0.05)
    belt, roof, c = b['belt_z'], b['roof_z'], b['cushion_z']

    _car_box('floor', (0, (front + rear) / 2, -0.03), (2 * hw, front - rear, 0.06), mats['trim'])
    b_pillar = -0.45
    rear_door_end = (b['rear_y'] + b['third_y']) / 2 if b['third_y'] is not None else rear
    opened = set(spec.get('open_doors', ()))  # 'rear right door': swung out on its front hinge (vehicle_geometry)
    for sign, side in ((-1, 'left'), (1, 'right')):
        x = sign * hw
        spans = [('front', front, b_pillar), ('rear', b_pillar, rear_door_end)] if b['rear_y'] is not None else [
            ('front', front, rear)]
        spans = [(row, hinge, end) for row, hinge, end in spans if f'{row} {side} door' in opened]
        cut = [front, *(y for _, h, e in spans for y in (h, e)), rear]  # closed panels between the open doors
        for i in range(0, len(cut), 2):
            if cut[i] - cut[i + 1] > 0.02:
                _car_box(f'door-{side}-{i}', (x, (cut[i] + cut[i + 1]) / 2, belt / 2), (0.06, cut[i] - cut[i + 1], belt),
                         mats['shell'])
        for row, hinge, end in spans:
            a = math.radians(sign * OPEN_DOOR_DEG)
            length = hinge - end
            along = (math.sin(a), -math.cos(a))  # from the hinge toward the free edge, swung out
            mid = lambda t: (x + along[0] * length * t, hinge + along[1] * length * t)  # noqa: E731
            _car_box(f'door-{side}-{row}-open', (*mid(0.5), belt / 2), (0.06, length, belt), mats['shell'],
                     yaw=math.degrees(a))
            _car_box(f'door-{side}-{row}-rail', (*mid(0.5), roof - 0.04), (0.05, length, 0.05), mats['shell'],
                     yaw=math.degrees(a))
            _car_box(f'door-{side}-{row}-post', (*mid(0.97), (belt + roof) / 2), (0.05, 0.05, roof - belt),
                     mats['shell'], yaw=math.degrees(a))
        _car_slanted(f'a-pillar-{side}', (front, belt), (ws_top, roof), x - sign * 0.03, 0.07, 0.09, mats['shell'])
        pillars = [-0.45] + ([(b['rear_y'] + b['third_y']) / 2] if b['third_y'] is not None else [])
        for i, y in enumerate(pillars):
            _car_box(f'pillar-{i}-{side}', (x, y, (belt + roof) / 2), (0.07, 0.12, roof - belt), mats['shell'])
        if sedan:
            _car_slanted(f'c-pillar-{side}', (rear, belt), (roof_end, roof), x - sign * C_PILLAR_INSET_M, 0.07,
                         C_PILLAR_DEPTH_M, mats['shell'])
        else:
            _car_box(f'd-pillar-{side}', (x - sign * 0.02, rear + 0.1, (belt + roof) / 2), (0.1, 0.2, roof - belt), mats['shell'])
    _car_box('roof', (0, (ws_top + roof_end) / 2, roof + 0.03), (2 * hw, ws_top - roof_end, 0.06), mats['shell'])
    _car_box('rear-wall', (0, rear, belt / 2), (2 * hw, 0.08, belt), mats['shell'])
    if not sedan:
        _car_box('tailgate-header', (0, rear, roof - 0.04), (2 * hw, 0.08, 0.08), mats['shell'])

    _car_box('dashboard', (0, b['dash_y'] + 0.13, (0.45 + belt + 0.12) / 2), (2 * b['half_width'], 0.26, belt + 0.12 - 0.45), mats['dash'])
    driver_x = spec['seats']['driver'][0]
    _car_box('instrument-hood', (driver_x, b['dash_y'] + 0.05, belt + 0.15), (0.42, 0.14, 0.08), mats['dash'])
    wheel_c = (driver_x, b['dash_y'] - 0.14, belt + 0.04)
    _car_cylinder('steering-wheel', wheel_c, 0.19, 0.035, 'Y', mats['wheel'], pitch=-25)
    _car_cylinder('steering-hub', wheel_c, 0.06, 0.07, 'Y', mats['dash'], pitch=-25)
    _car_box('console', (0, (b['dash_y'] - 0.25) / 2, 0.28), (0.24, b['dash_y'] + 0.25, 0.5), mats['dash'])

    for seat in ('driver', 'front-passenger'):  # no headrests, as film crews take them off for in-car shots: they hid the
        # mannequins; the sketch is a blueprint of camera and places, the render keeps the car's headrests
        x, y = spec['seats'][seat]
        _car_box(f'{seat}-pedestal', (x, y, (c - 0.12) / 2), (0.40, 0.42, c - 0.12), mats['trim'])
        _car_box(f'{seat}-cushion', (x, y + 0.02, c - 0.06), (0.52, 0.52, 0.12), mats['seat'])
        _car_box(f'{seat}-back', (x, y - 0.25, c + 0.30), (0.52, 0.13, 0.64), mats['seat'], pitch=14)
    for row, y in (('rear', b['rear_y']), ('third', b['third_y'])):
        if y is None:
            continue
        width = 2 * b['rear_x'] + 0.52
        _car_box(f'{row}-base', (0, y, (c - 0.12) / 2), (width, 0.48, c - 0.12), mats['trim'])
        _car_box(f'{row}-cushion', (0, y + 0.02, c - 0.06), (width, 0.52, 0.12), mats['seat'])
        _car_box(f'{row}-back', (0, y - 0.27, c + 0.30), (width, 0.13, 0.64), mats['seat'], pitch=14)

    hood = b['hood_len']
    _car_box('hood', (0, front + hood / 2, (belt + 0.02 - 0.05) / 2), (2 * hw, hood, belt + 0.07), mats['shell'])
    tail = rear - b['trunk_len']
    if sedan:
        _car_box('trunk', (0, rear - b['trunk_len'] / 2, (belt - 0.05) / 2), (2 * hw, b['trunk_len'], belt + 0.05), mats['shell'])
    elif b['open_bed']:  # bed floor, two side walls and the tailgate, open on top
        mid, wall = (rear + tail) / 2, belt - 0.1
        _car_box('bed-floor', (0, mid, 0.0), (2 * hw, b['trunk_len'], 0.06), mats['shell'])
        for sign in (-1, 1):
            _car_box(f'bed-side-{sign}', (sign * hw, mid, wall / 2), (0.06, b['trunk_len'], wall), mats['shell'])
        _car_box('tailgate', (0, tail, wall / 2), (2 * hw, 0.06, wall), mats['shell'])
    lift = b['floor_h']  # a truck cab stands higher above the road
    _car_box('skirt', (0, (front + hood + tail) / 2, -0.2 - lift / 2), (2 * hw, front + hood - tail, 0.34 + lift), mats['shell'])
    radius = 0.36 + lift / 2
    rear_axle = (b['rear_y'] - 0.35 if b['rear_y'] is not None and not b['open_bed']
                 else (rear + tail) / 2 if b['open_bed'] else rear - 0.5)
    for y in (front + hood * 0.45, rear_axle):
        for sign in (-1, 1):
            _car_cylinder(f'wheel-{y:.2f}-{sign}', (sign * (hw + 0.01), y, radius - 0.64 - lift), radius, 0.26, 'X',
                          mats['wheel'])
    _car_box('road', (0, 0, -0.66 - lift), (40, 60, 0.02), mats['ground'], bevel=0)


def _view(view: dict, clip: float | None) -> View:
    target = view.get('target_m') or [view['position_m'][0] + view['forward'][0],
                                      view['position_m'][1] + view['forward'][1], view['position_m'][2]]
    return View(tuple(view['position_m']), tuple(target), view['hfov_degrees'], view['width_px'], view['height_px'], clip,
                view.get('roll_degrees', 0.0))


def lens_blockers(objects: list[dict], view: dict) -> set[str]:
    """Ids of the objects in this spec view's camera space (blocks_lens)."""
    pos, target = view['position_m'], _view(view, None).target
    return {o['id'] for o in objects if blocks_lens(o, pos, target, reach=view.get('clear_m', LENS_CLEAR_M))}


def pulled_walls(spec: dict, view: dict) -> set[str]:
    """The room shell's pieces the camera stands behind, pulled as a set's wild walls. A near plane is square to the
    lens and cannot clear a wall the lens meets at a slant: a wide shot backed out through a side wall and re-aimed
    at the people drew that wall over half the frame (Learning S1P1)."""
    if spec.get('outdoor'):
        return set()
    w, d, h = spec['room_m']
    x, y, z = view['position_m']
    return {name for name, behind in (('left-wall', x < 0), ('right-wall', x > w), ('far-wall', y > d),
                                      *((f'entrance-wall{p}', y < 0) for p in ('', '-left', '-right', '-lintel', '-sill')),
                                      ('ceiling', z > h)) if behind}


def room_scenes(spec: dict) -> list[Scene]:
    """One scene per spec view: the room minus the walls the camera stands behind, its objects minus those culled for
    that camera, the view's mannequins."""
    with _collect() as base:
        _build_room(spec)
        _build_objects(spec)
        for oid, meshes in CREATED.items():  # CREATED is module state: read it under the same lock
            for mesh in meshes:
                mesh.group = oid
    scenes = []
    for view in spec['views']:
        hidden = set(view.get('culled_ids', ())) | lens_blockers(spec['objects'], view) | pulled_walls(spec, view)
        with _collect() as actors:
            for occ in view.get('mannequins', []):
                build_mannequin(occ, occ.get('seat_z', 0.45))
        scenes.append(Scene([m for m in base if (m.group or m.name) not in hidden] + actors,
                            _view(view, view.get('clip_start_m')), bool(spec.get('outdoor'))))
    return scenes


def car_scene(job: dict) -> Scene:
    with _collect() as meshes:
        _build_cabin(job, _car_materials())
        for occ in job['occupants']:
            build_mannequin(occ, job['body']['cushion_z'])
    cam = job['camera']
    return Scene(meshes, View(tuple(cam['position']), tuple(cam['target']), cam['hfov'],
                              job['width_px'], job['height_px'], 0.04))
