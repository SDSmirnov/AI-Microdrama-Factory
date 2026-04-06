"""Prompt builder video blocks behavior."""
import os
import unittest
from unittest import mock
from lib.animation.prompt_builder import (_positive_locks, _split_dialogue, _style_prefix)
from lib.core.utils import speaker_lines


P6_DIALOGUE = ("Гендир (м): Именно. Всё это допускалось только потому, что актёры продвигали идеи и товары. "
               "Менеджер (м): А сейчас в этом нет необходимости!")


class DialogueTests(unittest.TestCase):
    def test_two_speakers_on_one_line_are_two_lines(self):
        self.assertEqual([h for h, _ in _split_dialogue(P6_DIALOGUE)], ['Гендир (м)', 'Менеджер (м)'])

    def test_a_colon_in_speech_splits_no_line(self):
        self.assertEqual(speaker_lines("Гендир (м): Итог: двести. Вот так."), [('Гендир (м)', 'Итог: двести. Вот так.')])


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
