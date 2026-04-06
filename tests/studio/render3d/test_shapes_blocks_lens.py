"""Shapes blocks lens behavior."""
import unittest
from lib.studio.geometry.render3d.lens_lines import blocks_lens


class CarStrikeTests(unittest.TestCase):
    def test_the_riders_car_is_never_struck_past_the_lens_space(self):
        cab = {'id': 'lost-cab-exterior', 'category': 'vehicle', 'center_m': [10.8, 12.78, 0.75],
               'size_m': [1.8, 4.5, 1.5], 'yaw_degrees': 0.0}
        self.assertFalse(blocks_lens(cab, (9.59, 10.69, 1.4), (10.84, 12.62, 1.1), reach=1.3))
        self.assertTrue(blocks_lens(cab, (10.8, 12.0, 1.0), (10.8, 15.0, 1.0)))  # a lens in its body
