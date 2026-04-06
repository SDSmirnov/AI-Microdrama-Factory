"""Positions resting props behavior."""
import unittest
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.geometry.blocking.panel_props import resting_props


ANCHORS = {'objects': [{'id': 'exit-door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02},
                       {'id': 'right-wall-steel-column', 'x': 0.97, 'y': 0.5, 'width_x': 0.03, 'depth_y': 0.03},
                       {'id': 'full-length-mirror', 'x': 0.05, 'y': 0.3, 'width_x': 0.02, 'depth_y': 0.1}],
           'zones': [{'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.5}]}


class WornPropTests(unittest.TestCase):
    STATE = {'actors': [{'name': 'The-Man'}, {'name': 'Evelin'}],
             'props': [{'name': 'Wristwatch', 'position': "on The-Man's left wrist at [fallen-green-dress-zone]"},
                       {'name': 'Hairpins', 'position': "set in Evelin's pinned updo at [fallen-green-dress-zone]"},
                       {'name': 'Knife', 'position': "blade beside Evelin's shoulder"},
                       {'name': 'Vase', 'position': 'standing upright at [fallen-green-dress-zone]'},
                       {'name': 'green-dress', 'position': 'heaped in folds on [carpet] at [fallen-green-dress-zone]'}]}

    def test_a_worn_prop_has_a_wearer(self):
        self.assertEqual(prop_holder(self.STATE, 'Wristwatch'), 'The-Man')
        self.assertEqual(prop_holder(self.STATE, 'Hairpins'), 'Evelin')
        self.assertIsNone(prop_holder(self.STATE, 'Knife'))

    def test_an_anchor_id_is_no_resting_verb(self):
        """'[fallen-green-dress-zone]' put the watch and the hairpins on the floor with 'draw it'."""
        self.assertEqual(resting_props(self.STATE, ANCHORS), (('green-dress', 'fallen-green-dress-zone'),))
