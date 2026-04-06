"""Cards are dressed, dry and of their own species: Unforgiven's Davey, first seen leaping from a bed, was cast naked in the
snow, his pony with a man's face, and Ned under his horse's name."""
import tempfile
import unittest
from pathlib import Path

from lib.core.project import Project
from lib.core.prompts import DRESSED
from lib.studio.bible.enrichment import _ENRICH_RULES
from lib.studio.bible.name_merge import _mounts
from lib.studio.casting.bible_casting import (
    _cast_entity, _cast_look_block, entry_prompt, face_traits, is_animal, plan, undressed,
)


def character(name, look='', role='', variants=()):
    return {'key': name.lower(), 'ref_name': name, 'type': 'Character', 'role': role, 'visual_desc': look, 'aliases': [],
            'features': [], 'refs': [], 'chapters': ['c1'], 'periods': ['T01'], 'variants': [
                {'label': label, 'description': text, 'variance': '', 'context': '',
                 'time_context': {'from': 'T01', 'to': 'T01'}} for label, text in variants]}


def bible(*entities):
    return {'periods': [{'id': 'T01', 'label': 'Day 1', 'season': 'winter'}], 'chapters': [{'id': 'c1'}],
            'entities': {e['key']: e for e in entities}}


class CastLLM:
    def __init__(self, *looks):
        self.looks = list(looks)

    def make_json(self, prompt, schema):
        return [{'name': 'Davey', 'visual_desc': self.looks.pop(0), 'video_visual_desc': ''}]


class DressedTests(unittest.TestCase):
    def cast(self, *looks):
        davey = character('Davey', 'a kid, naked')
        with tempfile.TemporaryDirectory() as tmp:
            project = Project(ref_dir=Path(tmp))
            slots = plan(bible(davey), davey, None)
            return _cast_entity(bible(davey), davey, slots, slots, 'h', '', {}, {}, CastLLM(*looks), project)

    def test_an_undressed_card_is_asked_for_again_and_never_written(self):
        self.assertEqual(self.cast('He is naked.', 'A green cotton shirt.')['written'], ['Davey'])
        self.assertEqual(self.cast('He is naked.', 'No clothing.')['failed'], ['Davey'])

    def test_an_undressed_variant_gets_no_card(self):
        bill = character('Bill', 'a coat', variants=[('unclothed-except-hat', 'hat and boots'), ('wounded', 'a torn coat')])
        self.assertEqual([s.name for s in plan(bible(bill), bill, None)], ['Bill', 'Bill-Wounded'])

    def test_a_creature_a_naked_blade_and_a_nude_heel_are_no_undress(self):
        self.assertFalse(undressed(character('Grey', role='alien creature'), 'naked grey skin'))
        self.assertFalse(undressed(character('Ann'), 'a naked blade at her hip, nude heels'))

    def test_a_person_told_with_a_creature_is_still_dressed(self):
        for person in (character('Anna', role='a girl haunted by a ghost'), character('Kate', 'a woman of 30', role='robot engineer')):
            self.assertTrue(undressed(person, 'She is naked.'), person['key'])

    def test_the_bible_and_casting_share_the_rule(self):
        self.assertIn(DRESSED, _ENRICH_RULES)
        self.assertIn(DRESSED, _cast_look_block({'type': 'Character'}, {}))

    def test_a_person_s_card_carries_no_weather(self):
        davey = character('Davey')
        self.assertIn('drawn dry and in plain light', entry_prompt(bible(davey), davey, plan(bible(davey), davey, None), {}, []))


class AnimalTests(unittest.TestCase):
    def test_an_animal_is_dealt_no_human_face(self):
        pony, fox = character('Paint-Pony', 'a chestnut coat, a halter'), character('Megan-Fox', 'a tall woman')
        ridden, owned = character('Grey-Mare', 'a grey mare ridden by the girl'), character('Hunting-Dog', "the old man's hound")
        self.assertTrue(all(map(is_animal, (pony, ridden, owned))))
        self.assertFalse(is_animal(character('Black-Cat', 'a delicate woman')))
        self.assertEqual(set(face_traits(bible(pony, fox))), {'megan-fox'})

    def test_a_man_and_his_horse_stay_apart(self):
        self.assertEqual(_mounts(['ned', 'ned-horse', 'ned-logan'], 'Ned-Logan'), ['ned-horse'])
        self.assertEqual(_mounts(['delilah', 'delilahs-horse'], 'Delilah'), ['delilahs-horse'])
        self.assertEqual(_mounts(['paint', 'paint-pony'], 'Paint-Pony'), [])
