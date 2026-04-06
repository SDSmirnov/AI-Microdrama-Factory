"""Positions ground rings behavior."""
import unittest
from unittest import mock
from lib.studio.geometry.positions import positions, spatial_claims


class RingTests(unittest.TestCase):
    def test_two_placed_only_on_each_other_stand_where_one_was_last(self):
        """S3P2/P3: walking off the cafe, each beside the other and no anchor: no spot, a blank sketch."""
        anchors = {'room_m': [20.0, 10.0], 'objects': [{'id': 'f-janets-table', 'x': 0.5, 'y': 0.5}], 'zones': []}
        at_table = {'anchor': 'f-janets-table', 'relation': 'at', 'target': '', 'posture': 'seated'}
        walking = [{'name': 'Stanton', 'in_frame': True, 'placement': {'anchor': '', 'relation': 'left-of', 'target': 'Janet'}},
                   {'name': 'Janet', 'in_frame': True, 'placement': {'anchor': '', 'relation': 'right-of', 'target': 'Stanton'}}]
        scene = {'scene_id': 3, 'location': 'Street', 'panels': [
            {'panel_index': 1, 'state': {'place': 'Street', 'actors': [{'name': 'Stanton', 'in_frame': True, 'placement': at_table}]}},
            {'panel_index': 2, 'state': {'place': 'Street', 'actors': walking}}]}
        with mock.patch.object(positions, 'location_anchors', return_value=anchors):
            self.assertEqual(positions.ground_rings([scene], None), [(3, 2, 'Stanton', 'f-janets-table')])
            self.assertEqual(spatial_claims.ungrounded({a['name']: a['placement'] for a in walking}, anchors), [])
            self.assertEqual(positions.ground_rings([scene], None), [])  # grounded once
