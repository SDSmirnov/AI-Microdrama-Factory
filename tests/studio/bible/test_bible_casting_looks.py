"""Bible casting looks behavior."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from lib.core.prompts import GROUP_CARD
from lib.studio.bible.bible_query import chapter_texts
from lib.studio.bible.ref_names import latin_name, ref_key
from lib.studio.casting.bible_casting import _LIGHT_LOOKS, Slot, _forced, _misfits, entry_prompt, region_text, stated_age
from lib.studio.screenwriter.pipeline import steady_voices
from tests.support import placement_actor as actor


CHAIR = {'anchor': 'operator-chair', 'relation': 'on', 'posture': 'seated'}


def chen(gaze='', **extra):
    a = actor('Chen', gaze=gaze, posture='seated', position='seated on [operator-chair] facing the desk', **extra)
    a['placement'] = {**a['placement'], **CHAIR}
    return a


class CastingTests(unittest.TestCase):
    def test_looks_the_bible_contradicts_are_not_dealt(self):
        lin = {'visual_desc': '', 'refs': [{'fact': 'thirty-four years old, office plumpness from stable salary'}]}
        self.assertEqual(stated_age(lin['refs'][0]['fact']), 34)
        self.assertTrue({'salt-and-pepper hair', 'gaunt hollow-cheeked face', 'lanky and long-limbed, ~190 cm'}
                        <= _misfits(lin))

    def test_a_group_card_says_how_many_people_it_is(self):
        """Prize: 'the Thompson gang' was cast as its spokesman, one man."""
        gang = {'key': 'gang', 'ref_name': 'Gang', 'type': 'Character', 'role': 'killers', 'visual_desc': '', 'refs': [],
                'looks': [], 'names': ['Gang'], 'chapters': []}
        slot = Slot('Gang', '', '', '')
        self.assertIn(GROUP_CARD, entry_prompt({'entities': {'gang': gang}, 'periods': []}, gang, [slot], {}, []))
        for said, kept in ((4, 4), (None, 1), (0, 1), ('several', 1)):
            self.assertEqual(_forced(gang, slot, [slot], {'headcount': said}, {}, 'h', {})['headcount'], kept)

    def test_a_ukrainian_i_keeps_its_letter(self):
        self.assertEqual(latin_name('Лінь Вэй-мін'), 'Lin-Vey-Min')
        self.assertEqual(ref_key('Лінь'), 'lin')

    def test_the_ref_voice_fixes_age_across_nicks(self):
        refs = {'Chen': {'type': 'Character', 'voice': 'male, 26, soft clear tenor'}}
        scenes = [{'panels': [{'voiceover': 'x', 'voiceover_settings': {'actor': 'Chen', 'gender': 'male', 'age': '28'}},
                              {'voiceover': '', 'voiceover_settings': {'actor': 'Chen', 'gender': 'male', 'age': '48'}}]}]
        steady_voices(scenes, refs)
        self.assertEqual({p['voiceover_settings']['age'] for p in scenes[0]['panels']}, {'26'})


    def test_a_dark_haired_region_deals_no_light_hair_or_eyes(self):
        region = region_text('# World\n\n## Setting\n{"location": "Taiwan Strait; Kaohsiung"}\n\n## Protagonist\n- Lin')
        self.assertIn('Taiwan', region)
        chen = {'role': 'robotics engineer', 'refs': [{'fact': 'twenty-six years old'}]}
        self.assertTrue(set(_LIGHT_LOOKS) <= _misfits(chen, region))
        self.assertFalse(set(_LIGHT_LOOKS) & _misfits({'role': 'American liaison officer'}, region))  # another origin
        self.assertFalse(set(_LIGHT_LOOKS) & _misfits(chen, 'Moscow, 1990s'))
        self.assertFalse(set(_LIGHT_LOOKS) & _misfits(chen, 'корень зла, индивидуальный подход'))  # no country stem

    def test_an_episode_copied_beside_the_bible_keeps_its_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                Path('s01e002.txt').write_text('Линь стоял.', encoding='utf-8')
                bible = {'chapters': [{'id': 's01e002', 'path': 'book-split/s01e002.txt',
                                       'sha': hashlib.sha256('Линь стоял.'.encode()).hexdigest()}]}
                self.assertEqual(chapter_texts(bible), {'s01e002': 'Линь стоял.'})
            finally:
                os.chdir(cwd)
