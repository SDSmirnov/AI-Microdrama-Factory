"""Prompts voiceover rules behavior."""
import unittest
from lib.core.prompts import ARC_CEILING, VO_FROM_SOURCE, load_prompts


class VoiceoverRuleTests(unittest.TestCase):
    def test_microdrama_slots_take_the_sources_voiceover_never_a_quota(self):
        prompts, _ = load_prompts('vertical_9_16_microdrama')
        for name in ('pass1_architecture', 'screenplay_episodes', 'refinement_arc_rule'):
            text = prompts[name]
            self.assertIn(VO_FROM_SOURCE, text, name)
            self.assertNotIn('{{VO_FROM_SOURCE}}', text, name)
            self.assertNotRegex(text, r'(?i)voiceover mandatory|VO mandatory|hard failure if empty', name)
        for name in ('pass1_architecture', 'screenplay_episodes'):
            self.assertIn(ARC_CEILING, prompts[name], name)

    def test_every_vertical_style_voices_the_source(self):
        for style in ('vertical_9_16_generic', 'vertical_9_16_long_arc', 'vertical_9_16_microdrama'):
            prompts, _ = load_prompts(style)
            self.assertIn(VO_FROM_SOURCE, prompts['pass3_motion_audio'], style)
            self.assertNotIn('Never narrates the obvious', prompts['screenplay'], style)
