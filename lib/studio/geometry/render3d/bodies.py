"""Mannequins, animals and crowds."""
import functools
import math

from lib.studio.geometry.render3d.mesh_prims import (
    CREATED, _box, _chamfer_box, _chamfer_geom, _cone, _cyl, _frustum_geom, _icosphere_geom, _limb_geom,
    _link_mesh_object, _make_material, _prism, _prism_geom, _rotate_xyz, _shade, _sphere,
)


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


def _crawling(z):
    return [('torso', (0, -0.45, z - 0.08), (0.40, 0.65, 0.22), 'base', 0),
            *[part for s in (-1, 1) for part in (
                (f'arm-{s}', (s * 0.18, -0.22, z / 2 - 0.05), (0.09, 0.10, z - 0.1), 'base', 0),
                (f'thigh-{s}', (s * 0.1, -0.74, z / 2 - 0.05), (0.14, 0.14, z - 0.1), 'dark', 0),
                (f'shin-{s}', (s * 0.1, -0.98, 0.06), (0.12, 0.50, 0.12), 'dark', 0))]]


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


def _skeleton(posture, seat_z, head_z, prone=False, hanging=False):
    """Articulated body, local to the hip spot (+y forward): torso prisms (name, centre, bottom w/d/h, top w/d,
    top shift y, pitch), the right side's joints (mirrored for the left) and the collar. A neutral default pose:
    the sketch fixes where a body is, its posture and facing, not gestures."""
    if posture == 'lying':  # on the back, or prone (toes and hands down), head towards +y; pitch -90 lays a prism's top towards the head
        z = head_z
        torso = [('pelvis', (0, -0.66, z - 0.01), (0.34, 0.18, 0.19), (0.30, 0.18), 0.0, -90),
                 ('torso', (0, -0.38, z), (0.30, 0.20, 0.42), (0.39, 0.21), 0.0, -90)]
        return torso, {'hip': (0.10, -0.70, z - 0.02), 'knee': (0.10, -1.10, z - 0.02),
                       'ankle': (0.10, -1.48, z - 0.03), 'heel': (0.10, -1.48, z - 0.03),
                       'toe': (0.10, -1.52, z - 0.13 if prone else z + 0.11), 'shoulder': (0.17, -0.25, z - 0.01),
                       **({'elbow': (0.27, -0.08, z - 0.28), 'wrist': (0.14, 0.14, z - 0.30)} if prone else
                          {'elbow': (0.25, -0.49, z - 0.02), 'wrist': (0.22, -0.76, z - 0.03)})}, (0.0, -0.17, z)
    if posture == 'crawling':  # on hands and knees, the body behind the head
        z = head_z - 0.08
        torso = [('pelvis', (0, -0.72, z), (0.34, 0.18, 0.18), (0.30, 0.18), 0.0, -90),
                 ('torso', (0, -0.41, z), (0.30, 0.20, 0.46), (0.39, 0.21), 0.0, -90)]
        return torso, {'hip': (0.10, -0.76, z - 0.04), 'knee': (0.10, -0.72, 0.06), 'ankle': (0.10, -1.14, 0.06),
                       'heel': (0.10, -1.14, 0.06), 'toe': (0.10, -1.28, 0.03), 'shoulder': (0.17, -0.25, z - 0.02),
                       'elbow': (0.20, -0.25, z * 0.5), 'wrist': (0.18, -0.20, 0.04)}, (0.0, -0.17, z)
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
    if hanging:  # by the hands, from a sill over the head
        j['wrist'] = (0.20, 0.14, head_z + 0.42)
    elif posture == 'standing':  # arms hang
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


def _articulated_body(key, origin, body_yaw, posture, seat_z, head, mats, prone=False, aloft=''):
    torso, joints, collar = _skeleton(posture, seat_z, head[2] - origin[2], prone, aloft == 'hanging')
    hidden = ('hip', 'knee', 'heel') if aloft == 'window' else ()  # by the wall under the sill
    made = []
    for name, local, (bw, bd, bh), (tw, td), shift_y, pitch in torso:
        verts, faces = _prism_geom(bw, bd, tw, td, bh, shift_top_y=shift_y, pitch_x=pitch)
        made.append(_link_mesh_object(f'{key}-{name}', verts, faces, _offset(origin, body_yaw, 0, *local),
                                      mats['base'], body_yaw))
    for s in (-1, 1):
        side = {k: (s * x, y, z) for k, (x, y, z) in joints.items()}
        for name, a, b, r0, r1 in _LIMBS:
            if a in hidden:
                continue
            mat = 'base' if name == 'upper-arm' or (name == 'thigh' and posture == 'seated') else 'dark'
            verts, faces = _limb_geom(side[a], side[b], r0, r1)
            if verts:
                made.append(_link_mesh_object(f'{key}-{name}-{s}', verts, faces, origin, mats[mat], body_yaw))
        for name, at, r, mat in _JOINTS:
            if at in hidden:
                continue
            verts, faces = _icosphere_geom(r, subdivisions=1)
            made.append(_link_mesh_object(f'{key}-{name}-{s}', verts, faces, _offset(origin, body_yaw, 0, *side[at]),
                                          mats[mat]))
    collar_w = _offset(origin, body_yaw, 0, *collar)
    skull = head if posture in ('lying', 'crawling') else (head[0], head[1], head[2] - 0.075)
    if math.dist(collar_w, skull) <= 0.35:
        verts, faces = _limb_geom(collar_w, skull, 0.052, 0.046, segments=16)
        made.append(_link_mesh_object(f'{key}-neck', verts, faces, (0.0, 0.0, 0.0), mats['base']))
    return made


def _proxy_body(key, origin, body_yaw, posture, seat_z, head, mats):
    """Box body: the occlusion stand-in (room_blocking), solid between arms and torso where the drawn body has gaps
    a camera could slip through."""
    parts = (_seated(seat_z) if posture == 'seated' else _lying(head[2] - origin[2]) if posture == 'lying'
             else _crawling(head[2] - origin[2]) if posture == 'crawling'
             else _upright(0.95 if posture == 'standing' else 0.55))
    made = []
    for name, local, size, mat, pitch in parts:
        verts, faces = _chamfer_geom(*size, bevel=0.012, pitch_x=pitch)
        made.append(_link_mesh_object(f'{key}-{name}', verts, faces, _offset(origin, body_yaw, 0, *local),
                                      mats[mat], body_yaw))
    if posture not in ('lying', 'crawling'):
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
    body = (key, origin, occ.get('body_yaw', 0.0), occ.get('posture', 'seated'), seat_z, head, mats)
    made = _proxy_body(*body) if proxy else _articulated_body(*body, prone=occ.get('prone', False), aloft=occ.get('aloft', ''))
    yaw, pitch = occ['yaw_pitch']
    mats |= {'hair': _shade(rgb, 0.35), 'ear': _shade(rgb, 0.8), 'mouth': _shade(rgb, 0.3),
             'sclera': (0.80, 0.79, 0.76), 'iris': (0.02, 0.02, 0.025)}
    for name, verts, faces, mat in _head_template():
        made.append(_link_mesh_object(f'{key}-{name}', [_rotate_xyz(*v, pitch_x=pitch) for v in verts], faces,
                                      head, mats[mat], yaw))
    return made
