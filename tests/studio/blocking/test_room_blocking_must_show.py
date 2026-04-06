"""Room blocking must show behavior."""
import unittest
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# A lecture hall cut down: the entrance end at y=0, a lectern at the far end, ceiling panels over the middle.
HALL = {'room_m': [8.0, 10.0], 'room_height_m': 4.0, 'objects': [
    {'id': 'lectern', 'x': 0.5, 'y': 0.92, 'z': 0.15, 'width_x': 0.08, 'depth_y': 0.05, 'height_m': 1.1,
     'facing_degrees_y': 0},
    {'id': 'ceiling-led-panels', 'x': 0.5, 'y': 0.5, 'z': 0.99, 'width_x': 1.0, 'depth_y': 1.0, 'height_m': 0.05,
     'facing_degrees_y': -1, 'placement': 'ceiling'}],
    'zones': [{'id': 'seat-zone', 'x': 0.5, 'y': 0.3}, {'id': 'stage-zone', 'x': 0.5, 'y': 0.9},
              {'id': 'aisle-zone', 'x': 0.2, 'y': 0.5}]}


HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


class MustShowViewTests(unittest.TestCase):
    def test_a_wide_shot_turns_to_hold_the_person_it_must_show(self):
        """S3P1: the lecturer, must_show, behind a View-Center-To-Entrance camera that saw only Martin's back."""
        p = panel(actor('Martin', 'seat-zone', gaze='[lectern]', posture='seated'),
                  actor('Lecturer', 'stage-zone', gaze='Martin'), ref='Hall-View-Center-To-Entrance', scale='WS',
                  drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Martin'}})
        p['state']['must_show'] = ['Lecturer']
        b = panel_blocking(p, None, HALL_REFS.get, '16:9')
        self.assertIn('Lecturer', b.framed)
