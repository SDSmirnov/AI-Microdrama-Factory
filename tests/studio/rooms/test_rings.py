"""Stands all around an arena (room_models.is_ring): their opening, the floor of each row, the sketch's rows, the lens
over the arena, and the plan's checks."""
import copy
import unittest

from lib.studio.geometry.render3d.lens_lines import blocks_lens
from lib.studio.geometry.render3d.furniture import ring_boxes
from lib.studio.geometry.blocking.camera_rig import _named_camera
from lib.studio.geometry.rooms.room_geometry import rebased
from lib.studio.geometry.rooms.raked_floor import ringed, tier_of
from lib.studio.geometry.rooms.flights import underfoot_m
from lib.studio.geometry.rooms.room_models import is_ring
from lib.studio.geometry.rooms.stand_issues import _slab_stands
from lib.studio.geometry.rooms.plan_issues import validate_plan
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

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

    def test_rows_facing_inward_round_no_floor_open_by_their_depth(self):
        """Sevens.07 made its sand a zone: eight rows of 0.85 m leave the middle of a 35 x 47 m block open."""
        a = copy.deepcopy(GLADIATORIUM)
        a['objects'] = [o for o in a['objects'] if o.get('category') not in ('patch', 'fence')]
        ring = stands(rebased(a))
        self.assertTrue(is_ring(ring))
        self.assertAlmostEqual(ring['inner_x'], 1 - 2 * 8 * 0.85 / (0.98 * 36))

    def test_rows_facing_inward_round_nothing_too_small_to_open_stay_one_flat_block_and_say_so(self):
        a = copy.deepcopy(GLADIATORIUM)
        a['objects'] = [o for o in a['objects'] if o.get('category') not in ('patch', 'fence')]
        a['objects'][-1] = {**STANDS, 'id': 'stands-round-nothing', 'width_x': 0.5, 'x': 0.25}
        with self.assertLogs('lib.studio.geometry.rooms.raked_floor', 'WARNING'):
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

    def test_a_booth_in_the_rows_is_named_and_a_mast_on_the_sand_is_not(self):
        """Sevens.07's arena planned a booth and a floodlight tower inside its stands: the couple seated there was
        pushed a row up and a camera stood inside the booth."""
        def thing(oid, x):
            return {'id': oid, 'label': oid, 'category': 'cabinet', 'x': x, 'y': 0.5, 'width_x': 2 / 36,
                    'depth_y': 2 / 48, 'height_m': 3.0, 'placement': 'floor'}
        a = copy.deepcopy(GLADIATORIUM)
        a['objects'] += [thing('announcer-booth', 0.9), thing('sand-mast', 0.5)]
        issues = [i for i in validate_plan(a, build_sketch_spec(a, [], {})) if 'inside the rows' in i]
        self.assertEqual([i.split()[0] for i in issues], ['announcer-booth'], issues)

    def test_rows_steeper_than_a_step_are_named(self):
        from lib.studio.geometry.rooms.stand_issues import _steep_rows
        self.assertEqual(_steep_rows({'objects': [{**STANDS, 'category': 'bench'}]}), [])
        self.assertIn('rises 1.8 m a row', _steep_rows({'objects': [{**STANDS, 'category': 'bench', 'tier_rise_m': 1.8}]})[0])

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




class OutdoorStandsTests(unittest.TestCase):
    """Sevens.07's open-air arena: the street vocabulary made each stand a 12 m solid -facade, nobody could sit."""

    def test_stands_planned_as_a_facade_are_named_and_their_awning_is_not(self):
        from lib.studio.geometry.rooms.stand_issues import _solid_stands
        anchors = {'room_m': [40, 55], 'objects': [
            {'id': 'left-stands-facade', 'label': 'left-stands-facade', 'x': 0.1, 'y': 0.4, 'width_x': 0.2,
             'depth_y': 0.2, 'height_m': 12},
            {'id': 'left-awning', 'label': 'left-awning', 'x': 0.1, 'y': 0.4, 'width_x': 0.2, 'depth_y': 0.7,
             'height_m': 3}]}
        vocabulary = [{'id': 'left-stands-facade', 'description': '12 tiered rows of wooden benches rising 10 m'},
                      {'id': 'left-awning', 'description': 'Canvas awning over the upper four rows of the stands'}]
        issues = _solid_stands(anchors, vocabulary)
        self.assertEqual(len(issues), 1, issues)
        self.assertTrue(issues[0].startswith('left-stands-facade is described as 12 rows of seats'))
        board = {'id': 'scoreboard', 'label': 'scoreboard', 'x': 0.2, 'y': 0.4, 'width_x': 0.1, 'depth_y': 0.02}
        self.assertEqual(_solid_stands({'objects': [board]}, [{'id': 'scoreboard', 'description':
                         'A scoreboard by the left grandstand with two rows of blank flip panels.'}]), [])
        seated = {**anchors['objects'][0], 'tiers': 12, 'tier_rise_m': 0.5}  # tiers make it seats, whatever its id
        self.assertEqual(_solid_stands({'room_m': [40, 55], 'objects': [seated]}, vocabulary), [])

    def test_a_wire_planned_corner_to_corner_is_named(self):
        from lib.studio.geometry.rooms.stand_issues import _wire_issues
        cable = {'id': 'cable', 'label': 'High-wire overhead cable', 'x': 0.5, 'y': 0.5, 'width_x': 0.28,
                 'depth_y': 0.64, 'height_m': 0.1}
        tower = {'id': 'far-tower', 'label': 'Far high-wire tower', 'x': 0.6, 'y': 0.8, 'width_x': 0.28,
                 'depth_y': 0.64, 'height_m': 18}
        self.assertEqual([i.split()[0] for i in _wire_issues({'room_m': [58, 78], 'objects': [cable, tower]})],
                         ['cable'])
        self.assertEqual(_wire_issues({'room_m': [58, 78], 'objects': [{**cable, 'width_x': 0.0}]}), [])

    def test_a_performers_mark_on_the_sand_needs_no_landmark_beside_it(self):
        from lib.studio.geometry.rooms.street_rules import landmark_issues
        anchors = {'room_m': [58, 78], 'objects': [
            {'id': 'arena-floor', 'label': 'Arena floor', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 0.66,
             'depth_y': 0.7, 'height_m': 0.05}],
            'zones': [{'id': 'arena-centre-circle', 'x': 0.5, 'y': 0.48}, {'id': 'car-park', 'x': 0.05, 'y': 0.05}]}
        self.assertEqual([i for i in landmark_issues(anchors) if 'zone' in i],
                         ['zone car-park is far from any landmark: put it by a landmark, within 6 m, or add one '
                          'beside it'])

    def test_an_outdoor_stand_its_anchors_called_generic_takes_its_rows_from_the_vocabulary(self):
        """Sevens.07: the vocabulary said 'ten concrete tiers with benches, tier_rise_m 0.5, facing -1'; the anchors
        dropped every field, and no retry put them back."""
        from lib.studio.geometry.rooms.plan_wording import rows_described
        stands = {'id': 'arena-stands', 'label': 'arena-stands', 'x': 0.5, 'y': 0.5, 'width_x': 1.0, 'depth_y': 1.0,
                  'facing_degrees_y': -1}
        vocabulary = [{'id': 'arena-stands', 'description': 'One seating block around the arena floor: ten concrete '
                                                            'tiers with dark-green wooden benches, tier_rise_m 0.5.'},
                      {'id': 'awning', 'description': 'Canvas awning over the upper four rows of benches.'}]
        awning = {'id': 'awning', 'label': 'awning', 'x': 0.1, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.3}
        planned = rows_described({'objects': [stands, awning]}, vocabulary)['objects']
        self.assertEqual((planned[0]['tiers'], planned[0]['tier_rise_m']), (10, 0.5))
        self.assertEqual(planned[1], awning)

    def test_the_heights_the_vocabulary_states_fill_the_anchors_left_without(self):
        from lib.studio.geometry.rooms.plan_wording import heights_described
        vocabulary = [{'id': 'mast', 'description': 'Steel lattice floodlight mast 18 m tall behind the top tier'},
                      {'id': 'gate', 'description': 'Concrete arched gate 2.5 m wide x 3 m tall'},
                      {'id': 'tower', 'description': 'Far high-wire tower: 14 m steel lattice tower on the sand'},
                      {'id': 'box', 'description': 'Wooden box on stilts, floor 3 m above the sand'}]
        objects = [{'id': i} for i in ('mast', 'gate', 'tower', 'box')] + [{'id': 'kept', 'height_m': 2.0}]
        got = heights_described({'objects': objects}, vocabulary)['objects']
        self.assertEqual([o.get('height_m') for o in got], [18.0, 3.0, 14.0, None, 2.0])

    def test_rows_too_shallow_to_sit_in_are_named(self):
        from lib.studio.geometry.rooms.stand_issues import _shallow_rows
        tight = {**STANDS, 'category': 'bench', 'tiers': 10, 'inner_x': 40 / 35.28, 'inner_y': 0.95}
        self.assertEqual(_shallow_rows({'room_m': [36, 48], 'objects': [{**STANDS, 'category': 'bench'}]}), [])
        tight['inner_x'] = 0.9
        self.assertIn('rows in', _shallow_rows({'room_m': [36, 48], 'objects': [tight]})[0])

    def test_an_outdoor_plan_drops_room_wide_boxes_and_reads_z_in_metres_as_a_share(self):
        from lib.studio.geometry.rooms.plan_wording import described
        anchors = {'room_m': [85, 65], 'room_height_m': 18, 'objects': [
            {'id': 'arena', 'x': 0.5, 'y': 0.5, 'width_x': 1, 'depth_y': 1},
            {'id': 'stands', 'x': 0.5, 'y': 0.5, 'width_x': 1, 'depth_y': 1, 'tiers': 10},
            {'id': 'press-box', 'x': 0.8, 'y': 0.5, 'z': 9.0, 'width_x': 0.05, 'depth_y': 0.05}]}
        vocabulary = [{'id': 'arena', 'kind': 'room-wide'}, {'id': 'stands', 'kind': 'room-wide'}]
        got = described(anchors, vocabulary)['objects']
        self.assertEqual([o['id'] for o in got], ['stands', 'press-box'])
        self.assertAlmostEqual(got[1]['z'], 0.5)

    def test_a_wire_planned_on_the_ground_is_named_and_lifted_to_the_height_its_vocabulary_states(self):
        from lib.studio.geometry.rooms.stand_issues import _wire_issues
        from lib.studio.geometry.rooms.plan_wording import described
        cable = {'id': 'high-wire-cable', 'x': 0.5, 'y': 0.5, 'z': 0.0, 'width_x': 0.0, 'depth_y': 0.66}
        anchors = {'room_m': [65, 85], 'room_height_m': 20, 'objects': [cable]}
        self.assertIn('hangs 0.0 m up', _wire_issues(anchors)[0])
        lifted = described(anchors, [{'id': 'high-wire-cable', 'description': 'A steel cable 14 m above the sand'}])
        self.assertAlmostEqual(lifted['objects'][0]['z'], 0.7)
        self.assertEqual(_wire_issues(lifted), [])

    def test_a_high_wire_over_the_station_is_no_deck_to_stand_on(self):
        """Sevens.07: the cable over View-Primary's station raised the whole arena 14 m as a rooftop."""
        from lib.studio.geometry.rooms.room_geometry import rebased
        from lib.studio.geometry.rooms.raised_stations import station_level_m
        anchors = {'room_m': [65, 85], 'room_height_m': 20, 'station': [0.5, 0.32], 'objects': [
            {'id': 'high-wire-cable', 'label': 'High-Wire Overhead Cable', 'category': 'pipe', 'x': 0.5, 'y': 0.5,
             'z': 0.7, 'height_m': 0.1, 'width_x': 0.005, 'depth_y': 0.66}]}
        self.assertEqual(station_level_m(anchors), 0.0)
        self.assertAlmostEqual(rebased(anchors)['objects'][0]['z'], 0.7)

    def test_a_view_planned_as_an_object_is_a_spot_not_a_box_before_the_lens(self):
        from lib.studio.geometry.rooms.room_models import is_spot
        self.assertTrue(is_spot({'id': 'view-primary'}))
        self.assertFalse(is_spot({'id': 'viewing-platform'}))

    def test_an_opening_given_in_metres_is_read_as_its_share(self):
        """Sevens.07's plan wrote inner_x 40, inner_y 60: metres, which opened the ring by its rows instead."""
        a = copy.deepcopy(GLADIATORIUM)
        a['objects'] = [o for o in a['objects'] if o.get('category') not in ('patch', 'fence')]
        stands(a).update(inner_x=24, inner_y=36)
        ring = stands(rebased(a))
        self.assertAlmostEqual(ring['inner_x'], 24 / (0.98 * 36))
        self.assertAlmostEqual(ring['inner_y'], 36 / (0.98 * 48))
