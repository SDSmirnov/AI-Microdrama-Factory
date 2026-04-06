"""Bible casting kin behavior."""
import unittest
from lib.studio.casting.bible_casting import FACE_AXES, HERITABLE, _axes, face_traits, kin


def person(key, role='', offset=0, chapters=('c1',), **extra):
    return {'key': key, 'ref_name': key.title(), 'type': 'Character', 'role': role, 'aliases': extra.get('aliases', []),
            'chapters': list(chapters), 'refs': [{'chapter': chapters[0], 'offset': offset, 'fact': extra.get('fact', '')}]}


def bible(*people):
    return {'chapters': [{'id': 'c1'}], 'entities': {p['key']: p for p in people}}


class KinFaceTests(unittest.TestCase):
    """Sniper S4: the corpse is his brother, and the brothers were dealt unlike faces."""

    def setUp(self):
        self.book = bible(
            person('hero', 'A Republican sniper on a rooftop.', 10, aliases=['The Republican sniper']),
            person('enemy', "An opposing sniper who turns out to be the Republican sniper's brother.", 50),
            *(person(f'extra-{i}', 'A passer-by.', 20 + i) for i in range(4)))

    def test_a_brother_named_by_alias_is_kin_both_ways(self):
        self.assertEqual(kin(self.book), {'enemy': {'hero'}, 'hero': {'enemy'}})

    def test_other_kin_forms(self):
        for role in ('The twin sister of Anna.', 'Her mother Anna, a widow.', "Anna's younger son."):
            self.assertEqual(kin(bible(person('anna', '', 1), person('kid', role, 2))), {'anna': {'kid'}, 'kid': {'anna'}})
        self.assertEqual(kin(bible(person('anna', '', 1), person('kid', "Anna's mother-in-law.", 2))), {})

    def test_brothers_share_the_heritable_axes_and_deal_the_rest(self):
        faces = {k: _axes(v) for k, v in face_traits(self.book, seed=0).items()}
        self.assertEqual({a: faces['hero'][a] for a in HERITABLE}, {a: faces['enemy'][a] for a in HERITABLE})
        self.assertEqual(set(faces['enemy']), set(FACE_AXES))
        unrelated = face_traits(bible(*(e for k, e in self.book['entities'].items() if k != 'hero'),
                                      person('hero', 'A sniper.', 10)), seed=0)
        self.assertEqual(faces['enemy']['build'], _axes(unrelated['enemy'])['build'])  # still its own dealing

    def test_unrelated_co_cast_still_avoid_each_other(self):
        faces = {k: _axes(v) for k, v in face_traits(self.book, seed=0).items()}
        for axis in HERITABLE:
            others = [faces[k][axis] for k in faces if k != 'enemy']
            self.assertEqual(len(set(others)), len(others), axis)

    def test_kin_wins_over_a_kept_look_of_the_later_one_only(self):
        dealt = face_traits(bible(*(person(k, 'A sniper.', o) for k, o in (('hero', 10), ('enemy', 50)))), seed=0)
        faces = face_traits(self.book, seed=0, kept=dealt)
        self.assertEqual(faces['hero'], dealt['hero'])
        self.assertNotEqual(faces['enemy'], dealt['enemy'])
        self.assertEqual(_axes(faces['enemy'])['mark'], _axes(dealt['enemy'])['mark'])
        self.assertEqual(faces, face_traits(self.book, seed=0, kept=faces))  # stored after the rewrite: stable

    def test_the_text_order_picks_the_elder_not_a_setup_note(self):
        """A setup note (no offset) put the enemy first in dealing order; the hero is shown first."""
        enemy = person('enemy', "The Republican sniper's brother.", 50)
        enemy['refs'].append({'chapter': 'c1', 'offset': None, 'fact': 'Armed with a rifle.'})
        book = bible(person('hero', '', 10, aliases=['The Republican sniper']), enemy)
        kept = {'hero': face_traits(bible(person('hero', '', 10)), seed=0)['hero']}
        self.assertEqual(face_traits(book, seed=0, kept=kept)['hero'], kept['hero'])

    def test_a_trait_that_misfits_the_relative_is_dealt(self):
        father = person('father', '', 1)
        son = person('son', "The father's son, 20 years old.", 2)
        old = face_traits(bible(father), seed=0)['father'].replace(_axes(face_traits(bible(father), seed=0)['father'])['hair'],
                                                                   'salt-and-pepper hair')
        faces = face_traits(bible(father, son), seed=0, kept={'father': old})
        self.assertNotEqual(_axes(faces['son'])['hair'], 'salt-and-pepper hair')
        self.assertEqual(_axes(faces['son'])['nose'], _axes(old)['nose'])
