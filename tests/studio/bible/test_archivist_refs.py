"""Archivist refs behavior."""
import unittest
from lib.studio.bible.bible_query import needs_ref


class CastingTests(unittest.TestCase):
    def test_an_object_named_often_gets_a_ref(self):
        """The cane: six mentions, two facts, in every panel of Evelin's; no ref was cast."""
        cane = {'type': 'Object', 'refs': [{}, {}], 'chapters': ['c1'], 'aliases': ['трость', 'трости']}
        self.assertTrue(needs_ref(cane, {'c1': 'трость ' * 3 + 'трости ' * 3}))
        self.assertFalse(needs_ref(cane, {'c1': 'трость'}))
