"""Screen insert detection behavior."""
import unittest
from lib.studio.geometry.blocking import blocking


class ScreenInsertTests(unittest.TestCase):
    def test_an_object_showing_its_base_is_no_screen(self):
        lighter = {'name': 'Cigarette-Lighter', 'position': "in Janet's right hand, base showing .38 bore"}
        self.assertFalse(blocking._shows_content(lighter))
        self.assertTrue(blocking._shows_content({'name': 'Tablet', 'prop_change': 'screen showing 03-12'}))
        self.assertTrue(blocking._shows_content({'name': 'Ekran-Chenya', 'position': 'displaying a map'}))
