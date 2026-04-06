"""Positions placement behavior."""
import unittest

from lib.studio.geometry.positions import spots
from lib.studio.geometry.positions.positions import resolve
from tests.support import placement_actor as actor, placement_panel as panel


class SofaSideTests(unittest.TestCase):
    def test_beside_him_at_the_sofa_end_sits_on_the_cushion_beyond_him(self):
        """S7P6: Frelaine at the couch's entrance end, Janet 'on his left' — off its end; _settle pushed her off it."""
        couch = {'id': 'couch', 'x': 0.9182, 'y': 0.5238, 'width_x': 0.1636, 'depth_y': 0.4762,
                 'facing_degrees_y': 270, 'category': 'sofa', 'placement': 'floor'}
        him = spots._Spot(5.05, 1.53, 'couch', (-1.0, 0.0), True)
        her = spots._place({'relation': 'left-of', 'target': 'Him', 'side': -1, 'distance_m': 0.5,
                                'posture': 'seated'}, {'objects': [couch], 'zones': []}, (5.5, 4.2), {'Him': him})
        self.assertEqual(her.anchor, 'couch')
        self.assertAlmostEqual(her.y, 2.03, places=2)


class WalkedFromAZoneTests(unittest.TestCase):
    NAVE = {'room_m': [8, 15], 'objects': [
        {'id': 'front-door', 'label': 'Front door', 'x': 0.5, 'y': 0.0, 'width_x': 0.2, 'depth_y': 0.01, 'height_m': 2.2},
        {'id': 'altar', 'label': 'Altar table', 'x': 0.5, 'y': 0.9, 'width_x': 0.2, 'depth_y': 0.05, 'height_m': 1.0},
        {'id': 'font', 'label': 'Baptismal font', 'x': 0.1, 'y': 0.5, 'width_x': 0.05, 'depth_y': 0.03, 'height_m': 1.0}],
        'zones': [{'id': 'aisle-zone', 'x': 0.5, 'y': 0.07}]}

    def depth(self, position):
        pose = resolve(panel(actor('Raeder', 'aisle-zone', position=position), ref='Nave-View-From-Entrance'), self.NAVE)['Raeder']
        return round(pose.y * 15, 2)

    def test_metres_along_the_aisle_from_the_door_move_him_up_it(self):
        self.assertEqual(self.depth('at [aisle-zone]'), 1.05)
        self.assertEqual(self.depth('at [aisle-zone], 4m toward [altar] from [front-door]'), 4.0)

    def test_metres_along_a_line_the_zone_is_not_on_leave_him_at_the_zone(self):
        self.assertEqual(self.depth('at [aisle-zone], 3m toward [altar] from [font]'), 1.05)
