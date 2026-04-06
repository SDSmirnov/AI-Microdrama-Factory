"""Room blocking camera rules behavior."""
import unittest
from unittest import mock
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.camera_rig import _off_side
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.background_lines import stale_background
from tests.support import ROOM_VIEWS


# Martin's bedroom: the bed's head at the left wall, its foot toward the right; the door at the entrance, the window
# on the far wall
BEDROOM = {'room_m': [3.8, 3.4], 'room_height_m': 2.6, 'objects': [
    {'id': 'martin-bed', 'label': 'Single bed', 'x': 0.23, 'y': 0.79, 'z': 0, 'width_x': 0.46, 'depth_y': 0.27,
     'height_m': 0.55, 'facing_degrees_y': 90},
    {'id': 'entrance-door', 'label': 'Door', 'category': 'door', 'x': 0.8, 'y': 0.0, 'z': 0, 'width_x': 0.22,
     'depth_y': 0.02, 'height_m': 2.0},
    {'id': 'far-wall-window', 'label': 'Window', 'category': 'window', 'x': 0.75, 'y': 1.0, 'z': 0.9,
     'width_x': 0.3, 'depth_y': 0.02, 'height_m': 1.2}],
    'zones': [{'id': 'center-rug', 'x': 0.5, 'y': 0.4}]}


BEDROOM_REFS = {f'Bedroom-{v}': {'type': 'Room', **({'anchor_points': BEDROOM} if v == 'View-From-Entrance' else {})}
                for v in ROOM_VIEWS}


class LineTests(unittest.TestCase):
    ROOM = (4.5, 5.5)
    POSES = {'Father': Pose(2.97 / 4.5, 3.24 / 5.5, 283, 'seated', None, 'placement'),
             'Martin': Pose(0.49 / 4.5, 2.69 / 5.5, 103, 'seated', None, 'placement')}

    def off(self, x, y):
        return _off_side(Camera((x, y, 0.5), (2.97, 3.24, 1.2), 40, 25), 'Father', 'Martin', self.POSES, self.ROOM)

    def test_a_reverse_over_the_partners_head_crosses_no_line(self):
        """S3P6: the left-wall CU of Father, 13° off his eyeline to Martin, was turned to a profile from the entrance."""
        self.assertFalse(self.off(1.72, 3.24))

    def test_a_single_well_across_the_line_still_crosses_it(self):
        self.assertTrue(self.off(2.97, 4.49))  # the far-wall camera, 103° off the eyeline
        self.assertFalse(self.off(2.97, 2.0))  # the entrance side


class StaleBackgroundTests(unittest.TestCase):
    TEXT = ('CU 58mm eye-level cam@center-area-rug\nFather: seated, gaze:Martin\n'
            'BG: built-in-oak-bookshelf heavy-bokeh, closed entrance-door\nLIGHT: warm 3000K')

    def run_with(self, depths):
        b = mock.Mock(anchors={'objects': [{'id': 'built-in-oak-bookshelf'}, {'id': 'entrance-door'}]})
        with mock.patch('lib.studio.geometry.blocking.background_lines._projected',
                        return_value={i: [(0.5, 0.5, d)] for i, d in depths.items()}):
            return stale_background(self.TEXT, b)

    def test_a_background_behind_the_camera_is_dropped(self):
        """S3P6: To-Entrance turned From-Entrance kept the entrance door as BG; the render shot it from the far wall."""
        self.assertEqual(self.run_with({'built-in-oak-bookshelf': 2.0, 'entrance-door': -1.4}),
                         'CU 58mm eye-level cam@center-area-rug\nFather: seated, gaze:Martin\nLIGHT: warm 3000K')

    def test_a_background_ahead_of_the_camera_stays(self):
        self.assertEqual(self.run_with({'built-in-oak-bookshelf': 2.0, 'entrance-door': 3.1}), self.TEXT)


class SettleTests(unittest.TestCase):
    def test_annotate_stores_the_view_the_render_computes(self):
        """S4P11: the pass widened an ECU to a CU and kept its view; the next run, and the render, turned the CU to
        Martin's face (Primary → Ortho-Opposite), so the render warned of a stored view positions had just written."""
        p = {'panel_index': 11, 'scale': 'ECU', 'location_references': ['Beach-View-Primary'], 'state': {'actors': []}}
        steps = iter([('CU', 'Beach-View-Primary', 'ECU → CU'), ('CU', 'Beach-View-Ortho-Opposite', 'turned')])

        def one_pass(scenes, *_):
            scale, view, note = next(steps, (p['scale'], p['location_references'][0], None))
            p.update(scale=scale, location_references=[view])
            return {'camera_fixed': [(1, 11, note)] if note else [], 'conflicts': []}

        with mock.patch('lib.studio.geometry.blocking.annotation._annotate_pass', side_effect=one_pass) as run:
            stats = annotate([{'scene_id': 1, 'panels': [p]}], BEDROOM_REFS.get)
        self.assertEqual(run.call_count, 3)  # two that change, one that confirms
        self.assertEqual(p['location_references'], ['Beach-View-Ortho-Opposite'])
        self.assertEqual([n for *_, n in stats['camera_fixed']], ['ECU → CU', 'turned'])
