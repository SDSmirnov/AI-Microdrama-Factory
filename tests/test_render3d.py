"""render3d: engine-neutral scenes, the factory, the Blender engine's failure path, room-view metadata."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import vehicle_geometry as vg
from lib.studio.render3d import shapes
from lib.studio.render3d.engines.blender import BlenderEngine
from lib.studio.render3d.factory import get_engine
from lib.studio.room_sketch import _view_meta, build_sketch_spec

ANCHORS = {'room_m': [6, 5], 'objects': [
    {'id': 'dining-table', 'label': 'Dining table', 'x': 0.5, 'y': 0.6, 'z': 0.2, 'width_x': 0.3, 'depth_y': 0.2},
    {'id': 'tall-cabinet', 'label': 'Tall cabinet', 'x': 0.1, 'y': 0.9, 'z': 0.5, 'width_x': 0.1, 'depth_y': 0.1},
]}


def view(position, target, **extra):
    return {'name': 'v', 'suffix': 'View-From-Entrance', 'position_m': position, 'target_m': target,
            'forward': [0, 1], 'hfov_degrees': 60, 'width_px': 576, 'height_px': 1024, **extra}


def car_job(shot='front-center-back'):
    body = vg.BODIES['suv']
    occ = (vg.Occupant('Kid', 'rear-left', 'red', '#d62828', 'rear-right'), vg.Occupant('Girl', 'rear-right', 'blue', '#1d6fd6'))
    cam = vg.build_camera(shot, body, 'lhd', 'WS', (9, 16), 'rear-left')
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
        local = shapes._head_template()[0][1]
        yaw, pitch = occ['yaw_pitch']
        want = shapes._offset(occ['head'], yaw, pitch, *(sum(v[i] for v in local) / len(local) for i in range(3)))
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
    with shapes._collect() as sink:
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
        self.assertAlmostEqual(parts['seat'][1][2], shapes.SWIVEL_SEAT_M, delta=1e-6)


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
                self.assertIsNot(shapes.BUILDERS[category], shapes._generic)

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
    from lib.studio.positions import HEAD_Z
    occ = {'id': 'm', 'color': (0.2, 0.3, 0.8), 'hip': (0.0, 0.0), 'head': (0.0, 0.0, HEAD_Z[posture]),
           'yaw_pitch': (0, 0), 'body_yaw': 0, 'posture': posture}
    with shapes._collect() as sink:
        shapes.build_mannequin(occ, proxy=proxy)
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
        from lib.studio.positions import Pose
        from lib.studio.room_blocking import _parts
        drawn, proxy = _body('standing'), _body('standing', proxy=True)
        self.assertIn('forearm-1', drawn)
        self.assertNotIn('forearm-1', proxy)
        self.assertEqual(len(_parts(Pose(0.5, 0.5, 0, 'standing', None, 'placement'), (6, 5))), len(proxy))


class HeadTests(unittest.TestCase):
    """The mannequin head: closed, outward-wound, symmetric, the size of a real head, facing +y."""

    def setUp(self):
        self.parts = {name: (verts, faces) for name, verts, faces, _ in shapes._head_template()}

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
        """vehicle_geometry.head_yaw gives gaze 'down' as pitch -35: the face must drop, not rise."""
        def mouth_z(pitch):
            occ = {'id': 'a', 'color': [1, 0, 0], 'hip': [0, 0], 'head': [0, 0, 1.6], 'yaw_pitch': [0, pitch],
                   'posture': 'standing'}
            with shapes._collect() as sink:
                shapes.build_mannequin(occ)
            mouth = next(m for m in sink if m.name == 'a-mouth')
            return sum(v[2] for v in mouth.verts) / len(mouth.verts)
        self.assertLess(mouth_z(-35), mouth_z(0))
        self.assertGreater(mouth_z(35), mouth_z(0))

    def test_yaw_turns_the_face(self):
        occ = {'id': 'a', 'color': [1, 0, 0], 'hip': [0, 0], 'head': [0, 0, 1.6], 'yaw_pitch': [90, 0],
               'posture': 'standing'}
        with shapes._collect() as sink:
            shapes.build_mannequin(occ)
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



def _box(oid, centre, size, yaw=0.0):
    return {'id': oid, 'center_m': list(centre), 'size_m': list(size), 'yaw_degrees': yaw}


class LensClearanceTests(unittest.TestCase):
    """The camera strikes what stands in its own space: around the lens and the first half-metre of its sight line."""

    def test_camera_inside_or_pressed_against_an_object_strikes_it(self):
        sofa = _box('sofa', (2, 2, 0.4), (2, 0.9, 0.8))
        self.assertTrue(shapes.blocks_lens(sofa, (2, 2, 0.5), (2, 5, 1.5)))
        window = _box('window-wall', (2.25, 5.94, 1.6), (4.5, 0.12, 3.2))  # Doppelganger S3P4
        self.assertTrue(shapes.blocks_lens(window, (2.25, 6.19, 1.6), (2.25, 5.52, 1.6)))

    def test_what_stands_farther_off_or_under_the_subject_stays(self):
        self.assertFalse(shapes.blocks_lens(_box('table', (2, 3.5, 0.4), (1, 1, 0.8)), (2, 2, 1.5), (2, 5, 1.5)))
        table = _box('table', (2, 2, 0.375), (1.2, 0.8, 0.75))  # an insert shot of a cup on it, from 0.3 m above
        self.assertFalse(shapes.blocks_lens(table, (2, 1.9, 1.1), (2, 2.0, 0.8)))
        self.assertFalse(shapes.blocks_lens(_box('rack', (1, 2, 1), (0.5, 0.5, 2)), (2, 2, 1.5), (2, 5, 1.5)))

    def test_turned_box(self):
        bar = _box('bar', (2, 2.3, 0.5), (2, 0.2, 1), yaw=90)  # runs along y after the turn
        self.assertTrue(shapes.blocks_lens(bar, (2, 1.9, 0.5), (2, 5, 0.5)))
        self.assertFalse(shapes.blocks_lens(bar, (2.5, 1.9, 0.5), (2.5, 5, 0.5)))

    def test_room_scenes_drop_the_struck_object(self):
        spec = build_sketch_spec(ANCHORS, [], {})
        table = next(o for o in spec['objects'] if o['id'] == 'dining-table')
        x, y, _ = table['center_m']
        spec['views'] = [view([x, y - 0.1, 0.5], [x, 5, 0.5])]
        groups = {m.group for m in shapes.room_scenes(spec)[0].meshes}
        self.assertNotIn('dining-table', groups)
        self.assertIn('tall-cabinet', groups)

    def test_a_camera_outside_the_room_pulls_the_walls_it_stands_behind(self):
        """Learning S1P1: a wide shot backed out through the right wall and re-aimed at a slant drew that wall."""
        spec = build_sketch_spec(ANCHORS, [], {})
        spec['views'] = [view([6.6, 1.0, 1.5], [3, 3, 1.0]), view([3, 2, 1.5], [3, 5, 1.5])]
        outside, inside = (shapes.pulled_walls(spec, v) for v in spec['views'])
        self.assertEqual(outside, {'right-wall'})
        self.assertEqual(inside, set())
        names = {m.name for m in shapes.room_scenes(spec)[0].meshes}
        self.assertNotIn('right-wall', names)
        self.assertIn('left-wall', names)

    def test_close_shot_cut_clears_the_wall_a_full_depth_ceiling_reaches(self):
        from lib.studio.room_sketch import _cut
        ceiling = _box('ceiling', (2.25, 3.0, 3.15), (4.5, 6.0, 0.1))  # front face at the far wall
        cut = _cut([ceiling], [2.25, 6.19], (0, -1), 0.24, inset=0.05)
        self.assertGreater(cut['clip_start_m'], 0.19 + 0.01)  # past the wall's inner face, 0.19 m off

    def test_camera_inside_the_room_gets_no_near_plane_behind_the_lens(self):
        from lib.studio.room_sketch import _cut
        floor = _box('floor', (3.25, 2.75, 0.0), (6.5, 5.5, 0.02))  # front face behind the camera
        cut = _cut([floor], [0.41, 2.75], (1, 0), 0.22)  # cut 0.22 m ahead, wall face 0.28 m behind
        self.assertIsNone(cut['clip_start_m'])


class GlassTests(unittest.TestCase):
    def test_window_glass_is_translucent_and_its_frame_opaque(self):
        obj = {'id': 'w', 'category': 'window', 'color': (0.5, 0.6, 0.7), 'center_m': [0, 0, 1],
               'size_m': [2, 0.1, 2], 'yaw_degrees': 0.0}
        with shapes._collect() as sink:
            shapes._build_objects({'objects': [obj]})
        opacity = {m.name: m.opacity for m in sink}
        self.assertEqual(opacity['w-glass'], shapes.GLASS_OPACITY)
        self.assertTrue(all(v == 1.0 for k, v in opacity.items() if k != 'w-glass'))

    def test_glazed_walls_are_windows(self):
        from lib.studio.room_models import classify_object
        for name in ('window-wall', 'Panoramic Window Wall', 'glass-wall'):
            self.assertEqual(classify_object({'id': name}), 'window', name)
        self.assertEqual(classify_object({'id': 'server-partition-wall'}), 'panel')

    def test_a_parapet_is_a_solid_wall_unless_railed(self):
        from lib.studio.room_models import classify_object
        for name in ('front-brick-parapet', 'Bridge Parapet', 'left-party-parapet'):
            self.assertEqual(classify_object({'id': name}), 'parapet', name)
        self.assertEqual(classify_object({'id': 'parapet-railing'}), 'balustrade')
        parts = _furniture('parapet', (3.0, 0.3, 1.0))
        self.assertFalse(any('baluster' in k for k in parts))

    def test_blender_glass_pass_is_laid_over_at_the_pane_opacity(self):
        from lib.studio.render3d.engines.blender import _lay_glass
        from lib.studio.render3d.scene import Mesh, Scene
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'v.sketch.png'
            Image.new('RGB', (2, 1), (0, 0, 0)).save(out)
            pane = Image.new('RGBA', (2, 1), (0, 0, 0, 0))
            pane.putpixel((0, 0), (200, 200, 200, 255))  # glass in front; the other pixel: held out
            pane.save(out.with_suffix('.glass.png'))
            _lay_glass(Scene([Mesh('g', [], [], (1, 1, 1), opacity=0.5)]), out)
            with Image.open(out) as img:
                self.assertEqual(img.getpixel((0, 0)), (100, 100, 100))
                self.assertEqual(img.getpixel((1, 0)), (0, 0, 0))
            self.assertFalse(out.with_suffix('.glass.png').exists())

class EngineTests(unittest.TestCase):
    def test_factory(self):
        self.assertEqual(get_engine().name, 'blender')
        with mock.patch.dict(os.environ, {'AI_RENDER3D': 'nonsense'}):
            with self.assertRaises(ValueError):
                get_engine()

    def test_missing_blender_raises_and_reports_unavailable(self):
        engine = BlenderEngine('no-such-blender-binary')
        self.assertFalse(engine.available())
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError):
            engine.render([(shapes.car_scene(car_job()), Path(tmp) / 'x.png')])

    def test_empty_batch_is_a_no_op(self):
        BlenderEngine('no-such-blender-binary').render([])  # would raise if it tried to start Blender


def _has_pyvista():
    try:
        import pyvista  # noqa: F401
    except ImportError:
        return False
    return True


class PyVistaEngineTests(unittest.TestCase):
    def test_auto_prefers_pyvista_and_falls_back_to_blender(self):
        from lib.studio.render3d.engines.pyvista import PyVistaEngine
        with mock.patch.object(PyVistaEngine, 'available', return_value=True):
            self.assertEqual(get_engine('auto').name, 'pyvista')
        with mock.patch.object(PyVistaEngine, 'available', return_value=False):
            self.assertEqual(get_engine('auto').name, 'blender')
        self.assertEqual(get_engine('pyvista').name, 'pyvista')

    def test_lights_follow_the_outdoor_flag(self):
        from lib.studio.render3d.engines import pyvista as eng
        self.assertEqual(len(eng.LIGHTS['outdoor'][1]), 2)  # key + fill sun, unshadowed
        self.assertEqual(len(eng.LIGHTS['enclosed'][1]), 1)  # walls shadow the key sun
        self.assertGreater(eng.LIGHTS['enclosed'][0], eng.LIGHTS['outdoor'][0])

    @unittest.skipUnless(_has_pyvista(), 'pyvista not installed')
    @pytest.mark.pyvista
    def test_renders_headless_at_the_view_size(self):

        from lib.studio.render3d.engines.pyvista import PyVistaEngine
        scene = shapes.car_scene(car_job())
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}):
            out = Path(tmp) / 'car.png'
            PyVistaEngine().render([(scene, out)])
            with Image.open(out) as img:
                self.assertEqual(img.size, (scene.view.width_px, scene.view.height_px))
                self.assertGreater(len(set(img.convert('L').getdata())), 20)  # drawn, not a blank frame

    def test_sketch_cache_key_names_the_engine(self):
        from lib.studio.blocking_sketch import sketch_path
        b = vg.Blocking('SUV', 'suv', 'lhd', 'mirror-back', 't',
                        vg.build_camera('mirror-back', vg.BODIES['suv'], 'lhd', 'WS', (9, 16)),
                        (vg.Occupant('A', 'driver'),), (9, 16))
        paths = set()
        for engine in ('blender', 'pyvista'):
            with mock.patch.dict(os.environ, {'AI_RENDER3D': engine}):
                paths.add(sketch_path(Path('/x'), b))
        self.assertEqual(len(paths), 2)


if __name__ == '__main__':
    unittest.main()


class SceneJsonSidecarTest(unittest.TestCase):
    """The viewer's .scene.json must reach the committed PNG's folder, not die in the renderer's temp dir."""

    def setUp(self):
        self.staged, self.final = (Path(tempfile.mkdtemp()) for _ in range(2))
        self.inner = mock.Mock(name='engine')
        self.inner.name = 'fake'
        spec = build_sketch_spec(ANCHORS, [], {})
        spec['views'] = [view([3, 0.3, 1.5], [3, 5, 1.5])]
        self.scene = shapes.room_scenes(spec)[0]

    def test_sidecar_follows_png_from_staging_to_final(self):
        from lib.studio.render3d.factory import _SceneJsonExport, commit_sidecar
        png = self.staged / 'room-view-from-entrance.sketch.png'
        _SceneJsonExport(self.inner).render([(self.scene, png)])
        self.inner.render.assert_called_once()
        commit_sidecar(png, self.final / png.name)
        data = json.loads((self.final / 'room-view-from-entrance.sketch.scene.json').read_text())
        self.assertEqual(len(data['meshes']), len(self.scene.meshes))
        self.assertEqual(data['view']['hfov'], 60)
        self.assertFalse(png.with_suffix('.scene.json').exists())

    def test_scene_without_camera_writes_nothing(self):
        from lib.studio.render3d.factory import _SceneJsonExport
        self.scene.view = None
        png = self.staged / 'x.png'
        _SceneJsonExport(self.inner).render([(self.scene, png)])
        self.assertFalse(png.with_suffix('.scene.json').exists())
        self.inner.render.assert_called_once()

    def test_commit_without_staged_sidecar_is_a_no_op(self):
        from lib.studio.render3d.factory import commit_sidecar
        commit_sidecar(self.staged / 'x.png', self.final / 'x.png')
        self.assertEqual(list(self.final.iterdir()), [])
