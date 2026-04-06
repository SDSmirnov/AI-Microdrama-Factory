"""Room blocking occlusion behavior."""
import unittest
from types import SimpleNamespace
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.panel_checks import _screened
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import solid_parts
from lib.studio.geometry.blocking.lens_clearance import _free_lens, _hides


ROOM = [6.0, 6.0]


SOFA = {'room_m': ROOM, 'room_height_m': 2.7, 'objects': [
    {'id': 'couch', 'label': 'Sofa', 'placement': 'floor', 'x': 0.5, 'y': 0.5, 'z': 0.0, 'width_x': 1 / 3,
     'depth_y': 0.15, 'height_m': 0.8}], 'zones': []}


class FurnitureHidesTests(unittest.TestCase):
    def test_a_lens_that_sees_its_subject_only_through_the_couch_moves(self):
        pos, head = (3.0, 1.0, 1.0), (3.0, 4.0, 0.35)  # a man lying on the floor behind the couch
        opaque = solid_parts(SOFA, ROOM, glass=False)
        self.assertTrue(_hides(pos, head, opaque))
        moved = _free_lens(pos, head, {}, ROOM, SOFA)
        self.assertNotEqual(moved, pos)
        self.assertFalse(_hides(moved, head, opaque))

    def test_an_aim_that_is_no_subject_keeps_the_lens(self):
        self.assertEqual(_free_lens((3.0, 1.0, 1.0), (3.0, 4.0, 0.35), {}, ROOM, SOFA, sees=False), (3.0, 1.0, 1.0))


class ScreenedTests(unittest.TestCase):
    """Prize-v2 S3P9, S5P6, S6P9: the man a shot is about was behind a bush, an altar, a tombstone, and nothing said so."""

    def behind(self, category, height, posture='standing', width=0.2, depth=0.1):
        thing = {'id': 'thing', 'label': 'thing', 'category': category, 'placement': 'floor', 'x': 0.5, 'y': 0.5,
                 'width_x': width, 'depth_y': depth, 'height_m': height}
        blocking = SimpleNamespace(  # aimed beside him: what is on the aim is struck
            anchors={'room_m': [10, 20], 'room_height_m': 12, 'objects': [thing], 'zones': []}, room_m=(10, 20), hidden=set(),
            poses={'Raeder': Pose(0.5, 0.8, 0, posture, None, 'placement')}, camera=Camera((5, 2, 1.6), (9, 16, 1.2), 90, 60))
        return _screened(blocking, 'Raeder')

    def test_a_tombstone_or_a_bush_hides_him_a_low_table_or_a_tree_does_not(self):
        self.assertEqual(self.behind('generic', 2.2), ['thing'])
        self.assertEqual(self.behind('hedge', 2.2, width=0.25, depth=0.2), ['thing'])
        self.assertEqual(self.behind('table', 0.8), [])
        self.assertEqual(self.behind('tree', 8), [])
        self.assertEqual(self.behind('table', 1.0, 'lying'), ['thing'])
