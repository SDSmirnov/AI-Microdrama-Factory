"""Positions settle behavior."""
import unittest

from lib.studio.geometry.positions import spots
from lib.studio.geometry.positions.room_solids import within
from lib.studio.geometry.rooms.flights import up_a_level


class CafeTableTests(unittest.TestCase):
    """Sevens.07 S3/S4: Janet at her table with her back to the cafe facade, the Waiter 'behind' her."""
    ANCHORS = {'room_m': [18, 45], 'zones': [], 'objects': [
        {'id': 'right-facade-01-cafe', 'x': 1.0, 'y': 0.284, 'width_x': 0.01, 'depth_y': 0.08, 'facing_degrees_y': 180,
         'category': 'panel', 'placement': 'floor', 'height_m': 4},
        {'id': 'f-janets-table', 'x': 0.95, 'y': 0.316, 'width_x': 0.039, 'depth_y': 0.016, 'facing_degrees_y': 180,
         'category': 'table', 'placement': 'floor', 'height_m': 0.75}]}

    def _panel(self, *actors):
        return {'state': {'actors': [{'in_frame': True, **a} for a in actors]}}

    def test_back_to_the_facade_she_faces_the_street(self):
        from lib.studio.geometry.positions import positions
        janet = {'name': 'Janet', 'position': 'seated in the chair at [f-janets-table] against [right-facade-01-cafe]',
                 'placement': {'anchor': 'f-janets-table', 'relation': 'on', 'posture': 'seated'}}
        pose = positions.resolve(self._panel(janet), self.ANCHORS)['Janet']
        self.assertGreater(pose.x * 18, 17.1)  # between the table and the facade
        self.assertEqual(round(pose.facing_deg), 270)  # toward the street

    def test_someone_in_a_thicket_or_a_wood_stays_in_it(self):
        """Prize S1-S2: a man in the underbrush lay 15 m off, past its end; one running through a wood hugged the edge."""
        from lib.studio.geometry.positions import positions
        ravine = {'room_m': [30, 50], 'objects': [
            {'id': 'dense-underbrush', 'x': 0.5, 'y': 0.54, 'width_x': 0.1, 'depth_y': 0.6, 'category': 'hedge',
             'placement': 'floor', 'height_m': 1.2},
            {'id': 'clipped-hedge', 'x': 0.1, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.1, 'category': 'hedge',
             'placement': 'floor', 'height_m': 1.2}],
            'zones': [{'id': 'hiding-spot', 'x': 0.52, 'y': 0.5}, {'id': 'in-the-hedge', 'x': 0.1, 'y': 0.5}]}

        def spot(anchor):
            man = {'name': 'Jim', 'placement': {'anchor': anchor, 'relation': 'at', 'posture': 'lying'}}
            return tuple(round(v, 1) for v in positions.resolve(self._panel(man), ravine)['Jim'].metres((30, 50)))
        self.assertEqual(spot('dense-underbrush'), (15.0, 27.0))
        self.assertEqual(spot('hiding-spot'), (15.6, 25.0))
        self.assertNotEqual(spot('in-the-hedge'), (3.0, 25.0))  # a hedge of one crown's size is still an obstacle

    def test_children_in_a_tree_house_stand_on_its_deck(self):
        """Prize S6P1-P3: the trunk under the deck pushed them off it, onto the lawn."""
        from lib.studio.geometry.positions import positions
        tree = {'x': 0.5, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.05, 'placement': 'floor'}
        lawn = {'room_m': [20, 40], 'objects': [
            {**tree, 'id': 'centre-tree', 'category': 'tree', 'height_m': 7},
            {**tree, 'id': 'tree-house-platform', 'category': 'platform', 'height_m': 2.5}],
            'zones': [{'id': 'tree-platform-stand', 'x': 0.5, 'y': 0.5}, {'id': 'tree-house-ladder-foot', 'x': 0.5, 'y': 0.5}]}

        def pose(anchor):
            kids = {'name': 'Children', 'placement': {'anchor': anchor, 'relation': 'at', 'posture': 'standing'}}
            return positions.resolve(self._panel(kids), lawn)['Children']
        up, down = pose('tree-platform-stand'), pose('tree-house-ladder-foot')
        self.assertEqual((up.x, up.y), (0.5, 0.5))
        self.assertGreater(up.floor_m, 2.2)
        self.assertEqual(down.floor_m, 0)
        self.assertTrue(within(lawn['objects'][0], up.x, up.y))  # its crown is left out of the sketch
        self.assertFalse(within(lawn['objects'][0], down.x, down.y))
        self.assertGreater(abs(down.x - 0.5) * 20, 1)  # beside the trunk
        for zone, label, up in (('tree-house-floor', 'Boards by the ladder', True), ('plank-ladder', 'Ladder to tree house', False),
                                ('running-path', 'Path beside the tree house', False), ('beside-tree-house', '', False)):
            self.assertEqual(up_a_level({'id': zone, 'label': label}), up, zone)

    def test_someone_pushed_off_another_at_a_bound_steps_aside(self):
        points = {'Janet': [17.75, 14.22], 'Waiter': [17.75, 14.22]}
        spots._settle(points, {'room_m': [18, 45], 'objects': [], 'zones': []}, (18, 45), {})
        self.assertGreaterEqual(abs(points['Waiter'][1] - 14.22), spots._PERSONAL_M - 1e-6)
