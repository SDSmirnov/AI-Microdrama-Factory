"""Blocking aerial behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import is_aerial


class AerialWordsTests(unittest.TestCase):
    def test_an_anchor_id_is_no_aerial_camera(self):
        """C6, S3P1: 'overhead-skylight' made a low-angle WS aerial: no camera, block or sketch."""
        self.assertFalse(is_aerial({'scale': 'WS', 'camera_position': 'low, beneath overhead-skylight'}))
        self.assertTrue(is_aerial({'scale': 'WS', 'camera_position': 'overhead crane over the hall'}))

    def test_a_helicopter_looked_at_is_no_aerial_camera(self):
        for text in ('low behind Jim, looking up toward the helicopter', 'at [earth-banks], the helicopter small in the sky',
                     'behind Jim with the helicopter overhead beyond him', 'Jim hiding from the helicopter, eye level',
                     'near the helicopter on its pad', 'facing the drone'):
            self.assertFalse(is_aerial({'scale': 'WS', 'camera_position': text}), text)

    def test_a_camera_in_the_helicopter_is_aerial(self):
        for text in ('from the studio helicopter, straight down', 'helicopter shot over the woods', 'drone high above the roof',
                     'high above [earth-banks], from the circling helicopter', 'in the helicopter, looking down at Jim',
                     'looking down at Jim, drone shot'):
            self.assertTrue(is_aerial({'scale': 'WS', 'camera_position': text}), text)

    def test_a_low_angle_is_never_aerial(self):
        self.assertFalse(is_aerial({'scale': 'WS', 'camera_position': 'aerial helicopter overhead',
                                    'drama_requirements': {'camera_angle': 'Low-angle'}}))
