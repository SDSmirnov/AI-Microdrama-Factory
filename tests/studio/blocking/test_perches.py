"""Who is on a hill, a boulder or a ladder is up there; who is at or behind one is on the ground."""
import unittest

from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.rooms.room_models import is_mound, is_perch
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from tests.support import placement_actor as actor, placement_panel as panel

HILL = {'id': 'big-hill', 'x': 0.5, 'y': 0.8, 'width_x': 0.5, 'depth_y': 0.3, 'height_m': 6, 'placement': 'floor',
        'custom_shape': {'shape': 'grassy hill', 'dims_m': [20, 12, 6], 'operations': [
            {'type': 'prism', 'x': 0, 'y': 0, 'z': 0, 'w': 20, 'd': 12, 'h': 6, 'w_top': 6, 'd_top': 4}]}}
CANYON = {'room_m': [40, 40], 'room_height_m': 12, 'station': [0.5, 0.1], 'zones': [{'id': 'canyon-floor-zone', 'x': 0.5, 'y': 0.3}],
          'objects': [HILL, {'id': 'boulders', 'x': 0.2, 'y': 0.4, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 2, 'placement': 'floor'},
                      {'id': 'cliff-ledge', 'x': 0.85, 'y': 0.4, 'z': 0.5, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 0.5}]}
BARN = {'room_m': [8, 10], 'room_height_m': 4, 'zones': [], 'objects': [
    {'id': 'loft-ladder', 'x': 0.5, 'y': 0.95, 'width_x': 0.06, 'depth_y': 0.02, 'height_m': 3.6, 'facing_degrees_y': 0}]}


def floors(anchors, *actors):
    return {n: round(p.floor_m, 2) for n, p in resolve(panel(*actors), anchors).items()}


class PerchTests(unittest.TestCase):
    def test_on_a_boulder_is_on_top_at_or_behind_it_on_the_ground(self):
        self.assertEqual(floors(CANYON, actor('Ned', 'boulders', 'on')), {'Ned': 2.0})
        self.assertEqual(floors(CANYON, actor('Ned', 'boulders', 'on', posture='seated')), {'Ned': 1.55})
        for relation in ('at', 'behind', 'beside'):
            self.assertEqual(floors(CANYON, actor('Ned', 'boulders', relation)), {'Ned': 0.0}, relation)

    def test_beside_someone_on_a_boulder_is_on_it_too_while_it_reaches(self):
        for distance, up in ((1.0, 2.0), (8.0, 0.0)):
            got = floors(CANYON, actor('Ned', 'boulders', 'on'), actor('Munny', target='Ned', relation='right-of', distance=distance))
            self.assertEqual(got, {'Ned': 2.0, 'Munny': up})

    def test_a_sitter_beside_a_stander_on_a_rock_sits_on_it(self):
        self.assertEqual(floors(CANYON, actor('Ned', 'boulders', 'on'),
                                actor('Munny', target='Ned', relation='right-of', distance=1.0, posture='seated')),
                         {'Ned': 2.0, 'Munny': 1.55})

    def test_a_ledge_held_up_by_its_z_is_stood_on_at_that_height(self):
        self.assertEqual(floors(CANYON, actor('Kid', 'cliff-ledge', 'on')), {'Kid': 6.25})

    def test_the_feet_are_on_the_top_the_sketch_draws(self):
        for extra in ({}, {'z': 0.0}, {'z': 1 / 12}, {'placement': 'floor'}):
            rock = {'id': 'boulder', 'x': 0.2, 'y': 0.4, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 2, **extra}
            place = {**CANYON, 'objects': [rock]}
            [drawn] = build_sketch_spec(place, [], {})['objects']
            self.assertEqual(floors(place, actor('Ned', 'boulder', 'on')),
                             {'Ned': round(drawn['center_m'][2] + drawn['size_m'][2] / 2, 2)}, extra)

    def test_on_a_rock_below_a_raised_station_is_over_the_lower_ground(self):
        rock = {'id': 'boulder', 'x': 0.2, 'y': 0.6, 'width_x': 0.1, 'depth_y': 0.1, 'height_m': 2, 'placement': 'floor', 'level': 'ground'}
        self.assertEqual(floors({**CANYON, 'objects': [rock], 'station_level_m': 10.0}, actor('Ned', 'boulder', 'on')), {'Ned': -8.0})

    def test_a_hill_named_itself_is_climbed(self):
        for relation, up in (('on', 6.0), ('at', 0.0), ('behind', 0.0)):  # 'at the foot of the hill'
            self.assertEqual(floors(CANYON, actor('Munny', 'big-hill', relation)), {'Munny': up}, relation)

    def test_a_house_on_a_hill_and_a_rocking_chair_are_neither(self):
        self.assertFalse(is_mound({'id': 'farm', 'custom_shape': {'shape': 'log cabin on a low hill'}}))
        self.assertFalse(is_perch({'id': 'rocking-chair'}))

    def test_the_block_says_who_is_up(self):
        place = {'name': 'Canyon-View-Primary', 'type': 'Outdoor', 'anchor_points': CANYON}
        shot = panel(actor('Ned', 'boulders', 'on', gaze='Davey'), actor('Davey', 'canyon-floor-zone', gaze='Ned'),
                     ref='Canyon-View-Primary', scale='WS')
        text = block_text(panel_blocking(shot, {'location': 'Canyon-View-Primary'}, {'Canyon-View-Primary': place}.get, '16:9'))
        self.assertIn('up on top of [boulders], 2.0 m above the ground', text)


class LadderTests(unittest.TestCase):
    def test_a_climber_is_as_high_as_climbed_and_faces_the_rungs(self):
        for distance, up in ((0, 1.8), (3.0, 3.0), (9.0, 3.6)):
            self.assertEqual(floors(BARN, actor('Sue', 'loft-ladder', 'on', distance=distance)), {'Sue': up})
        self.assertAlmostEqual(resolve(panel(actor('Sue', 'loft-ladder', 'on')), BARN)['Sue'].facing_deg, 180)

    def test_at_its_foot_is_on_the_floor(self):
        self.assertEqual(floors(BARN, actor('Sue', 'loft-ladder')), {'Sue': 0.0})

    def test_the_block_says_they_are_on_the_rungs(self):
        place = {'name': 'Barn-View-From-Entrance', 'type': 'Room', 'anchor_points': BARN}
        shot = panel(actor('Sue', 'loft-ladder', 'on'), ref='Barn-View-From-Entrance', scale='WS')
        text = block_text(panel_blocking(shot, {'location': 'Barn-View-From-Entrance'}, {'Barn-View-From-Entrance': place}.get, '16:9'))
        self.assertIn('on the rungs of [loft-ladder], feet 1.8 m up', text)
