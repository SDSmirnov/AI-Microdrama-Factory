"""Artist panel render behavior."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from lib.core.project import Project
from lib.studio.artist.panels import _build_panel_prompt, _render_single_panel, render_extra_panel
from lib.studio.artist.ref_render import _render_single_ref
from lib.studio.artist.render_utils import _run_render_tasks


def _tmpdir(case):
    path = Path(tempfile.mkdtemp())
    case.addCleanup(shutil.rmtree, path, ignore_errors=True)
    return path


class _FakeImageLLM:
    def __init__(self):
        self.calls = []

    def make_image(self, prompt, refs=None, aspect_ratio=None, image_size=None):
        self.calls.append({'prompt': prompt, 'refs': refs, 'image_size': image_size})
        return b'png-bytes'


def _panel():
    return {'panel_index': 1, 'visual_start': 'MS 50mm eye-level cam@entrance-door',
            'references': [], 'location_references': [], 'state': {'actors': []}}


class PanelRenderConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = _tmpdir(self)
        self.project = Project(output_dir=self.tmp, ref_dir=self.tmp / 'refs', panels_dir=self.tmp / 'panels')
        self.project.ensure_dirs()
        self.llm = _FakeImageLLM()
        self.config = {'image_generation': {'image_size': '4K'}}

    def test_single_panel_is_written_at_configured_size(self):
        _render_single_panel({'location': 'Office'}, _panel(), 1, 'static', '9:16',
                                    self.project, self.llm, {}, self.config)
        self.assertTrue((self.project.panels_dir / '001_01_static.png').exists())
        self.assertEqual(self.llm.calls[0]['image_size'], '4K')

    def test_an_existing_panel_is_kept_unless_forced(self):
        args = ({'location': 'Office'}, _panel(), 1, 'static', '9:16', self.project, self.llm, {}, self.config)
        self.assertTrue(_render_single_panel(*args))
        self.assertFalse(_render_single_panel(*args))
        self.assertTrue(_render_single_panel(*args, force=True))
        self.assertEqual(len(self.llm.calls), 2)

    def test_extra_panel_is_written_at_configured_size(self):
        out = self.tmp / 'extra' / '001_4_5_static.png'
        render_extra_panel({'location': 'Office'}, _panel(), out, '9:16',
                                  self.project, self.llm, {}, self.config)
        self.assertTrue(out.exists())
        self.assertEqual(self.llm.calls[0]['image_size'], '4K')


class RenderFailuresAreReported(unittest.TestCase):
    def test_crashed_task_is_logged_and_others_finish(self):
        done = []

        def render(task):
            if task == 2:
                raise KeyError('pose')
            done.append(task)

        with self.assertLogs('lib.studio.artist', level='ERROR') as logs:
            _run_render_tasks(render, [1, 2, 3], lambda t: f'panel {t}', workers=2)
        self.assertEqual(sorted(done), [1, 3])
        self.assertTrue(any('Render crashed for panel 2' in m for m in logs.output))
        self.assertTrue(any('1/3 render task(s) crashed' in m for m in logs.output))

    def test_actor_with_missing_fields_still_builds_a_prompt(self):
        panel = {'panel_index': 1, 'visual_start': 'MS', 'state': {'actors': [
            {'name': 'Anna', 'in_frame': True, 'pose': 'standing', 'gaze_target': None},
            {'name': 'Mike'},
        ]}}
        prompt = _build_panel_prompt({'location': 'Office'}, panel, 'static', {})
        self.assertIn('Actors: Anna: standing.', prompt)
        self.assertNotIn('None', prompt)
        self.assertNotIn('Mike', prompt)

    def test_lean_panel_prompt_puts_the_panel_first_and_drops_unused_sections(self):
        prompts = {'style': '# Style\n## Rendering Style\nfilm grain\n## Shot-Scale Palette\nWS, MS',
                   'imagery': '## Grid Layout\n{grid_layout}\n## Composition Rules\nthirds',
                   'setting': '## Setting\nspace station\n## Screenplay Rules - IMPORTANT\nno jump cuts'}
        panel = {'panel_index': 1, 'visual_start': 'Anna at the desk.'}
        full = _build_panel_prompt({'location': 'Office'}, panel, 'static', prompts)
        with mock.patch.dict(os.environ, {'AI_PANEL_PROMPT': 'lean'}):
            lean = _build_panel_prompt({'location': 'Office'}, panel, 'static', prompts)
        self.assertLess(full.index('film grain'), full.index('Anna at the desk.'))
        self.assertLess(lean.index('Anna at the desk.'), lean.index('film grain'))
        for kept in ('thirds', 'space station', '# Style'):
            self.assertIn(kept, lean)
        for gone in ('One panel only', 'no jump cuts'):
            self.assertIn(gone, full)
            self.assertNotIn(gone, lean)
        self.assertIn('WS, MS', lean)  # no blocking block: the palette stays
        with mock.patch.dict(os.environ, {'AI_PANEL_PROMPT': 'lean'}):
            blocked = _build_panel_prompt({'location': 'Office'}, panel, 'static', prompts,
                                                 anchor_context='ROOM BLOCKING ...')
        self.assertNotIn('WS, MS', blocked)

    def test_panel_prompt_drops_the_lines_of_whom_the_blocking_framed_out(self):
        """Sevens S6P2: Pass 2 drew the arena attendants 30 m off into an MS of the duel; the clip dropped them, the
        image prompt kept them."""
        panel = {'panel_index': 2, 'visual_start': 'MS 35mm\nSwordsman: frame-right MG, standing\n'
                 'Arena-Attendant: frame-left BG, standing\nBG: pale sand', 'state': {'actors': [
                     {'name': 'Swordsman', 'in_frame': True}, {'name': 'Arena-Attendant', 'in_frame': False}]}}
        prompt = _build_panel_prompt({'location': 'Arena'}, panel, 'start', {})
        self.assertIn('Swordsman: frame-right MG', prompt)
        self.assertIn('BG: pale sand', prompt)
        self.assertNotIn('Arena-Attendant', prompt)

    def test_panel_prompt_forbids_printing_reference_ids(self):
        prompt = _build_panel_prompt({'location': 'Office'}, {'panel_index': 1}, 'static', {})
        self.assertIn('never print them', prompt)


class EntranceViewQACorrections(unittest.TestCase):
    def test_vfe_render_applies_qa_corrections(self):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp / 'panels')
        llm = _FakeImageLLM()
        _render_single_ref({'name': 'Office-View-From-Entrance', 'type': 'Room',
                                   'visual_desc': 'grey office',
                                   'qa_corrections': ['remove the second door']}, {}, project, llm)
        self.assertIn('remove the second door', llm.calls[0]['prompt'])

    def test_room_light_comes_from_its_description(self):
        """A night bar lit by neon must not be flattened by a studio-light clause."""
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp / 'panels')
        llm = _FakeImageLLM()
        _render_single_ref({'name': 'Bar-View-From-Entrance', 'type': 'Room',
                                   'visual_desc': 'night bar lit by red neon'}, {}, project, llm)
        prompt = llm.calls[0]['prompt']
        self.assertNotIn('studio lighting', prompt)
        self.assertIn('LIGHTING exactly as described', prompt)
