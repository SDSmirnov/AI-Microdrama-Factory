"""Meshes of a sketch scene: boxes, prisms, cylinders, cones, spheres, limbs."""
import math
import threading
from contextlib import contextmanager

from lib.studio.geometry.render3d.scene import Mesh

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


def _tube(obj, name, mats, mat, p0, p1, r0, r1, segments=10):
    verts, faces = _limb_geom(p0, p1, r0, r1, segments)
    created = _link_mesh_object(f"{obj['id']}-{name}", verts, faces, obj['center_m'], mats[mat], obj['yaw_degrees'])
    CREATED.setdefault(obj['id'], []).append(created)
    return created
