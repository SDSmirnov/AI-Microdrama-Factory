"""Enforce placements behavior."""
import unittest
from lib.studio.screenwriter import enforce


class RiderPlacementTests(unittest.TestCase):
    def test_a_riders_seat_is_their_place(self):
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [
            {'name': 'Stanton', 'vehicle_position': 'rear-right'}, {'name': 'Janet', 'vehicle_position': 'outside'}]}}]}
        p1b = {'panels': [{'panel_index': 1, 'placements': [
            {'character': 'Stanton', 'anchor': 'zone-curb-table', 'relation': 'at'},
            {'character': 'Janet', 'anchor': 'f-janets-table', 'relation': 'at'}]}]}
        enforce._apply_placements(p1a, p1b, {})
        actors = {a['name']: a for a in p1a['panels'][0]['state']['actors']}
        self.assertNotIn('placement', actors['Stanton'])
        self.assertEqual(actors['Janet']['placement']['anchor'], 'f-janets-table')
