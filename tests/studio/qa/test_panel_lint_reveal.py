"""Panel lint reveal behavior."""
import unittest
from lib.core import style_limits
from lib.studio.qa import panel_lint


def p1(*panels):  # (hook_type, scale, primary, secondary)
    return {'panels': [{'panel_index': i, 'hook_type': h, 'scale': s, 'drama_requirements': {
        'shot_scale': s, 'focus_priority': {'primary_target': a, 'secondary_target': b}}}
        for i, (h, s, a, b) in enumerate(panels, 1)]}


PEOPLE = {'Republican-Sniper', 'Enemy-Sniper'}


def who(name):
    return name if name in PEOPLE else None


class RevealReactionTests(unittest.TestCase):
    """Sniper S4: P5 revealed the corpse, P6 (last) framed the corpse's face again; the hero's was never shown."""

    def test_reveal_followed_by_the_revealed_face_fails(self):
        scene = p1(('revelation', 'MS', 'Enemy-Sniper', 'Republican-Sniper'), ('scene_close', 'CU', 'Enemy-Sniper', 'Republican-Sniper'))
        [issue] = panel_lint.reveal_issues(scene, 4, who)
        self.assertEqual(issue.panel_index, 1)
        self.assertIn('Republican-Sniper', issue.message)

    def test_reaction_on_the_recogniser_passes(self):
        scene = p1(('revelation', 'MS', 'Enemy-Sniper', 'Republican-Sniper'), ('emotional_beat', 'CU', 'Republican-Sniper', None))
        self.assertEqual(panel_lint.reveal_issues(scene, 4, who), [])

    def test_a_revealed_thing_needs_a_face_after_it(self):
        self.assertTrue(panel_lint.reveal_issues(p1(('cold_open/revelation', 'ECU', 'Letter', None)), 1, who))
        self.assertTrue(panel_lint.reveal_issues(p1(('revelation', 'ECU', 'Letter', None), ('action', 'WS', 'Republican-Sniper', None)), 1, who))
        self.assertEqual(panel_lint.reveal_issues(p1(('revelation', 'ECU', 'Letter', None), ('action', 'MCU', 'Enemy-Sniper', None)), 1, who), [])

    def test_a_close_shot_of_someone_realising_is_its_own_reaction(self):
        self.assertEqual(panel_lint.reveal_issues(p1(('revelation', 'CU', 'Republican-Sniper', 'Letter')), 1, who), [])

    def test_captions_off_need_a_line_at_the_reveal_or_its_reaction(self):
        scene = p1(('revelation', 'MS', 'Enemy-Sniper', 'Republican-Sniper'), ('emotional_beat', 'CU', 'Republican-Sniper', None))
        silent = {'panels': [{'panel_index': 1, 'dialogue': '', 'voiceover': ''}, {'panel_index': 2, 'dialogue': '', 'voiceover': ''}]}
        spoken = {'panels': [{'panel_index': 1, 'dialogue': ''}, {'panel_index': 2, 'voiceover': 'Мой брат.'}]}
        try:
            style_limits.configure({'captions': {'enabled': False}})
            self.assertEqual(len(panel_lint.reveal_speech_issues(silent, scene, 4)), 1)
            self.assertEqual(panel_lint.reveal_speech_issues(spoken, scene, 4), [])
            style_limits.configure({'captions': {'enabled': True}})
            self.assertEqual(panel_lint.reveal_speech_issues(silent, scene, 4), [])
        finally:
            style_limits.configure(None)

    def test_every_style_states_the_rule_and_the_line_with_captions_off(self):
        from lib.core.prompts import REVEAL_LINE, REVEAL_REACTION, load_prompts
        for style in ('vertical_9_16_generic', 'vertical_9_16_long_arc', 'vertical_9_16_microdrama',
                      'action_movie_9_16', 'action_movie_16_9_wide'):
            prompts, config = load_prompts(style)
            self.assertFalse(config['captions']['enabled'], style)
            self.assertIn(REVEAL_REACTION + REVEAL_LINE, prompts['pass1_architecture'], style)
            self.assertNotIn('{{REVEAL_REACTION}}', prompts['pass1_architecture'], style)
