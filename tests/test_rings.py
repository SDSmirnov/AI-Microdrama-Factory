"""Stands all around an arena (room_models.is_ring): their opening, the floor of each row, the sketch's rows, the lens
over the arena, and the plan's checks."""
import copy
import unittest

from lib.studio.render3d.shapes import blocks_lens, ring_boxes
from lib.studio.room_blocking import _named_camera
from lib.studio.room_geometry import rebased, ringed, tier_of, underfoot_m
from lib.studio.room_models import is_ring
from lib.studio.room_plan import _slab_stands, validate_plan
from lib.studio.room_sketch import build_sketch_spec

# Shekley's gladiatorium as the plan wrote it: stands a 'platform' with tiers over the whole hall, facing -1
STANDS = {'id': 'stands-around-arena', 'label': 'Stands around arena', 'category': 'platform', 'x': 0.5, 'y': 0.5,
          'z': 0.18, 'width_x': 0.98, 'depth_y': 0.98, 'height_m': 5.0, 'facing_degrees_y': -1, 'tiers': 8,
          'tier_rise_m': 0.45, 'placement': 'floor', 'notes': 'Tiered spectator stands on all four sides.'}
GLADIATORIUM = {'room_m': [36, 48], 'room_height_m': 14, 'objects': [
    {'id': 'entrance-doors', 'label': 'Entrance doors', 'x': 0.5, 'y': 0.0, 'z': 0.36, 'width_x': 0.067,
     'depth_y': 0.01, 'height_m': 3.0, 'facing_degrees_y': 0, 'placement': 'wall', 'opens': 'double-outward',
     'hinge_side': 'x0', 'leaf_state': 'closed'},
    {'id': 'sand-arena-floor', 'label': 'Sand arena floor', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'z': 0.01,
     'width_x': 0.667, 'depth_y': 0.75, 'height_m': 0.2, 'placement': 'floor'},
    {'id': 'arena-fence', 'label': 'Arena fence', 'category': 'fence', 'x': 0.5, 'y': 0.5, 'width_x': 0.69,
     'depth_y': 0.77, 'height_m': 1.5, 'placement': 'floor'},
    STANDS], 'zones': [{'id': 'sand-arena-zone', 'x': 0.4, 'y': 0.5}]}
ROOM = tuple(GLADIATORIUM['room_m'])


def stands(anchors):
    return next(o for o in anchors['objects'] if o['id'] == STANDS['id'])


class OpeningTests(unittest.TestCase):
    def test_the_arena_floor_opens_the_stands_not_the_fence(self):
        ring = stands(rebased(GLADIATORIUM))
        self.assertTrue(is_ring(ring))
        self.assertAlmostEqual(ring['inner_x'], 0.667 / 0.98)
        self.assertAlmostEqual(ring['inner_y'], 0.75 / 0.98)

    def test_a_stated_opening_is_kept(self):
        a = copy.deepcopy(GLADIATORIUM)
        stands(a).update(inner_x=0.5, inner_y=0.5)
        self.assertEqual(stands(rebased(a))['inner_x'], 0.5)

    def test_rows_facing_inward_round_nothing_stay_one_flat_block_and_say_so(self):
        a = copy.deepcopy(GLADIATORIUM)
        a['objects'] = [o for o in a['objects'] if o.get('category') not in ('patch', 'fence')]
        a['objects'][-1] = {**STANDS, 'id': 'stands-round-nothing'}
        with self.assertLogs('lib.studio.room_geometry', 'WARNING'):
            plain = ringed(rebased(a))
        self.assertFalse(is_ring(plain['objects'][-1]))
        self.assertEqual(underfoot_m(2.0, 24.0, plain, ROOM), 0.0)


class FloorTests(unittest.TestCase):
    a = rebased(GLADIATORIUM)

    def test_the_sand_is_the_ground_and_each_row_its_rise_up(self):
        self.assertEqual(underfoot_m(18.0, 24.0, self.a, ROOM), 0.0)
        tread = (17.64 - 12.0) / 8  # the side band over eight rows
        for k in (0, 3, 7):
            x = 18.0 - 12.0 - (k + 0.5) * tread
            self.assertAlmostEqual(underfoot_m(x, 24.0, self.a, ROOM), k * 0.45, msg=f'row {k}')
            self.assertEqual(tier_of(stands(self.a), x, 24.0, ROOM), k)

    def test_behind_the_top_row_is_its_landing_to_the_walls(self):
        self.assertAlmostEqual(underfoot_m(18.0, 0.2, self.a, ROOM), 7 * 0.45)  # the entrance strip
        self.assertIsNone(tier_of(stands(self.a), 18.0, 0.2, ROOM))  # a seat there is in no row

    def test_an_oval_circus_seat_on_row_three(self):
        circus = {'room_m': [20, 20], 'room_height_m': 10, 'objects': [
            {'id': 'circus-stands', 'label': 'Circus stands', 'category': 'bench', 'x': 0.5, 'y': 0.5,
             'width_x': 1.0, 'depth_y': 1.0, 'height_m': 0.9, 'tiers': 6, 'tier_rise_m': 0.4,
             'facing_degrees_y': -1, 'inner_x': 0.4, 'inner_y': 0.4, 'ring_shape': 'oval'}], 'zones': []}
        a = rebased(circus)
        self.assertAlmostEqual(underfoot_m(10 + 4 + 3.5, 10.0, a, (20, 20)), 3 * 0.4)  # 1 m treads from r = 4 m
        r = (4 + 3.5) / 2 ** 0.5
        self.assertAlmostEqual(underfoot_m(10 + r, 10 + r, a, (20, 20)), 3 * 0.4)  # round, not square
        self.assertEqual(underfoot_m(10 + 9.9 / 2 ** 0.5, 10 + 9.9 / 2 ** 0.5, a, (20, 20)), 5 * 0.4)
        self.assertEqual(underfoot_m(13.0, 10.0, a, (20, 20)), 0.0)


class SketchTests(unittest.TestCase):
    ring = next(o for o in build_sketch_spec(GLADIATORIUM, [], {})['objects'] if o['id'] == STANDS['id'])

    def test_the_stands_are_drawn_as_rows_round_the_opening(self):
        (ix, iy, oval, aisles) = self.ring['ring']
        self.assertAlmostEqual(ix, 0.667 / 0.98)
        self.assertAlmostEqual(iy, 0.75 / 0.98)
        self.assertEqual((oval, aisles), (False, []))
        names = [n for n, *_ in ring_boxes(self.ring)]
        self.assertEqual(sum(n.startswith('bench-') for n in names), 8 * 4)  # four sides a row
        self.assertEqual(sum(n.startswith('riser-') for n in names), 7 * 4)  # the front row stands on the floor

    def test_a_lens_over_the_arena_strikes_none_of_it_one_in_a_riser_does(self):
        self.assertFalse(blocks_lens(self.ring, (18.0, 10.0, 1.6), (18.0, 24.0, 1.2)))
        self.assertTrue(blocks_lens(self.ring, (1.0, 24.0, 1.2), (18.0, 24.0, 1.2)))  # row 6 stands 2.7 m

    def test_gangways_cut_the_oval_rows(self):
        oval = copy.deepcopy(self.ring)
        oval['ring'] = [*oval['ring'][:2], True, [90]]
        pieces = ring_boxes(oval)
        self.assertEqual(len({n for n, *_ in pieces if n.startswith('bench-0-')}), 48 - 2)  # a 1.2 m gap at r ~ 12 m
        self.assertFalse(any(c[0] > 0 and abs(c[1]) < 0.6 for _, _, c, _, _ in pieces))  # none across image-right


class PlanTests(unittest.TestCase):
    def test_what_stands_on_the_sand_and_seats_on_the_rows_clash_with_nothing(self):
        a = copy.deepcopy(GLADIATORIUM)
        a['objects'].append({'id': 'janet-seat', 'label': 'Janet seat', 'category': 'bench', 'x': 0.12, 'y': 0.5,
                             'width_x': 0.03, 'depth_y': 0.03, 'height_m': 0.9, 'placement': 'floor',
                             'facing_degrees_y': 90})
        a['objects'][0]['z'] = (3.15 + 1.5) / 14  # the entrance at the top row's landing
        issues = validate_plan(a, build_sketch_spec(a, [], {}))
        self.assertFalse([i for i in issues if 'same floor' in i or 'another level' in i or 'blocked' in i
                          or 'sill' in i], issues)

    def test_stands_planned_as_one_tall_platform_are_named(self):
        slab = {**STANDS, 'tiers': None}
        self.assertIn('5 m platform over 96% of the floor', _slab_stands({'objects': [slab]})[0])
        self.assertEqual(_slab_stands({'objects': [STANDS]}), [])


class NamedCameraTests(unittest.TestCase):
    anchors = {'room_m': [10, 10], 'objects': [
        {'id': 'entrance-doors', 'label': 'Entrance doors', 'x': 0.5, 'y': 0.0},
        {'id': 'stand-seats', 'label': 'Stand seats', 'x': 0.5, 'y': 0.8}], 'zones': []}

    def camera(self, text):
        return _named_camera({'camera_position': text}, self.anchors, (10, 10), (5.0, 8.0, 1.2), (0, 1), 4.7)

    def test_the_people_seated_do_not_seat_the_camera(self):
        self.assertEqual(self.camera('near entrance-doors, Ann and Max seated on stand-seats')[2], 4.7)

    def test_a_camera_sitting_at_its_anchor_is_seated(self):
        self.assertEqual(self.camera('sitting at entrance-doors, looking at Ann')[2], 1.2)


if __name__ == '__main__':
    unittest.main()
