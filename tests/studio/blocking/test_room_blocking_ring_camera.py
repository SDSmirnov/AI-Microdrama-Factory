"""Room blocking ring camera behavior."""
import unittest


class ArenaCameraTests(unittest.TestCase):
    def test_a_focus_flagged_out_of_frame_is_framed(self):
        from lib.studio.geometry.blocking.annotation import _frame_focus
        panel = {'drama_requirements': {'focus_priority': {'primary_target': 'Swordsman'}},
                 'state': {'actors': [{'name': 'Swordsman', 'in_frame': False}, {'name': 'Netman', 'in_frame': True}]}}
        _frame_focus(panel)
        self.assertTrue(panel['state']['actors'][0]['in_frame'])
        panel['state']['must_hide'] = ['Netman']
        panel['drama_requirements']['focus_priority']['primary_target'] = 'Netman'
        panel['state']['actors'][1]['in_frame'] = False
        _frame_focus(panel)
        self.assertFalse(panel['state']['actors'][1]['in_frame'])

    def test_a_camera_at_ring_stands_stands_on_their_first_row(self):
        from lib.studio.geometry.blocking.camera_rig import _front_row
        from lib.studio.geometry.rooms.raked_floor import ring_share
        ring = {'x': 0.5, 'y': 0.5, 'width_x': 0.9, 'depth_y': 0.9, 'inner_x': 0.6, 'inner_y': 0.6, 'tiers': 10}
        x, y = _front_row(ring, (50.0, 50.0, 1.6), (-1.0, 0.0), (100, 100))
        self.assertEqual(y, 50.0)
        self.assertLess(ring_share(ring, x, y, (100, 100)), 0.2)  # the first rows, not the sand nor the top
        self.assertGreater(x, 50 + 27)  # back from the subject, past the opening's edge (27 m)

    def test_the_panel_keeps_the_side_and_anchor_pass_1b_asked_for(self):
        from lib.studio.screenwriter.passes import _merge_scene_passes
        p1b = {'panels': [{'panel_index': 1, 'camera_position': 'at press-box-rail, Janet from behind',
                           'camera_side': 'rear', 'camera_anchor': 'press-box-rail', 'placements': []}]}
        merged = _merge_scene_passes({}, {'panels': [{'panel_index': 1}]}, None, {'panels': [{'panel_index': 1}]},
                                     {'panels': [{'panel_index': 1}]}, p1b)
        self.assertEqual({k: merged['panels'][0][k] for k in ('camera_side', 'camera_anchor')},
                         {'camera_side': 'rear', 'camera_anchor': 'press-box-rail'})
