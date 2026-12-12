"""Recommended make chain: stage order and the guards that keep room views QA-gated."""
import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands import setup, storyboard
from lib.core.project import Project
from lib.studio import artist
from lib.studio.artist import ref_render

ROOT = Path(__file__).resolve().parents[1]


class _RefDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ref_dir = Path(tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir

    def write(self, name, type_, **extra):
        data = {'name': name, 'type': type_, 'visual_desc': 'Desc.', 'style_reference': '', **extra}
        path = self.ref_dir / f'{name.lower()}.json'
        path.write_text(json.dumps(data))
        return path


class RefsFilterTests(_RefDir):
    def setUp(self):
        super().setUp()
        self.write('Hold-View-From-Left-Wall', 'Room')
        self.write('Beach-View-Primary', 'Outdoor')
        self.write('Lin', 'Character')

    def _rendered(self, **kwargs):
        names = []
        with mock.patch.object(ref_render, '_render_single_ref',
                               side_effect=lambda c, *a, **k: names.append(c['name'])):
            artist.render_character_refs({}, {}, None, self.project, **kwargs)
        return sorted(names)

    def test_no_rooms_leaves_room_and_outdoor_views_to_room_views(self):
        self.assertEqual(self._rendered(no_rooms=True), ['Lin'])

    def test_types_filter(self):
        self.assertEqual(self._rendered(types={'Outdoor'}), ['Beach-View-Primary'])



class RerenderFlagTests(_RefDir):
    """A stale ref whose PNG is already loaded: success is the render's return value, not a new dict key."""

    def _rerender(self, result):
        path = self.write('Lin', 'Character', needs_regenerate=True)
        self.project.character_images['Lin'] = str(self.ref_dir / 'Lin.png')
        with mock.patch.object(ref_render, '_render_single_ref', return_value=result):
            artist.render_character_refs({}, {}, None, self.project)
        return json.loads(path.read_text())

    def test_success_clears_needs_regenerate(self):
        self.assertNotIn('needs_regenerate', self._rerender(self.ref_dir / 'Lin.png'))

    def test_failure_keeps_needs_regenerate(self):
        self.assertTrue(self._rerender(None)['needs_regenerate'])

class RoomViewsExitTests(unittest.TestCase):
    def _run(self, summary, **flags):
        args = SimpleNamespace(style='s', llm='debug', rooms='', pass_threshold=9,
                               max_attempts=1, edit_attempts=1, **flags)
        with mock.patch.object(setup, 'load_project', return_value=(Project(), {'screenplay': ''}, {})), \
                mock.patch.object(setup, '_make_vision_llm'), \
                mock.patch.object(setup, 'run_room_views', return_value=summary) as run_views:
            setup.cmd_room_views(args)
        return run_views

    def test_blocked_room_stops_the_chain(self):
        with self.assertRaises(SystemExit) as ctx:
            self._run({'rooms': {'Hold': {'error': 'VFE QA failed'}}, 'failed_vte': []})
        self.assertEqual(ctx.exception.code, 2)
        with self.assertRaises(SystemExit):
            self._run({'rooms': {'Hold': {}}, 'failed_vte': ['Hold']})

    def test_waived_vte_and_clean_runs_pass(self):
        run = self._run({'rooms': {'Hold': {}}, 'failed_vte': ['Hold']},
                        allow_unverified_vte=True)
        self.assertEqual(run.call_count, 1)
        self.assertTrue(run.call_args.kwargs['allow_unverified_vte'])
        run = self._run({'rooms': {'Hold': {}}, 'passed_vte': ['Hold'],
                         'failed_vte': []})
        self.assertEqual(run.call_count, 1)
        self.assertFalse(run.call_args.kwargs['allow_unverified_vte'])


class PanelByPanelCliTests(unittest.TestCase):
    def test_accepts_all_and_resume(self):
        parser = argparse.ArgumentParser()
        storyboard.register(parser.add_subparsers())
        args = parser.parse_args(['panel-by-panel-with-qa', 'all', '--skip-existing'])
        self.assertEqual(args.scene, 'all')
        self.assertTrue(args.skip_existing)
        self.assertEqual(args.max_attempts, 3)


class UnrenderedViewTests(unittest.TestCase):
    """Lazy room views: a panel whose view has a JSON but no PNG must stop, not render without its place."""

    def setUp(self):
        self.project = Project()
        self.project.character_info = {'Hall-View-From-Entrance': {}, 'Hall-View-From-Left-Wall': {}, 'Kerk': {}}
        self.project.character_images = {'Hall-View-From-Entrance': 'a.png', 'Kerk': 'k.png'}
        self.scenes = [{'scene_id': 1, 'panels': [
            {'location_references': ['Hall-View-From-Entrance']},
            {'location_references': ['Hall-View-From-Left-Wall', 'Never-Cast-Place']}]}]

    def test_lists_views_with_json_but_no_png(self):
        from lib.studio.artist.render_utils import unrendered_views
        self.assertEqual(unrendered_views(self.scenes, self.project), ['Hall-View-From-Left-Wall'])

    def test_require_exits_2(self):
        from lib.studio.artist.render_utils import require_rendered_views
        with self.assertRaises(SystemExit) as cm, self.assertLogs(level='ERROR') as logs:
            require_rendered_views(self.scenes, self.project)
        self.assertEqual(cm.exception.code, 2)
        self.assertIn('room-views VIEWS=used', logs.output[0])
        require_rendered_views([{'panels': self.scenes[0]['panels'][:1]}], self.project)  # all rendered: no exit


class MakefileProductionTests(unittest.TestCase):
    def test_production_stage_order(self):
        makefile = (ROOT / 'Makefile').read_text()
        body = makefile.split('\nproduction:', 1)[1].split('\n\n', 1)[0]
        stages = [line.strip() for line in body.splitlines() if '$(MAKE)' in line]
        expected = [
            'init', 'styles', 'spirit', 'bible', 'casting',
            'detail-rooms VIEWS=truth',  # the vocabulary room-plan anchors and the truth views' text
            'room-plan',
            'room-views VIEWS=truth',  # truth views + anchors: the screenplay reads anchors, not derived PNGs
            'screenplay RESUME=1',
            'positions',  # the lost and found renders dress panels from
            'detail-rooms VIEWS=used',  # then only the derived views the panels name
            'room-views VIEWS=used',  # then only the derived views the panels name
            'refs NO_ROOMS=1',  # screenplay already computes visual_disposition: no LLM disposition stages
            'panel-by-panel-with-qa SCENE=all SKIP_EXISTING=1',
        ]
        self.assertEqual([s.split('$(MAKE) ', 1)[1].split(' || ', 1)[0] for s in stages], expected)
        # a casting stop (screenplay's cards; make reports its exit 3 as 2) casts them and resumes once
        self.assertIn('$(MAKE) screenplay RESUME=1 || { ls $(REQUESTED)/*.json >/dev/null 2>&1 && '
                      '$(MAKE) cast-requested && $(MAKE) screenplay RESUME=1; }', body)
        # styles overwrites custom_prompts/: guarded to fresh projects only.
        self.assertIn('[ -f custom_prompts/style.md ] || $(MAKE) styles', body)
        # spirit overwrites the guides: written once, before the bible reads them.
        self.assertIn('[ -f custom_prompts/archivist_guide.md ] || $(MAKE) spirit', body)
        # bible reads the whole book: skipped when there are no chapter files.
        self.assertIn('[ -z "$(CHAPTERS)" ] || $(MAKE) bible', body)


if __name__ == '__main__':
    unittest.main()
