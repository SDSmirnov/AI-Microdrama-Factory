"""Room blocking feet insert behavior."""
import unittest
from lib.studio.geometry.blocking.prompt_block import blocking_block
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


class FeetInsertTests(unittest.TestCase):
    """S2 P2: an ECU of the Bride's stiletto was framed on her face."""

    def shot(self, secondary):
        p = panel(actor('Bride', 'ceremonial-path'), ref='Hall-View-From-Entrance', scale='ECU',
                  drama_requirements={'shot_scale': 'ECU', 'focus_priority': {
                      'primary_target': 'Bride', 'secondary_target': secondary}})
        return panel_blocking(p, None, HALL_REFS.get)

    def test_a_close_shot_on_her_heel_frames_the_feet_from_above(self):
        b = self.shot('one gold confetti flake beside her heel')
        self.assertAlmostEqual(b.camera.target[2], 0.1)
        self.assertGreater(b.camera.position[2], b.camera.target[2])
        block = blocking_block(b)
        self.assertIn('extreme close-up of the feet', block)
        self.assertIn('only the feet and shoes', block)

    def test_a_close_shot_on_her_face_stays_on_the_face(self):
        b = self.shot('the chandelier above')
        self.assertGreater(b.camera.target[2], 1.4)
        self.assertIn('eyes, nose and mouth', blocking_block(b))
