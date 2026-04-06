"""Panel lint: visual, motion and dialogue issues."""
import os
import unittest
from unittest import mock
from lib.core import style_limits
from lib.core.prompts import (DIALOGUE_ADAPTATION, _substitute, load_prompts,
                              resolve_style_file)
from lib.studio.qa import panel_lint
from tests.support import ROOT


def p2(*panels):
    return {'panels': [{'panel_index': i, 'visual_start': vs, 'visual_end': ve} for i, (vs, ve) in enumerate(panels, 1)]}


class VisualIssueTests(unittest.TestCase):
    def test_flowing_tears_and_sweat_fail(self):
        issues = panel_lint.visual_issues(p2(('ANNA: frame-LEFT MG, tears stream down cheeks', 'brow sweating')), None, 1)
        self.assertEqual(len(issues), 2)

    def test_wet_film_and_glistening_skin_fail(self):
        bad = p2(('ANNA: a wet glistening film over both irises', 'MAX: glistening cheeks'))
        self.assertEqual(len(panel_lint.visual_issues(bad, None, 1)), 2)

    def test_moist_lashes_fail_in_lights_and_camera_too(self):
        """WWIMF S2P7/P9."""
        bad = p2(('EVELIN: lower eyelashes glistening with moisture', 'EVELIN: moisture pooled along the lower lid'))
        bad['panels'][0]['lights_and_camera'] = 'rim light catches wet lower lashes'
        self.assertEqual(len(panel_lint.visual_issues(bad, None, 1)), 3)
        bad['panels'][0].update(visual_start='BG: moisture on the window glass', visual_end='', lights_and_camera='')
        self.assertEqual(panel_lint.visual_issues(bad, None, 1), [])

    def test_allowed_wording_passes(self):
        ok = p2(('ANNA: one tear traces cheekbone, glistening marble floor', 'MAX tears the envelope open'))
        self.assertEqual(panel_lint.visual_issues(ok, None, 1), [])

    def test_actor_line_for_out_of_frame_actor_fails(self):
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Max', 'in_frame': False},
                                                                  {'name': 'Anna', 'in_frame': True}]}}]}
        issues = panel_lint.visual_issues(p2(('Anna: frame-LEFT\nMax: frame-RIGHT BG', 'Anna: frame-LEFT')), p1a, 1)
        self.assertEqual([(i.character, i.panel_index) for i in issues], [('Max', 1)])


    def test_an_ecu_on_a_face_describes_nothing_below_the_chin(self):
        def issues(target, text):
            p1 = {'panels': [{'panel_index': 1, 'drama_requirements': {
                'shot_scale': 'ECU', 'focus_priority': {'primary_target': target}}}]}
            p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Alisa'}],
                                                           'props': [{'name': 'Champagne-Flute'}]}}]}
            return panel_lint.visual_issues(p2((text, 'Alisa: eyes narrow.')), p1a, 1, p1=p1)
        bad = 'Alisa: FRONTAL→gaze:[Ruslan],chest->[Ruslan], eyes wide, both hands grip the glass'
        self.assertEqual(len(issues("Alisa's eyes", bad)), 1)
        self.assertEqual(len(issues('Alisa', bad)), 1)
        self.assertEqual(issues("Alisa's eyes", 'Alisa: FRONTAL→gaze:[Ruslan],chest->[Ruslan], eyes wide'), [])
        self.assertEqual(issues("Alisa's hands on the table", bad), [])
        self.assertEqual(issues('the Champagne-Flute Alisa raises', bad), [])
        self.assertEqual(panel_lint.visual_issues(p2((bad, '')), None, 1), [])  # no Pass 1 scale: unchecked


class MotionIssueTests(unittest.TestCase):
    def test_camera_direction_and_voice_budget(self):
        p3 = {'panels': [
            {'panel_index': 1, 'motion_prompt': '0s Anna steps toward the camera 2 steps', 'duration': 2,
             'dialogue': 'Anna (F): ' + 'x' * 40, 'voiceover': 'y' * 10},
            {'panel_index': 2, 'motion_prompt': '0s Anna steps toward [door], 2 steps', 'duration': 2,
             'dialogue': 'Anna (F): ' + 'x' * 20, 'voiceover': ''}]}  # within 2 s of VOICE_CHARS_PER_SEC
        messages = [str(i) for i in panel_lint.motion_issues(p3, 3)]
        self.assertEqual(len(messages), 2)
        self.assertIn('toward the camera', messages[0])
        self.assertIn('50 chars', messages[1])

    def test_millimetres_but_not_lenses(self):
        # Lincor S1P1: 'her lips part 3 mm' on a three-quarter rear shot
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': '0s→2s: Meta lips part 3 mm, brows lift 2.5mm; '
                                                             'Kerk steps 20 cm to [console]'},
                         {'panel_index': 2, 'motion_prompt': '0s→2s: Kerk raises the 9mm pistol 20 cm to [console], 35mm lens holds'}]}
        self.assertEqual(panel_lint.motion_issues(p3, 1), [])  # a note, never a retry
        [issue] = panel_lint.motion_notes(p3, 1)
        self.assertEqual(issue.panel_index, 1)
        self.assertIn("['2.5mm', '3 mm']", str(issue))

    def test_a_posture_change_the_motion_never_performs(self):
        """WWIMF S2P1: 'retreats ... to sit on [sofa]', the motion only stepped 25 cm toward it."""
        p1a = {'panels': [{'panel_index': 1, 'motion_action': 'Man retreats to sit on [sofa]'}]}
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': '0s→2s: Man retreats 25 cm toward [sofa], settles his weight'}]}
        self.assertIn('posture', str(panel_lint.motion_issues(p3, 1, p1a=p1a)))
        p3['panels'][0]['motion_prompt'] += '; 2s→4s: Man sits down on [sofa]'
        self.assertEqual(panel_lint.motion_issues(p3, 1, p1a=p1a), [])
        p1a['panels'][0]['motion_action'] = 'Bride picks up the photo that lies on [carpet]; smoke rises'
        p3['panels'][0]['motion_prompt'] = '0s Bride: standing. 0s→2s: Bride bends toward [carpet]'
        self.assertEqual(panel_lint.motion_issues(p3, 1, p1a=p1a), [])

    def test_ecu_motion_below_the_chin(self):
        """WWIMF S2P9: an ECU whose motion pulled the shoulder and arm against the ribcage; the video pulled back."""
        motion = ('0s→1.7s: Evelin right shoulder and arm pull 3 cm tighter against her ribcage below frame-bottom. '
                  '3.5s→5s: weight transfers 2 cm onto her lead foot as lips part')
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': motion}]}
        p1 = {'panels': [{'panel_index': 1, 'drama_requirements': {'shot_scale': 'ECU'}}]}
        [issue] = panel_lint.motion_issues(p3, 1, p1=p1)
        self.assertIn("'arm', 'below frame', 'foot', 'ribcage', 'shoulder', 'weight transfers'", str(issue))
        p1['panels'][0]['drama_requirements']['shot_scale'] = 'CU'  # the body moves, but below the frame: pulled back
        [issue] = panel_lint.motion_issues(p3, 1, p1=p1)
        self.assertIn("CU motion_prompt acts ['below frame']", str(issue))
        p1['panels'][0]['drama_requirements']['shot_scale'] = 'ECU'
        p3['panels'][0]['motion_prompt'] = '0s→2s: Evelin drops her chin 15 degrees toward [mirror], jaw clenching'
        self.assertEqual(panel_lint.motion_issues(p3, 1, p1=p1), [])

    def test_voiceover_colon_is_not_a_speaker_prefix(self):
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': '', 'duration': 2, 'dialogue': '',
                          'voiceover': 'Wait: ' + 'z' * 50}]}
        self.assertEqual(len(panel_lint.motion_issues(p3, 1)), 1)


class ArchitectureIssueTests(unittest.TestCase):
    def test_adjacent_identical_setups_are_a_jump_cut(self):
        def stub(i, scale, target):
            return {'panel_index': i, 'drama_requirements': {'shot_scale': scale, 'camera_angle': 'Low-angle',
                                                             'focus_priority': {'primary_target': target}}}
        p1 = {'panels': [stub(1, 'MS', 'Evelin'), stub(2, 'CU', 'Man'), stub(3, 'CU', 'Man'), stub(4, 'CU', 'Evelin')]}
        self.assertEqual([i.panel_index for i in panel_lint.architecture_issues(p1, 2)], [3])


class InventedDialogueTests(unittest.TestCase):
    """Match.In.Hell run 2: spoken lines the novel never has; Shekley: adapted replies are allowed, so only a note."""
    SOURCE = ("Невеста (холодным, безжизненным тоном): — Шоу окончено. Действие: она поправляет волосы и смотрит на "
              "жениха с явным отвращением. Невеста (резко, с угрозой): — Не смей ко мне приближаться.")
    P3 = {'panels': [{'panel_index': 3, 'dialogue': 'Невеста (female): Ты мне отвратителен.'},
                     {'panel_index': 4, 'dialogue': '', 'voiceover': 'Это была ложь.'}]}  # monologue may invent

    def test_quoted_and_trimmed_lines_pass(self):
        self.assertEqual(panel_lint.invented_lines("Невеста (female): Шоу окончено.\nНевеста: Не смей приближаться.",
                                                   self.SOURCE), [])

    def test_translated_lines_are_not_compared(self):
        self.assertEqual(panel_lint.invented_lines("Stenton (male): May I sit here?", self.SOURCE), [])

    def test_invented_lines_are_notes_only_under_warn_speech(self):
        self.assertEqual(panel_lint.motion_issues(self.P3, 2), [])
        with mock.patch.dict(os.environ, {'WARN_SPEECH': ''}):
            self.assertEqual(panel_lint.motion_notes(self.P3, 2, self.SOURCE), [])
        with mock.patch.dict(os.environ, {'WARN_SPEECH': '1'}):
            [note] = panel_lint.motion_notes(self.P3, 2, self.SOURCE)
        self.assertIn("'Ты мне отвратителен.' is not in the source text", str(note))


class DialogueSeedSourceTests(unittest.TestCase):
    def test_every_style_seeding_dialogue_asks_for_the_sources_words(self):
        """A DIALOGUE SEED is a line the condensed narrative keeps."""
        styles = ROOT / 'lib' / 'prompting'
        for style in sorted(p.parent.name for p in styles.glob('*/config.json')):
            if 'DIALOGUE SEED' in (text := resolve_style_file(style, 'screenplay_episodes') or ''):
                self.assertIn('Spoken lines come from the source', text, style)


class DialogueWordsTests(unittest.TestCase):
    LINE = {'panel_index': 1, 'dialogue': 'Montresor (m): I have my doubts, and I must satisfy them before the night ends.'}

    def tearDown(self):
        style_limits.configure(None)

    def over(self):
        return [i for i in panel_lint.speech_issues(self.LINE, 1) if 'words' in i.message]

    def test_cap_follows_the_style_config(self):
        self.assertTrue(self.over())  # 14 words over the default 8
        style_limits.configure({'dialogue': {'max_words_per_line': 14}})
        self.assertFalse(self.over())

    def test_prompts_state_the_styles_cap_and_adaptation_rule(self):
        out = _substitute("≤{{DIALOGUE_WORDS}} words. {{DIALOGUE_ADAPTATION}}", {'dialogue': {'max_words_per_line': 14}})
        self.assertEqual(out, f"≤14 words. {DIALOGUE_ADAPTATION}")
        prompts, config = load_prompts('action_movie_16_9_wide')
        self.assertIn("≤14 words per line", prompts['screenplay'])
        self.assertIn("DIALOGUE ADAPTATION", prompts['screenplay_episodes'])
        self.assertIn("split at its sentence ends", prompts['screenplay_episodes'])  # a long speech is not merged
        for name in ('screenplay_episodes', 'pass1a_state'):  # Dahl: a beer bought at a bar with nobody behind it
            self.assertIn("IMPLIED PEOPLE", prompts[name])
        self.assertIn("HELD REACTION", prompts['pass3_motion_audio'])
        self.assertFalse([k for k, v in prompts.items() if '{{DIALOGUE' in v])
