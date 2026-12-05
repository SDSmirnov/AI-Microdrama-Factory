"""WWIMF S01E01 review 2: a corset look in the frame before the cut, an action that never reaches its place, props
hidden below the frame, off-frame notes and cut words in prompts, a flat dutch angle, floor props dropped, in-frame
flags the camera contradicts, a sofa sitter turned backwards, voices that drift between episodes."""
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation.prompt_builder import clean_motion
from lib.studio import ledger, panel_lint
from lib.studio.positions import _warn_seat, resolve
from lib.studio.room_blocking import annotate, blocking_block, panel_blocking, sketch_spec
from lib.studio.screenwriter.passes import _setup
from lib.studio.screenwriter.pipeline import steady_voices

ROOM = 'Living-View-From-Entrance'
ANCHORS = {'room_m': [8, 10], 'objects': [
    {'id': 'leather-sofa', 'label': 'Leather Sofa', 'x': 0.75, 'y': 0.6, 'width_x': 0.1, 'depth_y': 0.25,
     'facing_degrees_y': 270},
    {'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.05, 'y': 0.5, 'width_x': 0.02,
     'depth_y': 0.1, 'height_m': 2.0, 'facing_degrees_y': 90}],
    'zones': [{'id': 'step-zone', 'x': 0.5, 'y': 0.5}, {'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.65},
              {'id': 'discarded-photographs-zone', 'x': 0.4, 'y': 0.7}, {'id': 'bride-standing-zone', 'x': 0.5,
                                                                         'y': 0.15}]}
REFS = {ROOM: {'type': 'Room', 'anchor_points': ANCHORS}}


def actor(name, anchor, relation='at', gaze='', posture='standing', in_frame=True, motion=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'position': f'{relation} [{anchor}]', 'motion_action': motion,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': 0, 'posture': posture}}


def panel(*actors, scale='MS', props=(), **extra):
    return {'panel_index': 1, 'location_references': [ROOM], 'drama_requirements': {'shot_scale': scale},
            'state': {'actors': list(actors), 'props': list(props)}, **extra}


def look(name, ref, motion=''):
    return {'name': name, 'visual_ref': ref, 'motion_action': motion, 'in_frame': True, 'vehicle_position': None}


class ExitLookTests(unittest.TestCase):
    """S1 P9 opened on the corset the cut in that very panel makes."""

    def test_the_last_panel_opens_on_the_look_its_action_changes(self):
        spec = {'scene_local_id': 1, 'location': 'Living',
                'exit_state': [{'character': 'Eve', 'visual_ref': 'Eve-Corset'}]}
        cut = [{'panel_index': 9, 'location_references': [ROOM], 'state': {'actors': [
            look('Eve', 'Eve-Gown', 'he slices both straps')]}}]
        self.assertEqual(ledger.declared_issues(cut, spec), [])
        cut[0]['state']['actors'][0]['motion_action'] = 'stands still'
        self.assertIn('wardrobe', str(ledger.declared_issues(cut, spec)[0]))

    def test_the_next_scene_opens_on_the_changed_look(self):
        s1 = {'scene_id': 1, 'panels': [{'panel_index': 9, 'location_references': [ROOM], 'state': {'actors': [
            look('Eve', 'Eve-Gown', 'he slices both straps')]}}]}
        s2 = {'scene_id': 2, 'panels': [{'panel_index': 1, 'location_references': [ROOM], 'state': {'actors': [
            look('Eve', 'Eve-Corset')]}}]}
        self.assertEqual(ledger.check([s1, s2]), [])
        s1['panels'][0]['state']['actors'][0]['motion_action'] = ''
        self.assertIn('wardrobe', str(ledger.check([s1, s2])[0]))


class LintTests(unittest.TestCase):
    def test_motion_reaches_where_the_action_moves(self):
        p1a = {'panels': [{'panel_index': 6, 'motion_action': 'he drags Evelin to [mirror-zone]'}]}
        stays = {'panels': [{'panel_index': 6, 'motion_prompt': 'He stands at the door, takes two steps.'}]}
        self.assertIn('never reaches [mirror-zone]', str(panel_lint.motion_issues(stays, 2, p1a=p1a)[0]))
        reaches = {'panels': [{'panel_index': 6, 'motion_prompt': 'He drags her across to [mirror-zone].'}]}
        self.assertEqual(panel_lint.motion_issues(reaches, 2, p1a=p1a), [])

    def test_a_prop_the_action_uses_starts_in_frame(self):
        p1a = {'panels': [{'panel_index': 2, 'motion_action': 'he raises the Folding-Knife',
                           'state': {'props': [{'name': 'Folding-Knife'}, {'name': 'Watch'}]}}]}
        hidden = {'panels': [{'panel_index': 2, 'visual_start': 'MAN: on the sofa\nPROP: Folding-Knife below the '
                                                                'frame edge\nPROP: Watch out of frame'}]}
        issues = panel_lint.visual_issues(hidden, p1a, 2)
        self.assertEqual([i.character for i in issues], ['Folding-Knife'])


class PromptTextTests(unittest.TestCase):
    def test_off_frame_notes_go_but_actions_stay(self):
        text = "Evelin's body is off-frame at frame-left. He walks off-frame. At 2s he turns while she is off-frame."
        self.assertEqual(clean_motion(text), 'He walks off-frame. At 2s he turns while she is off-frame.')

    def test_setup_is_cut_at_a_word(self):
        self.assertEqual(_setup('facing the fireplace', cap=14), 'facing the…')
        self.assertEqual(_setup('short'), 'short')


class DutchTests(unittest.TestCase):
    def test_a_dutch_angle_rolls_the_sketch_and_says_so(self):
        p = panel(actor('Man', 'step-zone'))
        p['drama_requirements']['camera_angle'] = 'Dutch-angle'
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(sketch_spec(b)['views'][0]['roll_degrees'], b.roll)
        self.assertIn('dutch tilt', blocking_block(b))
        level = panel_blocking(panel(actor('Man', 'step-zone')), None, REFS.get)
        self.assertEqual(level.roll, 0)
        self.assertNotIn('dutch tilt', blocking_block(level))


class FloorPropTests(unittest.TestCase):
    PROPS = [{'name': 'Green-Dress', 'position': 'heaped in folds on [carpet] at [fallen-green-dress-zone]'},
             {'name': 'Photos', 'position': 'scattered flat on [carpet] at [discarded-photographs-zone]'},
             {'name': 'Cane', 'position': "planted on [carpet] at [step-zone] under Man's right hand"},
             {'name': 'Knife', 'position': "in Man's right fist"}]

    def test_props_lying_in_frame_are_named_held_ones_are_not(self):
        b = panel_blocking(panel(actor('Man', 'bride-standing-zone'), scale='WS', props=self.PROPS), None, REFS.get)
        self.assertEqual(b.props, (('Green-Dress', 'fallen-green-dress-zone'),
                                   ('Photos', 'discarded-photographs-zone')))
        self.assertIn('Green-Dress: lies at [fallen-green-dress-zone]', blocking_block(b))


class InFrameSyncTests(unittest.TestCase):
    """S2 P3: Evelin in_frame behind the lens; her ref went to the render."""

    def test_an_actor_the_camera_cannot_see_is_out_of_frame(self):
        p = panel(actor('Bride', 'step-zone', gaze='Man'), actor('Man', 'bride-standing-zone', gaze='Bride'),
                  scale='CU', drama_requirements={'shot_scale': 'CU',
                                                  'focus_priority': {'primary_target': 'Bride'}})
        scenes = [{'scene_id': 1, 'panels': [p]}]
        annotate(scenes, REFS.get)
        frame = {a['name']: a['in_frame'] for a in p['state']['actors']}
        self.assertEqual(frame, {'Bride': True, 'Man': False})
        p['drama_requirements']['shot_scale'] = 'WS'  # a later re-placement that frames him gives him back
        annotate(scenes, REFS.get)
        self.assertTrue(all(a['in_frame'] for a in p['state']['actors']))

    def test_a_camera_that_misses_everyone_changes_no_flag(self):
        p = panel(actor('Man', 'bride-standing-zone'), scale='ECU')
        with unittest.mock.patch('lib.studio.room_blocking._shown', return_value=0):
            annotate([{'scene_id': 1, 'panels': [p]}], REFS.get)
        self.assertTrue(p['state']['actors'][0]['in_frame'])


class SeatTests(unittest.TestCase):
    def test_a_sitter_turns_no_more_than_a_seat_allows(self):
        p = panel(actor('Man', 'leather-sofa', 'on', gaze='Eve', posture='seated'),
                  actor('Eve', 'fallen-green-dress-zone'))
        p['state']['actors'][1]['placement'].update(anchor='', target='Man', relation='behind', distance_m=1.0)
        free = resolve(panel(actor('Man', 'leather-sofa', 'on', posture='seated')), ANCHORS)['Man'].facing_deg
        self.assertEqual(round(free), 270)
        man = resolve(p, ANCHORS)['Man']
        self.assertLessEqual(abs((man.facing_deg - 270 + 180) % 360 - 180), 60.001)

    def test_a_sitter_looking_over_the_backrest_flags_the_seat(self):
        p = panel(actor('Man', 'leather-sofa', 'on', gaze='Eve', posture='seated'), actor('Eve', 'window-zone'))
        _warn_seat.cache_clear()
        with self.assertLogs('lib.studio.positions', 'WARNING') as logs:
            resolve(p, {**ANCHORS, 'zones': [*ANCHORS['zones'], {'id': 'window-zone', 'x': 0.95, 'y': 0.6}]})
        self.assertIn('[leather-sofa]', logs.output[0])


class TwoShotScaleTests(unittest.TestCase):
    """S2 P6: a side-by-side MS in 9:16 frames them head to toe; 'head to the waist' made the judge fail it as WS."""

    def test_the_shot_size_names_what_the_camera_frames(self):
        side = {ROOM: {'type': 'Room', 'anchor_points': {
            **ANCHORS, 'zones': [*ANCHORS['zones'], {'id': 'side-zone', 'x': 0.625, 'y': 0.5}]}}}
        two = panel(actor('Man', 'step-zone', gaze='Eve'), actor('Eve', 'side-zone', gaze='Man'))
        self.assertIn('head to toe', blocking_block(panel_blocking(two, None, side.get)))
        one = panel(actor('Man', 'step-zone'))
        self.assertIn('head to the waist', blocking_block(panel_blocking(one, None, side.get)))


class HeldPropGazeTests(unittest.TestCase):
    def test_a_look_at_a_held_prop_faces_its_holder(self):
        """S2 P1: Evelin eyed the Man's knife with her back to him."""
        p = panel(actor('Man', 'step-zone'), actor('Eve', 'fallen-green-dress-zone', gaze='Folding-Knife'),
                  props=[{'name': 'Folding-Knife', 'position': "in Man's right hand"}])
        eve = resolve(p, ANCHORS)['Eve']
        self.assertEqual(round(eve.facing_deg), 0)
        self.assertEqual(eve.looks_at, 'Man')


class VoiceTests(unittest.TestCase):
    def test_age_and_gender_tags_stay_from_the_first_episode(self):
        scenes = [{'panels': [{'dialogue': 'ЭВЕЛИН (ж): «Да.»', 'voiceover': 'Опять он.', 'voiceover_settings': {
                      'actor': 'Evelin', 'gender': 'female', 'age': '27', 'tone': 'cold'}}]},
                  {'panels': [{'dialogue': 'МУЖЧИНА (муж.): «Нет.»\nЭВЕЛИН (жен.): «Да.»\nМУЖЧИНА (мягко): «Тише.»',
                               'voiceover': 'Не верю.',
                               'voiceover_settings': {'actor': 'Evelin', 'gender': 'female', 'age': '26',
                                                      'tone': 'icy'}}]}]
        later = steady_voices(scenes)[1]['panels'][0]
        self.assertEqual(later['dialogue'], 'МУЖЧИНА (м): «Нет.»\nЭВЕЛИН (ж): «Да.»\nМУЖЧИНА (мягко): «Тише.»')
        self.assertEqual(later['voiceover_settings'], {'actor': 'Evelin', 'gender': 'female', 'age': '27',
                                                       'tone': 'icy'})

    def test_placeholders_without_voiceover_set_no_voice(self):
        # Lincor EP2: no voiceover, and the required fields filled 'male' / 'none' / '30'
        placeholder = {'actor': 'none', 'gender': 'male', 'age': '30', 'tone': 'neutral'}
        narrator = {'actor': 'none', 'gender': 'female', 'age': '60', 'tone': 'warm'}
        scenes = [{'panels': [{'dialogue': '', 'voiceover': '', 'voiceover_settings': dict(placeholder)}]},
                  {'panels': [{'dialogue': '', 'voiceover': 'Так всё и началось.', 'voiceover_settings': dict(narrator)}]}]
        self.assertEqual(steady_voices(scenes)[1]['panels'][0]['voiceover_settings'], narrator)


if __name__ == '__main__':
    unittest.main()
