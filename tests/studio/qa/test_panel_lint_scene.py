"""Panel lint: scene scope, call coverage, scale rhythm and timing."""
import unittest
from pathlib import Path
from lib.core.prompts import (INTENSITY_FIRST, OPEN_FRONT, REMOTE_PARTY, _substitute, load_prompts,
                              resolve_style_file)
from lib.studio.qa import panel_lint
from tests.support import ROOT


def p2(*panels):
    return {'panels': [{'panel_index': i, 'visual_start': vs, 'visual_end': ve} for i, (vs, ve) in enumerate(panels, 1)]}


class ScopeTests(unittest.TestCase):
    """Seventh Victim 9:16: a taxi scene staged at the cafe table, a cafe scene ending in the taxi, a focus left out."""
    IDS, CARS = {'Sidewalk-Cafe': {'janets-table'}, 'Drugstore': {'counter'}}, {'Taxi'}

    def issues(self, scene, actors, focus='', place=''):
        p1 = {'panels': [{'panel_index': 1, 'drama_requirements': {'focus_priority': {'primary_target': focus}}}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'place': place, 'actors': actors}}]}
        return [i.message for i in panel_lint.scope_issues(p1a, p1, scene, 4, self.IDS, self.CARS,
                                                           lambda n: n if n in ('Stenton', 'Janet') else None)]

    def test_in_frame_at_another_places_anchor(self):
        janet = {'name': 'Janet', 'position': 'seated at [janets-table]'}
        self.assertIn('[janets-table] is an anchor of Sidewalk-Cafe', self.issues({'location': 'Taxi'}, [janet])[0])
        self.assertEqual(self.issues({'location': 'Taxi'}, [{**janet, 'in_frame': False}]), [])
        both = {'location': 'Taxi', 'environment': {'kind': 'area', 'places': ['Taxi', 'Sidewalk-Cafe']}}
        self.assertEqual(self.issues(both, [janet]), [])

    def test_at_an_anchor_of_the_scenes_other_place(self):
        """Prize-v2 S1P5: three people of a panel at the house stood at zones of the wood, all matched to one path."""
        scene = {'location': 'Drugstore', 'environment': {'kind': 'area', 'places': ['Drugstore', 'Sidewalk-Cafe', 'Taxi']}}
        janet = {'name': 'Janet', 'position': 'seated at [janets-table]'}
        self.assertIn("not of this panel's place, Drugstore", self.issues(scene, [janet], place='Drugstore')[0])
        for place in ('Sidewalk-Cafe', 'Taxi', ''):
            self.assertEqual(self.issues(scene, [janet], place=place), [], place)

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
        styles = ROOT / 'lib' / 'prompting'
        for style in sorted(p.parent.name for p in styles.glob('*/config.json')):
            for name in ('screenplay_episodes', 'pass1a_state'):
                self.assertIn(REMOTE_PARTY, _substitute(resolve_style_file(style, name) or ''), (style, name))


class CrossingTests(unittest.TestCase):
    """Sevens.07 S6P8: Janet crossed 3.7 m from the couch to the armchair, in an MCU, through three lines."""
    ROOM = {'Den-View-From-Entrance': {'type': 'Room', 'anchor_points': {'room_m': [6, 5], 'objects': [
        {'id': 'couch', 'x': 0.9, 'y': 0.5}, {'id': 'armchair', 'x': 0.1, 'y': 0.5}, {'id': 'lamp', 'x': 0.8, 'y': 0.5}]}}}

    def issues(self, to='armchair', scale='MCU', seed='Ann: “I do not love you.”', **state):
        def at(i, anchor, **extra):
            return {'panel_index': i, 'state': {'actors': [{'name': 'Ann', 'position': f'at [{anchor}]'}], **extra}}
        p1 = {'panels': [{'panel_index': 1, 'dialogue_seed': seed, 'drama_requirements': {
            'shot_scale': scale, 'focus_priority': {'primary_target': 'Ann'}}}]}
        return panel_lint.crossing_issues({'panels': [at(1, 'couch'), at(2, to, **state)]}, p1, {'location': 'Den'}, 6,
                                          self.ROOM.get)

    def test_a_speaker_walking_out_of_a_close_shot(self):
        issue, = self.issues()
        self.assertEqual((issue.panel_index, issue.character), (1, 'Ann'))
        self.assertIn('has them 4.8 m away, [couch] → [armchair]', issue.message)

    def test_what_is_no_crossing(self):
        for case in ({'to': 'lamp'}, {'to': 'nowhere'}, {'scale': 'WS'}, {'seed': ''}, {'seed': 'VO: Too easy.'},
                     {'time_cut': True}):
            self.assertEqual(self.issues(**case), [], case)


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

    def test_a_fall_opens_before_it(self):
        """Sevens S6P10: placed lying while he 'crashes down onto his back', the fall was lost in the cut."""
        def panels(*steps):
            return [{'panel_index': i, 'state': {'actors': [{'name': 'Stenton', 'motion_action': motion, 'at': posture}]}}
                    for i, (posture, motion) in enumerate(steps, 9)]

        def issues(*steps):
            return [i.panel_index for i in panel_lint.fall_issues(panels(*steps), 6, lambda a: a['at'])]
        fall = 'staggers back and crashes down onto his back'
        self.assertEqual(issues(('standing', 'draws'), ('lying', fall)), [10])
        self.assertEqual(issues(('standing', 'draws'), ('standing', fall), ('lying', 'gasps')), [])
        self.assertEqual(issues(('lying', 'sleeps'), ('lying', 'his chest rises and falls slowly')), [])
        self.assertEqual(issues(('lying', fall)), [])  # nothing before it: may open mid-action
        self.assertEqual(len(panel_lint.done_issues('He trips over the table and crashes down onto the rug',
                                                    'Stenton: lying, torso mid-twist', 6, 10)), 1)

    def test_only_the_faller_is_checked_for_the_aftermath(self):
        state = {'actors': [{'name': 'Man', 'motion_action': 'staggers and falls'},
                            {'name': 'Sniper', 'motion_action': 'fires; his chest rises and falls'}]}
        def issues(start):
            return [i.character for i in panel_lint.aftermath_issues(state, start, 1, 2)]
        self.assertEqual(issues('Man: sprawled over the table\nSniper: prone, eye at the scope'), ['Man'])
        self.assertEqual(issues('Man: standing, thrown off balance\nSniper: prone, eye at the scope'), [])
        self.assertEqual(panel_lint.aftermath_issues(state, 'Man: lying', 1, 2, {'actors': [{'name': 'Man', 'pose': 'prone'}]}), [])

    def test_the_clip_ends_on_the_hit_when_the_next_panel_falls(self):
        def issues(seconds, following='He crashes down onto the rug'):
            p1 = {'panels': [{'panel_index': 9, 'motion_intent': 'She fires'},
                             {'panel_index': 10, 'motion_intent': following}]}
            p3 = {'panels': [{'panel_index': 9, 'duration': seconds, 'motion_prompt':
                  '0s→1.6s: he reaches for the button.\n1.6s→2.4s: she squeezes the trigger, a muzzle flash.\n'
                  '2.4s→5s: he jerks from the bullet impact.'}]}
            return [i.panel_index for i in panel_lint.impact_issues(p3, p1, 6)]
        self.assertEqual(issues(5), [9])
        self.assertEqual(issues(3), [])
        self.assertEqual(issues(5, 'She smiles'), [])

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


class PackedFallTests(unittest.TestCase):
    """prompts.CUT_ON_IMPACT: no panel holds both the hit and the fall it causes."""

    def _flagged(self, *intents):
        p1 = {'panels': [{'panel_index': i, 'motion_intent': m} for i, m in enumerate(intents, 1)]}
        return [i.panel_index for i in panel_lint.packed_fall_issues(p1, 5)]

    def test_a_shot_and_its_fall_in_one_panel_fail(self):
        self.assertEqual(self._flagged('The lighter discharges with a muzzle flash; he staggers and topples over the coffee table.',
                                       'Joshua fires twice; the Bearded-Man jerks backward and falls.'), [1, 2])

    def test_the_hit_and_the_fall_apart_pass(self):
        self.assertEqual(self._flagged('Janet squeezes the trigger and the muzzle flash lights her face.',
                                       'He staggers back and topples over the coffee table.',
                                       'Chen kicks off both boots, collapses onto the mattress.'), [])


class PostureTests(unittest.TestCase):
    """A change of posture is performed on screen, or falls in a time cut."""

    def _issues(self, was, now, before='', own='', **state):
        def p(i, posture, action, **kw):
            return {'panel_index': i, 'state': {'actors': [
                {'name': 'Janet', 'posture': posture, 'motion_action': action}], **kw}}
        return [i.message for i in panel_lint.posture_issues([p(1, was, before), p(2, now, own, **state)], 1,
                                                             lambda a: a['posture'])]

    def test_a_change_nobody_performs_fails(self):
        [message] = self._issues('standing', 'seated', 'crushes the bottle', 'swivels in the chair')
        self.assertIn('nothing in the panel before', message)

    def test_a_panel_that_performs_it_opens_before_it(self):
        [message] = self._issues('seated', 'standing', 'lifts his palms', 'rises out of his armchair')
        self.assertIn('place them seated', message)

    def test_performed_before_or_cut_in_time_or_place_passes(self):
        self.assertEqual(self._issues('seated', 'standing', 'pushes up from [couch] and walks off'), [])
        self.assertEqual(self._issues('seated', 'standing', 'nods', time_cut=True), [])
        self.assertEqual(self._issues('seated', 'standing', 'nods', place='Street'), [])
        self.assertEqual(self._issues('standing', 'crouching', 'nods'), [])
