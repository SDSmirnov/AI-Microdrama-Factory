"""Pipeline voices behavior."""
import unittest
import unittest.mock
from lib.studio.screenwriter.pipeline import steady_voices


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
