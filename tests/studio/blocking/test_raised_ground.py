"""People on a ridge stand at its height, not on the ravine floor beside it."""
import types
import unittest

from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.blocking.people_lines import _relief
from lib.studio.geometry.positions.positions import Pose, resolve
from lib.studio.geometry.positions.room_solids import mound_at
from lib.studio.geometry.rooms.room_models import is_mound
from tests.support import placement_actor as actor, placement_panel as panel


def bank(x: float) -> dict:
    return {'type': 'prism', 'x': x, 'y': 0, 'z': 0, 'w': 3, 'd': 25, 'h': 3, 'w_top': 1.2, 'd_top': 25}


RIDGES = {'id': 'earth-ridges-both-sides', 'x': 0.5, 'y': 0.5, 'width_x': 1.0, 'depth_y': 1.0, 'height_m': 3.0,
          'placement': 'floor', 'custom_shape': {'shape': 'sloping earth ridges along both ravine sides',
                                                 'dims_m': [12, 25, 3], 'operations': [bank(-4.5), bank(4.5)]}}
RAVINE = {'room_m': [12, 25], 'objects': [RIDGES, {'id': 'ravine-floor', 'x': 0.5, 'y': 0.5, 'width_x': 1.0, 'depth_y': 1.0,
                                                   'height_m': 0.05, 'category': 'patch', 'placement': 'floor'}],
          'zones': [{'id': 'pine-ridge-zone', 'x': 0.125, 'y': 0.5}, {'id': 'slope-zone', 'x': 0.2125, 'y': 0.5},
                    {'id': 'floor-zone', 'x': 0.5, 'y': 0.5}]}


class RaisedGroundTests(unittest.TestCase):
    """Prize-v2 S2-S3: the gunmen searching a ravine from its ridges stood on its floor beside the man hiding there."""

    def test_each_stands_at_the_height_under_them(self):
        poses = resolve(panel(actor('Boz', 'pine-ridge-zone'), actor('Harry', 'slope-zone'), actor('Raeder', 'floor-zone')), RAVINE)
        self.assertEqual([round(poses[n].floor_m, 1) for n in ('Boz', 'Harry', 'Raeder')], [3.0, 1.5, 0.0])
        self.assertAlmostEqual(poses['Boz'].x, 0.125, delta=0.001)

    def test_the_block_says_who_is_up_and_who_is_down(self):
        place = {'name': 'Ravine-View-Primary', 'type': 'Outdoor', 'anchor_points': RAVINE}
        shot = {**panel(actor('Boz', 'pine-ridge-zone', gaze='Raeder'), actor('Raeder', 'floor-zone', gaze='Boz')), 'panel_index': 1,
                'location_references': ['Ravine-View-Primary'], 'drama_requirements': {'shot_scale': 'WS'}}
        text = block_text(panel_blocking(shot, {'location': 'Ravine-View-Primary'}, {'Ravine-View-Primary': place}.get, '16:9'))
        self.assertIn('up on [earth-ridges-both-sides], 3.0 m above its foot', text)
        self.assertIn('down inside [ravine-floor]', text)

    def test_what_is_raised_ground(self):
        """Sniper's 18 m 'Rear Left Embankment Facade' was one by its label."""
        for item, raised in ((RIDGES, True), ({'id': 'quay-facade', 'label': 'Rear Left Embankment Facade'}, False),
                             ({'id': 'oak-trunk-right-ridge', 'custom_shape': {'shape': 'fallen oak log'}}, False),
                             ({'id': 'log-cabin', 'custom_shape': {'shape': 'cabin, ridge roof'}}, False),
                             ({'id': 'steps', 'category': 'stairs', 'custom_shape': {'shape': 'earth bank steps'}}, False),
                             ({'id': 'grave-spoil', 'custom_shape': {'shape': 'earth mound with a spade'}}, False)):
            self.assertEqual(is_mound(item), raised, item['id'])

    def test_a_tree_on_a_bank_is_not_its_ground(self):
        tree = {'type': 'cyl', 'x': 4.5, 'y': 0, 'z': 3, 'r': 0.3, 'h': 3}
        shape = {**RIDGES['custom_shape'], 'dims_m': [12, 25, 6], 'operations': [bank(-4.5), bank(4.5), tree]}
        wooded = {**RAVINE, 'room_height_m': 12.0, 'objects': [{**RIDGES, 'height_m': 6.0, 'custom_shape': shape}]}
        self.assertEqual(mound_at(10.5, 12.5, wooded, (12, 25)), (3.0, 'earth-ridges-both-sides'))

    def test_a_deck_between_the_ridges_is_not_a_ridge(self):
        b = types.SimpleNamespace(anchors=RAVINE, room_m=(12, 25))
        self.assertEqual(_relief(b, Pose(0.5, 0.5, 0, 'standing', 'deck', 'placement', floor_m=1.2)), '')
