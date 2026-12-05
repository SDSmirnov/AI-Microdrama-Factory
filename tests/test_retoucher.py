import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.retoucher import edit_image


class EditImageTests(unittest.TestCase):
    def test_aspect_ratio_and_size_reach_the_backend(self):
        calls = []

        class LLM:
            def edit_image(self, src, prompt, refs=None, aspect_ratio=None, image_size=None):
                calls.append((aspect_ratio, image_size))
                return b'png'

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out.png'
            edit_image(str(out), 'make it night', ['src.png'], LLM(), aspect_ratio='9:16', image_size='2K')
            self.assertEqual(out.read_bytes(), b'png')
        self.assertEqual(calls, [('9:16', '2K')])


if __name__ == '__main__':
    unittest.main()
