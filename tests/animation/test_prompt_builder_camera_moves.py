"""Prompt builder camera moves behavior."""
import unittest
from lib.animation.prompt_builder import (_style_prefix)
from lib.studio.qa import panel_lint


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
