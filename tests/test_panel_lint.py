"""panel_lint flags HARD-FAILURE rule violations in Pass 2/3 output; the scene pipeline retries that pass once."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import panel_lint
from lib.studio.screenwriter.enforce import _enforce_lint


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


class MotionIssueTests(unittest.TestCase):
    def test_camera_direction_and_voice_budget(self):
        p3 = {'panels': [
            {'panel_index': 1, 'motion_prompt': '0s Anna steps toward the camera 2 steps', 'duration': 2,
             'dialogue': 'Anna (F): ' + 'x' * 40, 'voiceover': 'y' * 10},
            {'panel_index': 2, 'motion_prompt': '0s Anna steps toward [door], 2 steps', 'duration': 2,
             'dialogue': 'Anna (F): ' + 'x' * 40, 'voiceover': ''}]}
        messages = [str(i) for i in panel_lint.motion_issues(p3, 3)]
        self.assertEqual(len(messages), 2)
        self.assertIn('toward the camera', messages[0])
        self.assertIn('50 chars', messages[1])

    def test_millimetres_but_not_lenses(self):
        # Lincor S1P1: 'her lips part 3 mm' on a three-quarter rear shot
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': '0s→2s: Meta lips part 3 mm, brows lift 2.5mm; '
                                                             'Kerk steps 20 cm to [console]'},
                         {'panel_index': 2, 'motion_prompt': '0s→2s: Kerk raises the 9mm pistol 20 cm to [console], 35mm lens holds'}]}
        [issue] = panel_lint.motion_issues(p3, 1)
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
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': '', 'duration': 1, 'dialogue': '',
                          'voiceover': 'Wait: ' + 'z' * 20}]}
        self.assertEqual(len(panel_lint.motion_issues(p3, 1)), 1)


class ArchitectureIssueTests(unittest.TestCase):
    def test_adjacent_identical_setups_are_a_jump_cut(self):
        def stub(i, scale, target):
            return {'panel_index': i, 'drama_requirements': {'shot_scale': scale, 'camera_angle': 'Low-angle',
                                                             'focus_priority': {'primary_target': target}}}
        p1 = {'panels': [stub(1, 'MS', 'Evelin'), stub(2, 'CU', 'Man'), stub(3, 'CU', 'Man'), stub(4, 'CU', 'Evelin')]}
        self.assertEqual([i.panel_index for i in panel_lint.architecture_issues(p1, 2)], [3])


class InventedDialogueTests(unittest.TestCase):
    """Match.In.Hell run 2: five spoken lines the novel never has, while the QA report claimed none."""
    SOURCE = ("Невеста (холодным, безжизненным тоном): — Шоу окончено. Действие: она поправляет волосы и смотрит на "
              "жениха с явным отвращением. Невеста (резко, с угрозой): — Не смей ко мне приближаться.")

    def test_quoted_and_trimmed_lines_pass(self):
        self.assertEqual(panel_lint.invented_lines("Невеста (female): Шоу окончено.\nНевеста: Не смей приближаться.",
                                                   self.SOURCE), [])

    def test_invented_lines_are_issues(self):
        p3 = {'panels': [{'panel_index': 3, 'dialogue': 'Невеста (female): Ты мне отвратителен.'},
                         {'panel_index': 4, 'dialogue': '', 'voiceover': 'Это была ложь.'}]}  # monologue may invent
        issues = panel_lint.motion_issues(p3, 2, self.SOURCE)
        self.assertEqual(len(issues), 1)
        self.assertIn("'Ты мне отвратителен.' is not in the source text", str(issues[0]))

    def test_without_a_source_nothing_is_checked(self):
        self.assertEqual(panel_lint.motion_issues({'panels': [{'panel_index': 1, 'dialogue': 'A: Hi.'}]}, 1), [])


class EnforceLintTests(unittest.TestCase):
    BAD, GOOD = p2(('tears stream', '')), p2(('jaw clenches 2 mm', ''))

    def lint(self, r):
        return panel_lint.visual_issues(r, None, 1)

    def test_retry_with_fewer_issues_wins_and_gets_the_issue_list(self):
        seen = []
        out = _enforce_lint(self.BAD, lambda c: seen.append(c) or self.GOOD, self.lint, 'Pass 2')
        self.assertIs(out, self.GOOD)
        self.assertIn('tears stream', seen[0])

    def test_no_retry_when_clean_and_first_kept_when_retry_is_no_better(self):
        self.assertIs(_enforce_lint(self.GOOD, lambda c: self.fail('retried'), self.lint, 'Pass 2'), self.GOOD)
        self.assertIs(_enforce_lint(self.BAD, lambda c: self.BAD, self.lint, 'Pass 2'), self.BAD)


if __name__ == '__main__':
    unittest.main()
