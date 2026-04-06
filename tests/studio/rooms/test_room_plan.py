"""Room plan: validation and sketch rules."""
import unittest
from lib.studio.geometry.rooms.room_plan import PLAN_RULES
from lib.studio.geometry.rooms.plan_issues import _out_of_reach, validate_plan
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec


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


class ValidateTests(unittest.TestCase):
    def test_a_consistent_layout_passes(self):
        self.assertEqual(issues(grocery()), [])

    def test_the_descriptions_own_clash_is_reported_with_both_ids_and_metres(self):
        # As written: shelving "to ~0.85 m before the right corner" runs into the counter's far end.
        [issue] = issues(grocery(shelf_end=2.15))
        self.assertIn('grocery-counter and far-wall-shelving occupy the same floor: 0.45 x 0.15 m', issue)

    def test_a_crate_closing_the_aisle_strands_the_shopkeeper(self):
        plan = grocery()
        plan['objects'].append(obj('flour-sacks', 'Sack pile', 2.3, 3.0, 1.0, 1.4, h=0.8))
        self.assertEqual(issues(plan), ['no walkable path (0.4 m wide) from shop-entrance-doorway to: '
                                        'shopkeeper-behind-counter, back-room-curtained-doorway'])

    def test_a_chair_too_far_from_the_console_it_faces(self):
        # Lincor: the operator chairs stood 0.8 m back from the console the pilots press buttons on
        def plan(chair_y0, facing=180, console_y0=2.6):
            return {'room_m': [W, D], 'objects': [obj('pilot-console', 'Control console', 0.6, 1.6, console_y0, console_y0 + 0.4),
                                                  obj('pilot-chair', 'Pilot chair', 0.9, 1.3, chair_y0, chair_y0 + 0.5,
                                                      facing=facing)]}
        [issue] = _out_of_reach(plan(1.4), W, D)  # front edge 1.9, console 2.6
        self.assertIn('pilot-chair faces pilot-console with 0.70 m', issue)
        self.assertEqual(_out_of_reach(plan(1.8), W, D), [])  # 0.3 m: within reach
        self.assertEqual(_out_of_reach(plan(1.4, facing=0), W, D), [])  # turned away from it
        self.assertEqual(_out_of_reach(plan(0.0, console_y0=3.0), W, D), [])  # 2.5 m: across the room

    def test_chairs_may_tuck_under_tables(self):
        plan = grocery()
        plan['objects'] += [obj('cafe-table', 'Table', 0.9, 1.5, 2.4, 2.9, h=0.75),
                            obj('cafe-chair', 'Chair', 1.0, 1.4, 2.7, 3.05, h=0.9)]
        self.assertEqual(issues(plan), [])

    def test_a_stool_may_tuck_under_the_counter_front(self):
        plan = grocery()  # counter x 1.7–2.3 m: the stool slides 0.2 m under its long side
        plan['objects'].append(obj('bar-stool', 'Stool', 1.4, 1.9, 2.0, 2.4, h=0.75))
        self.assertEqual(issues(plan), [])

    def test_a_chair_group_through_the_counter_is_a_clash(self):
        # Runaway S01E01 wine shop: the card players' chairs ran 0.63 m into the service counter's end.
        plan = grocery()
        plan['objects'][4]['x'] = 0.5 / W  # shelving out of the way
        plan['objects'][4]['width_x'] = 1.0 / W
        plan['objects'].append(obj('card-players-seats', 'Chairs', 1.0, 2.25, 3.0, 3.15, h=0.9))
        [issue] = issues(plan)
        self.assertIn('grocery-counter and card-players-seats occupy the same floor: 0.55 x 0.15 m', issue)

    def test_bounds_follow_the_drawn_turn_of_a_square_prop(self):
        # Runaway S01E01 wine shop: a near-square sink facing 90° is drawn turned, its long side into the left wall.
        plan = grocery()
        plan['objects'].append(obj('wash-sink', 'Sink', -0.05, 0.35, 2.5, 3.0, h=0.9, facing=90))
        bounds, shelf = issues(plan)  # 0.15 m before the far-wall shelving, it also bars it
        self.assertIn('wash-sink extends outside the 3 x 3.5 m room (x -0.10–0.40 m', bounds)
        self.assertIn('wash-sink stands in front of far-wall-shelving', shelf)

    def test_openings_off_walls_outside_the_room_and_missing_ids(self):
        plan = grocery()
        plan['objects'][1].update(x=0.5, y=0.3)                # window floating 1 m into the room
        plan['objects'][2]['x'] = 0.0                          # crates half through the left wall
        found = issues(plan, VOCABULARY + [{'id': 'cured-goods-rail'}])
        self.assertEqual(len(found), 3, found)
        self.assertIn('named positions missing from objects and zones: cured-goods-rail', found[0])
        self.assertIn('produce-crates-stack extends outside', found[1])
        self.assertIn('frosted-side-window (window) stands 1.05 m from the nearest wall', found[2])

    def test_openings_straddle_their_wall(self):
        plan = grocery()
        plan['objects'][0]['depth_y'] = 0.1 / D   # door frame 10 cm deep, centred on the entrance wall line
        plan['objects'][1]['depth_y'] = 0.12 / D
        self.assertEqual(issues(plan), [])

    def test_garbage_numbers_are_reported_not_raised(self):
        plan = grocery()
        plan['objects'][2].update(x=None, width_x='wide')
        plan['zones'][0]['x'] = None
        self.assertIsInstance(issues(plan), list)

    # A weaker model's wine shop: spots as objects, no sizes, the storeroom doorway on the corner, zones on furniture.
    def test_standing_spots_written_as_objects_are_sent_to_zones_not_drawn(self):
        plan = grocery()
        plan['objects'] += [dict(id=i, label=i, x=x / W, y=y / D, z=0, width_x=0, depth_y=0) for i, x, y in (
            ('old-men-card-table-spot', 1.1, 1.6), ('barman-behind-counter-spot', 2.65, 2.4))]
        self.assertEqual(issues(plan), ['standing spots listed as objects, move them to zones: '
                                        'old-men-card-table-spot, barman-behind-counter-spot'])

    def test_furniture_without_a_size_is_sent_back(self):
        plan = grocery()
        del plan['objects'][3]['height_m']
        plan['objects'][2]['depth_y'] = 0
        self.assertIn('no real size (width_x, depth_y, height_m): produce-crates-stack, grocery-counter', issues(plan))

    def test_a_token_footprint_is_no_size(self):
        plan = grocery()  # the wine shop's "room" anchor shrunk to 4 x 5 cm, drawn as a 1.2 x 0.8 m default
        plan['objects'].append(obj('tiny-shop-shell', 'Room shell', 1.48, 1.52, 1.7, 1.75, h=2.6, z=0.5))
        self.assertIn('no real size (width_x, depth_y, height_m): tiny-shop-shell', issues(plan))

    def test_a_leafless_passage_is_a_door_and_may_not_sit_on_a_corner(self):
        plan = grocery()
        plan['objects'][5] = dict(id='storeroom-passage', label='storeroom-passage', x=1.0, y=1.0, z=0.37,
                                  width_x=0.75 / W, depth_y=0, height_m=1.9, opens='none')
        spec = build_sketch_spec(plan, [VFE], {})
        self.assertEqual({o['id']: o['category'] for o in spec['objects']}['storeroom-passage'], 'door')
        self.assertEqual(validate_plan(plan, spec, VOCABULARY),
                         ['storeroom-passage (door) runs past the corner of the right wall (3.12–3.88 m along a 3.5 m wall)'])

    def test_a_zone_on_furniture_names_it(self):
        plan = grocery()
        plan['zones'].append({'id': 'counter-zone', 'x': 2.0 / W, 'y': 2.4 / D})
        self.assertEqual(issues(plan), ['zones stand on furniture, move each to the free floor beside it: '
                                        'counter-zone (inside grocery-counter)'])

    def test_a_zone_on_the_reachable_edge_of_furniture_is_still_on_it(self):
        plan = grocery()
        plan['zones'].append({'id': 'counter-front-zone', 'x': 1.75 / W, 'y': 2.4 / D})  # 5 cm inside the front
        self.assertEqual(issues(plan), ['zones stand on furniture, move each to the free floor beside it: '
                                        'counter-front-zone (inside grocery-counter)'])

    def test_room_wide_entries_need_no_anchor(self):
        wide = [{'id': 'gloomy-interior', 'kind': 'room-wide'}, {'id': 'tiny-shop-shell', 'kind': 'room-wide'}]
        self.assertEqual(issues(grocery(), VOCABULARY + wide), [])
        self.assertEqual(issues(grocery(), VOCABULARY + [{'id': 'cured-goods-rail', 'kind': 'object'}]),
                         ['named positions missing from objects and zones: cured-goods-rail'])

    def test_a_counter_too_close_to_the_wall_leaves_no_standing_room_behind_it(self):
        plan = grocery()
        plan['objects'][3].update(x=(1.7 + 2.55) / 2 / W, width_x=0.85 / W)  # aisle 0.70 -> 0.45 m: walkable, not workable
        self.assertEqual(issues(plan), ['shopkeeper-behind-counter has 0.45 m of floor between grocery-counter and '
                                        'right wall; a person needs 0.6 m'])

    def test_no_entrance_door(self):
        plan = grocery()
        plan['objects'][0]['y'] = 1.0  # the doorway moved to the far wall
        self.assertIn('no door on the entrance wall', issues(plan)[-1])


class SketchRuleTests(unittest.TestCase):
    def test_hanging_strings_are_props_and_a_wall_shelf_hangs(self):
        plan = {'room_m': [W, D], 'room_height_m': 2.6, 'objects': [
            obj('pepper-strings-curtain', 'Pepper strings', 1.05, 1.95, 0, 0.02, h=1.2, z=0.6),
            obj('narrow-wall-shelf', 'Narrow wall shelf', 2.85, 3.0, 2.0, 2.8, h=0.05, z=0.65),
            obj('back-bar-bottle-shelves', 'Three wall shelves', 2.85, 3.0, 0.8, 1.6, h=0.9, z=0.6),
            obj('tall-shelf', 'Shelf unit', 0.0, 0.4, 1.0, 2.0, h=1.8, z=0.5)]}
        objs = {o['id']: o for o in build_sketch_spec(plan, [VFE], {})['objects']}
        self.assertNotIn('pepper-strings-curtain', objs)
        self.assertAlmostEqual(objs['narrow-wall-shelf']['center_m'][2], 0.65 * 2.6, places=2)
        self.assertAlmostEqual(objs['back-bar-bottle-shelves']['center_m'][2], 0.6 * 2.6, places=2)
        self.assertAlmostEqual(objs['tall-shelf']['center_m'][2], 0.9, places=2)


class LevelOpeningTests(unittest.TestCase):
    def test_room_views_and_the_plan_prompt_state_one_level_one_room(self):
        from lib.studio.geometry.rooms.view_rules import LEVEL_OPENING, view_rule
        self.assertIn(LEVEL_OPENING, view_rule('View-By-Far-Wall'))
        self.assertIn('BEHIND THE CAMERA', view_rule('View-By-Far-Wall'))
        self.assertNotIn(LEVEL_OPENING, view_rule('View-Primary'))
        self.assertIn(LEVEL_OPENING, PLAN_RULES)
