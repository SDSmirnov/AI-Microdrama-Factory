"""Render3d: scenes, furniture builders and the mannequin body."""
import json
import unittest
from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_body, car_people, car_shots
from lib.studio.geometry.render3d import shapes, bodies, furniture, mesh_prims
from lib.studio.geometry.rooms.room_sketch import _view_meta, build_sketch_spec


ANCHORS = {'room_m': [6, 5], 'objects': [
    {'id': 'dining-table', 'label': 'Dining table', 'x': 0.5, 'y': 0.6, 'z': 0.2, 'width_x': 0.3, 'depth_y': 0.2},
    {'id': 'tall-cabinet', 'label': 'Tall cabinet', 'x': 0.1, 'y': 0.9, 'z': 0.5, 'width_x': 0.1, 'depth_y': 0.1},
]}


def view(position, target, **extra):
    return {'name': 'v', 'suffix': 'View-From-Entrance', 'position_m': position, 'target_m': target,
            'forward': [0, 1], 'hfov_degrees': 60, 'width_px': 576, 'height_px': 1024, **extra}


def car_job(shot='front-center-back'):
    body = car_body.BODIES['suv']
    occ = (car_people.Occupant('Kid', 'rear-left', 'red', '#d62828', 'rear-right'), car_people.Occupant('Girl', 'rear-right', 'blue', '#1d6fd6'))
    cam = car_shots.build_camera(shot, body, 'lhd', 'WS', (9, 16), 'rear-left')
    return vg.sketch_spec(vg.Blocking('SUV', 'suv', 'lhd', shot, 't', cam, occ, (9, 16)))


class SceneTests(unittest.TestCase):
    def test_car_scene_has_cabin_and_one_mannequin_per_occupant(self):
        scene = shapes.car_scene(car_job())
        heads = [m for m in scene.meshes if m.name.endswith('-head')]
        self.assertEqual(sorted(m.name for m in heads), ['rear-left-head', 'rear-right-head'])
        self.assertTrue(any(m.name == 'steering-wheel' for m in scene.meshes))
        self.assertEqual((scene.view.width_px, scene.view.height_px, scene.view.clip_start), (1152, 1024, 0.04))  # 9:16 frame band in a 2× cabin (vg.CAR_SKETCH_WIDTH)
        json.dumps(scene.to_dict())

    def test_pov_owner_gets_no_mannequin(self):
        names = {m.name for m in shapes.car_scene(car_job('pov:rear-left>rear-right')).meshes}
        self.assertNotIn('rear-left-head', names)
        self.assertIn('rear-right-head', names)

    def test_meshes_are_world_space(self):
        job = car_job()
        occ = job['occupants'][0]
        head = next(m for m in shapes.car_scene(job).meshes if m.name == 'rear-left-head')
        local = bodies._head_template()[0][1]
        yaw, pitch = occ['yaw_pitch']
        want = bodies._offset(occ['head'], yaw, pitch, *(sum(v[i] for v in local) / len(local) for i in range(3)))
        centre = [sum(v[i] for v in head.verts) / len(head.verts) for i in range(3)]
        for got, w in zip(centre, want):
            self.assertAlmostEqual(got, w, places=6)

    def test_room_views_cull_per_camera_and_add_their_mannequins(self):
        spec = build_sketch_spec(ANCHORS, [], {})
        actor = {'id': 'ann', 'color': [1, 0, 0], 'hip': [3, 2], 'head': [3, 2, 1.6], 'yaw_pitch': [0, 0],
                 'body_yaw': 0, 'posture': 'standing'}
        spec['views'] = [view([3, 0.3, 1.5], [3, 5, 1.5], culled_ids=['dining-table'], mannequins=[actor]),
                         view([0.6, 4.5, 1.0], [3, 0, 1.0])]  # inside the cabinet's footprint and height
        first, second = shapes.room_scenes(spec)
        groups = lambda s: {m.group for m in s.meshes}  # noqa: E731
        self.assertNotIn('dining-table', groups(first))
        self.assertIn('tall-cabinet', groups(first))
        self.assertIn('dining-table', groups(second))
        self.assertNotIn('tall-cabinet', groups(second))
        self.assertTrue(any(m.name.startswith('ann-') for m in first.meshes))
        self.assertFalse(any(m.name.startswith('ann-') for m in second.meshes))


def _signed_volume(verts, faces):
    return sum(a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])
               for a, b, c in ([verts[i] for i in f] for f in faces)) / 6


def _open_edges(faces):
    from collections import Counter
    edges = Counter(tuple(sorted(e)) for a, b, c in faces for e in ((a, b), (b, c), (c, a)))
    return sum(n == 1 for n in edges.values())


def _furniture(category, size, **extra):
    """One object at the origin, facing the entrance: parts by name → (low, high) world bounds."""
    obj = {'id': 'o', 'category': category, 'color': (0.5, 0.5, 0.5), 'center_m': [0, 0, size[2] / 2],
           'size_m': list(size), 'yaw_degrees': 0.0, **extra}
    with mesh_prims._collect() as sink:
        shapes._build_objects({'objects': [obj]})
    return {m.name.removeprefix('o-'): (tuple(map(min, zip(*m.verts))), tuple(map(max, zip(*m.verts)))) for m in sink}


class FurnitureTests(unittest.TestCase):
    def test_monitor_housing_is_shallow_and_behind_the_screen(self):
        parts = _furniture('monitor', (0.6, 0.2, 0.45))
        (_, _, bz0), (_, by1, _) = parts['bezel-bot']
        bz1 = parts['bezel-top'][1][2]
        (_, hy0, hz0), (_, hy1, hz1) = parts['rear-housing']
        self.assertGreater(hy1, by1)                 # sticks out behind the bezel
        self.assertLess(hy1 - hy0, 0.06)             # a few centimetres deep, not the screen height
        self.assertLess(hz1 - hz0, bz1 - bz0)        # no taller than the screen
        self.assertGreater(hz1 - hz0, 0.8 * (bz1 - bz0))

    def test_chair_stretcher_meets_the_rear_stile(self):
        parts = _furniture('chair', (0.5, 0.5, 0.9))
        for side in ('-1', '1'):
            (_, sy0, _), (_, sy1, _) = parts[f'stile-r-{side}']
            ry1 = parts[f'stretcher-{side}'][1][1]
            self.assertLessEqual(sy0, ry1)           # the rung's rear end reaches into the stile's footprint
            self.assertLess(ry1 - sy0, sy1 - sy0)


    def test_armchair_is_one_seat_a_sofa_several(self):  # Doppelganger: an armchair drew as a two-seat sofa
        self.assertEqual(sum(k.startswith('seat-') for k in _furniture('sofa', (0.9, 0.9, 0.85))), 1)
        self.assertEqual(sum(k.startswith('seat-') for k in _furniture('sofa', (2.0, 0.9, 0.85))), 3)

    def test_swivel_chair_stands_on_five_castors_inside_its_footprint(self):
        parts = _furniture('chair', (0.72, 0.6, 1.15), swivel=True)
        self.assertEqual(sum(k.startswith('castor-') for k in parts), 5)
        self.assertNotIn('stile-r-1', parts)
        lows, highs = zip(*parts.values())
        self.assertGreaterEqual(min(l[0] for l in lows), -0.36 - 1e-6)
        self.assertLessEqual(max(h[1] for h in highs), 0.3 + 1e-6)
        self.assertAlmostEqual(max(h[2] for h in highs), 1.15, delta=0.03)
        self.assertAlmostEqual(parts['seat'][1][2], furniture.SWIVEL_SEAT_M, delta=1e-6)


PROCEDURAL_BUILDERS = {
    'platform': (1.6, 1.2, 0.6),
    'staircase': (1.4, 3.0, 2.7),
    'ladder': (0.5, 0.18, 2.4),
    'balustrade': (2.0, 0.16, 1.05),
    'parapet': (3.0, 0.3, 1.0),
    'balcony': (2.4, 1.2, 1.1),
    'tree': (1.6, 1.6, 5.0),
    'hedge': (2.0, 0.5, 1.2),
    'lamppost': (0.3, 0.3, 4.0),
    'bench': (1.6, 0.6, 0.9),
    'fence': (3.0, 0.16, 1.2),
    'gate': (1.2, 0.16, 1.6),
    'wheelchair': (0.7, 1.1, 1.0),
    'curb': (4.0, 0.4, 0.15),
    'sidewalk': (4.0, 1.6, 0.15),
    'quadruped': (0.35, 0.9, 0.6),
    'crowd_cluster': (2.5, 2.5, 1.7),
}


class ProceduralBuilderTests(unittest.TestCase):
    def test_every_new_category_has_a_real_builder(self):
        for category in PROCEDURAL_BUILDERS:
            with self.subTest(category=category):
                self.assertIsNot(shapes.BUILDERS[category], furniture._generic)

    def test_every_new_builder_is_grounded_and_fits_its_box(self):
        for category, size in PROCEDURAL_BUILDERS.items():
            # The platform's approach step deliberately projects beyond the slab footprint.
            parts = {k: v for k, v in _furniture(category, size).items() if k != 'approach-step'}
            with self.subTest(category=category):
                self.assertGreater(len(parts), 1)
                low = [min(p[0][i] for p in parts.values()) for i in range(3)]
                high = [max(p[1][i] for p in parts.values()) for i in range(3)]
                self.assertGreaterEqual(low[2], -0.02)          # base sits on the floor
                self.assertLessEqual(high[2], size[2] + 0.1)    # no part towers past its declared height
                for axis in (0, 1):
                    self.assertLessEqual(abs(low[axis]), size[axis] / 2 + 0.1)
                    self.assertLessEqual(abs(high[axis]), size[axis] / 2 + 0.1)

    def test_staircase_is_a_stepped_flight_with_side_rails(self):
        parts = _furniture('staircase', (1.4, 3.0, 2.7))
        steps = sorted(n for n in parts if n.startswith('step-'))
        self.assertGreaterEqual(len(steps), 3)
        self.assertTrue(any(n.startswith('handrail-') for n in parts))
        self.assertLess(parts[steps[0]][1][2], parts[steps[-1]][1][2])  # rises front to back
        self.assertTrue(any(n.startswith('newel-') for n in parts))

    def test_stair_nosings_sit_on_the_front_lip_of_each_tread(self):
        parts = _furniture('staircase', (1.4, 3.0, 2.7))
        for name in (n for n in parts if n.startswith('nose-')):
            (_, ny0, _), _ = parts[name]
            (_, sy0, _), _ = parts[name.replace('nose-', 'step-')]
            self.assertAlmostEqual(ny0, sy0 + 0.01, places=2, msg=name)  # flush with the riser below it

    def test_gate_and_fence_are_not_the_same_silhouette(self):
        fence = _furniture('fence', (3.0, 0.16, 1.2))
        gate = _furniture('gate', (1.2, 0.16, 1.6))
        self.assertTrue(any(n.startswith('picket-') for n in fence))
        self.assertTrue(any(n.startswith('bar-') for n in gate))


POSTURES = ('standing', 'seated', 'kneeling', 'crouching', 'lying')


def _body(posture, proxy=False):
    from lib.studio.geometry.positions.positions import HEAD_Z
    occ = {'id': 'm', 'color': (0.2, 0.3, 0.8), 'hip': (0.0, 0.0), 'head': (0.0, 0.0, HEAD_Z[posture]),
           'yaw_pitch': (0, 0), 'body_yaw': 0, 'posture': posture}
    with mesh_prims._collect() as sink:
        bodies.build_mannequin(occ, proxy=proxy)
    return {m.name.removeprefix('m-'): m for m in sink}


class MannequinBodyTests(unittest.TestCase):
    """The drawn body is articulated; occlusion uses the solid box proxy, so a lens never threads an arm gap."""

    def test_every_part_is_closed_and_outward(self):
        for posture in POSTURES:
            for name, m in _body(posture).items():
                if name.startswith(('hair', 'head', 'sclera', 'iris', 'ear', 'mouth')):
                    continue  # HeadTests
                tris = [(f[0], f[i], f[i + 1]) for f in m.faces for i in range(1, len(f) - 1)]
                with self.subTest(posture=posture, part=name):
                    self.assertEqual(_open_edges(tris), 0)
                    self.assertGreater(_signed_volume(m.verts, tris), 0)

    def test_lying_torso_widens_towards_the_head(self):
        torso = _body('lying')['torso'].verts
        near, far = max(v[1] for v in torso), min(v[1] for v in torso)
        width = lambda y: max(v[0] for v in torso if abs(v[1] - y) < 1e-6) * 2  # noqa: E731
        self.assertGreater(width(near), width(far))  # shoulders at the head end

    def test_neck_joins_torso_and_head(self):
        for posture in POSTURES:
            with self.subTest(posture=posture):
                self.assertIn('neck', _body(posture))

    def test_occlusion_uses_the_box_proxy(self):
        from lib.studio.geometry.positions.positions import Pose
        from lib.studio.geometry.blocking.lens_clearance import _parts
        drawn, proxy = _body('standing'), _body('standing', proxy=True)
        self.assertIn('forearm-1', drawn)
        self.assertNotIn('forearm-1', proxy)
        self.assertEqual(len(_parts(Pose(0.5, 0.5, 0, 'standing', None, 'placement'), (6, 5))), len(proxy))


class HeadTests(unittest.TestCase):
    """The mannequin head: closed, outward-wound, symmetric, the size of a real head, facing +y."""

    def setUp(self):
        self.parts = {name: (verts, faces) for name, verts, faces, _ in bodies._head_template()}

    def test_head_is_closed_outward_and_head_sized(self):
        verts, faces = self.parts['head']
        self.assertEqual(_open_edges(faces), 0)
        self.assertGreater(_signed_volume(verts, faces), 0.0025)  # m³: an adult head is ~3–4 l
        self.assertLess(_signed_volume(verts, faces), 0.0045)
        for axis, (lo, hi) in enumerate(((0.14, 0.17), (0.18, 0.23), (0.20, 0.25))):
            span = max(v[axis] for v in verts) - min(v[axis] for v in verts)
            self.assertTrue(lo < span < hi, (axis, span))

    def test_every_part_is_outward_wound(self):
        for name, (verts, faces) in self.parts.items():
            self.assertGreater(_signed_volume(verts, faces), 0, name)

    def test_hair_rim_is_the_only_open_edge(self):
        self.assertEqual(_open_edges(self.parts['hair'][1]), 48)

    def test_mirror_symmetric(self):
        verts = {tuple(round(c, 9) for c in v) for v in self.parts['head'][0]}
        self.assertTrue(all((round(-x, 9) or 0.0, y, z) in verts for x, y, z in verts))

    def test_face_points_forward(self):
        tip = max(self.parts['head'][0], key=lambda v: v[1])  # nose tip: on the midline, below the eyes
        self.assertLess(abs(tip[0]), 0.005)
        self.assertLess(tip[2], min(v[2] for v in self.parts['iris-1'][0]))
        for s in (-1, 1):
            iris, sclera = self.parts[f'iris-{s}'][0], self.parts[f'sclera-{s}'][0]
            self.assertGreater(max(v[1] for v in iris), max(v[1] for v in sclera))  # iris in front of the eyeball
            self.assertEqual(s > 0, min(v[0] for v in iris) > 0)

    def test_negative_pitch_looks_down(self):
        """car_people.head_yaw gives gaze 'down' as pitch -35: the face must drop, not rise."""
        def mouth_z(pitch):
            occ = {'id': 'a', 'color': [1, 0, 0], 'hip': [0, 0], 'head': [0, 0, 1.6], 'yaw_pitch': [0, pitch],
                   'posture': 'standing'}
            with mesh_prims._collect() as sink:
                bodies.build_mannequin(occ)
            mouth = next(m for m in sink if m.name == 'a-mouth')
            return sum(v[2] for v in mouth.verts) / len(mouth.verts)
        self.assertLess(mouth_z(-35), mouth_z(0))
        self.assertGreater(mouth_z(35), mouth_z(0))

    def test_yaw_turns_the_face(self):
        occ = {'id': 'a', 'color': [1, 0, 0], 'hip': [0, 0], 'head': [0, 0, 1.6], 'yaw_pitch': [90, 0],
               'posture': 'standing'}
        with mesh_prims._collect() as sink:
            bodies.build_mannequin(occ)
        mouth = next(m for m in sink if m.name == 'a-mouth')
        self.assertLess(sum(v[0] for v in mouth.verts) / len(mouth.verts), -0.05)  # yaw 90 = facing -x


class MetaTests(unittest.TestCase):
    def test_side_depth_and_culling(self):
        spec = build_sketch_spec(ANCHORS, [], {})
        spec['views'] = [view([3, 0.3, 1.5], [3, 5, 1.5], culled_ids=['tall-cabinet'])]
        meta = _view_meta(spec)['v']
        self.assertTrue(meta['dining-table']['in_front'] and meta['dining-table']['visible'])
        self.assertAlmostEqual(meta['dining-table']['img_x'], 0.5, places=6)
        self.assertFalse(meta['tall-cabinet']['in_front'])
        spec['views'] = [view([3, 4.9, 1.5], [3, 5.9, 1.5])]  # looking at the far wall: the table is behind
        self.assertFalse(_view_meta(spec)['v']['dining-table']['in_front'])
