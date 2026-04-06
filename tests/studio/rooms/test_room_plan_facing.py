"""Room plan facing behavior."""
import unittest
from lib.studio.geometry.rooms.plan_issues import validate_plan


class PlanFacingTests(unittest.TestCase):
    def test_a_facing_that_contradicts_its_notes_is_sent_back(self):
        from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
        anchors = {'room_m': [12, 15], 'room_height_m': 8, 'zones': [], 'objects': [
            {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'z': 0.17, 'width_x': 0.25,
             'depth_y': 0.5, 'height_m': 2.7, 'facing_degrees_y': 180,
             'notes': 'Ascends toward the far wall; faces the entrance (front of flight toward the entrance side).'},
            {'id': 'inner-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02,
             'height_m': 3, 'facing_degrees_y': 0}]}
        issues = validate_plan(anchors, build_sketch_spec(anchors, [], {}))
        self.assertTrue(any('grand-staircase has facing_degrees_y=180' in i for i in issues), issues)
        anchors['objects'][0]['facing_degrees_y'] = 0
        issues = validate_plan(anchors, build_sketch_spec(anchors, [], {}))
        self.assertFalse(any('facing_degrees_y' in i for i in issues), issues)
