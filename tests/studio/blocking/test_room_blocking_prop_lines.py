"""Room blocking prop lines behavior."""
import unittest
from types import SimpleNamespace
from unittest import mock
from lib.studio.geometry.blocking.blocking import below_frame_props
from lib.studio.geometry.blocking import resting_spots
from lib.studio.geometry.blocking.place_lines import prop_lines
from lib.studio.geometry.blocking.panel_props import resting_props


ANCHORS = {'objects': [{'id': 'exit-door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02},
                       {'id': 'right-wall-steel-column', 'x': 0.97, 'y': 0.5, 'width_x': 0.03, 'depth_y': 0.03},
                       {'id': 'full-length-mirror', 'x': 0.05, 'y': 0.3, 'width_x': 0.02, 'depth_y': 0.1}],
           'zones': [{'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.5}]}


class LowRestingPropTests(unittest.TestCase):
    def test_a_floor_prop_below_a_close_shot_gets_one_instruction(self):
        """A knife lying on the parquet is both a resting prop and below a CU's bottom edge: it got 'draw it' and
        'do not draw it' in one block."""
        state = {'actors': [{'name': 'Evelin', 'in_frame': True}],
                 'props': [{'name': 'Knife', 'position': 'lying on the parquet at [fallen-green-dress-zone]'}]}
        panel = {'scale': 'CU', 'references': ['Evelin', 'Knife'], 'state': state}
        b = SimpleNamespace(room_m=(6.0, 8.0), anchors=ANCHORS, camera=None, scale='CU', prop_actions=(), carried=(), traffic=(),
                            props=resting_props(state, ANCHORS), low_props=tuple(below_frame_props(panel)))
        self.assertEqual((b.props, b.low_props), ((('Knife', 'fallen-green-dress-zone'),), ('Knife',)))
        with mock.patch.object(resting_spots, 'project', return_value=(0.3, 0.9, 2.0)):
            lines = prop_lines(b)
        self.assertEqual(len(lines), 1)
        self.assertIn('do not draw it', lines[0])
