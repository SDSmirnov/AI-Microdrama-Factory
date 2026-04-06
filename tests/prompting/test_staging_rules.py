"""Shared rules every style's passes carry: intimacy and minors, riders, gravity, a body as its card says."""
import unittest

from lib.core.project import load_project
from lib.core.prompts import BODY_AS_CARD, GRAVITY, INTIMACY, MOUNTED
from lib.studio.casting.bible_casting import _cast_look_block
from lib.studio.qa.qa_gate import CRITICAL_TAGGING
from tests.support import STYLES


class StagingRuleTests(unittest.TestCase):
    def test_every_style_carries_them(self):
        for style in STYLES:
            _, prompts, _ = load_project(style=style)
            for name, rules in (('pass1_architecture', [INTIMACY]), ('pass1a_state', [MOUNTED, GRAVITY]),
                                ('pass2_visual', [INTIMACY])):
                for rule in rules:
                    self.assertEqual(prompts[name].count(rule), 1, (style, name, rule[:12]))

    def test_no_minor_is_staged_undressed_or_seductive_whatever_the_source(self):
        self.assertIn('never in a sexual, seductive or undressed staging', INTIMACY)
        self.assertIn(INTIMACY, _cast_look_block({'type': 'Character'}, {}))

    def test_the_judge_never_fails_a_missing_finger_the_card_states(self):
        self.assertIn(BODY_AS_CARD, CRITICAL_TAGGING)
        self.assertIn('its absence is correct', CRITICAL_TAGGING)
