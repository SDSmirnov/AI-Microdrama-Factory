"""Room models walkable behavior."""
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.rooms.room_models import classify_object, walkable_floor_m
from tests.support import PORTICO, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


class WalkableTests(unittest.TestCase):
    def test_an_entrance_staircase_is_no_door(self):
        stairs = PORTICO['objects'][0]
        self.assertEqual(classify_object(stairs), 'staircase')
        self.assertAlmostEqual(walkable_floor_m(stairs), 0.3)  # mid-flight
        landing = PORTICO['objects'][1]
        self.assertEqual(classify_object(landing), 'platform')
        self.assertAlmostEqual(walkable_floor_m(landing), 0.6)  # on top of the landing
        self.assertEqual(classify_object({'id': 'landing-door'}), 'door')
        self.assertIsNone(walkable_floor_m({'id': 'bar-stool', 'height_m': 0.75}))
        self.assertEqual(classify_object({'id': 'wheelchair-access-ramp'}), 'platform')
        self.assertEqual(classify_object({'id': 'wheelchair'}), 'wheelchair')

    def test_on_the_staircase_stands_on_it_raised_and_at_it_stands_at_its_foot(self):
        on = resolve(panel(actor('Bride', 'grand-staircase', 'on')), HALL)['Bride']
        self.assertAlmostEqual(on.y * 15, 9.75)
        self.assertAlmostEqual(on.floor_m, 1.35)
        self.assertGreater(on.head_z, 2.9)
        at = resolve(panel(actor('Bride', 'grand-staircase', 'at')), HALL)['Bride']
        self.assertLess(at.y * 15, 6.0)  # the entrance side of the first step
        self.assertEqual(at.floor_m, 0.0)

    def test_a_zone_is_its_own_point(self):
        pose = resolve(panel(actor('Groom', 'entrance-threshold')), HALL)['Groom']
        self.assertAlmostEqual(pose.y * 15, 1.5)


class NamedByAStageTests(unittest.TestCase):
    def test_a_thing_named_by_where_it_stands_is_no_floor(self):
        for id_ in ('centre-stage-microphone', 'centre-stage-spotlight', 'far-edge-church-steps-post'):
            self.assertIsNone(walkable_floor_m({'id': id_, 'label': id_.replace('-', ' '), 'height_m': 1.6,
                                                'category': 'generic'}), id_)
        for id_ in ('raised-stage-platform', 'stone-steps', 'low-stage'):
            self.assertIsNotNone(walkable_floor_m({'id': id_, 'label': id_.replace('-', ' '), 'height_m': 0.6}), id_)

    def test_a_railed_platform_is_stood_on_at_its_deck(self):
        deck = {'type': 'box', 'z': 2.4, 'h': 0.12, 'w': 2.0, 'd': 2.0}
        rail = {'type': 'box', 'z': 2.96, 'h': 0.12, 'w': 0.08, 'd': 1.96}
        platform = {'id': 'tree-house-platform', 'height_m': 3.1, 'custom_shape': {'operations': [deck, rail]}}
        self.assertAlmostEqual(walkable_floor_m(platform), 2.52)
        self.assertAlmostEqual(walkable_floor_m({**platform, 'custom_shape': None}), 3.1)
