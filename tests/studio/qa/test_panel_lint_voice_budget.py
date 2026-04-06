"""Panel lint voice budget behavior."""
import unittest
from lib.core import prompts as prompts_mod
from lib.core.prompts import VOICE_BUDGET, VOICE_CHARS_PER_SEC
from lib.studio.qa import panel_lint


class VoiceBudgetTests(unittest.TestCase):
    def test_one_budget_at_natural_speech(self):
        self.assertEqual(VOICE_CHARS_PER_SEC, 15)
        self.assertIn('15 characters a second', VOICE_BUDGET)
        for style in ('vertical_9_16_generic', 'action_movie_16_9_wide', 'vertical_9_16_microdrama'):
            loaded = prompts_mod.load_prompts(style)[0]
            self.assertIn(VOICE_BUDGET, loaded['screenplay'], style)
            self.assertNotIn('24 char', loaded['screenplay'] + loaded.get('pass3_motion_audio', ''), style)

    def test_a_panel_over_the_budget_is_sent_back(self):
        """S3P13: 217 chars of speech in a 10 s clip passed the old 24 chars a second."""
        panel = {'panel_index': 13, 'duration': 10, 'motion_prompt': 'x', 'voiceover': '',
                 'dialogue': 'Janet (f): ' + 'word ' * 40}
        self.assertTrue(any('budget' in i.message for i in panel_lint.motion_issues({'panels': [panel]}, 3)))

    def test_the_lines_no_seed_holds_go_first(self):
        """Sevens.07 S2P6: seeded with one short line, voiced with the source's 80 words."""
        p1 = {'panels': [{'panel_index': 1, 'dialogue_seed': 'Janet: “Oh, let’s forget it.”'}]}
        p3 = {'panels': [{'panel_index': 1, 'duration': 6, 'motion_prompt': 'x', 'voiceover': '', 'dialogue':
              "Janet (f): I had him in the sights and could not shoot. Oh, let's forget it. " + 'Something else entirely. ' * 5}]}
        [issue] = [i for i in panel_lint.motion_issues(p3, 2, p1=p1) if 'budget' in i.message]
        self.assertIn('«I had him in the sights and could not shoot.»', issue.message)
        self.assertNotIn("«Oh, let's forget it.»", issue.message)
        self.assertEqual(panel_lint.speech_weight(issue), 1)

    def test_a_translation_is_not_named_as_unseeded(self):
        p1 = {'panels': [{'panel_index': 1, 'dialogue_seed': 'Janet: «Приехали, выходим.»'}]}
        p3 = {'panels': [{'panel_index': 1, 'duration': 2, 'motion_prompt': 'x', 'voiceover': '',
                          'dialogue': 'Janet (f): We are here, get out of the car right now please.'}]}
        [issue] = [i for i in panel_lint.motion_issues(p3, 2, p1=p1) if 'budget' in i.message]
        self.assertNotIn('no dialogue_seed holds', issue.message)

    def test_a_lost_line_outweighs_any_overflow(self):
        lost = panel_lint.Issue(1, 1, '', f'{panel_lint.LOST_LINE} «No.» is gone')
        over = panel_lint.Issue(1, 1, '', f'{panel_lint.OVER_VOICED}dialogue')
        slight = panel_lint.Issue(1, 1, '', 'dialogue + voiceover is 91 chars')
        self.assertGreater(panel_lint.speech_weight(lost), 12 * panel_lint.speech_weight(over))
        self.assertEqual(panel_lint.speech_weight(slight), 0)
