"""Positions seating behavior."""
import math
import unittest
from lib.studio.geometry.positions.positions import resolve
from tests.support import LIVING, on, placement_actor as actor, placement_panel as panel


class SeatTests(unittest.TestCase):
    def test_a_sitter_on_an_ottoman_faces_whom_they_look_at(self):
        """S3: Father on the ottoman, its facing 125°, faced the window instead of Martin on the sofa."""
        poses = resolve(panel(on('Martin', 'oatmeal-sofa'), on('Father', 'sage-ottoman', gaze='Martin'),
                              ref='Living-View-From-Entrance'), LIVING)
        f, m = poses['Father'], poses['Martin']
        bearing = math.degrees(math.atan2((m.x - f.x) * 4.5, -(m.y - f.y) * 5.5)) % 360
        self.assertAlmostEqual(f.facing_deg, bearing, delta=5)

    def test_beside_someone_on_a_sofa_runs_along_its_length(self):
        """S3P8: 'beside Martin' on a sofa along the depth sat in front of him, across the cushion."""
        poses = resolve(panel(on('Martin', 'oatmeal-sofa'),
                              actor('Father', relation='beside', target='Martin', distance=0.45, posture='seated',
                                    gaze='Martin'), ref='Living-View-From-Entrance'), LIVING)
        f, m = poses['Father'], poses['Martin']
        self.assertEqual(f.anchor, 'oatmeal-sofa')
        self.assertLess(abs(f.x - m.x) * 4.5, 0.05)
        self.assertGreater(abs(f.y - m.y) * 5.5, 0.4)
