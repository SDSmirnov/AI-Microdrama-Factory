"""Room blocking mirror behavior."""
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


class MirrorTests(unittest.TestCase):
    def test_a_close_shot_at_a_mirror_turns_to_the_face(self):
        """WWIMF S2P7/P9: Evelin at the right-wall mirror, shot in profile from View-To-Entrance."""
        anchors = {**HALL, 'objects': [*HALL['objects'], {'id': 'wall-mirror', 'label': 'Wall Mirror', 'x': 0.98,
                                                          'y': 0.25, 'width_x': 0.02, 'depth_y': 0.1,
                                                          'facing_degrees_y': 270}]}
        refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': anchors}}
        p = panel(actor('Bride', 'ceremonial-path', gaze='her reflection in the wall-mirror'), scale='ECU',
                  ref='Hall-View-To-Entrance', drama_requirements={'shot_scale': 'ECU'})
        b = panel_blocking(p, None, refs.get)
        self.assertEqual(round(b.poses['Bride'].facing_deg), 90)
        # looking at her face from the mirror's side; mid-room, the center station's background matches the ECU
        self.assertEqual(b.suffix, 'View-Center-To-Left')
