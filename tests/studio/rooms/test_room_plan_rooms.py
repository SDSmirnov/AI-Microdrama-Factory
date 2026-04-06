"""Room plan: furniture clearances, levels, doors and outdoor plans."""
import unittest
from unittest import mock
from lib.studio.geometry.rooms import room_qa
from lib.studio.geometry.views.view_geometry import ROOM_LENS_HFOV, _view_rig
from lib.studio.geometry.rooms.furnishing_rules import FUNCTIONAL_LAYOUT, SERVICE_COUNTER
from lib.studio.geometry.rooms.room_geometry import WALL_INSET_M
from lib.studio.geometry.rooms.flights import entrance_floor_m, flight_facing, underfoot_m, up_a_level
from tests.support import catacomb_shaft as shaft
from lib.studio.geometry.rooms.room_plan import PLAN_RULES
from lib.studio.geometry.rooms.plan_issues import _front_issues, _service_issues, validate_plan
from lib.studio.geometry.rooms.stand_issues import _level_issues
from lib.studio.geometry.rooms.room_sketch import _view_meta, build_sketch_spec


W, D = 3.0, 3.5  # the Chiomonte grocery: crates left, counter right with the shopkeeper's aisle behind it


def obj(id, label, x0, x1, y0, y1, h=None, z=0.1, facing=-1, **kw):
    o = dict(id=id, label=label, x=(x0 + x1) / 2 / W, y=(y0 + y1) / 2 / D, z=z,
             width_x=(x1 - x0) / W, depth_y=(y1 - y0) / D, facing_degrees_y=facing, **kw)
    return {**o, 'height_m': h} if h else o


def grocery(shelf_end=1.65):
    return {'room_m': [W, D], 'room_height_m': 2.6, 'objects': [
        obj('shop-entrance-doorway', 'Entrance doorway', 1.05, 1.95, 0, 0, h=2.0, z=0.38, hinge_side='x0', opens='inward'),
        obj('frosted-side-window', 'Frosted window', 0.05, 0.65, 0, 0, h=0.6, z=0.58),
        obj('produce-crates-stack', 'Produce crates', 0.0, 0.5, 0.5, 2.3, h=0.7, facing=90),
        obj('grocery-counter', 'Grocery counter', 1.7, 2.3, 1.5, 3.3, h=0.95, facing=270),
        obj('far-wall-shelving', 'Far wall shelving', 0.0, shelf_end, 3.15, 3.5, h=2.6, facing=0),
        obj('back-room-curtained-doorway', 'Curtained doorway', 2.2, 2.95, 3.5, 3.5, h=1.9, z=0.37),
    ], 'zones': [
        {'id': 'birbante-doorway-watch-spot', 'label': 'watch spot', 'x': 1.5 / W, 'y': 0.5 / D},
        {'id': 'shopkeeper-behind-counter', 'label': 'shopkeeper', 'x': 2.65 / W, 'y': 2.4 / D},
        {'id': 'shop-centre-floor', 'label': 'centre', 'x': 1.1 / W, 'y': 1.6 / D},
    ]}


VOCABULARY = [{'id': i, 'description': ''} for i in (
    'shop-entrance-doorway', 'grocery-counter', 'shopkeeper-behind-counter', 'far-wall-shelving')]


VFE = 'Grocery-View-From-Entrance'


def issues(plan, vocabulary=VOCABULARY):
    return validate_plan(plan, build_sketch_spec(plan, [VFE], {}), vocabulary)


def living_room(side_table_x=4.53, **extra):
    """Martin-Daphne, 5.5 x 4 m: a TV console along the right wall (its front toward the room, though its facing says
    the entrance), the TV on it, armchairs angled before it, a coffee table, a train-style rack over a bench."""
    w, d = 5.5, 4.0

    def o(id, label, x0, x1, y0, y1, h, z=0.1, facing=0):
        return dict(id=id, label=label, x=(x0 + x1) / 2 / w, y=(y0 + y1) / 2 / d, z=z, width_x=(x1 - x0) / w,
                    depth_y=(y1 - y0) / d, height_m=h, facing_degrees_y=facing)

    return {'room_m': [w, d], 'room_height_m': 2.7, 'objects': [
        o('entrance-door', 'Door', 2.3, 3.2, 0, 0, 2.1, z=0.39),
        o('right-wall-tv-console', 'TV console', 5.05, 5.5, 0.8, 3.1, 0.55),
        o('right-wall-television', 'Television', 5.23, 5.31, 1.4, 2.5, 0.65, z=0.32, facing=270),
        o('right-wall-armchair-near', 'Armchair', 3.5, 4.3, 0.75, 1.6, 0.8, facing=225),
        o('center-coffee-table', 'Coffee table', 2.2, 3.3, 1.7, 2.3, 0.4),
        o('right-wall-side-table', 'Side table', side_table_x, side_table_x + 0.5, 1.8, 2.3, 0.55),
        o('left-wall-bench', 'Bench', 0.0, 0.5, 2.0, 3.5, 0.45),
        o('left-wall-luggage-rack', 'Luggage rack', 0.0, 0.4, 2.0, 3.5, 0.3, z=0.7),
        o('far-wall-desk', 'Desk', 1.0, 2.5, 3.3, 4.0, 0.75),
        o('far-wall-monitors', 'Monitors', 1.2, 2.3, 3.9, 4.0, 0.45, z=0.6),
    ]}


class FrontTests(unittest.TestCase):
    def test_a_lamp_table_before_the_tv_hides_its_screen(self):
        # the plan carried out its vocabulary: a lamp table 'between the armchairs closer to the console', 0.25 m off
        # it, square in the sofa's sightline; the armchairs flanking it and the low coffee table do not count
        plan = living_room()
        found = _front_issues(build_sketch_spec(plan, ['R-View-From-Entrance'], {}), [])
        self.assertEqual(len(found), 1, found)
        self.assertIn('right-wall-side-table stands in front of right-wall-television', found[0])

    def test_a_table_beside_the_seats_rack_and_desk_screens_pass(self):
        # beside the console, a bench under its rack, a desk under wall screens: all reached or watched over
        plan = living_room(side_table_x=4.4)
        plan['objects'][5]['y'] = 0.45 / 4.0
        self.assertEqual(_front_issues(build_sketch_spec(plan, ['R-View-From-Entrance'], {}), []), [])

    def test_the_story_may_put_it_there(self):
        vocabulary = [{'id': 'right-wall-side-table', 'description': 'In front of the right-wall-television, '
                                                                     'hiding it from the sofa.'}]
        self.assertEqual(_front_issues(build_sketch_spec(living_room(), ['R-View-From-Entrance'], {}), vocabulary), [])

    def test_the_rule_reaches_the_vocabulary_its_critique_and_the_plan(self):
        from lib.studio.artist import room_detail as rd
        for prompt in (rd._build_vocabulary_prompt('Living-Room', 'text', {}),
                       rd._build_vocabulary_critique_prompt('Living-Room', 'text', 'desc', []), PLAN_RULES):
            self.assertIn(FUNCTIONAL_LAYOUT, prompt)


def hotel_bar(counter_x0=0.2, label='Bar counter', counter_id='bar-counter'):
    """Dahl's hotel bar, 8 x 6 m: bottle shelves on the left wall, the bar counter before them."""
    w, d = 8.0, 6.0

    def o(id, label, x0, x1, y0, y1, h, z=0.1, facing=90):
        return dict(id=id, label=label, x=(x0 + x1) / 2 / w, y=(y0 + y1) / 2 / d, z=z, width_x=(x1 - x0) / w,
                    depth_y=(y1 - y0) / d, height_m=h, facing_degrees_y=facing)

    return {'room_m': [w, d], 'room_height_m': 3.0, 'objects': [
        o('bottle-shelves', 'Bottle shelves', 0.0, 0.2, 1.6, 4.6, 2.0),
        o(counter_id, label, counter_x0, counter_x0 + 0.6, 1.2, 5.2, 1.1),
        o('till', 'Till', counter_x0 + 0.08, counter_x0 + 0.53, 1.17, 1.62, 0.3, z=0.4),
        o('bar-stool', 'Bar stool', counter_x0 + 0.7, counter_x0 + 1.1, 2.0, 2.4, 0.75),
    ]}


class ServiceCounterTests(unittest.TestCase):
    def check(self, plan):
        return _service_issues(plan, build_sketch_spec(plan, ['R-View-From-Entrance'], {}), [])

    def test_a_bar_against_its_shelves_leaves_the_barman_no_floor(self):
        # Dahl's hotel bar: the vocabulary put the counter 'against the left wall', flush with the bottle shelves
        [issue] = self.check(hotel_bar())
        self.assertIn('bar-counter leaves 0.00 m behind it for the barman or cashier', issue)

    def test_a_bar_pulled_out_with_an_aisle_passes(self):
        self.assertEqual(self.check(hotel_bar(counter_x0=1.1)), [])

    def test_a_kitchen_counter_stands_at_its_wall(self):
        self.assertEqual(self.check(hotel_bar(label='Kitchen counter', counter_id='kitchen-counter')), [])

    def test_the_rule_reaches_the_vocabulary_its_critique_and_the_plan(self):
        from lib.studio.artist import room_detail as rd
        for prompt in (rd._build_vocabulary_prompt('Bar', 'text', {}),
                       rd._build_vocabulary_critique_prompt('Bar', 'text', 'desc', []), PLAN_RULES):
            self.assertIn(SERVICE_COUNTER, prompt)


class VfeRigTests(unittest.TestCase):
    def test_vfe_frames_the_whole_shop_from_behind_the_entrance_wall(self):
        hfov, back = _view_rig('View-From-Entrance', [W, D], 2.6)
        self.assertEqual(hfov, ROOM_LENS_HFOV)
        self.assertGreater(back, WALL_INSET_M)
        spec = build_sketch_spec(grocery(), [VFE], {})
        self.assertLess(spec['views'][0]['position_m'][1], 0)
        meta = _view_meta(spec)[VFE]
        self.assertTrue(meta['produce-crates-stack']['visible'])  # by the entrance wall, off-axis
        self.assertLess(meta['produce-crates-stack']['img_x'], 0.5)


class RaisedEntranceTests(unittest.TestCase):
    """The head of a stair shaft: the entrance is a level up and the flight runs down from it (Amontillado v3: the
    plan stood the camera on the floor of the shaft and the steps climbed away; the view was rendered as upstairs)."""
    VFE, VTE = 'Shaft-View-From-Entrance', 'Shaft-View-To-Entrance'

    def test_the_entrance_floor_is_the_sill_a_flight_reaches(self):
        self.assertAlmostEqual(entrance_floor_m(shaft()), 10.3 * 0.88 - 1.1)
        self.assertEqual(entrance_floor_m(shaft(steps_h=2.5)), 0.0)  # no flight up there: a 3 m-room z, as in old anchors
        self.assertEqual(entrance_floor_m(grocery()), 0.0)

    def test_a_flight_reaching_the_entrance_runs_down_from_it(self):
        steps = shaft()['objects'][2]
        self.assertEqual(flight_facing(steps, shaft()), 180.0)  # foot toward the far wall
        self.assertEqual(flight_facing({**steps, 'facing_degrees_y': 90}, shaft()), 90.0)  # a stated facing stands
        self.assertIsNone(flight_facing(shaft(steps_h=2.5)['objects'][2], shaft(steps_h=2.5)))

    def test_the_entrance_camera_stands_in_it_looking_down(self):
        vfe, vte = build_sketch_spec(shaft(), [self.VFE, self.VTE], {})['views']
        self.assertAlmostEqual(vfe['position_m'][2], entrance_floor_m(shaft()) + 1.55)
        self.assertLess(vfe['target_m'][2], vfe['position_m'][2])
        self.assertEqual(vte['position_m'][2], 1.55)
        self.assertNotIn('target_m', vte)
        self.assertNotIn('target_m', build_sketch_spec(grocery(), [VFE], {})['views'][0])

    def test_the_plan_puts_spots_on_the_steps_and_the_flight_under_the_sill(self):
        self.assertEqual(_level_issues(shaft(), 3.0, 5.0), [])
        [issue] = _level_issues(shaft(step_spot=(0.33, 0.12)), 3.0, 5.0)
        self.assertIn('upper-steps-spot', issue)
        self.assertNotIn('foot-landing', issue)
        [issue] = _level_issues(shaft(steps_facing=0), 3.0, 5.0)
        self.assertIn('spiral-stone-steps faces the entrance', issue)
        [issue] = _level_issues(shaft(steps_h=2.5, step_spot=(0.85, 0.1)), 3.0, 5.0)
        self.assertIn('no stairs or landing reach it', issue)


def stairwell(deck=True, ladder_z=0.75):
    """Sniper's house underneath: a 3.5 x 6 m hall rising 5.5 m to an attic landing 3 m up, the ladder on it."""
    objects = [
        {'id': 'laneway-exit-door', 'label': 'Laneway Exit Door', 'x': 0.5, 'y': 0.0, 'z': 0.19, 'width_x': 0.27,
         'depth_y': 0.03, 'height_m': 2.1, 'hinge_side': 'x0', 'opens': 'inward', 'leaf_state': 'closed'},
        {'id': 'staircase-flights', 'label': 'Staircase Flights', 'x': 0.15, 'y': 0.78, 'z': 0.27, 'width_x': 0.29,
         'depth_y': 0.36, 'facing_degrees_y': 0, 'height_m': 3.0},
        {'id': 'attic-ladder', 'label': 'Attic Ladder', 'x': 0.8, 'y': 0.75, 'z': ladder_z, 'width_x': 0.14,
         'depth_y': 0.03, 'facing_degrees_y': 180, 'height_m': 2.2},
        {'id': 'hall-chair', 'label': 'Hall Chair', 'x': 0.85, 'y': 0.2, 'z': 0.08, 'width_x': 0.14, 'depth_y': 0.08,
         'facing_degrees_y': 270, 'height_m': 0.9},
    ]
    if deck:
        objects.append({'id': 'attic-landing-platform', 'label': 'Attic Landing', 'x': 0.7, 'y': 0.75, 'z': 0.5,
                        'width_x': 0.5, 'depth_y': 0.3, 'height_m': 3.0})
    return {'room_m': [3.5, 6.0], 'room_height_m': 5.5, 'objects': objects, 'zones': [
        {'id': 'attic-landing', 'label': 'Attic Landing', 'x': 0.68, 'y': 0.75},
        {'id': 'ground-passage-exit', 'label': 'Ground Passage Exit', 'x': 0.5, 'y': 0.08},
    ]}


class UpperLevelTests(unittest.TestCase):
    """Sniper's house underneath: the attic landing was a bare zone and the ladder on it stood on the hall floor."""
    VFE = 'House-View-From-Entrance'

    def spec(self, plan):
        return {o['id']: o for o in build_sketch_spec(plan, [self.VFE], {})['objects']}

    def test_a_spot_or_object_a_level_up_needs_a_landing_under_it(self):
        spot, ladder = _level_issues(stairwell(deck=False), 3.5, 6.0)
        self.assertIn('spots a level up with nothing under them: attic-landing', spot)
        self.assertIn("attic-ladder's z puts its foot 3.0 m up", ladder)
        [split] = _level_issues(stairwell(), 3.5, 6.0)  # a new plan: one level, one room
        self.assertIn('attic-landing-platform: a floor above 2.2 m is another level, so another room', split)
        self.assertEqual(_level_issues(stairwell(deck=False, ladder_z=0.2), 3.5, 6.0)[1:], [])  # on the floor

    def test_the_ladder_stands_on_the_landing_and_the_chair_on_the_floor(self):
        objects = self.spec(stairwell())
        ladder = objects['attic-ladder']
        self.assertAlmostEqual(ladder['center_m'][2] - ladder['size_m'][2] / 2, 3.0)
        chair = objects['hall-chair']
        self.assertAlmostEqual(chair['center_m'][2] - chair['size_m'][2] / 2, 0.0)
        floor = self.spec(stairwell(deck=False))['attic-ladder']
        self.assertAlmostEqual(floor['center_m'][2] - floor['size_m'][2] / 2, 0.0)

    def test_an_upper_flight_starts_on_the_landing_its_foot_steps_off(self):
        plan = stairwell()
        plan['objects'] += [
            {'id': 'half-landing-platform', 'label': 'Half-Landing', 'x': 0.5, 'y': 0.917, 'z': 0.136,
             'width_x': 1.0, 'depth_y': 0.167, 'height_m': 1.5},
            {'id': 'upper-staircase-flight', 'label': 'Upper Staircase Flight', 'x': 0.857, 'y': 0.708, 'z': 0.409,
             'width_x': 0.286, 'depth_y': 0.25, 'height_m': 1.5, 'facing_degrees_y': 180}]
        upper = self.spec(plan)['upper-staircase-flight']
        self.assertAlmostEqual(upper['center_m'][2] - upper['size_m'][2] / 2, 1.5)  # off the half-landing
        top = underfoot_m(3.0, 0.708 * 6 - 0.7, plan, (3.5, 6.0))
        self.assertGreater(top, 2.5)  # near its head: close to the attic landing's 3 m
        lower = self.spec(plan)['staircase-flights']
        self.assertAlmostEqual(lower['center_m'][2] - lower['size_m'][2] / 2, 0.0)

    def test_under_the_deck_people_stand_on_the_ground_unless_their_spot_is_up_there(self):
        plan = stairwell()
        x, y = 0.68 * 3.5, 0.75 * 6.0
        self.assertEqual(underfoot_m(x, y, plan, (3.5, 6.0)), 3.0)
        self.assertEqual(underfoot_m(x, y, plan, (3.5, 6.0), upper=False), 0.0)
        self.assertTrue(up_a_level(plan['zones'][0]))  # attic-landing
        self.assertFalse(up_a_level({'id': 'ground-passage-foot'}))
        self.assertFalse(up_a_level({'id': 'foot-landing'}))  # a landing at the foot of the shaft is the floor

    def test_people_walk_under_a_landing_over_headroom_and_spots_on_it_are_no_furniture(self):
        plan = stairwell()
        issues = validate_plan(plan, build_sketch_spec(plan, [self.VFE], {}), [])
        self.assertFalse([i for i in issues if 'furniture' in i or 'walkable path' in i], issues)
        self.assertEqual([i for i in issues if 'attic' in i], [i for i in issues if 'another level' in i])

    def test_a_stage_a_half_landing_and_a_flight_to_the_ceiling_are_one_level(self):
        plan = stairwell(deck=False, ladder_z=0.2)
        plan['zones'] = [z for z in plan['zones'] if z['id'] != 'attic-landing']
        plan['objects'] += [
            {'id': 'half-landing-platform', 'label': 'Half-Landing', 'x': 0.5, 'y': 0.917, 'z': 0.136,
             'width_x': 1.0, 'depth_y': 0.167, 'height_m': 1.5},
            {'id': 'stage-platform', 'label': 'Stage', 'x': 0.5, 'y': 0.5, 'z': 0.1, 'width_x': 0.4, 'depth_y': 0.2,
             'height_m': 1.0}]
        self.assertFalse([i for i in _level_issues(plan, 3.5, 6.0) if 'another level' in i])


class DoorTests(unittest.TestCase):
    """Mechanism and state reach the sketch: the leaf stands where the door's swing puts it, or nowhere."""

    @staticmethod
    def door_room(**door):
        base = {'id': 'door', 'label': 'Door', 'x': 0.5, 'y': 1.0, 'z': 0.38, 'width_x': 0.9 / W, 'depth_y': 0,
                'height_m': 2.0, 'facing_degrees_y': 0, 'hinge_side': 'x1'}
        return {'room_m': [W, D], 'room_height_m': 2.6, 'objects': [{**base, **door}], 'zones': []}

    def parts(self, **door):
        from lib.studio.geometry.render3d.shapes import room_scenes
        spec = build_sketch_spec(self.door_room(**door), [VFE], {})
        meshes = room_scenes(spec)[0].meshes
        return {m.name.removeprefix('door-'): m for m in meshes if m.group == 'door'}

    @staticmethod
    def centre(mesh):
        xs, ys, _ = zip(*mesh.verts)
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def test_far_wall_door_spec_knows_the_room_side(self):
        spec = build_sketch_spec(self.door_room(opens='pocket', leaf_state='ajar'), [VFE], {})
        door = spec['objects'][0]
        self.assertEqual((door['inward'], door['opens'], door['leaf_state'], door['hinge_sign']),
                         ([0, -1], 'pocket', 'ajar', 1))

    def test_side_wall_door_with_its_footprint_across_still_runs_along_the_wall(self):
        # A model slip: a left-wall door given 0.9 m of width_x instead of depth_y keeps its y1 hinge.
        spec = build_sketch_spec(self.door_room(x=0.0, y=0.5, width_x=0.9 / W, depth_y=0, hinge_side='y1'), [VFE], {})
        self.assertEqual((spec['objects'][0]['inward'], spec['objects'][0]['hinge_sign']), ([1, 0], 1))

    def test_a_portal_mid_room_stands_open_in_a_partition_wall_to_wall(self):
        # Amontillado palazzo suites: 'connecting-portals' on the axis was an unknown word, drawn as a solid block.
        plan = self.door_room(id='connecting-portals', label='Connecting Portals', y=0.5, depth_y=0.2 / D)
        spec = build_sketch_spec(plan, [VFE], {})
        walls = sorted((o['center_m'], o['size_m']) for o in spec['objects'] if o['category'] == 'partition')
        self.assertEqual([tuple(round(v, 3) for v in (c[0], s[0], s[2])) for c, s in walls],
                         [(0.525, 1.05, 2.6), (1.5, 0.9, 0.6), (2.475, 1.05, 2.6)])
        portal = next(o for o in spec['objects'] if o['id'] == 'connecting-portals')
        self.assertEqual((portal['category'], portal['opens'], portal['inward'], portal['interior']),
                         ('door', 'none', [0, 1], True))
        self.assertEqual(validate_plan(plan, spec), ['no door on the entrance wall (y=0): the camera of '
                                                     'View-From-Entrance stands in it'])
        parts = self.parts(id='connecting-portals', label='Connecting Portals', y=0.5, depth_y=0.2 / D)
        self.assertNotIn('void', parts)                      # the next hall shows through it

    def test_a_partition_parts_the_walk_at_its_doorway_only(self):
        plan = grocery()  # a wall across the shop at 2.6 m: through the archway, never past the counter's back aisle
        plan['objects'].append(obj('storeroom-archway', 'Storeroom archway', 0.6, 1.5, 2.6, 2.7, h=2.0))
        self.assertEqual(issues(plan), [
            'grocery-counter and storeroom-archway-partition-1 occupy the same floor: 0.60 x 0.10 m around x=2.00 m, '
            'y=2.65 m',
            'no walkable path (0.4 m wide) from shop-entrance-doorway to: back-room-curtained-doorway'])

    def test_a_floor_hatch_or_an_outdoor_gate_builds_no_wall(self):
        hatch = self.door_room(id='cellar-hatch', label='Cellar hatch', y=0.5, depth_y=0.9 / D, height_m=0.1)
        arch = self.door_room(id='garden-archway', label='Garden archway', y=0.5)
        for spec in (build_sketch_spec(hatch, [VFE], {}), build_sketch_spec(arch, [], {}, outdoor=True)):
            self.assertFalse([o for o in spec['objects'] if o['category'] == 'partition'])

    def test_open_up_and_over_panel_lies_under_the_lintel_inside(self):
        panel = self.parts(opens='up-and-over', leaf_state='open')['panel']
        _, y = self.centre(panel)
        self.assertLess(y, D - 0.5)                          # projects into the room, not out of it
        self.assertGreater(min(v[2] for v in panel.verts), 1.8)

    def test_closed_hinged_door_covers_its_opening(self):
        parts = self.parts(opens='inward', leaf_state='closed')
        self.assertIn('leaf-panel', parts)
        self.assertNotIn('void', parts)

    def test_open_inward_leaf_stands_in_the_room_at_the_hinge(self):
        x, y = self.centre(self.parts(opens='inward', leaf_state='open')['leaf-panel'])
        self.assertLess(y, D - 0.3)                          # turned into the room, ~half a leaf off the far wall
        self.assertGreater(x, 1.5 + 0.3)                     # on the x1 (hinge) side of the door centre

    def test_open_outward_leaf_is_beyond_the_wall(self):
        _, y = self.centre(self.parts(opens='outward', leaf_state='open')['leaf-panel'])
        self.assertGreater(y, D + 0.3)

    def test_folded_leaf_lies_flat_on_the_wall_beside_the_opening(self):
        x, y = self.centre(self.parts(opens='inward', leaf_state='folded')['leaf-panel'])
        self.assertGreater(y, D - 0.15)
        self.assertGreater(x, 1.5 + 0.7)                     # past the hinge jamb, flat on the wall

    def test_doorway_without_leaf_is_an_opening(self):
        parts = self.parts(opens='none')
        self.assertIn('void', parts)
        self.assertFalse([p for p in parts if 'leaf' in p])

    def test_open_pocket_door_hides_its_leaf_and_sliding_door_moves_aside(self):
        self.assertFalse([p for p in self.parts(opens='pocket', leaf_state='open') if 'leaf' in p])
        x, _ = self.centre(self.parts(opens='sliding', leaf_state='open')['leaf-panel'])
        self.assertAlmostEqual(x, 1.5 + 0.8, delta=0.1)      # one leaf width toward hinge_side x1

    def test_side_wall_door_opens_into_the_room(self):
        parts = self.parts(x=0.0, y=0.5, width_x=0, depth_y=0.9 / D, hinge_side='y1', opens='inward',
                           leaf_state='open')
        x, y = self.centre(parts['leaf-panel'])
        self.assertGreater(x, 0.3)                           # off the left wall, inside
        self.assertGreater(y, D / 2 + 0.3)                   # at the y1 hinge end

    def test_furniture_in_an_inward_swing_is_reported(self):
        plan = grocery()
        plan['objects'].append(obj('stool', 'Stool', 1.1, 1.3, 0.3, 0.55, h=0.6))  # inside the door's swing
        plan['objects'][0]['opens'] = ''
        self.assertEqual(issues(plan), [])                   # mechanism unstated: not checked
        plan['objects'][0]['opens'] = 'inward'
        self.assertEqual(issues(plan), ['stool stands in the swing of shop-entrance-doorway '
                                        '(0.90 m leaf opening inward)'])
        plan['objects'][0]['opens'] = 'outward'
        self.assertEqual(issues(plan), [])


class OutdoorPlanSketchTests(unittest.TestCase):
    def test_a_planned_street_sketches_its_view_primary_before_rendering_it(self):
        street = {'type': 'Outdoor', 'floor_plan': {'w': 18}, 'anchor_points': [{'id': 'curb'}]}
        unplanned = {'type': 'Outdoor', 'anchor_points': [{'id': 'curb'}]}
        project = mock.Mock(character_info={'Street-View-Primary': street, 'Park-View-Primary': unplanned})
        order = []
        with mock.patch('lib.studio.geometry.rooms.room_qa.ensure_project_shapes'), \
             mock.patch('lib.studio.geometry.rooms.room_qa.render_sketches',
                        side_effect=lambda *a, room_filter, **k: order.append(('sketch', room_filter))), \
             mock.patch.object(room_qa, '_truth_waves',
                               side_effect=lambda p, targets, *a: order.append(('truth',)) or ([], [])), \
             mock.patch.object(room_qa, 'style_drift'):
            room_qa.run_outdoor_views(project, mock.Mock(), {})
        self.assertEqual(order, [('sketch', {'Street'}), ('truth',)])
