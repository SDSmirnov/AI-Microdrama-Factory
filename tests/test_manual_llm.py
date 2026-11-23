"""ManualLLM: temp images saved for an exchange are removed once it is answered."""
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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


if __name__ == '__main__':
    unittest.main()
