"""A portrait shows the face its card describes (portrait_critic): Billionaire's Alisa lost a hooked nose to a pretty one."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from lib.core.project import Project
from lib.commands import setup
from lib.studio.artist.ref_render import KEEP_FACE, render_character_refs
from lib.studio.qa.portrait_critic import missing_traits, worth_a_render

NOSE = {'trait': 'nose', 'card': 'prominent hooked nose', 'portrait': 'small straight nose'}
HAIR = {'trait': 'hair', 'card': 'ash-blond hair', 'portrait': 'black hair'}
EYES = {'trait': 'eyes', 'card': 'amber eyes', 'portrait': 'grey eyes'}
PROMPTS = {'style': '# S\n\n## Cast Look\nCAST: Real people.\n\n## Technical\nRENDER: 2K\n'}


def _png(colour):
    path = Path(tempfile.mkstemp(suffix='.png')[1])
    Image.new('RGB', (90, 120), colour).save(path)
    data = path.read_bytes()
    path.unlink()
    return data


class _LLM:
    """Renders red, then blue; answers each check with the next verdict."""

    def __init__(self, *verdicts):
        self.verdicts, self.renders, self.checks = list(verdicts), [], []

    def make_image(self, prompt, refs=None, aspect_ratio=None, image_size=None):
        self.renders.append(prompt)
        return _png(('red', 'blue')[len(self.renders) - 1])

    def analyze_image(self, image=None, prompt=None, schema=None):
        self.checks.append(prompt)
        verdict = self.verdicts.pop(0)
        if isinstance(verdict, Exception):
            raise verdict
        return {'missing': verdict} if isinstance(verdict, list) else verdict


class PortraitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def render(self, *verdicts, **card):
        path = self.dir / 'alisa.json'
        path.write_text(json.dumps({'name': 'Alisa', 'type': 'Character', 'visual_desc': 'A hooked nose.', **card}))
        llm = _LLM(*verdicts)
        render_character_refs(PROMPTS, {}, llm, Project(output_dir=self.dir, ref_dir=self.dir, panels_dir=self.dir),
                              judge=llm)
        with Image.open(self.dir / 'alisa.png') as img:
            colour = 'red' if img.convert('RGB').getpixel((5, 5))[0] else 'blue'
        self.assertEqual([p.name for p in self.dir.glob('*.png')], ['alisa.png'])  # no retake left behind
        return llm, colour, json.loads(path.read_text())

    def test_a_faithful_portrait_is_kept_and_told_the_cast_look(self):
        llm, colour, card = self.render([])
        self.assertEqual((len(llm.renders), colour), (1, 'red'))
        self.assertIn('Real people.', llm.renders[0])
        self.assertIn(KEEP_FACE, llm.renders[0])
        self.assertNotIn('silver-haired', llm.renders[0])  # it would be drawn
        self.assertNotIn('portrait_missing', card)

    def test_a_lost_trait_is_rendered_once_more_with_the_correction(self):
        llm, colour, card = self.render([NOSE], [], needs_regenerate=True, portrait_missing=[HAIR])
        self.assertEqual((len(llm.renders), colour), (2, 'blue'))
        self.assertIn('prominent hooked nose (not small straight nose)', llm.renders[1])
        self.assertFalse({'portrait_missing', 'needs_regenerate'} & set(card))

    def test_a_worse_or_unjudged_retake_is_dropped_and_the_loss_noted(self):
        for second in ([NOSE, HAIR], RuntimeError('503')):
            llm, colour, card = self.render([NOSE], second, needs_regenerate=True)
            self.assertEqual((len(llm.renders), colour, card['portrait_missing']), (2, 'red', [NOSE]))

    def test_eye_colour_alone_is_noted_not_rendered(self):
        llm, _, card = self.render([EYES])
        self.assertEqual((len(llm.renders), card['portrait_missing']), (1, [EYES]))
        self.assertFalse(worth_a_render(None))

    def test_a_variation_is_not_judged(self):
        self.assertEqual(self.render(character_ref='Base')[0].checks, [])

    def test_refs_judges_portraits_with_the_vision_model(self):
        with mock.patch.object(setup, '_make_vision_llm', return_value='judge'), mock.patch.object(setup, '_make_llm'), \
                mock.patch.object(setup, 'load_project', return_value=(mock.Mock(), {'screenplay': ''}, {})), \
                mock.patch.object(setup, 'render_character_refs') as render:
            setup.cmd_refs(SimpleNamespace(llm='openrouter', style='x'))
        self.assertEqual(render.call_args.kwargs['judge'], 'judge')

    def test_an_unusable_verdict_is_no_verdict(self):
        path = self.dir / 'x.png'
        path.write_bytes(_png('red'))
        for reply in ({}, 'fine', RuntimeError('429')):
            self.assertIsNone(missing_traits(_LLM(reply), path, 'card'))
        self.assertEqual(missing_traits(_LLM([NOSE, {'trait': 'shoes'}, 'x']), path, 'card'), [NOSE])
