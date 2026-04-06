"""Shapes lens clear behavior."""
import unittest
from lib.studio.geometry.render3d.lens_lines import LENS_CLEAR_M, blocks_lens


class LensClearTests(unittest.TestCase):
    MONITOR = {'id': 'monitor', 'category': 'monitor', 'center_m': [3.2, 2.5, 0.97], 'size_m': [0.24, 0.55, 0.45],
               'yaw_degrees': 0.0}

    def test_furniture_on_the_line_up_to_the_people_is_struck(self):
        """S10P2: the therapist's monitor, 0.7 m from a right-wall camera, stood in the middle of the two-shot."""
        lens = ((3.9, 2.5, 1.2), (1.92, 2.5, 0.9))
        self.assertFalse(blocks_lens(self.MONITOR, *lens))
        self.assertTrue(blocks_lens(self.MONITOR, *lens, reach=1.2))

    def test_a_doorway_framing_the_shot_stays(self):
        door = {**self.MONITOR, 'id': 'door', 'category': 'door'}
        self.assertFalse(blocks_lens(door, (3.9, 2.5, 1.2), (1.92, 2.5, 0.9), reach=1.2))
        self.assertEqual(LENS_CLEAR_M, 0.5)

    def test_a_platform_under_the_people_framed_stays(self):
        deck = {'id': 'deck', 'category': 'platform', 'center_m': [15.0, 12.0, 1.2], 'size_m': [3.0, 3.2, 2.4],
                'yaw_degrees': 0.0, 'custom_shape': {'dims_m': [3.0, 3.2, 2.4], 'operations': [
                    {'type': 'box', 'x': 0, 'y': 0, 'z': 2.2, 'h': 0.12, 'w': 3.0, 'd': 3.2},
                    {'type': 'box', 'x': -1.42, 'y': -1.52, 'z': 0, 'h': 2.2, 'w': 0.12, 'd': 0.12}]}}
        lens = (13.85, 9.06, 2.11), (13.85, 12.0, 2.55)
        self.assertFalse(blocks_lens(deck, *lens, reach=2.03))  # Prize-v2 S4P3: the children hung in mid-air
        self.assertTrue(blocks_lens({**deck, 'category': 'generic'}, *lens, reach=2.03))
        behind_the_deck_edge = (15.0, 9.0, 2.0), (15.0, 12.0, 2.38)  # aimed at who stands on it, inside its bounds
        self.assertFalse(blocks_lens(deck, *behind_the_deck_edge))
        self.assertTrue(blocks_lens({**deck, 'category': 'generic'}, *behind_the_deck_edge))
        self.assertTrue(blocks_lens(deck, (15.0, 12.0, 2.25), (15.0, 20.0, 2.25)))  # a lens in the deck
