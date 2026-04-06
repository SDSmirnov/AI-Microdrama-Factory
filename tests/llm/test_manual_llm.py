"""ManualLLM: temp images saved for an exchange are removed once it is answered."""
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from PIL import Image

from lib.llm import manual


class TempImageTests(unittest.TestCase):
    def test_attached_images_are_deleted_after_the_answer(self):
        answer = Path(tempfile.mkdtemp()) / 'answer.png'
        Image.new('RGB', (2, 2)).save(answer)
        shown = []
        with mock.patch.object(manual, '_display', lambda title, body: shown.append(body)), \
                mock.patch.object(sys, 'stdin', io.StringIO(f'{answer}\n')), \
                mock.patch.object(sys, 'stdout', io.StringIO()):
            manual.ManualLLM().make_image('a lamp', refs=[Image.new('RGB', (2, 2))])
        temp = re.search(r'→ (\S+manual_ref_\S+\.png)', shown[0])[1]
        self.assertFalse(Path(temp).exists())


class RepeatedImageTests(unittest.TestCase):
    def answer(self, *paths):
        with mock.patch.object(manual, '_display', lambda *_: None), mock.patch.object(sys, 'stdout', io.StringIO()), \
                mock.patch.object(sys, 'stdin', io.StringIO(''.join(f'{p}\n' for p in paths))):
            return manual.ManualLLM().make_image('a church')

    def test_the_previous_picture_given_again_is_asked_about_once(self):
        folder = Path(tempfile.mkdtemp())
        studio, church = folder / 'studio.png', folder / 'church.png'
        studio.write_bytes(b'studio')
        church.write_bytes(b'church')
        with mock.patch.object(manual, '_last_image', ''):
            self.assertEqual(b'studio', self.answer(studio))
            self.assertEqual(b'church', self.answer(studio, church))
            self.assertEqual(b'church', self.answer(church, church))  # meant: entered twice
