"""Editor refine fallback behavior."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image


def _png(path: Path) -> Path:
    Image.new('RGB', (4, 4)).save(path)
    return path


class RefineFallbackTests(unittest.TestCase):
    """A failed I2I edit regenerates with the blocking block and the 3D sketch."""

    def test_fallback_keeps_blocking_and_sketch(self):
        from lib.studio.qa import editor
        with tempfile.TemporaryDirectory() as d:
            project = mock.Mock(panels_dir=Path(d), refined_dir=Path(d) / 'refined', ref_dir=Path(d),
                                character_images={})
            _png(Path(d) / '001_01_static.png')
            panel = {'panel_index': 1, 'references': ['B', 'A', 'B'], 'visual_start': 'v'}
            sketch = Image.new('RGB', (2, 2))
            llm = mock.Mock()
            llm.edit_image.side_effect = RuntimeError('edit down')
            with mock.patch.object(editor, 'find_scene_panel', return_value={'scene': {'scene_id': 1}, 'panel': panel}), \
                    mock.patch.object(editor, 'load_character_references',
                                      return_value=(['img'], ['B', 'A'], [])) as load, \
                    mock.patch('lib.studio.qa.editor._panel_blocking_context',
                               side_effect=lambda *a, with_sketch: ('BLOCK', sketch if with_sketch else None, False)), \
                    mock.patch('lib.studio.qa.editor._panel_image_size', return_value='1K'), \
                    mock.patch.object(editor, '_regenerate_t2i', return_value=None) as regen, \
                    self.assertRaises(RuntimeError):
                editor.refine_panel(1, 1, 'static', {}, {'image_generation': {}}, llm, project=project)
        self.assertEqual(load.call_args.args[0], ['B', 'A'])  # order kept, duplicates dropped
        self.assertEqual(regen.call_args.kwargs['anchor_context'], 'BLOCK')
        self.assertIs(regen.call_args.args[4][0], sketch)

    def test_an_existing_refined_panel_opens_no_image(self):
        from lib.studio.qa import editor
        with tempfile.TemporaryDirectory() as d:
            project = mock.Mock(panels_dir=Path(d), refined_dir=Path(d) / 'refined', ref_dir=Path(d),
                                character_images={})
            _png(Path(d) / '001_01_static.png')
            (Path(d) / 'refined').mkdir()
            _png(Path(d) / 'refined' / '001_01_static_refined.png')
            panel = {'panel_index': 1, 'references': ['A'], 'visual_start': 'v'}
            with mock.patch.object(editor, 'find_scene_panel', return_value={'scene': {'scene_id': 1}, 'panel': panel}), \
                    mock.patch.object(editor, 'load_character_references') as load, \
                    mock.patch.object(editor.Image, 'open') as opened:
                self.assertTrue(editor.refine_panel(1, 1, 'static', {}, {'image_generation': {}}, mock.Mock(),
                                                    project=project))
        load.assert_not_called()
        opened.assert_not_called()

    def test_edit_names_the_visual_ref_and_drops_disposition_under_blocking(self):
        from lib.studio.qa import editor
        with tempfile.TemporaryDirectory() as d:
            project = mock.Mock(panels_dir=Path(d), refined_dir=Path(d) / 'refined', ref_dir=Path(d),
                                character_images={})
            _png(Path(d) / '001_01_static.png')
            panel = {'panel_index': 1, 'references': ['A'], 'visual_start': 'v', 'visual_disposition': 'Ann at [door]',
                     'state': {'actors': [{'name': 'Ann', 'visual_ref': 'Ann-Bride', 'in_frame': True}]}}
            llm = mock.Mock()
            llm.edit_image.return_value = None
            with mock.patch.object(editor, 'find_scene_panel', return_value={'scene': {'scene_id': 1}, 'panel': panel}), \
                    mock.patch.object(editor, 'load_character_references', return_value=(['img'], ['A'], [])), \
                    mock.patch('lib.studio.qa.editor._panel_blocking_context', return_value=('ROOM BLOCKING\n- Ann', None, False)), \
                    mock.patch('lib.studio.qa.editor._panel_image_size', return_value='1K'), \
                    self.assertRaises(RuntimeError):
                editor.refine_panel(1, 1, 'static', {}, {'image_generation': {}}, llm, project=project)
        prompt = llm.edit_image.call_args.kwargs['prompt']
        self.assertIn('Ann-Bride:', prompt)
        self.assertNotIn('Spatial disposition', prompt)

    def test_regeneration_uses_the_panel_prompt(self):
        from lib.studio.qa import editor
        llm = mock.Mock()
        scene = {'location': 'Hall', 'detour': 'flashback', 'setting': 'Moscow, 1985'}
        panel = {'panel_index': 1, 'visual_start': 'v', 'visual_disposition': 'Ann at [door]',
                 'state': {'actors': [{'name': 'Ann', 'visual_ref': 'Ann-Bride', 'in_frame': True}]}}
        with mock.patch('lib.studio.qa.editor._panel_image_size', return_value='1K'):
            editor._regenerate_t2i(llm, scene, panel, 'static', [], '9:16', anchor_context='ROOM BLOCKING\n- Ann',
                                   brief='MUST: …\n- Ann stands frame-left.')
        prompt = llm.make_image.call_args.args[0]
        for part in ('Moscow, 1985', 'Ann-Bride:', '- Ann stands frame-left.'):
            self.assertIn(part, prompt)
        self.assertNotIn('Disposition:', prompt)
