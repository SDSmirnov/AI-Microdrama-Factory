"""An atmospheric panel (CRAB 8.1-8.2: surf and breakwaters under a voiceover) has nobody to match and no face or
confrontation for the drama count: neither score may fail it, and every style's judge is told so (qa_gate.NOBODY)."""
import unittest

from PIL import Image


from lib.core.prompts import resolve_style_file
from lib.studio.qa import critic
from lib.studio.qa.qa_gate import NOBODY, apply_score_gate, unexplained_scores, unscored
from tests.support import STYLES

SURF = {'fidelity': 9, 'character_consistency': 0, 'composition_match': 9, 'dramatic_intensity': 4, 'artifacts': []}


class _Judge:
    def __init__(self, verdict):
        self.verdict, self.prompts = verdict, []

    def analyze_image(self, image=None, prompt=None, schema=None):
        self.prompts.append(prompt)
        return dict(self.verdict)


def judge(actors, verdict=SURF, qa=None):
    panel = {'panel_index': 1, 'visual_start': 'WS surf over pebbles', 'references': [], 'location_references': [],
             'state': {'actors': actors}}
    llm = _Judge(verdict)
    result = critic.analyze_panel(llm=llm, panel_img=Image.new('RGB', (8, 8)), panel_meta=panel,
                                  scene_meta={'scene_id': 8, 'panels': [panel]}, ref_catalog={}, scene_id=8,
                                  panel_id=1, threshold=8, prompts={'qa': qa} if qa else None)
    return result, llm.prompts


class NobodyTests(unittest.TestCase):

    def test_an_empty_panel_is_gated_on_fidelity_alone(self):
        self.assertFalse(apply_score_gate(dict(SURF), 8, people=False)['needs_refinement'])
        self.assertTrue(apply_score_gate({**SURF, 'fidelity': 6}, 8, people=False)['needs_refinement'])
        self.assertTrue(apply_score_gate(dict(SURF), 8)['needs_refinement'])  # with people both scores count
        self.assertEqual([], unexplained_scores(dict(SURF), 8, people=False))

    def test_the_judge_of_an_empty_panel_is_told_and_passes_it_once(self):
        result, prompts = judge([])
        self.assertFalse(result['needs_refinement'])
        self.assertEqual(1, len(prompts))  # no 'scores with no defect named' second ask
        self.assertIn(NOBODY, prompts[0])
        _, prompts = judge([{'name': 'Lin', 'in_frame': True}])
        self.assertNotIn(NOBODY, prompts[0])

    def test_no_style_tells_the_judge_an_empty_panel_scores_zero(self):
        for style in STYLES:
            self.assertNotIn('can score 0', resolve_style_file(style, 'qa'), style)
            self.assertNotIn('Score 0 if no character', resolve_style_file(style, 'qa'), style)
            _, prompts = judge([], qa=resolve_style_file(style, 'qa'))
            self.assertEqual(1, prompts[0].count(NOBODY), style)

    def test_a_verdict_without_scores_is_asked_again_then_never_passes(self):
        """38 saved verdicts of the vertical runs had passed with no score in them."""
        result, prompts = judge([{'name': 'Lin', 'in_frame': True}], {'artifacts': []})
        self.assertEqual(2, len(prompts))
        self.assertTrue(result['api_error'])
        self.assertTrue(result['needs_refinement'])

    def test_a_missing_score_fails_the_gate(self):
        self.assertTrue(apply_score_gate({'fidelity': 9, 'dramatic_intensity': 9}, 8)['needs_refinement'])
        self.assertEqual(['character_consistency'], unscored({'fidelity': 9, 'dramatic_intensity': 9}))
        self.assertEqual([], unscored({'fidelity': 9}, people=False))
        self.assertTrue(apply_score_gate({**SURF, 'character_consistency': float('nan'), 'dramatic_intensity': 9}, 8)['needs_refinement'])
