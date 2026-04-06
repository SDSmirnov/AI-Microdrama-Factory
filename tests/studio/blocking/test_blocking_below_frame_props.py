"""Blocking below frame props behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import below_frame_props
from lib.studio.screenwriter.enforce import canonical_panel_refs


class BelowFramePropTests(unittest.TestCase):
    def _panel(self, scale='CU', focus='Evelin', position="in The-Man's right hand on his knee at [leather-sofa]"):
        return {'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'The-Man',
                                                                               'secondary_target': focus}},
                'references': ['The-Man', 'Folding-Knife'],
                'state': {'actors': [{'name': 'The-Man', 'in_frame': True, 'visual_ref': 'The-Man'}],
                          'props': [{'name': 'Folding-Knife', 'position': position}]}}

    def test_a_close_shot_drops_a_prop_resting_low_that_it_is_not_about(self):
        """S2P2/P4: the knife went from his knee to his throat."""
        self.assertEqual(below_frame_props(self._panel()), ['Folding-Knife'])
        self.assertEqual(below_frame_props(self._panel(focus='Folding-Knife')), [])
        self.assertEqual(below_frame_props(self._panel(scale='MS')), [])
        self.assertEqual(below_frame_props(self._panel(position="at his throat, two scraps on the parquet")), [])

    def test_canonical_refs_leave_it_out(self):
        merged = {'panels': [self._panel()]}
        canonical_panel_refs(merged, {'The-Man': {}, 'Folding-Knife': {}})
        self.assertEqual(merged['panels'][0]['references'], ['The-Man'])
