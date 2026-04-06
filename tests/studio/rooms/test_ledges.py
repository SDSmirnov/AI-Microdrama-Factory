"""A canyon: its walls as tall as its vocabulary says, one rock face each, and riflemen up on their ledge, not under it."""
import unittest

from lib.studio.casting.bible_casting import Slot, _slot_text
from lib.studio.geometry.rooms.plan_wording import heights_described
from lib.studio.geometry.rooms.raised_stations import ledge_issues
from lib.studio.geometry.rooms.room_sketch import _view_meta
from lib.studio.geometry.rooms.street_rules import STATION_LEVEL, landmark_issues
from lib.studio.geometry.views.view_geometry import view_camera

BOULDERS = {'id': 'ledge-boulders', 'x': 0.5, 'y': 0.6, 'z': 0.6, 'width_x': 0.4, 'depth_y': 0.2, 'height_m': 3.0,
            'category': 'generic'}
CANYON = {'room_m': [50, 60], 'room_height_m': 35, 'station': [0.5, 0.25], 'objects': [BOULDERS],
          'zones': [{'id': 'ledge-boulders-zone', 'x': 0.5, 'y': 0.6}]}


class LedgeTests(unittest.TestCase):
    def test_a_zone_up_on_rocks_wants_the_station_up_there(self):
        self.assertIn('station_level_m 20', ledge_issues(CANYON)[0])
        self.assertEqual(ledge_issues({**CANYON, 'station_level_m': 20}), [])

    def test_rocks_on_the_ground_and_an_awning_overhead_do_not(self):
        for thing in ({**BOULDERS, 'z': 0.0}, {**BOULDERS, 'id': 'cafe-awning', 'height_m': 0.3}):
            self.assertEqual(ledge_issues({**CANYON, 'objects': [thing]}), [], thing['id'])

    def test_casting_puts_the_station_where_the_action_is(self):
        slot = Slot('b', '', 'View-Primary', 'Boulders-View-Primary', 'wide')
        self.assertIn(STATION_LEVEL, _slot_text({'type': 'Outdoor'}, slot))


class CanyonWallTests(unittest.TestCase):
    WALL = {'id': 'left-canyon-wall', 'x': 0.02, 'y': 0.5, 'width_x': 0.04, 'depth_y': 1.0, 'height_m': 25.0, 'category': 'panel'}

    def test_the_vocabulary_s_height_field_is_taken(self):
        got = heights_described({'objects': [{'id': 'wall'}, {'id': 'rock', 'height_m': 1.0}]},
                                [{'id': 'wall', 'height_m': 25}, {'id': 'rock', 'height_m': 3}])
        self.assertEqual([o['height_m'] for o in got['objects']], [25.0, 1.0])

    def test_a_rock_face_is_no_row_of_buildings(self):
        self.assertEqual(landmark_issues({'room_m': [40, 100], 'objects': [self.WALL], 'zones': []}), [])
        for built in ('left-brick-wall', 'left-rock-club-wall', 'left-cliff-hotel-facade'):
            self.assertTrue(landmark_issues({'room_m': [40, 100], 'objects': [{**self.WALL, 'id': built}], 'zones': []}), built)

    def test_a_wall_whose_middle_is_out_of_the_frame_is_in_it(self):
        view = {'name': 'v', 'position_m': [0, 0, 1.6], 'forward': [0, 1], 'hfov_degrees': 65, 'width_px': 1600, 'height_px': 900}
        wall = {'id': 'wall', 'center_m': [0, 12, 12.5], 'size_m': [40, 2, 25], 'yaw_degrees': 0}
        aloft = {'id': 'sign', 'center_m': [0, 12, 20], 'size_m': [1, 1, 1], 'yaw_degrees': 0}
        beside = {'id': 'long', 'center_m': [12, 0, 12.5], 'size_m': [2, 100, 25], 'yaw_degrees': 0}
        behind = {**wall, 'id': 'behind', 'center_m': [0, -12, 12.5]}
        meta = _view_meta({'views': [view], 'objects': [wall, aloft, beside, behind]})['v']
        self.assertEqual({i: m['visible'] for i, m in meta.items()}, {'wall': True, 'sign': False, 'long': True, 'behind': False})

    def test_a_long_wall_up_close_is_in_the_frame_and_bare_ground_is_not(self):
        wall = {'id': 'wall', 'center_m': [6, 5, 12], 'size_m': [1, 100, 24], 'yaw_degrees': 0}
        ground = {'id': 'ground', 'center_m': [-30, 0, 0.02], 'size_m': [100, 40, 0.05], 'yaw_degrees': 0}
        for y in range(0, 14):
            view = {'name': 'v', 'position_m': [0, y, 1.6], 'forward': [1, 0], 'hfov_degrees': 65, 'width_px': 1600, 'height_px': 900}
            meta = _view_meta({'views': [view], 'objects': [wall, ground]})['v']
            self.assertEqual((meta['wall']['visible'], meta['ground']['visible']), (True, False), y)

    def test_a_wide_camera_leaves_a_long_wall_by_its_face_not_its_far_end(self):
        walls = [{'id': f'{side}-wall', 'category': 'panel', 'x': x, 'y': 0.5, 'width_x': 0.1, 'depth_y': 1.0, 'height_m': 25.0}
                 for side, x in (('left', 0.05), ('right', 0.95))]
        for view, across, along in (('View-Primary-Ortho-Wide', 4.5, 15), ('View-Primary-Opposite-Ortho-Wide', 35.5, 85)):
            x, y, *_ = view_camera(view, {'room_m': [40, 100], 'objects': walls})
            self.assertAlmostEqual(x * 40, across, places=1)
            self.assertLess(abs(y * 100 - along), 3)

    def test_the_slope_below_a_ledge_is_no_landmark_of_a_spot_on_it(self):
        rock, slope = ({'id': i, 'x': 0.5, 'y': y, 'width_x': 0.1, 'depth_y': 0.05, 'height_m': 3.0, 'level': level}
                       for i, y, level in (('tall-rock', 0.2, 'station'), ('scree-slope', 0.3, 'ground')))
        zone = {'id': 'zone-tall-rock', 'x': 0.5, 'y': 0.25, 'level': 'station'}
        self.assertEqual(landmark_issues({'room_m': [40, 60], 'objects': [rock, slope], 'zones': [zone]}), [])
