"""Someone outside a room, seen through its window."""
import unittest

from lib.studio.geometry.blocking.blocking_sketch import block_text
from lib.studio.geometry.blocking.in_frame import _shown, _through
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.positions.positions import resolve, spatial_conflicts
from lib.studio.geometry.render3d.shapes import _pierced

ANCHORS = {'room_m': [3.1, 16.75], 'room_height_m': 2.4, 'objects': [
    {'id': 'entrance-bench', 'label': 'Bench', 'x': 0.21, 'y': 0.045, 'z': 0.23, 'width_x': 0.42, 'depth_y': 0.03,
     'facing_degrees_y': 180, 'height_m': 1.1},
    {'id': 'far-bench', 'label': 'Bench', 'x': 0.21, 'y': 0.119, 'z': 0.23, 'width_x': 0.42, 'depth_y': 0.03,
     'facing_degrees_y': 0, 'height_m': 1.1},
    {'id': 'left-window', 'label': 'Left window', 'x': 0.0032, 'y': 0.0821, 'z': 0.5833, 'width_x': 0.0065,
     'depth_y': 0.0716, 'height_m': 0.9}],
    'zones': [{'id': 'aisle-spot', 'x': 0.5565, 'y': 0.0821}]}
REFS = {f'Carriage-{v}': {'name': f'Carriage-{v}', 'type': 'Room', 'anchor_points': ANCHORS}
        for v in ('View-From-Entrance', 'View-To-Entrance')}
INDOOR = {**ANCHORS, 'indoor': True}


def actor(name, position, anchor, relation='at', posture='standing', **extra):
    return {'name': name, 'position': position, 'in_frame': True, **extra,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': 0, 'posture': posture}}


def drunk(position='at [platform-zone], standing 1.0m outside [left-window]', anchor='platform-zone', **extra):
    return actor('Drunk', position, anchor, **{'gaze_target': 'left-window', **extra})


def panel(*actors, scale='MS'):
    return {'panel_index': 4, 'scale': scale, 'location_references': ['Carriage-View-From-Entrance'],
            'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Drunk'}},
            'state': {'actors': list(actors), 'must_show': [a['name'] for a in actors]}}


DIMA = actor('Dima', 'at [entrance-bench]', 'entrance-bench', 'on', 'seated', gaze_target='Drunk')


class WindowOutsiderTests(unittest.TestCase):
    def pose(self, who, anchors=INDOOR):
        return resolve(panel(who), anchors).get('Drunk')

    def test_an_anchor_of_the_place_outside_stands_past_the_glass(self):
        pose = self.pose(drunk())
        self.assertAlmostEqual(pose.x * 3.1, -0.99, places=2)
        self.assertEqual((pose.past.id, round(pose.facing_deg)), ('left-window', 90))
        self.assertEqual(spatial_conflicts(panel(drunk()), INDOOR), [])

    def test_behind_a_wall_window_is_outside(self):
        who = drunk('at [left-window]', 'left-window')
        who['placement']['relation'] = 'behind'
        self.assertLess(self.pose(who).x, 0)

    def test_a_person_at_the_rooms_own_anchor_looking_out_stays_in(self):
        pose = self.pose(drunk('at [aisle-spot], looking outside [left-window]', 'aisle-spot'))
        self.assertIsNone(pose.past)
        self.assertGreater(pose.x, 0)

    def test_a_street_window_has_the_street_on_this_side(self):
        self.assertIsNone(self.pose(drunk(), ANCHORS).past)

    def test_out_of_frame_outside_is_offstage(self):
        self.assertIsNone(self.pose(drunk('behind the moving [left-window]', in_frame=False)))

    def test_the_camera_sees_both_through_the_window(self):
        for scale in ('MS', 'WS'):
            b = panel_blocking(panel(drunk(), DIMA, scale=scale), {}, REFS.get)
            self.assertEqual(_shown((b.camera, None, 0, None), b.poses, ['Drunk', 'Dima'], b.room_m), 2, scale)
            self.assertTrue(_through(b.camera, b.poses['Drunk'], _head(b.poses['Drunk'], b.room_m)))
            self.assertNotIn('Drunk', b.hidden)

    def test_a_close_shot_of_them_is_from_inside(self):
        b = panel_blocking(panel(drunk(), scale='CU'), {}, REFS.get)
        self.assertTrue(0 < b.camera.position[0] < 3.1)
        self.assertNotIn('Drunk', b.hidden)

    def test_the_block_and_the_sketch_open_the_window(self):
        b = panel_blocking(panel(drunk(), DIMA), {}, REFS.get)
        self.assertIn('outside, beyond the glass of [left-window]', block_text(b))
        self.assertEqual(len(sketch_spec(b)['openings']), 1)
        self.assertNotIn('openings', sketch_spec(panel_blocking(panel(DIMA), {}, REFS.get)))

    def test_a_pierced_wall_keeps_its_area_less_the_opening(self):
        pieces = _pierced((-0.03, 5, 1.2), (0.06, 10, 2.4), [((0, 1, 0.9), (0.05, 2, 1.8))])
        self.assertAlmostEqual(sum(s[1] * s[2] for _, s in pieces), 24 - 0.9)
        self.assertEqual(len(_pierced((3.13, 5, 1.2), (0.06, 10, 2.4), [((0, 1, 0.9), (0.05, 2, 1.8))])), 1)
