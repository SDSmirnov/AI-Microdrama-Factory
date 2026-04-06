"""Voices binding behavior."""
import unittest
from lib.animation.refs import RefBite
from lib.animation.voices import resolve_voice


ACTORS = ('General-Director', 'Manager', 'Chief-Accountant')


def _panel(in_frame: tuple, **fields) -> dict:
    return {'state': {'actors': [{'name': n, 'in_frame': n in in_frame, 'pose': 'seated'} for n in ACTORS]}, **fields}


P7 = _panel(('General-Director',),
            motion_prompt="0s→1.9s: General-Director head pivots 15° toward Manager, gaze locking onto Manager. "
                          "OFF-FRAME: Manager and Chief-Accountant are off-frame.",
            visual_end="ECU 70mm low-angle cam@conference-table\nGeneral-Director: seated, gaze:Manager")


P6_DIALOGUE = ("Гендир (м): Именно. Всё это допускалось только потому, что актёры продвигали идеи и товары. "
               "Менеджер (м): А сейчас в этом нет необходимости!")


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
