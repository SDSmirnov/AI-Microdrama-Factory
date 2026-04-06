"""Panel lint foreign lines behavior."""
import unittest
from lib.studio.qa import panel_lint


class ForeignLineTests(unittest.TestCase):
    CURB = 'P2 [action | MS | Street]:\nACTION: x\nDIALOGUE SEED: — silence —'
    CAB = 'P1 [scene_open | MS | Cab]:\nACTION: x\nDIALOGUE SEED: Frelaine: “Drive around the block very slowly.”'

    def test_another_scenes_line_is_sent_back(self):
        """S1P2: the cab scene's first line spoken at the curb, then again as the cab scene opened."""
        p3 = {'panels': [{'panel_index': 2, 'dialogue': 'Frelaine (m): Drive around the block very slowly.'}]}
        [issue] = panel_lint.foreign_line_issues(p3, 1, self.CURB, self.CAB)
        self.assertEqual(issue.panel_index, 2)
        self.assertEqual(panel_lint.foreign_line_issues(p3, 2, self.CAB, self.CURB), [])
