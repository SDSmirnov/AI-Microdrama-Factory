"""A panel's background view is the one of its heading whose lens stands nearest the camera: along the room
(From-Entrance, Center-To-Far, By-Far-Wall) and across it (From-Left-Wall, Center-To-Right)
(room_blocking._snap_depth_station)."""
import unittest

from lib.studio.room_blocking import _snap_depth_station

LECTURE = {'room_m': [10, 20], 'room_height_m': 4, 'objects': []}
VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall', 'View-Center-To-Far',
         'View-Center-To-Entrance', 'View-Center-To-Left', 'View-Center-To-Right', 'View-By-Far-Wall',
         'View-By-Entrance')
REFS = {f'Hall-{v}': {'type': 'Room'} for v in VIEWS}


def snap(suffix, camera, subject=None, refs=REFS):
    return _snap_depth_station('Hall', suffix, camera, LECTURE, 4.0, refs.get, subject)


class DepthStationTests(unittest.TestCase):
    """A lecturer at the blackboard on the far wall (y = 19.5 m), filmed from the hall."""

    def test_a_close_shot_takes_the_far_wall_station(self):
        self.assertEqual(snap('View-From-Entrance', (5.0, 17.7, 1.6), (5.0, 19.5)), 'View-By-Far-Wall')

    def test_a_medium_shot_takes_the_centre_station(self):
        self.assertEqual(snap('View-From-Entrance', (5.0, 16.0, 1.6)), 'View-Center-To-Far')

    def test_a_wide_shot_from_the_entrance_keeps_the_entrance_view(self):
        self.assertEqual(snap('View-Center-To-Far', (5.0, 1.0, 1.6)), 'View-From-Entrance')

    def test_a_close_shot_never_takes_a_station_past_its_subject(self):
        self.assertEqual(snap('View-From-Entrance', (5.0, 15.0, 1.6), (5.0, 16.0)), 'View-Center-To-Far')

    def test_across_the_room_the_centre_station_matches_a_close_shot(self):
        """Shekley S2: a man at a phone on the left wall, filmed from the right: Center-To-Left, not the far wall."""
        self.assertEqual(snap('View-From-Right-Wall', (4.0, 10.0, 1.6), (1.0, 10.0)), 'View-Center-To-Left')
        self.assertEqual(snap('View-From-Left-Wall', (2.0, 10.0, 1.6)), 'View-From-Left-Wall')

    def test_a_room_cast_before_the_centre_side_views_keeps_its_wall_view(self):
        old = {k: v for k, v in REFS.items() if not k.endswith(('To-Left', 'To-Right'))}
        self.assertEqual(snap('View-From-Right-Wall', (4.0, 10.0, 1.6), (1.0, 10.0), old), 'View-From-Right-Wall')


if __name__ == '__main__':
    unittest.main()
