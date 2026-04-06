"""Room blocking car header behavior."""
import unittest

from lib.studio.geometry.blocking import annotation


class CarHeaderTests(unittest.TestCase):
    def test_a_car_panel_without_a_seat_camera_loses_the_placeholder_brackets(self):
        """Sevens.07 S2P7: only Janet outside in frame, no seat camera; '[ECU] [100]mm [eye-level] cam@[…]' stayed."""
        panel = {'visual_start': '[ECU] [100]mm [eye-level] cam@[Cab-Rear-Side-Window]\nJanet: lighter', 'state': {}}
        annotation._car_shot(panel, {}, lambda _: None, '16:9')
        self.assertEqual(panel['visual_start'], 'ECU 100mm eye-level cam@Cab-Rear-Side-Window\nJanet: lighter')
