"""Lost and found: a prop left lying at a place stays there in later panels until someone takes it. Sniper: the
armoured car destroyed on O'Connell Street vanished from the street's later shots."""
import copy
import math
import shutil
import tempfile
import unittest
from pathlib import Path


from lib.studio.continuity import lost_found
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import CAFE_REFS as REFS, CAFE_ROOM as ROOM, blocking_actor as actor

LOOKUP = {**REFS, 'Bag': {'name': 'Bag', 'type': 'Object'}, 'Cup': {'name': 'Cup', 'type': 'Object'},
          'Bob': {'name': 'Bob', 'type': 'Character'}}.get
DROPPED = {'name': 'Bag', 'position': 'lies on the floor at [window-zone], torn open', 'prop_change': 'dropped in the fight'}


def shot(i, *props, who='on [long-sofa]', ref=ROOM, **extra):
    return {'panel_index': i, 'scale': 'WS', 'location_references': [ref], 'references': [],
            'state': {'actors': [actor('Max', who)], 'props': list(props)}, **extra}


def story(*scenes):
    return [{'scene_id': i, 'episode_id': 1, 'detour': 'none', 'location': 'Cafe', **s} for i, s in enumerate(scenes, 1)]


class CollectTests(unittest.TestCase):
    def test_a_dropped_prop_lies_until_someone_holds_it(self):
        scenes = story({'panels': [shot(1, DROPPED), shot(2)]},
                       {'panels': [shot(1), shot(2, {'name': 'Bag', 'position': "in Max's left hand", 'prop_change': 'picked up'})]})
        [rec] = lost_found.collect(scenes, LOOKUP)['Cafe']
        self.assertEqual((rec['ref'], rec['anchor'], rec['x'], rec['y']), ('Bag', 'window-zone', 0.9, 0.5))
        self.assertEqual(lost_found.label(rec['dropped_at']), 'S1P1')
        self.assertEqual((lost_found.label(rec['picked_at']), rec['picked_at']['note']), ('S2P2', 'picked up'))

    def test_a_vague_mention_here_keeps_it_lying_and_a_mention_elsewhere_takes_it(self):
        vague = {'name': 'Bag', 'position': 'somewhere near the window', 'prop_change': ''}
        scenes = story({'panels': [shot(1, DROPPED), shot(2, vague)]},
                       {'location': 'Street', 'panels': [shot(1, vague, ref='Street-View-Primary')]})
        [rec] = lost_found.collect(scenes, LOOKUP)['Cafe']
        self.assertEqual(lost_found.label(rec['picked_at']), 'S2P1')

    def test_no_ref_no_record_and_a_detour_drops_nothing(self):
        stray = {**DROPPED, 'name': 'Napkin'}
        self.assertEqual(lost_found.collect(story({'panels': [shot(1, stray)]}), LOOKUP), {})
        self.assertEqual(lost_found.collect(story({'detour': 'flashback', 'panels': [shot(1, DROPPED)]}), LOOKUP), {})


    def test_a_thing_rolling_past_an_anchor_is_not_left_there(self):
        rolling = {'name': 'Bag', 'position': 'on [window-zone]', 'prop_change': 'rolls past it toward the door'}
        self.assertEqual(lost_found.collect(story({'panels': [shot(1, rolling)]}), LOOKUP), {})


class DressTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def dressed(self, scenes):
        lost_found.write(self.dir, lost_found.collect(scenes, LOOKUP))
        lost_found.dress(scenes, self.dir, LOOKUP)
        return {(s['scene_id'], p['panel_index']): p for s in scenes for p in s['panels']}

    def carried(self, panel):
        return [p['name'] for p in panel['state']['props'] if p.get(lost_found.CARRIED)]

    def test_later_panels_at_the_place_get_it_until_it_is_picked_up(self):
        held = {'name': 'Bag', 'position': "in Max's left hand", 'prop_change': 'picked up'}
        scenes = story({'panels': [shot(1, DROPPED), shot(2)]},
                       {'location': 'Street', 'panels': [shot(1, ref='Street-View-Primary')]},
                       {'panels': [shot(1), shot(2, held), shot(3)]})
        panels = self.dressed(scenes)
        self.assertEqual([k for k, p in panels.items() if self.carried(p)], [(1, 2), (3, 1)])
        self.assertEqual(panels[(1, 2)]['state']['props'][0]['position'], DROPPED['position'])

    def test_its_ref_joins_only_a_shot_that_shows_it_and_a_second_dress_changes_nothing(self):
        scenes = story({'panels': [shot(1, DROPPED), shot(2, who='at [window-zone]'), shot(3)]})
        panels = self.dressed(scenes)
        self.assertIn('Bag', panels[(1, 2)]['references'])
        self.assertEqual(self.carried(panels[(1, 3)]), ['Bag'])  # the wide shot of the sofa: put, not shown
        self.assertNotIn('Bag', panels[(1, 3)]['references'])
        once = copy.deepcopy(scenes)
        lost_found.dress(scenes, self.dir, LOOKUP)
        self.assertEqual(scenes, once)

    def test_a_panel_that_lists_it_and_a_flashback_get_nothing(self):
        cup = {'name': 'Cup', 'position': 'stands on [key-table]', 'prop_change': ''}
        scenes = story({'panels': [shot(1, DROPPED), shot(2, {**DROPPED, 'position': 'at [window-zone]'}), shot(3, cup)]},
                       {'detour': 'flashback', 'panels': [shot(1)]})
        panels = self.dressed(scenes)
        self.assertEqual(self.carried(panels[(1, 2)]), [])
        self.assertEqual(self.carried(panels[(1, 3)]), ['Bag'])
        self.assertEqual(self.carried(panels[(2, 1)]), [])

    def test_a_record_whose_drop_panel_was_rewritten_is_skipped(self):
        scenes = story({'panels': [shot(1, DROPPED), shot(2)]})
        lost_found.write(self.dir, lost_found.collect(scenes, LOOKUP))
        scenes[0]['panels'][0]['state']['props'] = []  # the screenplay rewritten since positions
        with self.assertLogs('lib.studio.continuity.lost_found', 'WARNING'):
            self.assertEqual(lost_found.dress(scenes, self.dir, LOOKUP), 0)

    def test_the_sketch_boxes_a_carried_prop_on_a_zone_by_its_kind(self):
        from lib.studio.geometry.blocking.room_blocking import panel_blocking
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
        lookup = {**REFS, 'Bag': {'type': 'Object'}, 'Van': {'type': 'Vehicle'}, 'Cup': {'type': 'Object'}}.get
        van = {'name': 'Van', 'position': 'stands wrecked at [window-zone]', 'prop_change': ''}
        cup = {'name': 'Cup', 'position': 'lies on [key-table]', 'prop_change': ''}
        scenes = story({'panels': [shot(1, van, cup), shot(2, who='at [window-zone]')]})
        lost_found.write(self.dir, lost_found.collect(scenes, lookup))
        lost_found.dress(scenes, self.dir, lookup)
        b = panel_blocking(scenes[0]['panels'][1], scenes[0], lookup)
        boxes = {o['id']: o for o in sketch_spec(b)['objects'] if o['id'].startswith('lost-')}
        self.assertEqual(list(boxes), ['lost-van'])  # the cup on the table: the block's line only
        self.assertEqual(boxes['lost-van']['size_m'], [1.8, 4.5, 1.5])

    def test_a_hand_edited_record_wins(self):
        scenes = story({'panels': [shot(1, DROPPED), shot(2), shot(3)]})
        found = lost_found.collect(scenes, LOOKUP)
        found['Cafe'][0]['picked_at'] = {'episode_id': 1, 'scene_id': 1, 'panel_index': 3, 'note': 'cleaned up'}
        lost_found.write(self.dir, found)
        lost_found.dress(scenes, self.dir, LOOKUP)
        self.assertEqual([self.carried(p) for p in scenes[0]['panels']], [[], ['Bag'], []])




def dead(name, x, y, **extra):
    """A body as annotate leaves it: lying, its pos resolved."""
    return {**actor(name, 'on the floor', in_frame=True), 'pose': 'on his back, arms flung out',
            'motion_action': 'lies dead', 'placement': {'posture': 'lying', 'target': 'Max', 'relation': 'behind'},
            'pos': {'x': x, 'y': y, 'facing_deg': 90, 'posture': 'lying'}, **extra}


def body_shot(i, *bodies, who='on [long-sofa]', **extra):
    p = shot(i, who=who, **extra)
    p['state']['actors'] += list(bodies)
    return p


class BodyTests(unittest.TestCase):
    """Oldie S4P6: Bearded-Man and Hairy-Brute lay '1.5 m behind Dzhoshua' and walked with him, then were gone."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_a_body_lies_where_it_fell_until_listed_alive(self):
        scenes = story({'panels': [body_shot(1, dead('Bob', 0.9, 0.5)), body_shot(2)]},
                       {'panels': [body_shot(1, actor('Bob', 'at [window-zone]'))]})
        [rec] = lost_found.collect(scenes, LOOKUP)['Cafe']
        self.assertEqual((rec['kind'], rec['ref'], rec['x'], rec['y']), ('body', 'Bob', 0.9, 0.5))
        self.assertEqual(lost_found.label(rec['picked_at']), 'S2P1')

    def test_a_wounded_limb_and_a_hand_on_another_body_are_no_body(self):
        wounded = dead('Max', 0.5, 0.5, pose='lying hunched, right forearm hanging limp', motion_action='slits his sleeve')
        hiding = dead('Max', 0.5, 0.5, position='prone at [window-zone] before [dead-oak-snag]', pose='lying prone',
                      motion_action='presses his chest into the leaves')
        turner = dead('Max', 0.5, 0.5, pose='prone, left hand braced',
                      motion_action="grips Bob's coat and heaves the heavy limp body over")
        for max_ in (wounded, hiding, turner):
            scenes = story({'panels': [{**shot(1), 'state': {'actors': [max_, dead('Bob', 0.9, 0.5)], 'props': []}}]})
            self.assertEqual([r['ref'] for r in lost_found.collect(scenes, LOOKUP)['Cafe']], ['Bob'])

    def test_a_listed_body_is_pinned_and_a_forgotten_one_comes_back_unaimed(self):
        drifted = {**dead('Bob', 0.2, 0.2), 'pos': None}
        scenes = story({'panels': [body_shot(1, dead('Bob', 0.9, 0.5)), body_shot(2, drifted, who='at [window-zone]')]},
                       {'panels': [body_shot(1, who='at [window-zone]'), body_shot(2)]})
        lost_found.write(self.dir, lost_found.collect(scenes, LOOKUP))
        lost_found.dress(scenes, self.dir, LOOKUP)
        pinned = panel_blocking(scenes[0]['panels'][1], scenes[0], LOOKUP).poses['Bob']
        self.assertEqual((pinned.x, pinned.y, pinned.posture), (0.9, 0.5, 'lying'))
        shown, wide = scenes[1]['panels']
        [bob] = [a for a in shown['state']['actors'] if a['name'] == 'Bob']
        self.assertEqual((bob['in_frame'], bob[lost_found.CARRIED]), (False, True))
        self.assertIn('Bob', shown['references'])  # beside Max at the window: in the shot
        self.assertNotIn('Bob', wide['references'])  # the sofa shot does not catch him
        self.assertNotIn('Bob', panel_blocking(wide, scenes[1], LOOKUP).framed)


class SpotTests(unittest.TestCase):
    """Sniper S4P4: the armoured car carried to the barber corner was drawn over the body and the man kneeling at it."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_a_carried_box_clears_everyone_in_all_its_panels_at_one_spot(self):
        from lib.studio.geometry.blocking.resting_spots import carried_box
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
        wide = {**REFS[ROOM], 'anchor_points': {**REFS[ROOM]['anchor_points'], 'room_m': [30, 12]}}  # room for a van
        lookup = {ROOM: wide, 'Van': {'type': 'Vehicle'}, 'Bob': {'type': 'Character'}}.get
        van = {'name': 'Van', 'position': 'stands wrecked at [window-zone]', 'prop_change': ''}
        scenes = story({'panels': [shot(1, van), body_shot(2, dead('Bob', 0.9, 0.5), who='on [long-sofa]'),
                                   body_shot(3, dead('Bob', 0.9, 0.5), who='at [window-zone]')]})
        lost_found.write(self.dir, lost_found.collect(scenes, lookup))
        lost_found.dress(scenes, self.dir, lookup)
        spots = [next(p['spot'] for p in panel['state']['props'] if p.get(lost_found.CARRIED))
                 for panel in scenes[0]['panels'][1:]]
        self.assertEqual(spots[0], spots[1])  # one spot: the van does not jump between the shots
        w, d = wide['anchor_points']['room_m']
        hw, hd = (s / 2 for s in carried_box('Van vehicle')[::1 if spots[0]['yaw'] == 0 else -1])
        for panel in scenes[0]['panels'][1:]:
            b = panel_blocking(panel, scenes[0], lookup)
            for pose in b.poses.values():
                gap = math.hypot(max(abs(pose.x * w - spots[0]['x'] * w) - hw, 0),
                                 max(abs(pose.y * d - spots[0]['y'] * d) - hd, 0))
                self.assertGreater(gap, 0.5, pose)
            [box] = [o for o in sketch_spec(b)['objects'] if o['id'] == 'lost-van']
            self.assertAlmostEqual(box['center_m'][0], spots[0]['x'] * w, places=1)

    def test_no_room_for_the_box_no_spot(self):
        from lib.studio.geometry.blocking.resting_spots import clear_spot
        anchors = {'room_m': [3, 3], 'zones': [{'id': 'nook', 'x': 0.5, 'y': 0.5}]}
        self.assertIsNone(clear_spot(anchors, 'nook', 'Van vehicle', []))
        self.assertIsNone(clear_spot(anchors, 'nook', 'Iodine Bottle', []))  # the sketch draws no box for it


class DepartureTests(unittest.TestCase):
    """Sniper S2P3: only a PROP line said the armoured car accelerates away; it stayed parked at the corner for scene 4."""

    def test_a_visual_line_driving_it_away_picks_it_up(self):
        van = {'name': 'Van', 'position': 'parked at [window-zone]', 'prop_change': ''}
        lookup = {**REFS, 'Van': {'type': 'Vehicle'}}.get
        gone = shot(2, visual_start='Max: standing\nPROP: Van small in the far street, accelerating away')
        scenes = story({'panels': [shot(1, van), gone, shot(3)]})
        [rec] = lost_found.collect(scenes, lookup)['Cafe']
        self.assertEqual(lost_found.label(rec['picked_at']), 'S1P2')
        self.assertIn('accelerating away', rec['picked_at']['note'])

    def test_a_body_dragged_off_is_gone_and_a_trail_left_is_not_a_departure(self):
        dragged = shot(2, motion_prompt='Two orderlies drag Bob off toward the door.')
        scenes = story({'panels': [body_shot(1, dead('Bob', 0.9, 0.5)), dragged]})
        [rec] = lost_found.collect(scenes, LOOKUP)['Cafe']
        self.assertEqual(lost_found.label(rec['picked_at']), 'S1P2')
        self.assertEqual(lost_found.departure(shot(2, visual_start='PROP: Van leaves a trail of oil.'), 'Van'), '')
