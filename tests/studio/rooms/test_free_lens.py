"""Furniture is met by the parts the sketch draws, and a lens in furniture moves clear of it (_free_lens)."""
import unittest

from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import solid_parts, solids
from lib.studio.geometry.render3d.lens_lines import blocks_lens
from lib.studio.geometry.blocking.lens_clearance import _free_lens, _hides, _lens_hits

ROOM = [10.0, 10.0]

# A 6 x 6 m pen: four 1.5 m walls with a gap in the near one, and a 0.1 m slab floor (the gladiatorium's fence)
PEN = {'id': 'pen', 'label': 'Pen fence', 'category': 'fence', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'z': 0.0,
       'width_x': 0.6, 'depth_y': 0.6, 'height_m': 1.5, 'facing_degrees_y': -1,
       'custom_shape': {'dims_m': [6.0, 6.0, 1.5], 'operations': [
           {'type': 'box', 'x': -2.95, 'y': 0.0, 'z': 0.0, 'w': 0.1, 'd': 6.0, 'h': 1.5},
           {'type': 'box', 'x': 2.95, 'y': 0.0, 'z': 0.0, 'w': 0.1, 'd': 6.0, 'h': 1.5},
           {'type': 'box', 'x': 0.0, 'y': 2.95, 'z': 0.0, 'w': 6.0, 'd': 0.1, 'h': 1.5},
           {'type': 'box', 'x': -2.0, 'y': -2.95, 'z': 0.0, 'w': 2.0, 'd': 0.1, 'h': 1.5},
           {'type': 'box', 'x': 2.0, 'y': -2.95, 'z': 0.0, 'w': 2.0, 'd': 0.1, 'h': 1.5},
           {'type': 'box', 'x': 0.0, 'y': 0.0, 'z': 0.0, 'w': 6.0, 'd': 6.0, 'h': 0.1}]}}

# Two 4 m posts and a cable at 5.4 m between them (the tightrope)
ROPE = {'id': 'rope', 'label': 'Tightrope', 'category': 'generic', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'z': 0.0,
        'width_x': 0.1, 'depth_y': 0.8, 'height_m': 5.5, 'facing_degrees_y': -1,
        'custom_shape': {'dims_m': [1.0, 8.0, 5.5], 'operations': [
            {'type': 'box', 'x': 0.0, 'y': -3.5, 'z': 0.0, 'w': 1.0, 'd': 1.0, 'h': 4.0},
            {'type': 'box', 'x': 0.0, 'y': 3.5, 'z': 0.0, 'w': 1.0, 'd': 1.0, 'h': 4.0},
            {'type': 'cyl', 'x': 0.0, 'y': 0.0, 'z': 5.4, 'h': 8.0, 'r': 0.05, 'axis': 'Y'}]}}

# A booth: a solid back and sides, a glass front
BOOTH = {'id': 'booth', 'label': 'Telephone booth', 'category': 'generic', 'placement': 'floor', 'x': 0.5, 'y': 0.5,
         'z': 0.0, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 2.3, 'facing_degrees_y': 0,
         'custom_shape': {'dims_m': [1.0, 1.0, 2.3], 'operations': [
             {'type': 'box', 'x': 0.0, 'y': 0.47, 'z': 0.0, 'w': 1.0, 'd': 0.06, 'h': 2.3},
             {'type': 'box', 'x': -0.47, 'y': 0.0, 'z': 0.0, 'w': 0.06, 'd': 1.0, 'h': 2.3},
             {'type': 'box', 'x': 0.47, 'y': 0.0, 'z': 0.0, 'w': 0.06, 'd': 1.0, 'h': 2.3},
             {'type': 'box', 'x': 0.0, 'y': -0.47, 'z': 0.0, 'w': 1.0, 'd': 0.06, 'h': 2.3, 'tone': 'glass'}]}}

TABLE = {'id': 'table', 'label': 'Table', 'category': 'table', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'z': 0.0,
         'width_x': 0.12, 'depth_y': 0.12, 'height_m': 0.75}
BED = {'id': 'bed', 'label': 'Bed', 'category': 'bed', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'z': 0.0,
       'width_x': 0.16, 'depth_y': 0.2, 'height_m': 0.6, 'facing_degrees_y': 180}


def anchors(*objects):
    return {'room_m': ROOM, 'room_height_m': 3.0, 'objects': list(objects), 'zones': []}


def clamp(x, y):
    return min(9.9, max(0.1, x)), min(9.9, max(0.1, y))


class PartTests(unittest.TestCase):
    def test_a_hollow_fence_is_its_walls_not_its_box(self):
        walls = solids(anchors(PEN), ROOM)
        self.assertEqual(len(walls), 5)  # the slab floor is stepped onto
        self.assertTrue(all(min(hx, hy) < 0.1 for _, _, _, hx, hy, _ in walls))

    def test_an_overhead_cable_is_walked_under(self):
        posts = solid_parts(anchors(ROPE), ROOM)
        self.assertEqual(len(posts), 2)
        self.assertTrue(all(hi[2] <= 4.01 for _, _, hi in posts))

    def test_glass_is_solid_to_walk_and_open_to_see(self):
        self.assertEqual(len(solid_parts(anchors(BOOTH), ROOM)), 4)
        self.assertEqual(len(solid_parts(anchors(BOOTH), ROOM, glass=False)), 3)

    def test_a_plain_object_stays_one_box(self):
        (oid, *box), = solids(anchors(TABLE), ROOM)
        self.assertEqual(oid, 'table')
        for got, want in zip(box, (5.0, 5.0, 0.6, 0.6, 0.75)):
            self.assertAlmostEqual(got, want)

    def test_the_sketch_strikes_no_part_around_a_lens_inside_a_hollow_box(self):
        from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
        pen = next(o for o in build_sketch_spec(anchors(PEN), [], {})['objects'] if o['id'] == 'pen')
        self.assertFalse(blocks_lens(pen, (5.0, 5.0, 1.6), (6.0, 5.0, 1.6)))  # mid-pen, over the slab
        self.assertTrue(blocks_lens(pen, (7.95, 5.0, 1.2), (5.0, 5.0, 1.2)))  # in its right wall


class FreeLensTests(unittest.TestCase):
    def test_a_lens_in_a_table_moves_clear_of_it(self):
        a = anchors(TABLE)
        head = (5.0, 7.0, 1.2)
        moved = _free_lens((5.0, 5.0, 0.6), head, {}, ROOM, a, clamp)
        parts = solid_parts(a, ROOM)
        self.assertNotEqual(moved, (5.0, 5.0, 0.6))
        self.assertEqual(_lens_hits(moved, head, parts), [])
        self.assertFalse(_hides(moved, head, parts))

    def test_a_clear_lens_stays(self):
        self.assertEqual(_free_lens((2.0, 2.0, 1.5), (2.0, 4.0, 1.5), {}, ROOM, anchors(TABLE), clamp),
                         (2.0, 2.0, 1.5))

    def test_the_bed_a_man_lies_on_never_hides_him(self):
        a = anchors(BED)
        man = Pose(0.5, 0.42, 0.0, 'lying', 'bed', 'placement', floor_m=0.6)
        head = (5.0, 4.2, 0.55)  # sunk into the mattress: inside the bed's box
        moved = _free_lens((5.0, 4.6, 0.5), head, {'Man': man}, ROOM, a, clamp)  # the lens in the bed, at his head
        self.assertNotEqual(moved, (5.0, 4.6, 0.5))
        self.assertEqual(_lens_hits(moved, head, solid_parts(a, ROOM)), [])

    def test_a_lens_shut_in_stays_and_says_so(self):
        crate = {'id': 'crate', 'label': 'Crate', 'category': 'generic', 'placement': 'floor', 'x': 0.5, 'y': 0.5,
                 'z': 0.0, 'width_x': 1.0, 'depth_y': 1.0, 'height_m': 3.0}
        with self.assertLogs('lib.studio.geometry.blocking.lens_clearance', 'WARNING') as logs:
            pos = _free_lens((5.0, 5.0, 1.5), (5.0, 6.0, 1.5), {}, ROOM, anchors(crate), clamp)
        self.assertEqual(pos, (5.0, 5.0, 1.5))
        self.assertIn('crate', logs.output[0])


