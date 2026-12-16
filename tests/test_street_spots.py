"""Street spots, from the Shekley Seventh S1P1 sketch: 'on [right-sidewalk]' stood Stenton beside the sidewalk, on the
roadway; Janet 'seated at [janets-table] on [cafe-platform], facing [roadway]' sat 0.5 m beside the table on its
roadway side, off the platform; a lens lifted to 4.7 m over a lamppost between it and the head."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.positions import resolve
from lib.studio.room_blocking import Camera, _over_solids

# A street 20 × 40 m: the roadway x 5–15 m, the right sidewalk x 15–16.2 m, the cafe platform beyond it.
STREET = {'room_m': [20, 40], 'objects': [
    {'id': 'roadway', 'label': 'Roadway', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 0.5, 'depth_y': 1.0,
     'height_m': 0.05, 'placement': 'floor'},
    {'id': 'right-sidewalk', 'label': 'Right Sidewalk', 'category': 'sidewalk', 'x': 0.78, 'y': 0.5,
     'width_x': 0.06, 'depth_y': 1.0, 'height_m': 0.1, 'placement': 'floor'},
    {'id': 'cafe-platform', 'label': 'Cafe Platform', 'category': 'platform', 'x': 0.9, 'y': 0.4,
     'width_x': 0.2, 'depth_y': 0.3, 'height_m': 0.2, 'placement': 'floor'},
    {'id': 'janets-table', 'label': 'Cafe Table', 'category': 'table', 'x': 0.84, 'y': 0.38,
     'width_x': 0.04, 'depth_y': 0.02, 'height_m': 0.75, 'placement': 'floor'},
    {'id': 'right-lamppost', 'label': 'Lamppost', 'category': 'lamppost', 'x': 0.8, 'y': 0.32,
     'width_x': 0.02, 'depth_y': 0.02, 'height_m': 4.5, 'placement': 'floor'}], 'zones': []}


def actor(name, anchor, position, relation='at', posture='standing', distance=0):
    return {'name': name, 'visual_ref': name, 'in_frame': True, 'vehicle_position': 'none', 'position': position,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': distance,
                          'posture': posture}}


def spot(a):
    return resolve({'state': {'actors': [a]}}, STREET)[a['name']].metres(STREET['room_m'])


class StreetSpotTests(unittest.TestCase):
    def test_at_a_sidewalk_stands_on_it(self):
        x, _ = spot(actor('Stenton', 'right-sidewalk', 'on [right-sidewalk]'))
        self.assertTrue(15.0 <= x <= 16.2, x)

    def test_metres_toward_an_anchor_from_another_walk_along_the_surface(self):
        x, y = spot(actor('Stenton', 'right-sidewalk',
                          'on [right-sidewalk], 1m toward [janets-table] from [right-lamppost]'))
        self.assertTrue(15.0 <= x <= 16.2, x)
        self.assertAlmostEqual(math.dist((x, y), (16.0, 12.8)), 1.0, delta=0.35)  # the lamppost's point
        self.assertGreater(y, 12.8)  # toward the table

    def test_seated_at_a_table_facing_an_anchor_has_the_table_before_them(self):
        a = actor('Janet', 'janets-table', 'seated at [janets-table] on [cafe-platform], facing [roadway]',
                  relation='beside', posture='seated', distance=0.5)
        x, _ = spot(a)
        self.assertGreater(x, 17.2)  # the far side from the roadway, on the platform

    def test_beside_a_table_unsaid_facing_keeps_the_open_side(self):
        x, _ = spot(actor('Janet', 'janets-table', 'seated at [janets-table]', relation='beside', posture='seated',
                          distance=0.5))
        self.assertLess(x, 16.4)  # toward the street's middle, as before


class OverTallSolidTests(unittest.TestCase):
    LAMPPOST = ('right-lamppost', 1.5, 0.0, 0.2, 0.2, 4.5)  # (id, x, y, half x, half y, top)

    def test_a_lamppost_is_cut_not_climbed(self):
        shot = (Camera((0.0, 0.0, 1.55), (4.0, 0.0, 1.7), 40, 60), None, 0.0, None)
        camera, _, cut, _ = _over_solids(shot, (4.0, 0.0, 1.7), [self.LAMPPOST])
        self.assertEqual(camera.position[2], 1.55)
        self.assertGreater(cut, 1.7)


if __name__ == '__main__':
    unittest.main()
