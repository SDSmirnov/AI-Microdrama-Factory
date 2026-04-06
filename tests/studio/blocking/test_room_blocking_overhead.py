"""Room blocking overhead behavior."""
import unittest
from lib.studio.geometry.blocking.background_lines import background_line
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


class OverheadTests(unittest.TestCase):
    """Run 2 S2 P5: a chandelier 5.5 m up, above the frame, rendered just over the actors' heads like a crown."""

    def blocking(self, scale):
        chandelier = {'id': 'chandelier', 'label': 'Chandelier', 'x': 0.5, 'y': 0.5, 'z': 0.844,
                      'width_x': 0.1, 'depth_y': 0.067, 'height_m': 2.5}
        cladding = {'id': 'wall-wood-panels', 'label': 'Wall Wood Panels', 'x': 0.5, 'y': 0.5, 'z': 0.5,
                    'width_x': 1.0, 'depth_y': 1.0}
        refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': {
            **HALL, 'objects': [*HALL['objects'], chandelier, cladding]}}}
        p = panel(actor('Bride', 'hall-centre'), scale=scale, ref='Hall-View-From-Right-Wall')
        return panel_blocking(p, None, refs.get)

    def test_a_chandelier_above_the_frame_is_not_drawn(self):
        from lib.studio.geometry.blocking.background_lines import overhead_line
        line = overhead_line(self.blocking('CU'))
        self.assertIn('ceiling 8 m high', line)
        self.assertIn('outside this frame, do not draw: [chandelier]', line)
        self.assertNotIn('wall-wood-panels', line)

    def test_the_background_wall_has_its_distance(self):
        self.assertRegex(background_line(self.blocking('CU')), r'the image-left wall, \d+ m behind the subject')
