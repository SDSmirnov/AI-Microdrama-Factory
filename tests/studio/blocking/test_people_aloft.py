"""People and cameras off the ground with no floor there: a window up a facade, a sill, the air, the water."""
import unittest

from lib.studio.geometry.blocking.blocking_sketch import block_text
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.screenwriter.enforce import _apply_placements

YARD = {'room_m': [6, 8], 'room_height_m': 9, 'zones': [{'id': 'yard-floor', 'x': 0.5, 'y': 0.35}], 'objects': [
    {'id': 'bathroom-window', 'label': 'Window', 'category': 'window', 'x': 0.5, 'y': 0.96, 'z': 0.667,
     'width_x': 0.15, 'depth_y': 0.02, 'height_m': 0.9},
    {'id': 'fire-escape', 'label': 'Fire escape', 'category': 'platform', 'x': 0.2, 'y': 0.9, 'z': 0.22,
     'width_x': 0.3, 'depth_y': 0.15, 'height_m': 4.0}]}
REFS = {f'Yard-{v}': {'name': f'Yard-{v}', 'type': 'Outdoor', 'anchor_points': YARD}
        for v in ('View-Primary', 'View-Opposite')}
SILL_M = 0.667 * 9 - 0.45


def actor(name, anchor, pose='', relation='at', posture='standing', height=0):
    return {'name': name, 'in_frame': True, 'position': f'{relation} [{anchor}]', 'pose': pose,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': 0, 'height_m': height,
                          'posture': posture}}


def blocking(*actors, scale='WS', angle='Eye-level', camera=''):
    refs = REFS | {a['name']: {'name': a['name'], 'type': 'Character'} for a in actors}
    return panel_blocking({'panel_index': 1, 'scale': scale, 'location_references': ['Yard-View-Primary'],
                           'camera_position': camera, 'state': {'actors': list(actors)},
                           'drama_requirements': {'shot_scale': scale, 'camera_angle': angle,
                                                  'focus_priority': {'primary_target': actors[0]['name']}}},
                          None, refs.get, '16:9')


class PeopleAloftTests(unittest.TestCase):
    def test_someone_at_an_upper_window_leans_out_of_it(self):
        b = blocking(actor('Killer', 'bathroom-window', 'leaning out'), actor('Jim', 'yard-floor'))
        killer = b.poses['Killer']
        self.assertAlmostEqual(killer.floor_m, SILL_M - 1.0, places=1)
        self.assertEqual(round(killer.facing_deg) % 360, 0)  # into the yard
        self.assertIn('in the open window [bathroom-window]', block_text(b))

    def test_hanging_from_the_sill_the_feet_are_an_arm_and_a_body_below_it(self):
        b = blocking(actor('Jim', 'bathroom-window', 'hanging by his fingertips'))
        self.assertAlmostEqual(b.poses['Jim'].floor_m, SILL_M - 2.1, places=1)
        self.assertEqual(round(b.poses['Jim'].facing_deg) % 360, 180)  # to the wall
        self.assertIn('hanging by both hands from the sill', block_text(b))

    def test_under_the_window_is_on_the_ground(self):
        self.assertEqual(blocking(actor('Jim', 'bathroom-window', relation='in-front-of')).poses['Jim'].floor_m, 0)

    def test_a_stated_height_lifts_only_someone_with_nothing_underfoot(self):
        self.assertEqual(blocking(actor('Jim', 'yard-floor', 'thrown', height=1.6)).poses['Jim'].floor_m, 1.6)
        self.assertAlmostEqual(blocking(actor('Jim', 'fire-escape', relation='on', height=9)).poses['Jim'].floor_m,
                               4.0, delta=0.1)

    def test_two_swimmers_are_shot_from_their_own_height(self):
        b = blocking(actor('Jim', 'yard-floor', 'swimming up', posture='lying', height=15),
                     actor('Diver', 'yard-floor', 'floating', height=15), scale='MS')
        self.assertTrue(b.poses['Jim'].prone)
        self.assertGreater(b.camera.position[2], 14)  # not under the 9 m top of the place's landmarks

    def test_a_camera_at_the_window_looks_down_from_it(self):
        b = blocking(actor('Jim', 'yard-floor'), angle='High-angle', camera='at [bathroom-window], looking down at Jim')
        self.assertAlmostEqual(b.camera.position[2], SILL_M + 0.5, places=1)

    def test_pass_1b_height_reaches_the_actor(self):
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Jim'}]}}]}
        _apply_placements(p1a, {'panels': [{'panel_index': 1, 'placements': [
            {'character': 'Jim', 'anchor': 'yard-floor', 'height_m': 1.6}]}]}, {})
        self.assertEqual(p1a['panels'][0]['state']['actors'][0]['placement']['height_m'], 1.6)
