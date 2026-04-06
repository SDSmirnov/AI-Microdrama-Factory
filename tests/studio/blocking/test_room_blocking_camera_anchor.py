"""Room blocking camera anchor behavior."""
import unittest
from types import SimpleNamespace
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.annotation import camera_header
from lib.studio.geometry.blocking.panel_checks import repoint_camera


# A lecture hall cut down: the entrance end at y=0, a lectern at the far end, ceiling panels over the middle.
HALL = {'room_m': [8.0, 10.0], 'room_height_m': 4.0, 'objects': [
    {'id': 'lectern', 'x': 0.5, 'y': 0.92, 'z': 0.15, 'width_x': 0.08, 'depth_y': 0.05, 'height_m': 1.1,
     'facing_degrees_y': 0},
    {'id': 'ceiling-led-panels', 'x': 0.5, 'y': 0.5, 'z': 0.99, 'width_x': 1.0, 'depth_y': 1.0, 'height_m': 0.05,
     'facing_degrees_y': -1, 'placement': 'ceiling'}],
    'zones': [{'id': 'seat-zone', 'x': 0.5, 'y': 0.3}, {'id': 'stage-zone', 'x': 0.5, 'y': 0.9},
              {'id': 'aisle-zone', 'x': 0.2, 'y': 0.5}]}


def _blocking(x: float, y: float, z: float = 1.5) -> SimpleNamespace:
    return SimpleNamespace(camera=SimpleNamespace(position=(x, y, z)), room_m=(8.0, 10.0), room_h=4.0, anchors=HALL,
                           turned=None)


class CeilingAnchorTests(unittest.TestCase):
    def test_a_camera_never_stands_at_a_ceiling_anchor(self):
        """S3P1: 'cam@ceiling-led-panels', the grid over the whole hall the nearest anchor to every camera."""
        b = SimpleNamespace(**{**vars(_blocking(4.0, 5.0)), 'scale': 'WS',
                               'camera': Camera((4.0, 5.0, 1.5), (4.0, 9.0, 1.5), 60, 40)})
        self.assertNotIn('ceiling', camera_header({}, b))
        panel_ = {'camera_position': 'near ceiling-led-panels, Martin from behind'}
        repoint_camera(panel_, _blocking(1.6, 5.0))
        self.assertEqual(panel_['camera_position'], 'near aisle-zone, Martin from behind')
