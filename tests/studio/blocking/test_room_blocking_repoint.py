"""Room blocking repoint behavior."""
import unittest
from types import SimpleNamespace
from lib.studio.geometry.blocking.panel_checks import repoint_camera


ANCHORS = {'objects': [{'id': 'exit-door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02},
                       {'id': 'right-wall-steel-column', 'x': 0.97, 'y': 0.5, 'width_x': 0.03, 'depth_y': 0.03},
                       {'id': 'full-length-mirror', 'x': 0.05, 'y': 0.3, 'width_x': 0.02, 'depth_y': 0.1}],
           'zones': [{'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.5}]}


class RepointCameraTests(unittest.TestCase):
    def _b(self, x, y, turned=None):
        return SimpleNamespace(camera=SimpleNamespace(position=(x, y, 1.5)), room_m=(6.0, 8.0), room_h=3.0, anchors=ANCHORS,
                               turned=turned)

    def test_a_far_anchor_is_replaced_by_the_one_by_the_camera(self):
        """S2P7: a left-wall view kept 'near right-wall-steel-column', 5.8 m ahead of the lens."""
        panel = {'camera_position': 'near right-wall-steel-column, eye level'}
        repoint_camera(panel, self._b(0.1, 2.5))
        self.assertEqual(panel['camera_position'], 'near full-length-mirror, eye level')

    def test_a_near_anchor_is_kept_and_a_turned_view_without_one_gets_one(self):
        panel = {'camera_position': 'near exit-door'}
        repoint_camera(panel, self._b(3.0, 0.5))
        self.assertEqual(panel['camera_position'], 'near exit-door')
        panel = {'camera_position': 'low, behind Evelin'}
        repoint_camera(panel, self._b(0.1, 2.5, turned='sees her back'))
        self.assertEqual(panel['camera_position'], 'near full-length-mirror')


    def test_only_the_cameras_own_anchor_is_replaced(self):
        """Every far anchor was replaced, the gaze target too."""
        cases = {
            'at fallen-green-dress-zone, Evelin looking toward right-wall-steel-column':
                'at full-length-mirror, Evelin looking toward right-wall-steel-column',
            'facing right-wall-steel-column from near fallen-green-dress-zone':
                'facing right-wall-steel-column from near full-length-mirror',
            'looking down from fallen-green-dress-zone': 'looking down from full-length-mirror',
            'near full-length-mirror, facing right-wall-steel-column':
                'near full-length-mirror, facing right-wall-steel-column',
            'looking toward right-wall-steel-column': 'looking toward right-wall-steel-column',
        }
        for before, after in cases.items():
            panel = {'camera_position': before}
            repoint_camera(panel, self._b(0.1, 2.5))
            self.assertEqual(panel['camera_position'], after, before)
