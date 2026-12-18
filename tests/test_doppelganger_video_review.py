"""Doppelganger S1 video review (2026-12-06, wan-3.0): absent people in the clip, lines in the wrong voice and mouth,
invented speech in silent clips, habits the shot cannot show, monologues cut with their clip."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.prompts import VOICE_CHARS_PER_SEC
from lib.animation.prompt_builder import (_location_map, _positive_locks, _split_dialogue, _style_prefix,
                                          off_screen)
from lib.animation.refs import RefBite
from lib.animation.voices import resolve_voice
from lib.core.utils import speaker_lines
from lib.studio import panel_lint

ACTORS = ('General-Director', 'Manager', 'Chief-Accountant')


def _panel(in_frame: tuple, **fields) -> dict:
    return {'state': {'actors': [{'name': n, 'in_frame': n in in_frame, 'pose': 'seated'} for n in ACTORS]}, **fields}


# the three shapes that sent an absent man's ref and dropped his off-screen lock
P1 = _panel(('General-Director', 'Chief-Accountant'),
            motion_prompt="0s→1.6s: General-Director lowers corporate-tablet between ceo-chair and manager-chair. "
                          "OFF-FRAME: Manager is off-frame.",
            visual_end="MS 36mm low-angle cam@manager-chair\nGeneral-Director: seated, gaze:Chief-Accountant\n"
                       "PROP: corporate-tablet between ceo-chair and manager-chair",
            motion_action="General-Director slaps the corporate-tablet down onto conference-table; Chief-Accountant "
                          "flinches back; Manager shifts forward toward the landing corporate-tablet.")
P5 = _panel(('General-Director', 'Manager'),
            motion_prompt="2.2s→4.6s: Manager sweeps both hands between General-Director at frame-right and off-frame "
                          "Chief-Accountant at frame-left.",
            visual_end="Manager: seated, gesturing between General-Director and off-frame Chief-Accountant")
P7 = _panel(('General-Director',),
            motion_prompt="0s→1.9s: General-Director head pivots 15° toward Manager, gaze locking onto Manager. "
                          "OFF-FRAME: Manager and Chief-Accountant are off-frame.",
            visual_end="ECU 70mm low-angle cam@conference-table\nGeneral-Director: seated, gaze:Manager")


class OffScreenTests(unittest.TestCase):
    def test_an_anchor_a_gaze_or_an_off_frame_mention_lets_nobody_in(self):
        self.assertEqual(off_screen(P1), ['Manager'])
        self.assertEqual(off_screen(P5), ['Chief-Accountant'])
        self.assertEqual(off_screen(P7), ['Manager', 'Chief-Accountant'])

    def test_one_who_acts_or_enters_is_let_in(self):
        walks = {**P7, 'motion_prompt': P7['motion_prompt'] + " 4s: Manager steps into frame-left."}
        self.assertEqual(off_screen(walks), ['Chief-Accountant'])
        enters = {**P7, 'screen_directions': ['Chief-Accountant enters from the left foreground, past the camera.']}
        self.assertEqual(off_screen(enters), ['Manager'])
        ends_in = {**P7, 'visual_end': P7['visual_end'] + "\nManager: seated, frame-left"}
        self.assertEqual(off_screen(ends_in), ['Chief-Accountant'])

    def test_the_location_map_drops_what_an_absent_actor_does(self):
        walk = {**P1, 'motion_action': "Chief-Accountant walks to [window]; Manager walks to [door]."}
        path = _location_map(walk)
        self.assertNotIn('Manager', path)
        self.assertIn('Chief-Accountant walks to [window]', path)

    def test_the_location_map_carries_travel_not_in_place_moves(self):
        """Billionaire S1P2: 'turns his torso 45 degrees' restated ACTION TIMING's turn with other numbers."""
        self.assertEqual(_location_map(P1), '')  # a slap and a flinch: ACTION TIMING has them


P6_DIALOGUE = ("Гендир (м): Именно. Всё это допускалось только потому, что актёры продвигали идеи и товары. "
               "Менеджер (м): А сейчас в этом нет необходимости!")


class DialogueTests(unittest.TestCase):
    def test_two_speakers_on_one_line_are_two_lines(self):
        self.assertEqual([h for h, _ in _split_dialogue(P6_DIALOGUE)], ['Гендир (м)', 'Менеджер (м)'])

    def test_a_colon_in_speech_splits_no_line(self):
        self.assertEqual(speaker_lines("Гендир (м): Итог: двести. Вот так."), [('Гендир (м)', 'Итог: двести. Вот так.')])


INFO = {'General-Director': {'type': 'Character', 'display_name': 'Гендир', 'aliases': ['Гендира'],
                             'voice': 'male, ~50, raspy baritone'},
        'Manager': {'type': 'Character', 'display_name': 'Менеджер', 'aliases': [],
                    'voice': 'male, ~35, smooth tenor'}}
GD = RefBite('<IMAGE_2>', None, 'character', 'General-Director', '')
MANAGER = RefBite('<IMAGE_3>', None, 'character', 'Manager', '')


class VoiceBindingTests(unittest.TestCase):
    def test_a_nick_binds_the_ref_it_names(self):
        """S1P6: 'Гендир' matched no ref name and took the panel actor's (Manager's) tenor."""
        p = {'dialogue': P6_DIALOGUE, 'voiceover_settings': {'actor': 'Manager'}}
        gd, manager = resolve_voice(p, [MANAGER, GD], INFO)
        self.assertIn('raspy baritone', gd.descriptor)
        self.assertIn('(General-Director)', gd.descriptor)
        self.assertIn('smooth tenor', manager.descriptor)

    def test_an_absent_speaker_speaks_off_screen(self):
        """S1P7: Manager's line, only General-Director in the clip: the ECU of General-Director mouthed it."""
        from lib.animation.prompt_builder import build_video_prompt
        p = {**P7, 'panel_index': 7, 'dialogue': 'Менеджер (м): Эврика!',
             'voiceover_settings': {'actor': 'General-Director'}}
        [v] = resolve_voice(p, [GD], INFO)
        self.assertEqual(v.kind, 'off_screen')
        self.assertIn('smooth tenor', v.descriptor)
        self.assertNotIn('baritone', v.descriptor)
        prompt = build_video_prompt(p, [GD], [v], 8)
        self.assertIn('OFF-SCREEN VOICE (Менеджер speaks it, lips in frame do not move): Эврика!', prompt)
        self.assertIn('Lip lock', prompt)
        self.assertNotIn('Speaker-count lock', prompt)

    def test_an_on_screen_speaker_whose_image_the_budget_dropped_still_speaks_on_screen(self):
        p = {**P7, 'dialogue': 'Гендир (м): Эврика!'}
        with self.assertLogs('lib.animation.voices', 'WARNING'):
            [v] = resolve_voice(p, [], INFO)
        self.assertEqual(v.kind, 'dialogue')
        self.assertIn('raspy baritone', v.descriptor)

    def test_a_nick_no_ref_names_stays_unbound(self):
        with self.assertLogs('lib.animation.voices', 'WARNING'):
            [v] = resolve_voice({'dialogue': 'Прохожий (м): Эй!', 'voiceover_settings': {'actor': 'Manager'}},
                                [MANAGER], INFO)
        self.assertEqual((v.kind, v.descriptor), ('dialogue', 'male voice.'))


class SilenceLockTests(unittest.TestCase):
    def test_a_clip_with_nothing_to_say_is_silent(self):
        self.assertIn('Silence lock', _positive_locks({'dialogue': '', 'voiceover': ''}, [], [], []))
        self.assertNotIn('Silence lock', _positive_locks({'dialogue': '', 'voiceover': 'Мы боги.'}, [], [], []))
        self.assertNotIn('Silence lock', _positive_locks({'dialogue': 'Гендир (м): Да.'}, [], [], ['Гендир']))

    def test_no_voiceover_leaves_the_clip_silent(self):
        from lib.animation.prompt_builder import build_video_prompt
        with mock.patch.dict(os.environ, {'NO_VOICEOVER': '1'}):
            prompt = build_video_prompt({'panel_index': 8, 'voiceover': 'Мы — новые боги кинематографа.'}, [], [], 6)
        self.assertIn('Silence lock', prompt)
        self.assertNotIn('боги', prompt)


class PromptTrimTests(unittest.TestCase):
    def test_style_prefix_keeps_whole_sentences_and_no_render_line(self):
        style = "RENDER: Photorealistic 1K\n" + " ".join(f"Sentence {i} about tactile skin texture." for i in range(60))
        out = _style_prefix({'style': style})
        self.assertNotIn('RENDER', out)
        self.assertLessEqual(len(out), 1400)
        self.assertTrue(out.endswith('texture.'), out[-40:])



def _p1a(*panels: dict) -> dict:
    return {'panels': [{'panel_index': i, **p} for i, p in enumerate(panels, 1)]}


class LintTests(unittest.TestCase):
    speaker = staticmethod({'Гендир': 'General-Director', 'Менеджер': 'Manager'}.get)

    def _issues(self, **panel):
        p3 = {'panels': [{'panel_index': 1, 'duration': 4, **panel}]}
        with mock.patch.dict(os.environ, {'AI_VIDEO_MODEL': 'alibaba/wan-3.0'}):
            return [i.message for i in panel_lint.motion_issues(p3, 1, _p1a(P7), speaker=self.speaker)]

    def test_an_out_of_frame_speaker_and_a_pivot_line_fail(self):
        [message] = self._issues(dialogue='Менеджер (м): Эврика!')
        self.assertIn('keeps Manager out of frame', message)
        self.assertEqual(len(self._issues(dialogue='Гендир (м): Эврика!', hook_type='pivot')), 1)
        self.assertEqual(self._issues(voiceover='Артисты отправляются на свалку.', hook_type='pivot'), [])

    def test_two_speakers_on_a_line_and_a_long_line_fail(self):
        messages = self._issues(dialogue=P6_DIALOGUE.replace('Менеджер', 'Гендир'), duration=10)
        self.assertTrue(any('own line' in m for m in messages), messages)
        self.assertTrue(any('over 8' in m for m in messages), messages)

    def test_the_budget_is_the_clip_the_model_makes(self):
        """S1P6: 15 s asked, 10 s made on wan-3.0: the 39-word monologue was squeezed into it."""
        messages = self._issues(dialogue='Гендир (м): ' + 'Слово ' * 7 + '\n' + 'Гендир (м): ' + 'Длиннющее ' * 7
                                + ('\nГендир (м): ' + 'Предложение ' * 6) * 2, duration=15)
        self.assertTrue(any('over the 10s clip' in m for m in messages), messages)
        self.assertTrue(any(f'{VOICE_CHARS_PER_SEC * 10}-char budget of a 10s clip' in m for m in messages), messages)

    def test_a_hook_over_its_cap_fails_in_pass_1_too(self):
        p1 = {'panels': [{'panel_index': 1, 'hook_type': 'cold_open/revelation', 'duration': 7},
                         {'panel_index': 2, 'hook_type': 'escalation', 'duration': 7}]}
        [issue] = panel_lint.architecture_issues(p1, 1)
        self.assertEqual(issue.panel_index, 1)
        self.assertIn('cold_open panel runs 7s, over its 4s cap', issue.message)



ROOM = 'Meeting'
TABLE_ANCHORS = {'room_m': [4.5, 6.0], 'zones': [], 'objects': [  # Len-Film-Meeting-Room
    {'id': 'conference-table', 'label': 'Conference Table', 'x': 0.5, 'y': 0.5, 'z': 0.133, 'width_x': 0.267,
     'depth_y': 0.467, 'facing_degrees_y': -1, 'height_m': 0.8},
    {'id': 'ceo-chair', 'label': 'CEO Chair', 'x': 0.5, 'y': 0.792, 'z': 0.192, 'width_x': 0.144, 'depth_y': 0.108,
     'facing_degrees_y': 0, 'height_m': 1.15},
    {'id': 'manager-chair', 'label': 'Manager Chair', 'x': 0.711, 'y': 0.5, 'z': 0.167, 'width_x': 0.144,
     'depth_y': 0.108, 'facing_degrees_y': 270, 'height_m': 1.0},
    {'id': 'chief-accountant-chair', 'label': 'Chief Accountant Chair', 'x': 0.289, 'y': 0.5, 'z': 0.167,
     'width_x': 0.144, 'depth_y': 0.108, 'facing_degrees_y': 90, 'height_m': 1.0}]}
TABLE_REFS = {f'{ROOM}-View-From-Entrance': {'name': f'{ROOM}-View-From-Entrance', 'type': 'Room',
                                             'anchor_points': TABLE_ANCHORS},
              f'{ROOM}-View-From-Left-Wall': {'name': f'{ROOM}-View-From-Left-Wall', 'type': 'Room'}}


def _seated(name: str, chair: str, gaze: str) -> dict:
    return {'name': name, 'in_frame': True, 'visual_ref': name, 'position': f'seated in [{chair}]', 'gaze_target': gaze,
            'placement': {'anchor': chair, 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}}


class TableLineTests(unittest.TestCase):
    def test_corner_seating_is_spelled_out(self):
        """S1P5: the sketch sat General-Director at the table's head, Manager on its long side; the render put them
        face to face across the width, General-Director in Chief-Accountant's place."""
        from lib.studio.room_blocking import blocking_block, panel_blocking
        p = {'panel_index': 5, 'scale': 'MS', 'location_references': [f'{ROOM}-View-From-Left-Wall'],
             'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Manager'}},
             'state': {'actors': [_seated('General-Director', 'ceo-chair', 'Manager'),
                                  _seated('Manager', 'manager-chair', 'General-Director')]}}
        block = blocking_block(panel_blocking(p, None, TABLE_REFS.get))
        self.assertIn("Table: [conference-table] runs across the frame, frame-left to frame-right; General-Director at "
                      "its frame-left end, Manager at its far long side — at right angles across a corner, not facing "
                      "each other across it.", block)

    def test_across_the_width_from_the_entrance(self):
        from lib.studio.room_blocking import panel_blocking, table_line
        p = {'panel_index': 1, 'scale': 'WS', 'location_references': [f'{ROOM}-View-From-Entrance'],
             'state': {'actors': [_seated('Chief-Accountant', 'chief-accountant-chair', 'Manager'),
                                  _seated('Manager', 'manager-chair', 'Chief-Accountant')]}}
        line = table_line(panel_blocking(p, None, TABLE_REFS.get))
        self.assertIn('runs away from the lens, into depth', line)
        self.assertIn('facing each other across its width', line)



def _moving(move: str, scale: str = 'CU', speed: str = 'Slow', **fields) -> dict:
    return {'panel_index': 9, 'visual_start': f'{scale} 50mm low-angle cam@conference-table',
            'drama_requirements': {'shot_scale': scale, 'movement_intent': {'type': move, 'dynamic_speed': speed}},
            **fields}


class CameraTests(unittest.TestCase):
    """WAN camera review: P9, the one Static panel, pulled back; P5's Pan orbited; P3's Truck crossed the line."""

    def test_a_static_panel_locks_the_camera_in_three_blocks(self):
        from lib.animation.prompt_builder import build_video_prompt
        prompt = build_video_prompt(_moving('Static', speed='None', lights_and_camera='CU, static locked-off camera'),
                                    [], [], 6)
        camera = prompt.split('CAMERA:')[1].split('\n\n')[0]
        self.assertTrue(camera.strip().startswith('Camera move: None — a locked-off tripod'), camera)
        self.assertIn('CU, static locked-off camera', camera)
        self.assertIn('The camera does not move', prompt.split('FORMAT MODE:')[1].split('\n\n')[0])
        self.assertNotIn('corrective motion', prompt)

    def test_each_move_names_what_it_must_not_do(self):
        from lib.animation.prompt_builder import camera_move
        self.assertIn('turns in place on a fixed tripod head; it does not travel or orbit', camera_move(_moving('Pan')))
        self.assertIn('Slow dolly-in', camera_move(_moving('Dolly-in')))
        self.assertIn('Quick lateral truck', camera_move(_moving('Truck', 'MS', 'Burst')))
        self.assertIn("operator's small corrective motion", camera_move(_moving('Handheld-shake', 'MS')))
        self.assertEqual(camera_move({'panel_index': 1}), '')

    def test_the_style_camera_line_stays_out_of_the_prefix(self):
        style = ("STYLE: Photorealistic Cinematic satire.\nCAMERA: Arri Alexa Mini LF (restrained handheld "
                 "micro-movement for commuter chaos)\nLIGHT: cold fluorescent.")
        out = _style_prefix({'style': style})
        self.assertNotIn('handheld', out)
        self.assertIn('cold fluorescent', out)

    def test_a_close_shot_that_travels_or_turns_fails_pass_1(self):
        p1 = {'panels': [{**_moving('Pan'), 'panel_index': 5}, {**_moving('Dolly-in', 'ECU'), 'panel_index': 7},
                         {**_moving('Pan', 'MS'), 'panel_index': 8}]}
        self.assertEqual([(i.panel_index, i.message[:24]) for i in panel_lint.architecture_issues(p1, 1)],
                         [(5, 'a CU with a Pan camera: ')])

    def test_a_close_shot_acting_below_its_frame_fails_pass_3(self):
        def issues(scale, motion):
            p1 = {'panels': [{'panel_index': 1, 'drama_requirements': {'shot_scale': scale}}]}
            p3 = {'panels': [{'panel_index': 1, 'motion_prompt': motion}]}
            return [i.message for i in panel_lint.motion_issues(p3, 1, p1=p1)]
        [cu] = issues('CU', "5s: Manager's right arm plunges 20 cm below lower frame-edge toward the tablet.")
        self.assertIn('below the frame', cu)
        self.assertEqual(issues('CU', "2s: Manager's right hand rises from below lower frame-edge to nose level."), [])
        self.assertEqual(issues('MS', "Manager's arm plunges below lower frame-edge."), [])
        [ecu] = issues('ECU', '1.9s→3.8s: General-Director face leans 15 cm toward Manager.')
        self.assertIn('face leans', ecu)
        self.assertEqual(issues('ECU', "Dima leans Dima's head 3 cm back."), [])



def _cabin_refs(room_m: list, template: str = '') -> dict:
    """Two transverse benches across a 3.1 m aisle, facing each other, in a cabin entered at y=0."""
    anchors = {'room_m': room_m, 'zones': [{'id': 'aisle-center', 'label': 'Aisle', 'x': 0.5, 'y': 0.5}], 'objects': [
        {'id': 'far-bench', 'label': 'Bench', 'x': 0.25, 'y': 0.55, 'z': 0.1, 'width_x': 0.4, 'depth_y': 0.03,
         'facing_degrees_y': 0},
        {'id': 'near-bench', 'label': 'Bench', 'x': 0.25, 'y': 0.45, 'z': 0.1, 'width_x': 0.4, 'depth_y': 0.03,
         'facing_degrees_y': 180}]}
    views = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
             'View-Center-To-Far', 'View-Center-To-Entrance')
    refs = {f'Cabin-{v}': {'name': f'Cabin-{v}', 'type': 'Room'} for v in views}
    refs['Cabin-View-From-Entrance'].update(anchor_points=anchors, template=template)
    return refs


def _bench_pair(view: str) -> dict:
    def sit(name, side):
        return {'name': name, 'in_frame': True, 'visual_ref': name, 'position': f'seated on the {side} of [far-bench]',
                'placement': {'anchor': 'far-bench', 'relation': side, 'target': '', 'distance_m': 0,
                              'posture': 'seated'}}
    return {'panel_index': 1, 'scale': 'MS', 'location_references': [f'Cabin-{view}'],
            'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Dima'}},
            'state': {'actors': [sit('Dima', 'left-of'), sit('Kolya', 'right-of')]}}


class CabinViewTests(unittest.TestCase):
    """S2: the carriage was cut between its two side walls; films shoot a carriage or an airliner end to end."""

    def test_a_side_wall_view_in_a_vehicle_cabin_turns_to_an_end_view(self):
        from lib.studio.room_blocking import SIDE_VIEWS, panel_blocking
        b = panel_blocking(_bench_pair('View-From-Left-Wall'), None, _cabin_refs([3.1, 16.75], 'commuter-carriage').get)
        self.assertNotIn(b.suffix, SIDE_VIEWS)
        self.assertIn(b.suffix, ('View-From-Entrance', 'View-Center-To-Far'))  # the far bench faces the entrance

    def test_a_long_room_is_axial_and_a_square_room_keeps_its_side_views(self):
        from lib.studio.room_blocking import axial, usable_views
        self.assertTrue(axial('Cabin', _cabin_refs([3.0, 8.0]).get))
        square = _cabin_refs([5.0, 4.0]).get
        self.assertFalse(axial('Cabin', square))
        self.assertIn('View-From-Left-Wall', usable_views('Cabin', 'View-From-Entrance', square))


if __name__ == '__main__':
    unittest.main()


class BillionaireI2VTests(unittest.TestCase):
    """Billionaire clips-wan: three blocks that contradicted the shot or the speaker lock."""

    def test_style_prefix_drops_storyboard_lines_and_the_lens_set(self):
        style = ("FRAME_SAFETY: faces in the middle 65%\nPANEL_GRID: 9 panel-pairs per grid\n"
                 "STYLE: Photorealistic Cinematic.\nLENS: Zeiss Supreme Prime set — 35mm, 50mm, 85mm")
        self.assertEqual(_style_prefix({'style': style}), "STYLE: Photorealistic Cinematic.")

    def test_background_sounds_carry_no_voice(self):
        from lib.animation.prompt_builder import _audio_block
        text, _ = _audio_block({'sound_design': "Quiet velvety feminine voice, crisp stiletto tap on asphalt, "
                                                "distant crowd chatter"}, [])
        self.assertIn("crisp stiletto tap on asphalt, distant crowd chatter", text)
        self.assertNotIn("feminine voice", text)

    def test_background_motion_skips_people_with_timed_beats(self):
        from lib.animation.prompt_builder import background_motion
        panel = {'motion_prompt': "0s→1.5s: Alisa steps closer. CONCURRENT: Ruslan-Vikontov left hand retracts.",
                 'state': {'actors': [
                     {'name': 'Ruslan-Vikontov', 'in_frame': True, 'parallel_action': 'holds his posture turned toward the gates'},
                     {'name': 'Mihail', 'in_frame': True, 'parallel_action': 'keeps both hands on the wheel'}]}}
        self.assertEqual(background_motion(panel), '- Mihail: keeps both hands on the wheel')
