"""Room plan bedside behavior."""
import unittest
from lib.studio.geometry.rooms.plan_issues import _bedside_issues
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec


def bedroom(table_x, table_y):
    """3.6 x 4 m: a single bed against the left wall, headboard at the far wall, and a bedside table."""
    anchors = {'room_m': [3.6, 4.0], 'room_height_m': 2.6, 'objects': [
        {'id': 'bed', 'label': 'Single bed', 'x': 0.14, 'y': 0.72, 'z': 0, 'width_x': 0.25, 'depth_y': 0.5,
         'height_m': 0.5, 'facing_degrees_y': 0},
        {'id': 'bedside-table', 'label': 'Bedside table', 'x': table_x, 'y': table_y, 'z': 0, 'width_x': 0.12,
         'depth_y': 0.1, 'height_m': 0.55, 'facing_degrees_y': 0}]}
    return _bedside_issues(anchors, build_sketch_spec(anchors, [], {}))


class BedsideTests(unittest.TestCase):
    def test_a_bedside_table_stands_against_the_head_of_its_bed(self):
        """Learning: the bedside table stood 1.3 m off the bed by the door; the father crossed the room to it."""
        self.assertEqual(bedroom(0.36, 0.9), [])
        self.assertIn('1.', bedroom(0.6, 0.3)[0])
        self.assertIn('beside the foot', bedroom(0.36, 0.52)[0])
