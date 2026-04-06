"""Artist ref variations behavior."""
import shutil
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from lib.core.project import Project
from lib.studio.artist.ref_render import _render_single_ref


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


class VariationIdentityLabel(unittest.TestCase):
    def _labels(self, char):
        tmp = _tmpdir(self)
        project = Project(output_dir=tmp, ref_dir=tmp, panels_dir=tmp / 'panels')
        Image.new('RGB', (4, 4)).save(tmp / 'alisa.png')  # safe_name() lowercases ref files
        llm = _FakeImageLLM()
        _render_single_ref(char, {}, project, llm)
        return [r for r in llm.calls[0]['refs'] if isinstance(r, str)], llm.calls[0]['prompt']

    def test_variation_parent_is_an_identity_anchor(self):
        labels, prompt = self._labels({'name': 'Alisa-Gown', 'type': 'Character', 'visual_desc': 'gown',
                                       'style_reference': 'Alisa', 'character_ref': 'Alisa'})
        self.assertIn('SAME PERSON', labels[0])
        self.assertIn('Full-height figure', prompt)
        self.assertIn('no character sheet', prompt)
        self.assertNotIn('Close-up', prompt)

    def test_plain_style_reference_keeps_style_label(self):
        labels, prompt = self._labels({'name': 'Desk-Lamp', 'type': 'Object', 'visual_desc': 'lamp',
                                       'style_reference': 'Alisa'})
        self.assertIn('Visual style reference', labels[0])
        self.assertIn('The whole object in frame', prompt)
        self.assertNotIn('expression', prompt)
