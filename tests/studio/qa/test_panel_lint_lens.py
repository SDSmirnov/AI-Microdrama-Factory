"""Panel lint lens behavior."""
import unittest
from lib.studio.qa import panel_lint


class MotionTowardLensTests(unittest.TestCase):
    """Sniper S2P3: the armoured car drove away across the bridge end where the camera stood, into the lens."""

    def panel(self, camera, action):
        return {'panel_index': 3, 'camera_position': camera, 'motion_action': action, 'state': {'actors': []}}

    def test_a_move_across_the_camera_anchor_is_an_issue(self):
        panel = self.panel('at rear-oconnell-bridge-end, looking toward far-upper-street-horizon with Machine-Gunner on '
                           'central-cobblestone-roadway',
                           'Armored-Car accelerates speedily away across [rear-oconnell-bridge-end] with dead '
                           'Machine-Gunner jolting limp over its turret rim')
        [issue] = panel_lint.lens_issues([panel], 2)
        self.assertIn('rear-oconnell-bridge-end', issue.message)

    def test_a_move_elsewhere_or_from_the_camera_passes(self):
        camera = 'at rear-oconnell-bridge-end, looking toward far-upper-street-horizon'
        for action in ('Armored-Car drives up the street toward [far-upper-street-horizon]',
                       'Machine-Gunner walks toward [rear-oconnell-bridge-end], at the lens',
                       'A bullet from across [rear-oconnell-bridge-end] hits the turret',
                       'He leans back against [rear-oconnell-bridge-end]'):
            self.assertEqual(panel_lint.lens_issues([self.panel(camera, action)], 2), [], action)

    def test_an_actor_motion_and_a_camera_near_an_anchor_count(self):
        panel = self.panel('Low-angle near [bar-counter], Anna in profile', '')
        panel['camera_position'] = 'low-angle near [bar-counter], Anna in profile'
        panel['state']['actors'] = [{'name': 'Anna', 'motion_action': 'walks to [bar-counter]'}]
        self.assertEqual(len(panel_lint.lens_issues([panel], 1)), 1)

    def test_pass1b_retries_on_it(self):
        from lib.studio.screenwriter.enforce import _position_issues
        p1a = {'panels': [{'panel_index': 3, 'motion_action': 'The car drives onto [bridge-end].',
                           'state': {'actors': []}}]}
        p1b = {'panels': [{'panel_index': 3, 'camera_position': 'at bridge-end, looking up the street', 'placements': []}]}
        issues = _position_issues(p1a, p1b, {'scene_local_id': 2, 'location': 'Street'}, {}, '16:9')
        self.assertTrue(any('bridge-end' in i.message for i in issues))
