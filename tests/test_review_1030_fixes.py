"""Regressions from the 2026-11-30 code review: image edits, paid video jobs, panel prompts, judges."""
import sys
import tempfile
import types as pytypes
import unittest
from pathlib import Path
from unittest import mock

import requests
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lib.llm.base as base_mod
import lib.llm.openrouter as or_mod
from lib.llm.gemini import GeminiLLM
from lib.llm.openrouter import OpenRouterLLM


def _png(path: Path) -> Path:
    Image.new('RGB', (4, 4)).save(path)
    return path


class GeminiEditImageTests(unittest.TestCase):
    """The SDK sends a bare str as text: str paths must reach it as images."""

    def _edit(self, src, refs):
        llm = GeminiLLM(api_key='k')
        sent = {}

        def fake_generate(model, contents, config):
            sent['contents'] = list(contents)
            part = pytypes.SimpleNamespace(inline_data=pytypes.SimpleNamespace(data=b'png'))
            return pytypes.SimpleNamespace(parts=[part])

        with mock.patch.object(llm.client.models, 'generate_content', side_effect=fake_generate):
            self.assertEqual(llm.edit_image(src, 'fix', refs=refs), b'png')
        return sent['contents']

    def test_str_paths_become_images_and_text_blocks_stay_text(self):
        with tempfile.TemporaryDirectory() as d:
            src, ref = _png(Path(d) / 'src.png'), _png(Path(d) / 'ref.png')
            contents = self._edit(str(src), ['# LIBRARY', str(ref)])
        self.assertEqual(contents[0], '# LIBRARY')
        self.assertIsInstance(contents[1], Image.Image)
        self.assertIsInstance(contents[2], Image.Image)

    def test_opened_images_are_closed(self):
        with tempfile.TemporaryDirectory() as d:
            contents = self._edit(_png(Path(d) / 'src.png'), [])
        with self.assertRaises(ValueError):
            contents[0].load()  # closed file

    def test_image_after_a_text_part(self):
        from lib.llm.gemini import _image_bytes
        text = pytypes.SimpleNamespace(inline_data=None)
        image = pytypes.SimpleNamespace(inline_data=pytypes.SimpleNamespace(data=b'png'))
        self.assertEqual(_image_bytes(pytypes.SimpleNamespace(parts=[text, image])), b'png')
        self.assertIsNone(_image_bytes(pytypes.SimpleNamespace(parts=None)))

    def test_judge_reasoning_effort_reaches_thinking_config(self):
        llm = GeminiLLM(api_key='k')
        llm.reasoning_effort = 'low'
        with mock.patch.object(llm.client.models, 'generate_content',
                               return_value=pytypes.SimpleNamespace(text='{}', parts=[])) as gen:
            llm.analyze_image('img', 'judge', schema={'type': 'object'})
        self.assertEqual(gen.call_args.kwargs['config']['thinking_config'], {'thinking_level': 'LOW'})


class _Resp:
    def __init__(self, payload=None, status=200, content=b''):
        self._payload, self.status_code, self.content, self.text = payload, status, content, 'body'

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f'{self.status_code} Server Error', response=self)

    def json(self):
        return self._payload


class VideoJobTests(unittest.TestCase):
    def _run(self, gets):
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        urls = []

        def fake_get(url, headers=None, timeout=None):
            urls.append((url, headers.get('Authorization')))
            return gets.pop(0)

        job = {'id': 'j', 'polling_url': 'https://openrouter.ai/api/v1/videos/j', 'status': 'pending'}
        with mock.patch.object(or_mod.requests, 'post', return_value=_Resp(job)), \
                mock.patch.object(or_mod.requests, 'get', side_effect=fake_get), \
                mock.patch.object(or_mod.time, 'sleep'), mock.patch.object(base_mod.time, 'sleep'):
            return llm.generate_video('p', b'\x89PNG', poll_interval=0), urls

    def test_transient_poll_error_does_not_lose_the_paid_job(self):
        content = 'https://openrouter.ai/api/v1/videos/j/content?index=0'
        video, urls = self._run([_Resp(status=502),
                                 _Resp({'status': 'completed', 'unsigned_urls': [content]}),
                                 _Resp(content=b'mp4')])
        self.assertEqual(video, b'mp4')
        # unsigned_urls are not presigned: the download carries the API key
        self.assertEqual(urls[-1], (content, 'Bearer sk-test'))

    def test_submit_error_keeps_the_body(self):
        llm = OpenRouterLLM(api_key='sk-test', text_model='t', image_model='')
        with mock.patch.object(or_mod.requests, 'post', return_value=_Resp(status=400)):
            with self.assertRaisesRegex(requests.HTTPError, 'body'):
                llm.generate_video('p', b'\x89PNG')


class ExtraPanelAspectTests(unittest.TestCase):
    def test_prompt_uses_the_render_aspect(self):
        from lib.studio.artist import panels
        llm = mock.Mock()
        llm.make_image.return_value = None
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(panels, '_build_ref_contents', return_value=([], [])), \
                mock.patch.object(panels, '_panel_blocking_context', return_value=('', None, False)), \
                mock.patch.object(panels, '_build_panel_prompt', return_value='p') as build:
            try:
                panels.render_extra_panel({}, {}, Path(d) / 'x.png', '16:9', mock.Mock(), llm, {}, {})
            except Exception:
                pass  # only the prompt matters here
        self.assertEqual(build.call_args.args[4], '16:9')


class RefineFallbackTests(unittest.TestCase):
    """A failed I2I edit regenerates with the blocking block and the 3D sketch."""

    def test_fallback_keeps_blocking_and_sketch(self):
        from lib.studio import editor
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
                    mock.patch('lib.studio.artist._panel_blocking_context',
                               side_effect=lambda *a, with_sketch: ('BLOCK', sketch if with_sketch else None, False)), \
                    mock.patch('lib.studio.artist._panel_image_size', return_value='1K'), \
                    mock.patch.object(editor, '_regenerate_t2i', return_value=None) as regen, \
                    self.assertRaises(RuntimeError):
                editor.refine_panel(1, 1, 'static', {}, {'image_generation': {}}, llm, project=project)
        self.assertEqual(load.call_args.args[0], ['B', 'A'])  # order kept, duplicates dropped
        self.assertEqual(regen.call_args.kwargs['anchor_context'], 'BLOCK')
        self.assertIs(regen.call_args.args[4][0], sketch)


    def test_edit_names_the_visual_ref_and_drops_disposition_under_blocking(self):
        from lib.studio import editor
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
                    mock.patch('lib.studio.artist._panel_blocking_context', return_value=('ROOM BLOCKING\n- Ann', None, False)), \
                    mock.patch('lib.studio.artist._panel_image_size', return_value='1K'), \
                    self.assertRaises(RuntimeError):
                editor.refine_panel(1, 1, 'static', {}, {'image_generation': {}}, llm, project=project)
        prompt = llm.edit_image.call_args.kwargs['prompt']
        self.assertIn('Ann-Bride:', prompt)
        self.assertNotIn('Spatial disposition', prompt)

    def test_regeneration_uses_the_panel_prompt(self):
        from lib.studio import editor
        llm = mock.Mock()
        scene = {'location': 'Hall', 'detour': 'flashback', 'setting': 'Moscow, 1985'}
        panel = {'panel_index': 1, 'visual_start': 'v', 'visual_disposition': 'Ann at [door]',
                 'state': {'actors': [{'name': 'Ann', 'visual_ref': 'Ann-Bride', 'in_frame': True}]}}
        with mock.patch('lib.studio.artist._panel_image_size', return_value='1K'):
            editor._regenerate_t2i(llm, scene, panel, 'static', [], '9:16', anchor_context='ROOM BLOCKING\n- Ann',
                                   brief='MUST: …\n- Ann stands frame-left.')
        prompt = llm.make_image.call_args.args[0]
        for part in ('Moscow, 1985', 'Ann-Bride:', '- Ann stands frame-left.'):
            self.assertIn(part, prompt)
        self.assertNotIn('Disposition:', prompt)


class AutocutJudgeTests(unittest.TestCase):
    def test_model_flag_selects_the_judge(self):
        from lib.commands import animation
        args = pytypes.SimpleNamespace(style='s', llm='gemini', model='judge-x', json='j', clips_dir='c',
                                       out_dir='o', min_fidelity=3, edge_trim=0)
        with mock.patch.object(animation, 'load_project', return_value=(mock.Mock(), None, None)), \
                mock.patch.object(animation, '_make_vision_llm') as make, \
                mock.patch.object(animation, 'run_autocut'):
            animation.cmd_autocut(args)
        self.assertEqual(make.call_args.kwargs['model'], 'judge-x')


class AtomicBytesTests(unittest.TestCase):
    def test_bytes_are_written_atomically(self):
        from lib.core.utils import atomic_write
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'clip.mp4'
            atomic_write(out, b'\x00mp4')
            self.assertEqual(out.read_bytes(), b'\x00mp4')
            self.assertEqual([f.name for f in Path(d).iterdir()], ['clip.mp4'])  # no tmp left behind


class GenServerInfoTests(unittest.TestCase):
    def test_lists_every_episode_not_just_30(self):
        import json
        import subprocess
        script = Path(__file__).resolve().parents[1] / 'web' / 'gen_server_info.py'
        with tempfile.TemporaryDirectory() as d:
            cr = Path(d) / 'cinematic_render'
            cr.mkdir()
            for name in ('001', '031', '031_refined', '120'):
                (cr / f'animation_episode_scenes_{name}.json').write_text('{}')
            subprocess.run([sys.executable, str(script)], cwd=d, check=True, capture_output=True)
            info = json.loads((Path(d) / 'web' / 'server-info.json').read_text())
        self.assertEqual(info['scene_files'], [
            {'episode': 1, 'has_refined': False, 'has_raw': True},
            {'episode': 31, 'has_refined': True, 'has_raw': True},
            {'episode': 120, 'has_refined': False, 'has_raw': True}])


if __name__ == '__main__':
    unittest.main()
