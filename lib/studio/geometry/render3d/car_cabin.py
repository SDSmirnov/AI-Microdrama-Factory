"""The car cabin of an interior sketch."""
import math

from lib.studio.geometry.render3d.mesh_prims import _chamfer_geom, _frustum_geom, _link_mesh_object, _rotate_xyz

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


OPEN_DOOR_DEG = 65.0     # an open car door's swing on its front hinges (car_people.outsiders)
SIDE_M = 0.06            # the cabin side, this far outside the body's half width
B_PILLAR_Y = -0.45       # behind the front seats' hips
PILLAR_M = (0.07, 0.12)  # an upright pillar, wide and deep
C_PILLAR_RAKE_M = 0.45   # a sedan's C-pillar reaches the roof this far forward of the rear wall
C_PILLAR_DEPTH_M = 0.22  # its thickness across the slant
C_PILLAR_INSET_M = 0.03  # its centre inside the cabin side


def _build_cabin(spec, mats):
    b = spec['body']
    hw = b['half_width'] + SIDE_M
    front = b['dash_y'] + 0.25           # windshield base / firewall
    ws_top = b['dash_y'] - 0.35          # windshield top edge on the roof
    rear = b['rear_wall_y']
    sedan = b['trunk_len'] > 0 and not b['open_bed']  # a pickup's cab ends in a vertical wall
    roof_end = rear + (C_PILLAR_RAKE_M if sedan else 0.05)
    belt, roof, c = b['belt_z'], b['roof_z'], b['cushion_z']

    _car_box('floor', (0, (front + rear) / 2, -0.03), (2 * hw, front - rear, 0.06), mats['trim'])
    rear_door_end = (b['rear_y'] + b['third_y']) / 2 if b['third_y'] is not None else rear
    opened = set(spec.get('open_doors', ()))  # 'rear right door': swung out on its front hinge (vehicle_geometry)
    for sign, side in ((-1, 'left'), (1, 'right')):
        x = sign * hw
        spans = [('front', front, B_PILLAR_Y), ('rear', B_PILLAR_Y, rear_door_end)] if b['rear_y'] is not None else [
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
        pillars = [B_PILLAR_Y] + ([(b['rear_y'] + b['third_y']) / 2] if b['third_y'] is not None else [])
        for i, y in enumerate(pillars):
            _car_box(f'pillar-{i}-{side}', (x, y, (belt + roof) / 2), (*PILLAR_M, roof - belt), mats['shell'])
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
