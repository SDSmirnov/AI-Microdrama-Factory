"""Room blocking mannequin behavior."""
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


class MannequinColourTests(unittest.TestCase):
    def test_a_colour_keeps_when_someone_leaves_the_scene(self):
        """WWIMF S2: the Man's mannequin turned from blue to red once the Bride left."""
        both = panel(actor('Man', 'hall-centre'), actor('Bride', 'ceremonial-path'))
        alone = {**panel(actor('Man', 'hall-centre')), 'panel_index': 2}
        scene = {'panels': [both, alone]}
        colours = [panel_blocking(p, scene, HALL_REFS.get).colors()['Man'] for p in (both, alone)]
        self.assertEqual(colours[0], colours[1])
