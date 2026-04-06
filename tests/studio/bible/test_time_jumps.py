"""The present moves on inside a chapter: Unforgiven's first opens in a Nebraska winter and goes on "Some months later" in
Kansas, and as one period it put snow on everyone's card."""
import tempfile
import unittest
from pathlib import Path

from lib.core.utils import TIME_JUMP
from lib.studio.bible import archivist, name_merge, source_text, story_timeline

TEXT = 'Snow fell on the street. Some months later the hog lay in mud. He recalled the war, the smoke. The hog rose.'


def passage(kind, starts_at, ends_at=''):
    return {'kind': kind, 'starts_at': starts_at, 'ends_at': ends_at, 'label': kind, 'season': 'summer'}


class TimeJumpTests(unittest.TestCase):
    def setUp(self):
        self.chunk = source_text.Chunk('c#001', 'c', 0, TEXT)
        fact = lambda q: {'fact': q, 'quote': q, 'kind': 'appearance', 'explicit': True}
        self.extracted = {'c#001': {'time': {'season': 'winter'}, 'detours': [
            passage(TIME_JUMP, 'Some months later'), passage('flashback', 'He recalled the war', 'the smoke')],
            'entities': [{'ref_name': 'Hog', 'type': 'Character', 'names': [], 'facts': [
                fact('Snow fell on the street'), fact('the hog lay in mud'), fact('the war, the smoke'), fact('The hog rose')]}]}}

    def test_each_fact_takes_the_period_of_its_innermost_passage(self):
        assign = {'c#001': 'T01', 'c#001~1': 'T02', 'c#001~2': 'T00'}
        refs, _ = name_merge._references([self.chunk], self.extracted, assign)
        self.assertEqual([r['period'] for r in refs], ['T01', 'T02', 'T00', 'T02'])

    def test_a_jump_is_no_detour_the_screenplay_may_show(self):
        envs = archivist.detour_envs([self.chunk], self.extracted, {}, {})
        self.assertEqual([e['id'] for e in envs], ['c#001~2'])

    def test_an_unplaced_fragment_goes_on_from_the_jump(self):
        after = source_text.Chunk('c#002', 'c', len(TEXT), 'The hog ate.')
        reply = {'periods': [{'id': 'T01', 'order': 1, 'season': 'winter'}, {'id': 'T02', 'order': 2, 'season': 'summer'}],
                 'chunks': [{'chunk': 'c#001', 'period': 'T01'}, {'chunk': 'c#001~1', 'period': 'T02'}]}
        prompts = []

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return reply

        with tempfile.TemporaryDirectory() as tmp:
            _, assign = story_timeline._timeline([self.chunk, after], self.extracted, LLM(), Path(tmp), False)
        self.assertEqual(assign['c#002'], 'T02')
        self.assertRegex(prompts[0], rf'(?m)^  c#001~1 \|.*summer.*\| {TIME_JUMP}$')
