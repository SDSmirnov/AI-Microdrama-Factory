"""Room blocking table behavior."""
import unittest


ROOM = 'Meeting'


TABLE_ANCHORS = {'room_m': [4.5, 6.0], 'zones': [], 'objects': [  # Len-Film-Meeting-Room
    {'id': 'conference-table', 'label': 'Conference Table', 'x': 0.5, 'y': 0.5, 'z': 0.133, 'width_x': 0.267,
     'depth_y': 0.467, 'facing_degrees_y': -1, 'height_m': 0.8},
    {'id': 'ceo-chair', 'label': 'CEO Chair', 'x': 0.5, 'y': 0.792, 'z': 0.192, 'width_x': 0.144, 'depth_y': 0.108,
     'facing_degrees_y': 0, 'height_m': 1.15},
    {'id': 'manager-chair', 'label': 'Manager Chair', 'x': 0.711, 'y': 0.5, 'z': 0.167, 'width_x': 0.144,
     'depth_y': 0.108, 'facing_degrees_y': 270, 'height_m': 1.0},
    {'id': 'chief-accountant-chair', 'label': 'Chief Accountant Chair', 'x': 0.289, 'y': 0.5, 'z': 0.167,
     'width_x': 0.144, 'depth_y': 0.108, 'facing_degrees_y': 90, 'height_m': 1.0}]}


TABLE_REFS = {f'{ROOM}-View-From-Entrance': {'name': f'{ROOM}-View-From-Entrance', 'type': 'Room',
                                             'anchor_points': TABLE_ANCHORS},
              f'{ROOM}-View-From-Left-Wall': {'name': f'{ROOM}-View-From-Left-Wall', 'type': 'Room'}}


def _seated(name: str, chair: str, gaze: str) -> dict:
    return {'name': name, 'in_frame': True, 'visual_ref': name, 'position': f'seated in [{chair}]', 'gaze_target': gaze,
            'placement': {'anchor': chair, 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}}


class TableLineTests(unittest.TestCase):
    def test_corner_seating_is_spelled_out(self):
        """S1P5: the sketch sat General-Director at the table's head, Manager on its long side; the render put them
        face to face across the width, General-Director in Chief-Accountant's place."""
        from lib.studio.geometry.blocking.prompt_block import blocking_block
        from lib.studio.geometry.blocking.room_blocking import panel_blocking
        p = {'panel_index': 5, 'scale': 'MS', 'location_references': [f'{ROOM}-View-From-Left-Wall'],
             'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Manager'}},
             'state': {'actors': [_seated('General-Director', 'ceo-chair', 'Manager'),
                                  _seated('Manager', 'manager-chair', 'General-Director')]}}
        block = blocking_block(panel_blocking(p, None, TABLE_REFS.get))
        self.assertIn("Table: [conference-table] runs across the frame, frame-left to frame-right; General-Director at "
                      "its frame-left end, Manager at its far long side — at right angles across a corner, not facing "
                      "each other across it.", block)

    def test_across_the_width_from_the_entrance(self):
        from lib.studio.geometry.blocking.room_blocking import panel_blocking
        from lib.studio.geometry.blocking.people_lines import table_line
        p = {'panel_index': 1, 'scale': 'WS', 'location_references': [f'{ROOM}-View-From-Entrance'],
             'state': {'actors': [_seated('Chief-Accountant', 'chief-accountant-chair', 'Manager'),
                                  _seated('Manager', 'manager-chair', 'Chief-Accountant')]}}
        line = table_line(panel_blocking(p, None, TABLE_REFS.get))
        self.assertIn('runs away from the lens, into depth', line)
        self.assertIn('facing each other across its width', line)
