"""Qa gate regen behavior."""
import unittest
from lib.studio.qa.editor import _regen_reason
from lib.studio.qa.qa_gate import apply_score_gate


class QaGateTests(unittest.TestCase):
    def test_the_scores_decide_not_the_judge(self):
        """Twelve panels passed at fidelity 7 under threshold 8; S2P4 failed on drama alone with no defect."""
        def verdict(**kw):
            return apply_score_gate({'fidelity': 8, 'character_consistency': 8, 'dramatic_intensity': 7,
                                     'artifacts': [], 'needs_refinement': False, **kw}, 8)['needs_refinement']
        self.assertTrue(verdict(fidelity=7))
        self.assertFalse(verdict(dramatic_intensity=5, needs_refinement=True))
        self.assertTrue(verdict(dramatic_intensity=4))
        self.assertTrue(verdict(needs_refinement=True, artifacts=['Frontal trap — Groom faces camera']))
        self.assertTrue(apply_score_gate({'api_error': True, 'needs_refinement': True, 'fidelity': 0}, 8)
                        ['needs_refinement'])

    def test_a_blocking_defect_is_re_rendered_not_edited(self):
        self.assertIn('BLOCKING', _regen_reason(7, 'Groom should stand to the left of Evelin',
                                                ['BLOCKING: Groom is positioned to the right of Evelin']))
        self.assertIn('fidelity', _regen_reason(2, '', []))
        self.assertEqual(_regen_reason(7, 'Tighten the jaw', ['Groom missing waistcoat']), '')
