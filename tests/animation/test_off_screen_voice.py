"""An off-screen voice (prompts.OFF_SCREEN_VOICE) is dialogue heard in the scene, not voiceover; no seed line is lost."""
import unittest

from lib.animation.prompt_builder import build_video_prompt
from lib.animation.voices import resolve_voice, simple_speech
from lib.core.prompts import REMOTE_PARTY
from lib.core.utils import off_screen_source, speaker_lines
from lib.studio.qa.panel_lint import kept_issues, lost_line

INFO = {'Jack': {'name': 'Jack', 'type': 'Character', 'visual_desc': 'a man of 30'}}
JACK = {'name': 'Jack', 'in_frame': True}
STREET = {'panel_index': 1, 'duration': 8, 'visual_start': 'MS 35mm\nJack: standing, gaze:street',
          'state': {'actors': [JACK]}, 'voiceover': '', 'voiceover_settings': {},
          'dialogue': 'Voice (m, off-screen, from behind): Hey, Jack! Is that you?\nJack (m): Who is it?\n'
                      'Voice (m, off-screen, from the roof): Look at the roof!'}


class ClipTests(unittest.TestCase):
    def test_the_mark_gives_the_source(self):
        self.assertEqual(off_screen_source('Voice (male, off-screen, from the roof)'), 'from the roof')
        self.assertEqual(off_screen_source('Jack (male, off-screen)'), '')
        self.assertIsNone(off_screen_source('Jack (male)'))

    def test_a_marked_speaker_inside_a_line_is_split_off(self):
        self.assertEqual(len(speaker_lines('Jack (m): Who is it? Voice (male, off-screen, from the roof): Up here!')), 2)

    def test_an_unnamed_voice_is_off_screen_and_the_answer_on_screen(self):
        voices = resolve_voice(STREET, [], INFO)
        self.assertEqual({v.kind for v in voices if v.speaker == 'Voice'}, {'off_screen'})
        self.assertTrue(all('male voice' in v.descriptor for v in voices if v.speaker == 'Voice'))
        prompt = build_video_prompt(STREET, [], voices, 8)
        self.assertIn('OFF-SCREEN VOICE (Voice speaks it, from the roof, lips in frame do not move): Look at the roof!', prompt)
        self.assertIn('Exactly 1 person speaks on screen (Jack)', prompt)
        self.assertNotIn('VOICE OVER', prompt)

    def test_the_simple_prompt_places_the_voice(self):
        speech = simple_speech(STREET, INFO)
        self.assertIn('Voice (off-screen, from behind, no lips in frame move, male voice): "Hey, Jack!', speech)
        self.assertIn('Jack (on screen, male voice', speech)

    def test_the_far_end_of_a_call_is_heard_from_the_phone(self):
        speech = simple_speech({**STREET, 'dialogue': 'Jack (m): Is she in?\nClerk (female, off-screen, from the phone): Hold on.'}, INFO)
        self.assertIn('Clerk (off-screen, from the phone, no lips in frame move, female voice): "Hold on."', speech)
        self.assertIn('Clerk (female, off-screen, from the phone)', REMOTE_PARTY)
        self.assertIn('is a beat of its own, shown there', REMOTE_PARTY)  # Prize E03: the host's wink was never seen

    def test_an_actor_in_frame_overrides_the_mark(self):
        panel = {**STREET, 'dialogue': 'Jack (m, off-screen): Who is it?'}
        self.assertNotIn('off_screen', [v.kind for v in resolve_voice(panel, [], INFO)])


class KeptTests(unittest.TestCase):
    SEEDS = ['Frelaine: “Stanton Frelaine.” / Janet: “Janet Patzig.”',
             'Frelaine: “Doing anything tonight, Janet?” / Janet: “I’m probably being killed tonight.”',
             'Frelaine: “Got any spotters?” / Janet: “No.”']

    def _issues(self, *panels, seeds=None):
        numbered = lambda items: {'panels': [{'panel_index': i, **x} for i, x in enumerate(items, 1)]}
        return kept_issues(numbered(panels), numbered([{'dialogue_seed': s} for s in seeds or self.SEEDS]),
                           2, {'Frelaine': 'Frelaine', 'Janet': 'Janet'}.get)

    def test_the_planned_exchange_passes(self):
        self.assertEqual(self._issues(
            {'dialogue': "Frelaine (m): My name's Stanton Frelaine.\nJanet (f, off-screen): Janet Patzig."},
            {'dialogue': "Frelaine (m): Doing anything tonight, Janet?\nJanet (f): I'm probably being killed tonight."},
            {'dialogue': 'Frelaine (m): Got any spotters?\nJanet (f): No.'}), [])

    def test_a_line_moved_back_and_an_answer_dropped_fail(self):
        """Sevens.07 S2P4, P5, P8 after the retry."""
        issues = self._issues(
            {'dialogue': "Frelaine (m): My name's Stanton Frelaine.\nFrelaine (m): Doing anything tonight, Janet?"},
            {'dialogue': "Janet (f): Janet Patzig.\nJanet (f): I'm probably being killed tonight."},
            {'dialogue': 'Frelaine (m): Got any spotters?'})
        self.assertEqual([i.panel_index for i in issues], [2, 3])
        self.assertIn('is in panel 1 now', issues[0].message)
        self.assertIn('is gone', issues[1].message)
        self.assertTrue(all(map(lost_line, issues)))

    def test_a_spoken_line_made_voiceover_fails(self):
        voiced = {'dialogue': '', 'voiceover': 'Around the block again.'}
        [issue] = self._issues(voiced, seeds=['Frelaine: “Around the block again.”'])
        self.assertIn('is voiceover now', issue.message)

    def test_a_voiceover_seed_is_not_a_spoken_line(self):
        self.assertEqual(self._issues({'dialogue': '', 'voiceover': 'No spotters.'}, seeds=['VO: “No spotters.”']), [])

    def test_a_dropped_thought_fails_without_outweighing_a_spoken_line(self):
        """Sevens.07 S4: 'Too easy, no sport' was seeded and nobody voiced it."""
        [issue] = self._issues({'dialogue': '', 'voiceover': ''}, seeds=['VO: “No spotters.”'])
        self.assertIn('«No spotters.» is gone', issue.message)
        self.assertFalse(lost_line(issue))

    def test_a_seed_with_no_speaker_may_be_voiced_either_way(self):
        for panel in ({'dialogue': 'Janet (f): Приехали, выходим.'}, {'dialogue': '', 'voiceover': 'Приехали.'}):
            self.assertEqual(self._issues(panel, seeds=['Приехали.']), [])
        self.assertEqual(len(self._issues({'dialogue': '', 'voiceover': ''}, seeds=['Приехали.'])), 1)

    def test_a_condensed_thought_is_kept(self):
        self.assertEqual(self._issues({'dialogue': '', 'voiceover': 'Too easy.'}, seeds=['VO: “It is too easy, no sport.”']), [])

    def test_a_common_word_elsewhere_does_not_voice_a_thought(self):
        self.assertEqual(len(self._issues({'dialogue': 'Janet (f): Give me the gun.', 'voiceover': ''},
                                          seeds=['VO: “The hunt is too easy.”'])), 1)

    def test_a_line_pushed_on_in_translation_is_not_lost(self):
        p1 = {'panels': [{'panel_index': 1, 'dialogue_seed': 'Janet: «Выходим.»'}, {'panel_index': 2}]}
        p3 = {'panels': [{'panel_index': 1, 'dialogue': ''}, {'panel_index': 2, 'dialogue': 'Janet (f): Get out.'}]}
        self.assertEqual(kept_issues(p3, p1, 1), [])

    def test_a_translated_thought_is_not_compared(self):
        self.assertEqual(self._issues({'dialogue': '', 'voiceover': 'Слишком легко.'}, seeds=['VO: “Too easy.”']), [])


