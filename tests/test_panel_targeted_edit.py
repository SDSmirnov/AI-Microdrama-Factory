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
                    mock.patch('lib.studio.artist._panel_blocking_context', return_value=('BLOCK', None, False)), \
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
        self.assertIn('NOT IN THE FRAME: tears.', regen.call_args.kwargs['brief'])  # an end state: no 'remove'

    def test_escalation_re_renders_with_the_correction(self):
        action, llm, _, regen = self._refine({'fidelity': 6, 'edit_instructions': [KNIFE],
                                              'refinement_prompt': 'move the knife'}, escalate=True)
        self.assertEqual(action, 'regen')
        llm.edit_image.assert_not_called()
        self.assertIn("- Folding-Knife: resting in The-Man's right hand on his right knee.", regen.call_args.kwargs['brief'])
        self.assertNotIn('move the knife', regen.call_args.kwargs['brief'])  # a change to a panel the re-render never sees


class FallbackPromptTests(unittest.TestCase):
    def test_a_missing_prompt_is_built_from_the_defects_not_the_praise(self):
        """WWIMF gemini-2 001_01: 'Raise fidelity=7: The panel successfully captures the requested blocking…'.
        Only an edit, which sees the panel, gets the defects; the verdict keeps no prompt written from them."""
        from lib.studio.editor import edit_correction
        result = apply_score_gate({'fidelity': 7, 'character_consistency': 9, 'dramatic_intensity': 7,
                                   'artifacts': ['photos float without a point of release'],
                                   'reasoning': 'The panel successfully captures the blocking.'}, 8)
        self.assertNotIn('refinement_prompt', result)
        self.assertEqual(edit_correction(result), 'Fix these defects: photos float without a point of release')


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
            with mock.patch.object(storyboard, '_render_single_panel', side_effect=lambda *a, **k: _png(png) or True), \
                    mock.patch.object(storyboard, 'analyze_panel', side_effect=lambda **k: verdicts.pop(0)), \
                    mock.patch.object(storyboard, 'load_ref_catalog', return_value={}), \
                    mock.patch.object(storyboard, 'refine_panel', side_effect=refine):
                failed = storyboard._panel_by_panel_scene(
                    scene, {'scenes': [scene]}, None, SimpleNamespace(max_attempts=3, threshold=8),
                    project, {}, {'image_generation': {}}, None, None)
            record = json.loads(storyboard._panel_qa_path(png).read_text(encoding='utf-8'))
        self.assertEqual((failed, plans), (0, [False, True]))
        self.assertEqual([r['action'] for r in record['refinements']], ['targeted', 'regen'])

    def _run(self, refine, verdicts, attempts=3):
        import json
        with tempfile.TemporaryDirectory() as d:
            project = Project()
            project.panels_dir, project.refined_dir, project.ref_dir = (Path(d) / n for n in ('p', 'r', 'f'))
            for p in (project.panels_dir, project.refined_dir, project.ref_dir):
                p.mkdir()
            png = project.panels_dir / '001_01_static.png'
            scene = {'scene_id': 1, 'panels': [{'panel_index': 1}]}
            with mock.patch.object(storyboard, '_render_single_panel', side_effect=lambda *a, **k: _png(png) or True), \
                    mock.patch.object(storyboard, 'analyze_panel', side_effect=lambda **k: verdicts.pop(0)), \
                    mock.patch.object(storyboard, 'load_ref_catalog', return_value={}), \
                    mock.patch.object(storyboard, 'refine_panel', side_effect=refine(project)):
                failed = storyboard._panel_by_panel_scene(
                    scene, {'scenes': [scene]}, None, SimpleNamespace(max_attempts=attempts, threshold=8),
                    project, {}, {'image_generation': {}}, None, None)
            return failed, json.loads(storyboard._panel_qa_path(png).read_text(encoding='utf-8'))

    def test_an_api_failure_costs_one_attempt_and_is_recorded(self):
        failing = {'needs_refinement': True, 'fidelity': 6, 'refinement_prompt': 'fix'}
        calls = []

        def refine(project):
            def run(*args, **kwargs):
                calls.append(1)
                if len(calls) == 1:
                    raise RuntimeError('504 Gateway Timeout')
                _png(project.refined_dir / '001_01_static_refined.png', (1, 0, 0))
                return 'regen'
            return run

        failed, record = self._run(refine, [dict(failing), {'needs_refinement': False, 'fidelity': 9}])
        self.assertEqual((failed, len(calls), record['status']), (0, 2, 'passed'))
        self.assertEqual(record['refine_errors'], [{'attempt': 1, 'error': '504 Gateway Timeout'}])

    def test_failing_every_attempt_ends_failed(self):
        failing = {'needs_refinement': True, 'fidelity': 6, 'refinement_prompt': 'fix'}

        def refine(project):
            def run(*args, **kwargs):
                raise RuntimeError('down')
            return run

        failed, record = self._run(refine, [dict(failing)])
        self.assertEqual((failed, record['status'], record['attempts']), (1, 'failed', 3))
        self.assertEqual([e['attempt'] for e in record['refine_errors']], [1, 2])


if __name__ == '__main__':
    unittest.main()


class RegenBriefTests(unittest.TestCase):
    """Billionaire-fresh S2P4: 'Re-render as a Close-Up… Remove Ruslan-Vikontov entirely from the frame. Remove the
    foreground steering wheel…' went to a fresh render that never saw the panel, last in a long prompt."""
    BLOCK = ("VEHICLE BLOCKING\nShot size: CU: face and the top of the shoulders fill the frame.\n"
             "- Alisa [blue mannequin] — rear left seat (behind the driver): frame-center; head: face toward the camera.\n"
             "- Ruslan-Vikontov — front passenger seat: out of frame — do not draw this person.\n")

    def test_end_states_only_the_block_first(self):
        from lib.studio.editor import regen_brief
        brief = regen_brief({'must': ['Re-render as a Close-Up (CU) from the rear-view mirror.',
                                      'Alisa sits in the rear row, her own side window on frame-right.',
                                      'Remove the foreground steering wheel.',
                                      'Alisa shown at CU instead of a medium shot'],
                             'not_in_frame': ['Ruslan-Vikontov']}, self.BLOCK)
        lines = brief.splitlines()
        self.assertEqual(lines[1], '- Shot size: CU: face and the top of the shoulders fill the frame.')
        self.assertIn('- Alisa sits in the rear row, her own side window on frame-right.', lines)
        self.assertEqual(lines[-1], 'NOT IN THE FRAME: Ruslan-Vikontov; the foreground steering wheel.')
        self.assertNotRegex(brief, r'(?i)re-render|remove|instead of')

    def test_a_wrong_place_is_no_absence(self):
        """Billionaire-fresh S1P8: not_in_frame 'Ruslan-Vikontov seated in the rear row' for a Ruslan the frame shows."""
        from lib.studio.editor import regen_brief
        block = self.BLOCK.replace('- Ruslan-Vikontov — front passenger seat: out of frame — do not draw this person.',
                                   '- Ruslan-Vikontov [red mannequin] — front passenger seat: frame-left; head: in profile')
        brief = regen_brief({'must': [], 'not_in_frame': ['Ruslan-Vikontov seated in the rear row', 'the steering wheel']}, block)
        self.assertTrue(brief.endswith('NOT IN THE FRAME: the steering wheel.'))

    def test_the_seat_gate_writes_the_seat_as_an_end_state(self):
        from lib.studio.qa_gate import apply_seat_gate
        r = apply_seat_gate({'seats_seen': [{'name': 'Alisa', 'row': 'rear', 'window': 'frame-left', 'seat_faces': 'camera'}],
                             'must': []}, {'Alisa': ('rear', 'frame-right', 'camera')})
        self.assertEqual(r['must'], ['Alisa sits in the rear row, their own side window on frame-right, in a seat facing '
                                     'the camera (every seat faces the hood).'])

    def test_the_re_render_reads_the_brief_first_and_last(self):
        from lib.studio import editor
        llm = mock.Mock()
        with mock.patch('lib.studio.artist._build_panel_prompt', return_value='PANEL'), \
                mock.patch('lib.studio.artist._panel_image_size', return_value='1K'):
            editor._regenerate_t2i(llm, {}, {}, 'static', [], '9:16', brief='MUST: x\n- y')
        prompt = llm.make_image.call_args.args[0]
        self.assertTrue(prompt.startswith('MUST: x\n- y\n\nPANEL'))
        self.assertIn('check every MUST line', prompt.splitlines()[-1])


class SceneLockTests(unittest.TestCase):
    """Two runs on one scene: the second skips it; other scenes are free."""

    def test_a_held_scene_is_refused_and_released_after(self):
        import subprocess
        import sys as _sys
        with tempfile.TemporaryDirectory() as d:
            holder = subprocess.Popen(
                [_sys.executable, '-c', 'import fcntl,sys,time; f=open(sys.argv[1],"w"); '
                 'fcntl.flock(f, fcntl.LOCK_EX); print("held", flush=True); time.sleep(30)',
                 str(Path(d) / '.scene_001.lock')], stdout=subprocess.PIPE, text=True)
            try:
                holder.stdout.readline()
                with storyboard._scene_lock(Path(d), 1) as held:
                    self.assertFalse(held)
                with storyboard._scene_lock(Path(d), 2) as held:
                    self.assertTrue(held)
            finally:
                holder.kill()
                holder.wait()
            with storyboard._scene_lock(Path(d), 1) as held:
                self.assertTrue(held)
