"""Panel QA is QA and developer in one call: the report, then its fix, in schema order. Reasoning effort reaches the
QA judge and the image calls, and a model that rejects it is called without it."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.schemas import PANEL_QA_SCHEMA
from lib.llm.base import BaseLLM
from lib.llm.gemini import GeminiLLM, sanitize_schema_for_gemini
from lib.llm.openrouter import OpenRouterLLM
from lib.studio.critic import analyze_panel
from lib.studio.editor import refine_plan
from lib.studio.qa_gate import QA_FIX_RULE, SCORE_SCALE

MOVE = {'issues': [1], 'op': 'move', 'target': 'Photographs', 'region': 'right hand', 'to': "in The-Man's left hand"}


class FixPlanTests(unittest.TestCase):
    def test_the_fix_follows_the_report_in_every_backend(self):
        order = list(PANEL_QA_SCHEMA['properties'])
        self.assertLess(order.index('artifacts'), order.index('fix_action'))
        self.assertEqual(order[-4:], ['fix_action', 'edit_instructions', 'must', 'not_in_frame'])
        # Gemini writes properties alphabetically unless told
        self.assertEqual(sanitize_schema_for_gemini(PANEL_QA_SCHEMA)['property_ordering'], order)

    def test_the_judge_decides_and_code_overrules_only_toward_a_re_render(self):
        self.assertEqual(refine_plan({'fidelity': 6, 'fix_action': 'regen', 'edit_instructions': [MOVE]})[0], 'regen')
        self.assertEqual(refine_plan({'fidelity': 6, 'fix_action': 'edit', 'edit_instructions': [MOVE]})[0], 'targeted')
        self.assertEqual(refine_plan({'fidelity': 6, 'fix_action': 'edit', 'edit_instructions': [MOVE],
                                      'artifacts': ['BLOCKING: The-Man stands frame-left']})[0], 'regen')

    def test_the_judge_sees_the_rule_and_the_fixes_that_did_not_hold(self):
        llm = mock.Mock()
        llm.analyze_image.return_value = {'fidelity': 9, 'character_consistency': 9, 'dramatic_intensity': 9,
                                          'artifacts': [], 'fix_action': 'none'}
        history = [{'attempt': 1, 'action': 'targeted', 'fix': 'move Photographs -> left hand', 'kept': False},
                   {'attempt': 2, 'action': 'regen', 'fix': 'MUST: photos in the left hand', 'kept': None}]
        analyze_panel(llm=llm, panel_img=Image.new('RGB', (4, 4)), panel_meta={'panel_index': 1, 'visual_start': 'v'},
                      scene_meta={'scene_id': 1, 'panels': []}, ref_catalog={}, scene_id=1, panel_id=1, threshold=8,
                      history=history)
        prompt = llm.analyze_image.call_args.kwargs['prompt']
        self.assertIn(QA_FIX_RULE, prompt)
        self.assertIn(SCORE_SCALE, prompt)  # each number means a count of listed defects, not an impression
        self.assertIn('1. targeted: move Photographs -> left hand -> rejected', prompt)
        self.assertIn('2. regen: MUST: photos in the left hand -> applied: this is its result', prompt)


class UnexplainedScoreTests(unittest.TestCase):
    """The pasted verdict: fidelity 7, character_consistency 7, no artifacts, fix_action none, praise."""
    PRAISE = {'fidelity': 7, 'character_consistency': 7, 'composition_match': 7, 'dramatic_intensity': 7,
              'artifacts': [], 'fix_action': 'none', 'edit_instructions': [], 'refinement_prompt': '',
              'reasoning': 'The composition, character designs, and blocking align well.'}
    NAMED = {'fidelity': 7, 'character_consistency': 8, 'dramatic_intensity': 7, 'fix_action': 'edit',
             'artifacts': ['Photographs in the right hand; the description puts them in the left'],
             'edit_instructions': [MOVE]}

    def _judge(self, *answers):
        llm = mock.Mock()
        llm.analyze_image.side_effect = list(answers)
        result = analyze_panel(llm=llm, panel_img=Image.new('RGB', (4, 4)),
                               panel_meta={'panel_index': 1, 'visual_start': 'v',  # someone to match
                                           'state': {'actors': [{'name': 'Alisa', 'in_frame': True}]}},
                               scene_meta={'scene_id': 1, 'panels': []}, ref_catalog={}, scene_id=1, panel_id=1,
                               threshold=8)
        return result, [c.kwargs['prompt'] for c in llm.analyze_image.call_args_list]

    def test_a_fail_that_names_nothing_is_put_to_the_judge_once(self):
        result, prompts = self._judge(dict(self.PRAISE), dict(self.NAMED))
        self.assertEqual(len(prompts), 2)
        self.assertIn('You scored fidelity=7, character_consistency=7, under the pass mark 8', prompts[1])
        self.assertIn('align well', prompts[1])
        self.assertEqual((result['fix_action'], result['edit_instructions']), ('edit', [MOVE]))

    def test_a_judge_that_names_defects_or_passes_is_asked_once(self):
        self.assertEqual(len(self._judge(dict(self.NAMED))[1]), 1)
        self.assertEqual(len(self._judge({**self.PRAISE, 'fidelity': 9, 'character_consistency': 9})[1]), 1)

    def test_a_failed_second_call_keeps_the_first_verdict(self):
        result, prompts = self._judge(dict(self.PRAISE), RuntimeError('503'))
        self.assertEqual((len(prompts), result['fidelity'], result.get('api_error')), (2, 7, None))
        self.assertTrue(result['needs_refinement'])


class ImageReasoningTests(unittest.TestCase):
    def test_a_model_that_rejects_reasoning_is_called_without_it_from_then_on(self):
        backend = SimpleNamespace(image_reasoning_effort='medium')
        calls = []

        def call(effort):
            calls.append(effort)
            if effort:
                raise RuntimeError('400: thinking is not supported for this model')
            return b'png'

        self.assertEqual(BaseLLM._with_image_reasoning(backend, call), b'png')
        self.assertEqual((calls, backend.image_reasoning_effort), (['medium', ''], ''))

    def test_any_other_error_is_raised(self):
        backend = SimpleNamespace(image_reasoning_effort='medium')
        with self.assertRaises(RuntimeError):
            BaseLLM._with_image_reasoning(backend, mock.Mock(side_effect=RuntimeError('500 upstream')))
        self.assertEqual(backend.image_reasoning_effort, 'medium')

    def test_openrouter_sends_it_with_renders_and_edits(self):
        llm = OpenRouterLLM(api_key='k', text_model='t', image_model='i')
        llm.image_reasoning_effort = 'medium'
        data = {'choices': [{'message': {'images': [{'image_url': {'url': 'data:image/png;base64,cG5n'}}]}}]}
        with mock.patch.object(llm, '_post_openrouter', return_value=data) as post:
            llm.make_image('p', aspect_ratio='9:16', image_size='2K')
            llm.edit_image(Image.new('RGB', (4, 4)), 'fix', aspect_ratio='9:16', image_size='2K')
        payloads = [c.args[0] for c in post.call_args_list]
        self.assertEqual([p['reasoning'] for p in payloads], [{'effort': 'medium'}] * 2)
        # an edit without it came back at 1K (WWIMF 001_06: 768x1376 in a 2K scene)
        self.assertEqual([p['image_config'] for p in payloads], [{'aspect_ratio': '9:16', 'image_size': '2K'}] * 2)

    def test_gemini_sends_it_with_renders_and_edits(self):
        llm = GeminiLLM(api_key='k')
        llm.image_reasoning_effort = 'medium'
        llm.client = mock.Mock()
        with mock.patch('lib.llm.gemini._image_bytes', return_value=b'png'):
            llm.make_image('p', aspect_ratio='9:16', image_size='1K')
            llm.edit_image(Image.new('RGB', (4, 4)), 'fix')
        configs = [c.kwargs['config'] for c in llm.client.models.generate_content.call_args_list]
        self.assertEqual([c['thinking_config'] for c in configs], [{'thinking_level': 'MEDIUM'}] * 2)


if __name__ == '__main__':
    unittest.main()
