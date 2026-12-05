"""panel-by-panel-with-qa: local defects come back as edit ops and are edited, not re-rendered or re-described."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands import storyboard
from lib.core.project import Project
from lib.studio import editor
from lib.studio.editor import MAX_PANEL_EDITS, edit_refs, refine_plan, targeted_edit_prompt
from lib.studio.qa_gate import QA_FIX_RULE, apply_score_gate

KNIFE = {'op': 'move', 'target': 'Folding-Knife', 'region': 'centre, at the throat',
         'to': "resting in The-Man's right hand on his right knee"}
TEARS = {'op': 'remove', 'target': 'tears', 'region': 'both cheeks', 'to': ''}


def _png(path: Path, color=(0, 0, 0)):
    Image.new('RGB', (4, 4), color).save(path)


class RefinePlanTests(unittest.TestCase):
    def test_local_ops_are_a_targeted_edit_whatever_the_prose_says(self):
        """'close up' in the judge's prose sent a one-op fix to a full re-render."""
        qa = {'fidelity': 6, 'edit_instructions': [KNIFE, TEARS], 'refinement_prompt': 'in this close up, lower the knife'}
        self.assertEqual(refine_plan(qa)[0], 'targeted')

    def test_a_hard_scale_or_blocking_artifact_or_a_broken_panel_overrules_the_ops(self):
        for qa in ({'fidelity': 6, 'edit_instructions': [KNIFE],
                    'artifacts': ['[CRITICAL] wrong shot scale: rendered as a Medium Shot instead of the requested CU']},
                   {'fidelity': 6, 'edit_instructions': [KNIFE], 'artifacts': ['BLOCKING: The-Man stands frame-left']},
                   {'fidelity': 2, 'edit_instructions': [KNIFE]},
                   {'fidelity': 6, 'edit_instructions': [KNIFE] * (MAX_PANEL_EDITS + 1)}):
            self.assertEqual(refine_plan(qa)[0], 'regen', qa)

    def test_an_escalated_panel_is_re_rendered(self):
        self.assertEqual(refine_plan({'fidelity': 6, 'edit_instructions': [KNIFE]}, escalate=True)[0], 'regen')

    def test_without_ops_the_free_text_decides_as_before(self):
        self.assertEqual(refine_plan({'fidelity': 6, 'refinement_prompt': 'Tighten the jaw'})[0], 'edit')
        self.assertEqual(refine_plan({'fidelity': 6, 'refinement_prompt': 'Reframe to a close-up'})[0], 'regen')
        self.assertEqual(refine_plan({'fidelity': 6, 'refinement_prompt': 'Tighten the jaw',
                                     'edit_instructions': [{'op': 'move', 'target': ' '}]})[0], 'edit')

    def test_the_prompt_is_the_ops_under_a_keep_lock(self):
        prompt = targeted_edit_prompt([KNIFE, TEARS])
        self.assertIn("1. move Folding-Knife (now: centre, at the throat) → resting in The-Man's right hand", prompt)
        self.assertIn('2. remove tears (now: both cheeks)', prompt)
        self.assertIn('pixel-identical', prompt)

    def test_only_the_refs_an_op_names_go_with_the_edit(self):
        refs = ['The-Man', 'Folding-Knife', 'Wristwatch', 'Loft-View-From-Entrance']
        self.assertEqual(edit_refs(refs, [KNIFE]), ['The-Man', 'Folding-Knife'])
        self.assertEqual(edit_refs(refs, [TEARS]), [])

    def test_an_ops_ref_goes_with_the_edit_and_is_named_in_its_note(self):
        helmet = {'op': 'dress', 'target': 'The-Man', 'region': 'centre', 'to': 'helmet with a clear visor on',
                  'ref': 'man-combat-suit'}
        self.assertEqual(edit_refs(['The-Man', 'Man-Combat-Suit', 'Wristwatch'], [helmet]), ['The-Man', 'Man-Combat-Suit'])
        self.assertIn('2. dress The-Man (now: centre) → helmet with a clear visor on, its look exactly as in the '
                      'reference man-combat-suit', targeted_edit_prompt([KNIFE, helmet]))

    def test_the_fix_rule_names_the_supervisor_strokes(self):
        from lib.core.schemas import EDIT_OPS, PANEL_QA_SCHEMA
        item = PANEL_QA_SCHEMA['properties']['edit_instructions']['items']
        self.assertEqual(item['properties']['op']['enum'], list(EDIT_OPS))
        self.assertIn('ref', item['required'])
        for op in ('flip', 'turn', 'resize', 'dress', 'open / close', 'replace'):
            self.assertIn(f'    {op} ', QA_FIX_RULE)


class RefinePanelTests(unittest.TestCase):
    def _refine(self, qa, escalate=False, edit_error=None):
        with tempfile.TemporaryDirectory() as d:
            project = mock.Mock(panels_dir=Path(d), refined_dir=Path(d) / 'refined', ref_dir=Path(d),
                                character_images={})
            _png(Path(d) / '001_01_static.png')
            panel = {'panel_index': 1, 'references': ['The-Man', 'Folding-Knife', 'Wristwatch'], 'visual_start': 'v'}
            llm = mock.Mock()
            llm.edit_image.return_value = b'png'
            llm.edit_image.side_effect = edit_error
            with mock.patch.object(editor, 'find_scene_panel', return_value={'scene': {'scene_id': 1}, 'panel': panel}), \
                    mock.patch.object(editor, 'load_character_references',
                                      side_effect=lambda refs, _: (list(refs), list(refs), [])) as load, \
                    mock.patch('lib.studio.artist._panel_blocking_context', return_value=('BLOCK', None)), \
                    mock.patch('lib.studio.artist._panel_image_size', return_value='1K'), \
                    mock.patch.object(editor, '_regenerate_t2i', return_value=b'png') as regen:
                action = editor.refine_panel(1, 1, 'static', {}, {'image_generation': {}}, llm, {'1_1': qa},
                                             project=project, prompts={'imagery': 'IMAGE GENERATION TEMPLATE'},
                                             escalate=escalate)
        return action, llm, load, regen

    def test_ops_edit_with_their_own_prompt_and_refs(self):
        action, llm, load, regen = self._refine({'fidelity': 6, 'edit_instructions': [KNIFE],
                                                 'refinement_prompt': 'move the knife'})
        self.assertEqual(action, 'targeted')
        self.assertEqual(load.call_args.args[0], ['The-Man', 'Folding-Knife'])
        prompt = llm.edit_image.call_args.kwargs['prompt']
        self.assertEqual(prompt, targeted_edit_prompt([KNIFE]))
        self.assertNotIn('TEMPLATE', prompt)
        regen.assert_not_called()

    def test_a_failed_edit_re_renders_with_the_whole_cast_and_the_ops(self):
        """The fallback re-render reused the ops' narrowed refs (none for 'remove tears') and an empty correction."""
        action, _, _, regen = self._refine({'fidelity': 6, 'fix_action': 'edit', 'edit_instructions': [TEARS]},
                                           edit_error=RuntimeError('edit endpoint down'))
        self.assertEqual(action, 'regen')
        refs = ' '.join(r for r in regen.call_args.args[4] if isinstance(r, str))
        for ref in ('The-Man', 'Folding-Knife', 'Wristwatch'):
            self.assertIn(ref, refs)
        self.assertEqual(regen.call_args.kwargs['correction'], 'remove tears (now: both cheeks)')

    def test_escalation_re_renders_with_the_correction(self):
        action, llm, _, regen = self._refine({'fidelity': 6, 'edit_instructions': [KNIFE],
                                              'refinement_prompt': 'move the knife'}, escalate=True)
        self.assertEqual(action, 'regen')
        llm.edit_image.assert_not_called()
        self.assertEqual(regen.call_args.kwargs['correction'], 'move the knife')


class FallbackPromptTests(unittest.TestCase):
    def test_a_missing_prompt_is_built_from_the_defects_not_the_praise(self):
        """WWIMF gemini-2 001_01: 'Raise fidelity=7: The panel successfully captures the requested blocking…'."""
        result = apply_score_gate({'fidelity': 7, 'character_consistency': 9, 'dramatic_intensity': 7,
                                   'artifacts': ['photos float without a point of release'],
                                   'reasoning': 'The panel successfully captures the blocking.'}, 8)
        self.assertIn('Fix: photos float without a point of release', result['refinement_prompt'])
        self.assertNotIn('successfully', result['refinement_prompt'])


class JudgePromptTests(unittest.TestCase):
    def test_the_judge_is_asked_for_ops(self):
        from lib.studio.critic import analyze_panel
        llm = mock.Mock()
        llm.analyze_image.return_value = {'fidelity': 9, 'character_consistency': 9, 'dramatic_intensity': 9,
                                          'artifacts': [], 'edit_instructions': []}
        analyze_panel(llm=llm, panel_img=Image.new('RGB', (4, 4)), panel_meta={'panel_index': 1, 'visual_start': 'v'},
                      scene_meta={'scene_id': 1, 'panels': []}, ref_catalog={}, scene_id=1, panel_id=1, threshold=8)
        self.assertIn(QA_FIX_RULE, llm.analyze_image.call_args.kwargs['prompt'])


class LoopEscalationTests(unittest.TestCase):
    """An edit that did not raise the score is not repeated: the next attempt re-renders."""

    def test_a_failed_edit_escalates_and_the_record_says_what_was_tried(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            project = Project()
            project.panels_dir, project.refined_dir, project.ref_dir = (Path(d) / n for n in ('p', 'r', 'f'))
            for p in (project.panels_dir, project.refined_dir, project.ref_dir):
                p.mkdir()
            png = project.panels_dir / '001_01_static.png'
            failing = {'needs_refinement': True, 'fidelity': 6, 'edit_instructions': [KNIFE]}
            verdicts = [dict(failing), dict(failing), {'needs_refinement': False, 'fidelity': 9}]
            plans = []

            def refine(*args, escalate, **kwargs):
                plans.append(escalate)
                _png(project.refined_dir / '001_01_static_refined.png', (len(plans), 0, 0))
                return 'regen' if escalate else 'targeted'

            scene = {'scene_id': 1, 'panels': [{'panel_index': 1}]}
            with mock.patch.object(storyboard, '_render_single_panel', side_effect=lambda *a, **k: _png(png)), \
                    mock.patch.object(storyboard, 'analyze_panel', side_effect=lambda **k: verdicts.pop(0)), \
                    mock.patch.object(storyboard, 'load_ref_catalog', return_value={}), \
                    mock.patch.object(storyboard, 'refine_panel', side_effect=refine):
                failed = storyboard._panel_by_panel_scene(
                    scene, {'scenes': [scene]}, None, SimpleNamespace(max_attempts=3, threshold=8),
                    project, {}, {'image_generation': {}}, None, None)
            record = json.loads(storyboard._panel_qa_path(png).read_text(encoding='utf-8'))
        self.assertEqual((failed, plans), (0, [False, True]))
        self.assertEqual([r['action'] for r in record['refinements']], ['targeted', 'regen'])


if __name__ == '__main__':
    unittest.main()
