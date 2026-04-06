"""Prompts violence staging behavior."""
import unittest
from lib.core.prompts import load_prompts


class PromptTests(unittest.TestCase):
    def test_every_style_stages_violence_against_a_child_around_the_blow(self):
        for style in ('vertical_9_16_microdrama', 'vertical_9_16_long_arc', 'vertical_9_16_generic',
                      'action_movie_9_16', 'action_movie_16_9_wide'):
            prompts, _ = load_prompts(style)
            self.assertIn('VIOLENCE AGAINST A CHILD', prompts['pass1_architecture'], style)
