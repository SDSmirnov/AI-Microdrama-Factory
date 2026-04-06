"""Room blocking shoulder behavior."""
import unittest
from lib.studio.geometry.blocking.room_blocking import (
    panel_blocking,
)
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


class FrontalShoulderTests(unittest.TestCase):
    def test_a_partner_facing_the_lens_keeps_the_face_in_frame(self):
        """WWIMF S2P4: the Man walking out toward the lens was cut by the frame edge at the nose."""
        from lib.studio.geometry.blocking.blocking import project
        from lib.studio.geometry.blocking.mannequins import _head
        p = panel(actor('Groom', 'entrance-threshold', gaze='inner-double-doors'), actor('Bride', 'hall-centre', gaze='Groom'),
                  drama_requirements={'shot_scale': 'MS', 'focus_priority': {
                      'primary_target': 'Bride', 'secondary_target': 'Groom', 'focus_depth': 'Deep'}})
        b = panel_blocking(p, None, HALL_P4_REFS.get)
        self.assertEqual(b.ots, 'Groom')
        self.assertTrue(0.15 < project(b.camera, _head(b.poses['Groom'], b.room_m))[0] < 0.85)
