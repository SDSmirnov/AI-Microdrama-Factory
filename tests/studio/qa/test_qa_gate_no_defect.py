"""Qa gate no defect behavior."""
import unittest
from lib.studio.qa.editor import refine_plan
from lib.studio.qa.qa_gate import apply_score_gate


class NoDefectNamedTests(unittest.TestCase):
    def test_a_score_fail_with_no_defect_is_re_rendered_not_edited_with_praise(self):
        """'Raise fidelity=7. Fix: The panel aligns well with blocking, characters, wardrobe…' went to an edit."""
        verdict = apply_score_gate({'fidelity': 7, 'character_consistency': 7, 'dramatic_intensity': 7,
                                    'artifacts': [], 'refinement_prompt': '',
                                    'reasoning': 'The panel aligns well with blocking.'}, 8)
        self.assertTrue(verdict['needs_refinement'])
        self.assertEqual(verdict['refinement_prompt'], '')
        self.assertEqual(refine_plan(verdict)[0], 'regen')
