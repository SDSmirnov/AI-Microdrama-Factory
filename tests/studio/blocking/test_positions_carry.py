"""Positions carry behavior."""
import math
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.in_frame import _hidden
from lib.studio.geometry.blocking.background_lines import background_line
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.mannequins import gaze_target
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


# Scene 2 panel 4: the entrance doors the Bride turns her back to.
HALL_P4 = {**HALL, 'objects': [*HALL['objects'],
                               {'id': 'inner-double-doors', 'label': 'Inner Double Doors', 'x': 0.5, 'y': 0.0,
                                'width_x': 0.167, 'depth_y': 0.067, 'height_m': 3, 'facing_degrees_y': 0}],
           'zones': [*HALL['zones'], {'id': 'bouquet-drop-zone', 'x': 0.5, 'y': 0.2}]}


HALL_P4_REFS = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': HALL_P4}}


def metres(pose, room_m):
    return pose.x * room_m[0], pose.y * room_m[1]


class CarryTests(unittest.TestCase):
    """Scene 1 panels 8-9, scene 2 panel 1: the bridal carry. The Bride was 'lying' 0.8 m from the Groom, her head
    0.35 m off the floor, or a separate standing person 0.45 m in front of him."""

    def carry(self, **bride):
        groom = actor('Groom', 'entrance-threshold', gaze='[grand-staircase]')
        groom['pose'] = 'standing, cradling the Bride'
        b = actor('Bride', relation='in-front-of', target='Groom', distance=0.2, **bride)
        b['pose'] = 'cradled horizontally in his arms, arm hooked at his neck'
        return panel(groom, b)

    def test_the_carried_lie_in_the_carriers_arms(self):
        poses = resolve(self.carry(gaze='Groom'), HALL)
        bride, groom = poses['Bride'], poses['Groom']
        self.assertEqual(bride.carried_by, 'Groom')
        self.assertEqual(bride.posture, 'lying')
        self.assertLess(math.dist(metres(bride, HALL['room_m']), metres(groom, HALL['room_m'])), 0.4)
        self.assertAlmostEqual(bride.head_z, 1.2)
        self.assertAlmostEqual(abs(bride.facing_deg - groom.facing_deg) % 180, 90)  # across his front
        self.assertEqual(gaze_target('Bride', poses, HALL['room_m']), 'Groom')

    def test_the_text_says_carried_and_neither_hides_the_other(self):
        b = panel_blocking(self.carry(), None, HALL_REFS.get)
        self.assertIn("Bride (carried in Groom's arms", blocking_block(b))
        self.assertEqual(_hidden(b.camera, b.poses, ['Groom', 'Bride'], b.room_m), 0)

    def test_the_carrier_doing_the_carrying_is_not_carried(self):
        poses = resolve(self.carry(), HALL)
        self.assertIsNone(poses['Groom'].carried_by)

    def test_the_carried_name_inside_the_carrier_pose_does_not_make_the_carrier_carried(self):
        """Scene 1 panels 8-11: 'standing, Bride cradled in both arms' is the Groom carrying her, not the Bride
        carrying him: the mutual carry laid both on the floor."""
        groom = actor('Groom', 'entrance-threshold', gaze='Bride',
                      pose='standing, Bride cradled in both arms, hips and feet still pointed toward the foyer')
        bride = actor('Bride', relation='on', target='Groom', posture='lying', gaze='Groom',
                      pose="cradled, right arm around Groom's neck, body oriented toward the foyer")
        poses = resolve(panel(groom, bride), HALL)
        self.assertIsNone(poses['Groom'].carried_by)
        self.assertEqual(poses['Groom'].posture, 'standing')
        self.assertEqual(poses['Bride'].carried_by, 'Groom')
        self.assertEqual(poses['Bride'].posture, 'lying')

    def test_a_pose_that_says_standing_overrides_a_lying_placement(self):
        """Scene 1 panel 7: Pass 1B wrote posture 'lying' for the Bride while her pose and the visual say standing."""
        bride = actor('Bride', relation='on', target='Groom', posture='lying', gaze='the TV-Camera lens',
                      pose='standing, arms still half-raised from the kiss, hands on the Wedding-Bouquet stems')
        poses = resolve(panel(actor('Groom', 'entrance-threshold'), bride), HALL)
        self.assertEqual(poses['Bride'].posture, 'standing')


class DirectionTests(unittest.TestCase):
    def test_toward_an_anchor_from_the_target_places_the_actor_on_that_side(self):
        """Scene 2 panel 4: the Groom 1 m toward the inner doors from the Bride, not on the hall-centre side."""
        p = panel(actor('Groom', relation='in-front-of', target='Bride', distance=1.0, gaze='Bride',
                        position='on the hall axis between [hall-centre] and [bouquet-drop-zone], about 1m toward '
                                 '[inner-double-doors] from Bride'),
                  actor('Bride', 'bouquet-drop-zone', gaze='Groom'), scale='CU',
                  drama_requirements={'focus_priority': {'primary_target': 'Bride', 'secondary_target': 'Groom'}})
        poses = resolve(p, HALL_P4)
        self.assertLess(poses['Groom'].y, poses['Bride'].y)
        self.assertAlmostEqual(metres(poses['Groom'], HALL_P4['room_m'])[1], 1.8, places=1)
        b = panel_blocking(p, None, HALL_P4_REFS.get)
        self.assertEqual(b.suffix, 'View-From-Entrance')
        self.assertIn('[grand-staircase]', background_line(b))
