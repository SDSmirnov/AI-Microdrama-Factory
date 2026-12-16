"""panel_lint flags HARD-FAILURE rule violations in Pass 2/3 output; the scene pipeline retries that pass once."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.prompts import (DIALOGUE_ADAPTATION, INTENSITY_FIRST, OPEN_FRONT, REMOTE_PARTY, _substitute, load_prompts,
                              resolve_style_file)
from lib.studio import panel_lint
from lib.studio.ledger import Issue
from lib.studio.screenwriter.enforce import _enforce_lint, _retry
from lib.studio.screenwriter.passes import _merge_scene_passes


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

    def test_translated_lines_are_not_compared(self):
        """Seventh Victim 9:16: a Russian source with TARGET_LANGUAGE English moved every spoken line to voiceover."""
        self.assertEqual(panel_lint.invented_lines("Stenton (male): May I sit here?", self.SOURCE + " <note>"), [])
        self.assertEqual(panel_lint.invented_lines("Bride (female): You disgust me.", "The show is over. Bride: Don't."),
                         ["You disgust me."])

    def test_without_a_source_nothing_is_checked(self):
        self.assertEqual(panel_lint.motion_issues({'panels': [{'panel_index': 1, 'dialogue': 'A: Hi.'}]}, 1), [])


class DialogueSeedSourceTests(unittest.TestCase):
    def test_every_style_seeding_dialogue_asks_for_the_sources_words(self):
        """invented_lines rejects Pass 3 dialogue the source lacks."""
        styles = Path(__file__).resolve().parents[1] / 'lib' / 'prompting'
        for style in sorted(p.parent.name for p in styles.glob('*/config.json')):
            if 'DIALOGUE SEED' in (text := resolve_style_file(style, 'screenplay_episodes') or ''):
                self.assertIn('Spoken lines come from the source', text, style)


class DialogueWordsTests(unittest.TestCase):
    LINE = {'panel_index': 1, 'dialogue': 'Montresor (m): I have my doubts, and I must satisfy them before the night ends.'}

    def tearDown(self):
        panel_lint.configure(None)

    def over(self):
        return [i for i in panel_lint.speech_issues(self.LINE, 1, set()) if 'words' in i.message]

    def test_cap_follows_the_style_config(self):
        self.assertTrue(self.over())  # 14 words over the default 8
        panel_lint.configure({'dialogue': {'max_words_per_line': 14}})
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


class CountTests(unittest.TestCase):
    def test_a_pass_1_off_the_scene_count_is_rewritten_whole(self):
        six = {'panels': [{'panel_index': i} for i in range(1, 7)]}
        self.assertEqual(panel_lint.count_issues(six, 6, 1), [])
        [issue] = panel_lint.count_issues({'panels': six['panels'] + [{'panel_index': 7}]}, 6, 1)
        self.assertEqual((issue.panel_index, issue.message), ('scene', '7 panels: write exactly 6'))

    def test_a_panel_pass_2_never_drew_is_dropped(self):
        stubs = {'panels': [{'panel_index': i, 'dialogue_seed': f'seed {i}'} for i in (1, 2, 3)]}
        drawn = {'panels': [{'panel_index': i, 'visual_start': 'v'} for i in (1, 2)]}
        with self.assertLogs('lib.studio.screenwriter.passes', 'WARNING') as logs:
            merged = _merge_scene_passes({}, stubs, None, drawn, {'panels': []})
        self.assertIn('Pass 2 drew no panel [3]', logs.output[0])
        self.assertEqual([(p['panel_index'], p['dialogue_seed']) for p in merged['panels']],
                         [(1, 'seed 1'), (2, 'seed 2')])


class PatchRetryTests(unittest.TestCase):
    FIRST = p2(('a', ''), ('b', ''), ('c', ''), ('d', ''))

    def retry(self, issues, patch=True):
        seen = []

        def rerun(correction):
            seen.append(correction)
            return p2(*[('fixed', '')] * 4)
        out = _retry(self.FIRST, issues, 'ISSUES', rerun, patch)
        return [p['visual_start'] for p in out['panels']], seen[0]

    def test_panels_from_the_first_named_on_are_asked_and_merged(self):
        starts, asked = self.retry([Issue(1, 4, '', 'y'), Issue(1, 3, '', 'x')])
        self.assertIn('RETURN ONLY PANELS 3, 4,', asked)
        self.assertIn('"visual_start": "c"', asked)
        self.assertNotIn('"visual_start": "b"', asked)
        self.assertEqual(starts, ['a', 'b', 'fixed', 'fixed'])

    def test_whole_answer_otherwise(self):
        for issues, patch in (([Issue(1, 'scene', '', 'x')], True), (["visual_ref 'X' names no ref"], True),
                              ([Issue(1, 9, '', 'x')], True), ([Issue(1, 1, '', 'x')], True),
                              ([Issue(1, 3, '', 'x')], False)):
            self.assertEqual(self.retry(issues, patch), (['fixed'] * 4, 'ISSUES'))

    def test_a_reply_without_panels_is_no_answer(self):
        for reply in ({'panels': []}, None):
            self.assertIsNone(_retry(self.FIRST, [Issue(1, 2, '', 'x')], 'ISSUES', lambda c, r=reply: r))



class ScopeTests(unittest.TestCase):
    """Seventh Victim 9:16: a taxi scene staged at the cafe table, a cafe scene ending in the taxi, a focus left out."""
    IDS, CARS = {'Sidewalk-Cafe': {'janets-table'}, 'Drugstore': {'counter'}}, {'Taxi'}

    def issues(self, scene, actors, focus=''):
        p1 = {'panels': [{'panel_index': 1, 'drama_requirements': {'focus_priority': {'primary_target': focus}}}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': actors}}]}
        return [i.message for i in panel_lint.scope_issues(p1a, p1, scene, 4, self.IDS, self.CARS,
                                                           lambda n: n if n in ('Stenton', 'Janet') else None)]

    def test_in_frame_at_another_places_anchor(self):
        janet = {'name': 'Janet', 'position': 'seated at [janets-table]'}
        self.assertIn('[janets-table] is an anchor of Sidewalk-Cafe', self.issues({'location': 'Taxi'}, [janet])[0])
        self.assertEqual(self.issues({'location': 'Taxi'}, [{**janet, 'in_frame': False}]), [])
        both = {'location': 'Taxi', 'environment': {'kind': 'area', 'places': ['Taxi', 'Sidewalk-Cafe']}}
        self.assertEqual(self.issues(both, [janet]), [])

    def test_seated_in_a_vehicle_the_scene_lacks(self):
        rider = {'name': 'Stenton', 'vehicle_position': 'rear-left'}
        self.assertIn('on a vehicle seat', self.issues({'location': 'Sidewalk-Cafe'}, [rider])[0])
        self.assertEqual(self.issues({'location': 'Taxi'}, [rider]), [])
        self.assertEqual(self.issues({'location': 'Sidewalk-Cafe'}, [{**rider, 'vehicle_position': 'outside'}]), [])

    def test_focus_person_is_an_actor(self):
        self.assertIn('primary_target', self.issues({'location': 'Taxi'}, [{'name': 'Stenton'}], 'Janet')[0])
        self.assertEqual(self.issues({'location': 'Taxi'}, [{'name': 'Stenton'}], 'Stenton'), [])
        self.assertEqual(self.issues({'location': 'Taxi'}, [{'name': 'Stenton'}], 'lighter'), [])


class CallTests(unittest.TestCase):
    """Seventh Victim 9:16 S2: the B.E.K. clerk took Frelane's call behind the drugstore counter, handset to his ear."""

    def panel(self, clerk):
        return {'panels': [{'panel_index': 1, 'state': {'place': 'Drugstore', 'actors': [
            {'name': 'Stenton', 'position': 'inside the booth', 'pose': 'handset held to his ear'},
            {'name': 'Clerk', 'position': 'behind [counter]', 'pose': clerk}]}}]}

    def test_both_ends_of_a_call_in_one_place(self):
        issues = panel_lint.call_issues(self.panel('standing, handset to his ear, papers in hand'), 2)
        self.assertEqual(len(issues), 1)
        self.assertIn(REMOTE_PARTY, issues[0].message)
        self.assertEqual(panel_lint.call_issues(self.panel('speaking into the phone'), 2)[0].panel_index, 1)

    def test_a_listener_in_the_room_is_no_far_end(self):
        self.assertEqual(panel_lint.call_issues(self.panel('standing, papers in hand, ear cocked to the booth'), 2), [])

    def test_the_plan_and_pass_1a_get_the_rule(self):
        styles = Path(__file__).resolve().parents[1] / 'lib' / 'prompting'
        for style in sorted(p.parent.name for p in styles.glob('*/config.json')):
            for name in ('screenplay_episodes', 'pass1a_state'):
                self.assertIn(REMOTE_PARTY, _substitute(resolve_style_file(style, name) or ''), (style, name))


def scales(*names, first_hook=''):
    return {'panels': [{'panel_index': i, 'scale': s, 'hook_type': first_hook if i == 1 else ''}
                       for i, s in enumerate(names, 1)]}


class ScaleRhythmTests(unittest.TestCase):
    """Shekley: eight CUs in a row in S8; S2 opened on the CU S1 closed on."""

    def test_a_long_run_of_one_scale_is_flagged_once(self):
        issues = panel_lint.scale_issues(scales('MS', 'CU', 'CU', 'CU', 'CU', 'CU', 'ECU'), 8)
        self.assertEqual([i.panel_index for i in issues], [5])

    def test_a_long_scene_needs_three_scales(self):
        issues = panel_lint.scale_issues(scales('MS', 'CU', 'MS', 'CU', 'MS', 'CU'), 8)
        self.assertEqual([i.panel_index for i in issues], ['scene'])

    def test_the_cut_between_scenes_changes_scale(self):
        self.assertEqual([i.panel_index for i in panel_lint.scale_issues(scales('CU', 'MS', 'ECU'), 2, ['MS', 'CU'])], [1])
        self.assertEqual(panel_lint.scale_issues(scales('CU', 'MS', 'ECU', first_hook='arc_pickup'), 2, ['MS', 'CU']),
                         [])

    def test_the_previous_scenes_sequence_is_not_repeated(self):
        issues = panel_lint.scale_issues(scales('MS', 'CU', 'ECU'), 2, ['MS', 'CU', 'ECU'])
        self.assertEqual([i.panel_index for i in issues], ['scene'])

    def test_a_varied_scene_passes(self):
        self.assertEqual(panel_lint.scale_issues(scales('MS', 'CU', 'MS', 'CU', 'ECU', 'MS', 'CU', 'ECU', 'CU'), 1,
                                                 ['CU', 'ECU', 'CU']), [])


class SharedRuleTests(unittest.TestCase):
    def test_every_style_plans_for_intensity_and_casts_open_fronts_on_their_street(self):
        for style in ('vertical_9_16_generic', 'vertical_9_16_microdrama', 'vertical_9_16_long_arc', 'action_movie_9_16',
                      'action_movie_16_9_wide'):
            prompts, _ = load_prompts(style)
            self.assertIn(INTENSITY_FIRST, prompts['screenplay_episodes'], style)
            self.assertIn(INTENSITY_FIRST, prompts['pass1a_state'], style)
            self.assertIn(OPEN_FRONT, prompts['casting'], style)


class JustBeforeTests(unittest.TestCase):
    """Shekley: 'lowers the handset' started on 'handset lowered at waist height'; 'collapses over the coffee table'
    on him already lying (prompts.JUST_BEFORE)."""

    def test_the_motion_done_in_the_start_frame_is_flagged(self):
        issues = panel_lint.done_issues('Stenton lowers the black rotary handset and sets his jaw',
                                        'Stenton: standing, right hand holding the black handset lowered at waist', 2, 7)
        self.assertEqual(len(issues), 1)
        self.assertIn('handset already lowered', issues[0].message)
        self.assertEqual(len(panel_lint.done_issues('He reaches for his pistol and collapses over the coffee table',
                                                    'Stenton: lying, eyelids half lowered', 9, 6)), 1)

    def test_the_wind_up_passes(self):
        self.assertEqual(panel_lint.done_issues('Stenton pushes the middle booth door open',
                                                'left hand on the booth door handle, door not yet pushed', 2, 6), [])
        self.assertEqual(panel_lint.done_issues('He raises the pistol to the window',
                                                'pistol held low in his lap, chin raised 5 degrees', 4, 6), [])
        self.assertEqual(panel_lint.done_issues('He falls fully asleep on the bed', 'lying, eyelids half-closed', 3, 6), [])

    def test_pass2_lint_skips_a_cold_open(self):
        p1 = {'panels': [{'panel_index': 1, 'hook_type': 'cold_open', 'motion_intent': 'He lowers the handset'},
                         {'panel_index': 2, 'hook_type': 'context', 'motion_intent': 'He lowers the handset'}]}
        p2 = {'panels': [{'panel_index': i, 'visual_start': 'handset lowered at his waist'} for i in (1, 2)]}
        self.assertEqual([i.panel_index for i in panel_lint.visual_issues(p2, None, 1, p1=p1)], [2])


class DurationTests(unittest.TestCase):
    """The old 4 s floor and fixed 6 s clip were provider limits; panels run 2-15 s by their beats."""

    def test_a_panel_runs_two_seconds_up_to_the_model_cap(self):
        def issues(seconds, hook='context'):
            return panel_lint.duration_issues({'panel_index': 1, 'duration': seconds, 'hook_type': hook}, 1)
        self.assertEqual(issues(2), [])
        self.assertEqual(issues(14), [])
        self.assertIn('under the 2s', issues(1)[0].message)
        self.assertEqual(len(issues(5, 'pivot')), 1)

    def test_no_prompt_anchors_on_a_six_second_clip(self):
        from lib.core import schemas
        self.assertNotIn('default 6', Path(schemas.__file__).read_text(encoding='utf-8'))
        for style in ('vertical_9_16_generic', 'action_movie_9_16'):
            self.assertNotIn('~6 seconds', load_prompts(style)[0]['motion_dynamics'])

if __name__ == '__main__':
    unittest.main()
