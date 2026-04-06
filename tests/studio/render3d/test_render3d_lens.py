"""Render3d: lens clearance and glass surfaces."""
import unittest
from lib.studio.geometry.render3d import shapes, lens_lines, mesh_prims
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec


ANCHORS = {'room_m': [6, 5], 'objects': [
    {'id': 'dining-table', 'label': 'Dining table', 'x': 0.5, 'y': 0.6, 'z': 0.2, 'width_x': 0.3, 'depth_y': 0.2},
    {'id': 'tall-cabinet', 'label': 'Tall cabinet', 'x': 0.1, 'y': 0.9, 'z': 0.5, 'width_x': 0.1, 'depth_y': 0.1},
]}


def view(position, target, **extra):
    return {'name': 'v', 'suffix': 'View-From-Entrance', 'position_m': position, 'target_m': target,
            'forward': [0, 1], 'hfov_degrees': 60, 'width_px': 576, 'height_px': 1024, **extra}


def _furniture(category, size, **extra):
    """One object at the origin, facing the entrance: parts by name → (low, high) world bounds."""
    obj = {'id': 'o', 'category': category, 'color': (0.5, 0.5, 0.5), 'center_m': [0, 0, size[2] / 2],
           'size_m': list(size), 'yaw_degrees': 0.0, **extra}
    with mesh_prims._collect() as sink:
        shapes._build_objects({'objects': [obj]})
    return {m.name.removeprefix('o-'): (tuple(map(min, zip(*m.verts))), tuple(map(max, zip(*m.verts)))) for m in sink}


def _box(oid, centre, size, yaw=0.0):
    return {'id': oid, 'center_m': list(centre), 'size_m': list(size), 'yaw_degrees': yaw}


class LensClearanceTests(unittest.TestCase):
    """The camera strikes what stands in its own space: around the lens and the first half-metre of its sight line."""

    def test_camera_inside_or_pressed_against_an_object_strikes_it(self):
        sofa = _box('sofa', (2, 2, 0.4), (2, 0.9, 0.8))
        self.assertTrue(lens_lines.blocks_lens(sofa, (2, 2, 0.5), (2, 5, 1.5)))
        window = _box('window-wall', (2.25, 5.94, 1.6), (4.5, 0.12, 3.2))  # Doppelganger S3P4
        self.assertTrue(lens_lines.blocks_lens(window, (2.25, 6.19, 1.6), (2.25, 5.52, 1.6)))

    def test_what_stands_farther_off_or_under_the_subject_stays(self):
        self.assertFalse(lens_lines.blocks_lens(_box('table', (2, 3.5, 0.4), (1, 1, 0.8)), (2, 2, 1.5), (2, 5, 1.5)))
        table = _box('table', (2, 2, 0.375), (1.2, 0.8, 0.75))  # an insert shot of a cup on it, from 0.3 m above
        self.assertFalse(lens_lines.blocks_lens(table, (2, 1.9, 1.1), (2, 2.0, 0.8)))
        self.assertFalse(lens_lines.blocks_lens(_box('rack', (1, 2, 1), (0.5, 0.5, 2)), (2, 2, 1.5), (2, 5, 1.5)))

    def test_turned_box(self):
        bar = _box('bar', (2, 2.3, 0.5), (2, 0.2, 1), yaw=90)  # runs along y after the turn
        self.assertTrue(lens_lines.blocks_lens(bar, (2, 1.9, 0.5), (2, 5, 0.5)))
        self.assertFalse(lens_lines.blocks_lens(bar, (2.5, 1.9, 0.5), (2.5, 5, 0.5)))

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
        outside, inside = (lens_lines.pulled_walls(spec, v) for v in spec['views'])
        self.assertEqual(outside, {'right-wall'})
        self.assertEqual(inside, set())
        names = {m.name for m in shapes.room_scenes(spec)[0].meshes}
        self.assertNotIn('right-wall', names)
        self.assertIn('left-wall', names)

    def test_close_shot_cut_clears_the_wall_a_full_depth_ceiling_reaches(self):
        from lib.studio.geometry.rooms.room_sketch import _cut
        ceiling = _box('ceiling', (2.25, 3.0, 3.15), (4.5, 6.0, 0.1))  # front face at the far wall
        cut = _cut([ceiling], [2.25, 6.19], (0, -1), 0.24, inset=0.05)
        self.assertGreater(cut['clip_start_m'], 0.19 + 0.01)  # past the wall's inner face, 0.19 m off

    def test_camera_inside_the_room_gets_no_near_plane_behind_the_lens(self):
        from lib.studio.geometry.rooms.room_sketch import _cut
        floor = _box('floor', (3.25, 2.75, 0.0), (6.5, 5.5, 0.02))  # front face behind the camera
        cut = _cut([floor], [0.41, 2.75], (1, 0), 0.22)  # cut 0.22 m ahead, wall face 0.28 m behind
        self.assertIsNone(cut['clip_start_m'])


class GlassTests(unittest.TestCase):
    def test_window_glass_is_translucent_and_its_frame_opaque(self):
        obj = {'id': 'w', 'category': 'window', 'color': (0.5, 0.6, 0.7), 'center_m': [0, 0, 1],
               'size_m': [2, 0.1, 2], 'yaw_degrees': 0.0}
        with mesh_prims._collect() as sink:
            shapes._build_objects({'objects': [obj]})
        opacity = {m.name: m.opacity for m in sink}
        self.assertEqual(opacity['w-glass'], shapes.GLASS_OPACITY)
        self.assertTrue(all(v == 1.0 for k, v in opacity.items() if k != 'w-glass'))

    def test_glazed_walls_are_windows(self):
        from lib.studio.geometry.rooms.room_models import classify_object
        for name in ('window-wall', 'Panoramic Window Wall', 'glass-wall'):
            self.assertEqual(classify_object({'id': name}), 'window', name)
        self.assertEqual(classify_object({'id': 'server-partition-wall'}), 'panel')

    def test_a_parapet_is_a_solid_wall_unless_railed(self):
        from lib.studio.geometry.rooms.room_models import classify_object
        for name in ('front-brick-parapet', 'Bridge Parapet', 'left-party-parapet'):
            self.assertEqual(classify_object({'id': name}), 'parapet', name)
        self.assertEqual(classify_object({'id': 'parapet-railing'}), 'balustrade')
        parts = _furniture('parapet', (3.0, 0.3, 1.0))
        self.assertFalse(any('baluster' in k for k in parts))
