"""How attractive people are is the style's (style.md, Cast Look): a microdrama is glamorous, an action film is not."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lib.animation.prompt_builder import _style_prefix
from lib.core import prompts as prompts_mod
from lib.core.prompts import OWN_FACE, cast_look, load_prompts
from lib.studio.casting.bible_casting import entry_prompt
from tests.support import STYLES


class CastLookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.custom = Path(tmp.name)
        patch = mock.patch.object(prompts_mod, 'CUSTOM_PROMPTS_DIR', self.custom)
        patch.start()
        self.addCleanup(patch.stop)

    def look(self, style):
        return cast_look(load_prompts(style)[0]['style'])

    def test_each_style_states_its_own(self):
        for style in STYLES:
            self.assertTrue(self.look(style).startswith('CAST: '), style)
        for style in ('vertical_9_16_microdrama', 'vertical_9_16_long_arc'):
            self.assertIn('Glamorous and distinctive', self.look(style))
        for style in ('action_movie_9_16', 'action_movie_16_9_wide'):
            self.assertIn('not models', self.look(style))

    def test_a_projects_style_wins_and_one_without_the_section_takes_the_presets(self):
        custom = self.custom / 'style.md'
        custom.write_text('# S\n\n## Atmosphere\nGrim.\n')
        style = load_prompts('vertical_9_16_microdrama')[0]['style']
        self.assertIn('Grim.', style)
        self.assertIn('Glamorous and distinctive', cast_look(style))
        custom.write_text('# S\n\n## Cast Look\nCAST: Plain clerks.\n\n## Atmosphere\nGrim.\n')
        self.assertEqual(self.look('vertical_9_16_microdrama'), 'CAST: Plain clerks.')

    def test_casting_gets_it_for_people_only_and_a_clip_never(self):
        prompts = load_prompts('action_movie_16_9_wide')[0]
        bible = {'entities': {}, 'chapters': [], 'periods': []}
        entity = {'key': 'x', 'ref_name': 'X', 'type': 'Character', 'role': 'A clerk.', 'chapters': [], 'refs': [],
                  'features': [], 'variants': [], 'aliases': [], 'visual_desc': '', 'periods': [], 'conflicts': []}
        person = entry_prompt(bible, entity, [], prompts, [])
        self.assertIn(cast_look(prompts['style']), person)
        self.assertIn(OWN_FACE, person)
        self.assertNotIn('## CAST LOOK', entry_prompt(bible, {**entity, 'type': 'Object'}, [], prompts, []))
        self.assertNotIn('CAST:', _style_prefix(prompts))

    def test_no_style_beautifies_a_close_up(self):
        for style in STYLES:
            imagery = load_prompts(style)[0]['imagery']
            self.assertNotIn('dewy', imagery, style)
            self.assertIn("style's CAST line", imagery, style)
