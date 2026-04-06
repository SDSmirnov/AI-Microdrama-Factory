"""Panel lint motion targets behavior."""
import unittest
import unittest.mock
from lib.studio.qa import panel_lint


class LintTests(unittest.TestCase):
    def test_motion_reaches_where_the_action_moves(self):
        p1a = {'panels': [{'panel_index': 6, 'motion_action': 'he drags Evelin to [mirror-zone]'}]}
        stays = {'panels': [{'panel_index': 6, 'motion_prompt': 'He stands at the door, takes two steps.'}]}
        self.assertIn('never reaches [mirror-zone]', str(panel_lint.motion_issues(stays, 2, p1a=p1a)[0]))
        reaches = {'panels': [{'panel_index': 6, 'motion_prompt': 'He drags her across to [mirror-zone].'}]}
        self.assertEqual(panel_lint.motion_issues(reaches, 2, p1a=p1a), [])

    def test_a_prop_the_action_uses_starts_in_frame(self):
        p1a = {'panels': [{'panel_index': 2, 'motion_action': 'he raises the Folding-Knife',
                           'state': {'props': [{'name': 'Folding-Knife'}, {'name': 'Watch'}]}}]}
        hidden = {'panels': [{'panel_index': 2, 'visual_start': 'MAN: on the sofa\nPROP: Folding-Knife below the '
                                                                'frame edge\nPROP: Watch out of frame'}]}
        issues = panel_lint.visual_issues(hidden, p1a, 2)
        self.assertEqual([i.character for i in issues], ['Folding-Knife'])
