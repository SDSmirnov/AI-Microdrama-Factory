"""Bible casting object variants behavior."""
import unittest
from lib.studio.casting.bible_casting import plan
from lib.studio.screenwriter.cast import entries


class ObjectVariantTests(unittest.TestCase):
    def test_an_object_gets_a_card_per_variant_and_the_screenplay_sees_it(self):
        bible = {'periods': [{'id': 'T01', 'label': 'night'}, {'id': 'T02', 'label': 'day two'}], 'entities': {}}
        krab = {'key': 'krab', 'ref_name': 'Krab-04471', 'type': 'Object', 'variants': [
            {'label': 'severed-leg', 'time_context': {'from': 'T02', 'to': 'T02'}, 'context': 'after the shot',
             'variance': 'one leg gone', 'description': 'seven legs'}]}
        self.assertEqual([s.name for s in plan(bible, krab, None)], ['Krab-04471', 'Krab-04471-Severed-Leg'])
        refs = {'Krab-04471': {'type': 'Object'},
                'Krab-04471-Severed-Leg': {'type': 'Object', 'character_ref': 'Krab-04471', 'context': 'after the shot'}}
        self.assertEqual(entries(refs)['thing'], [{'ref_name': 'Krab-04471', 'variations': [
            {'ref_name': 'Krab-04471-Severed-Leg', 'when': 'after the shot'}]}])

    def test_a_label_that_repeats_the_name_does_not_double_it(self):
        """Sevens.07: Stanton-Frelaine-Stanton-Frelaine-Hunter-In-New-York."""
        bible = {'periods': [{'id': 'T01', 'label': 'day one'}], 'entities': {}}
        lighter = {'key': 'lighter', 'ref_name': 'Lighter-Weapon', 'type': 'Object', 'variants': [
            {'label': 'lighter-weapon-aimed', 'time_context': {'from': 'T01', 'to': 'T01'}, 'context': 'in the duel'}]}
        self.assertEqual([s.name for s in plan(bible, lighter, None)], ['Lighter-Weapon', 'Lighter-Weapon-Aimed'])
