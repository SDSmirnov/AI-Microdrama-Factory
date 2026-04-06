"""Archivist ref filter behavior."""
import unittest


class PartOfAnotherTests(unittest.TestCase):
    def test_worn_things_and_furniture_get_no_card(self):
        """Sevens: a Protec-Suit jacket card in charcoal fought Frelaine's forest-green suit look; the couch and the
        coffee table had cards beside the room's views."""
        from lib.studio.bible.bible_query import needs_ref
        def obj(key): return {'key': key, 'name': key, 'type': 'Object', 'refs': [{}] * 4, 'chapters': ['1']}
        for key in ('protec-suit-special', 'frelaines-belt', 'couch', 'coffee-table', 'largest-armchair'):
            self.assertFalse(needs_ref(obj(key)), key)
        for key in ('revolver', 'cigarette-lighter-weapon', 'suitcase', 'trick-canes'):
            self.assertTrue(needs_ref(obj(key)), key)
        self.assertTrue(needs_ref({**obj('couch'), 'type': 'Character'}))
