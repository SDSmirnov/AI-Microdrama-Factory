"""Positions names behavior."""
import unittest
from lib.studio.geometry.positions.people_names import persons_named
from lib.studio.geometry.positions.positions import resolve
from tests.support import placement_actor as actor, placement_panel as panel


PARK = {'room_m': [14, 13], 'objects': [], 'zones': [{'id': 'path', 'x': 0.43, 'y': 0.15}]}


class NameTests(unittest.TestCase):
    def test_a_hyphenated_name_is_not_its_first_word(self):
        self.assertEqual(persons_named('Gang-Boy', ['Gang', 'Gang-Boy']), ['Gang-Boy'])
        self.assertEqual(persons_named('the gang', ['Gang', 'Gang-Boy']), ['Gang'])
        self.assertEqual(persons_named('Martin-Age-6', ['Martin', 'Eva']), ['Martin'])

    def test_one_faces_the_boy_he_looks_at_not_the_gang_behind_him(self):
        """S2P1: Martin between the gang and the boy faced the gang (270°) for a gaze at 'Gang-Boy'."""
        poses = resolve(panel(actor('Gang', relation='left-of', target='Martin', distance=0.5, gaze='Martin'),
                              actor('Martin', 'path', gaze='Gang-Boy'),
                              actor('Gang-Boy', relation='right-of', target='Martin', distance=1.5, gaze='Martin'),
                              ref='Park-View-Primary'), PARK)
        self.assertEqual(poses['Martin'].looks_at, 'Gang-Boy')
        self.assertAlmostEqual(poses['Martin'].facing_deg, 90, delta=5)
