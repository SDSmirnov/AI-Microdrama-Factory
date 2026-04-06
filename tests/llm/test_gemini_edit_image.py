"""Gemini edit image behavior."""
import tempfile
import types as pytypes
import unittest
from pathlib import Path
from unittest import mock
from PIL import Image
from lib.llm.gemini import GeminiLLM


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
