"""bible['detours']: who and where each detour shows, from the references inside its span. Oldie: Akiro and the
Okinawa coast belonged to no detour, and the screenplay staged their flashback on an empty place."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import archivist

PRESENT = 'Джошуа лежал на берегу. '
MEMORY = 'Он вспомнил побережье Окинавы и глаза Акиро. '
TEXT = PRESENT + MEMORY + 'Ниндзя прыгнул.'


def _ref(chapter: str, offset: int | None, origin: str = 'story') -> dict:
    return {'chapter': chapter, 'offset': offset, 'origin': origin}


def _entity(key: str, kind: str, *refs) -> dict:
    return {'key': key, 'type': kind, 'refs': list(refs)}


class DetourEnvTests(unittest.TestCase):
    def setUp(self):
        # the chunk starts 1000 characters into its chapter: offsets and spans differ by exactly that
        self.chunk = archivist.Chunk('c#002', 'c', 1000, TEXT)
        self.extracted = {'c#002': {'time': {}, 'detours': [
            {'starts_at': 'Он вспомнил', 'ends_at': 'глаза Акиро.', 'label': 'flashback: Okinawa'}]}}
        def at(word: str) -> int:
            return 1000 + TEXT.index(word)
        self.entities = {
            'okinawa-coast': _entity('okinawa-coast', 'Outdoor', _ref('c', at('Окинавы'))),
            'akiro': _entity('akiro', 'Character', _ref('c', at('Акиро'))),
            'dzhoshua': _entity('dzhoshua', 'Character', _ref('c', at('Джошуа'))),
            # inside the span only if the chunk offset were ignored
            'ninja': _entity('ninja', 'Character', _ref('c', TEXT.index('Окинавы'))),
            'setup-note': _entity('setup-note', 'Object', _ref('c', at('Акиро'), origin='setup')),
        }

    def _envs(self):
        return archivist.detour_envs([self.chunk], self.extracted, {'c#002': 'T01', 'c#002~1': 'T00'}, self.entities)

    def test_who_and_where_are_the_entities_inside_the_span(self):
        (env,) = self._envs()
        self.assertEqual((env['id'], env['period'], env['what']), ('c#002~1', 'T00', 'flashback: Okinawa'))
        self.assertEqual((env['where'], env['who']), (['okinawa-coast'], ['akiro']))

    def test_a_detour_with_no_place_is_reported(self):
        del self.entities['okinawa-coast']
        with self.assertLogs(archivist.logger, 'WARNING') as logs:
            (env,) = self._envs()
        self.assertEqual(env['where'], [])
        self.assertIn('no place', logs.output[0])

    def test_a_whole_fragment_detour_spans_the_fragment(self):
        self.extracted['c#002'] = {'time': {'detour': 'flashback', 'label': 'childhood'}}
        (env,) = archivist.detour_envs([self.chunk], self.extracted, {'c#002': 'T00'}, self.entities)
        self.assertEqual((env['id'], sorted(env['who'])), ('c#002', ['akiro', 'dzhoshua']))

    def test_no_detour_no_entry(self):
        self.extracted['c#002'] = {'time': {}}
        self.assertEqual(self._envs(), [])

    def test_the_markdown_lists_them_and_flags_a_missing_place(self):
        md = archivist.render_markdown({'periods': [], 'chapters': [], 'entities': {}, 'detours': [
            {'id': 'c#002~1', 'period': 'T00', 'what': 'flashback', 'where': [], 'who': ['akiro']}]})
        self.assertIn('| c#002~1 | T00 | flashback | **no place** | akiro |', md)


if __name__ == '__main__':
    unittest.main()
