"""Room sketch furniture behavior."""
import unittest
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from tests.support import LIVING


class SketchTests(unittest.TestCase):
    def test_a_sofa_backs_onto_its_wall_and_an_ottoman_has_no_back(self):
        objects = {o['id']: o for o in build_sketch_spec(LIVING, [], {})['objects']}
        sofa = objects['oatmeal-sofa']
        self.assertEqual(sofa['yaw_degrees'], 90.0)  # front toward x=1, the back on the left wall
        self.assertGreater(sofa['size_m'][0], sofa['size_m'][1])  # local: long across the seats
        self.assertTrue(objects['sage-ottoman'].get('backless'))
