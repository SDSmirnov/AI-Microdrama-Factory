"""Episodics and bible detours in the episode plan. Oldie: the plan staged a flashback the bible did not list, with
Akiro (a bible entity under the casting threshold) and an empty place."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import ledger
from lib.studio.screenwriter import cast
from lib.studio.screenwriter.episodes import detour_ids_of, episodes_brief


def _entity(key, ref_name, kind, chapters=('c1',)):
    return {'key': key, 'ref_name': ref_name, 'type': kind, 'aliases': [ref_name], 'role': f'{ref_name} role',
            'chapters': list(chapters), 'refs': []}


BIBLE = {'entities': {e['key']: e for e in (
    _entity('dzhoshua', 'Dzhoshua', 'Character'),
    _entity('akiro', 'Akiro-Kurosava', 'Character'),
    _entity('okinawa', 'Okinawa-Coast', 'Outdoor'),
    _entity('elsewhere', 'Elsewhere-Man', 'Character', chapters=('c2',)))},
    'detours': [{'id': 'c1#001~1', 'chapter': 'c1', 'what': 'flashback: Okinawa', 'where': ['okinawa'],
                 'who': ['akiro', 'dzhoshua']},
                {'id': 'c2#001~1', 'chapter': 'c2', 'what': 'other', 'where': [], 'who': []}]}
REFS = {'Dzhoshua': {'type': 'Character', 'bible_key': 'dzhoshua'}}


class ScopeTests(unittest.TestCase):
    def test_episodics_are_the_chapter_s_entities_without_a_ref(self):
        scope = cast.story_scope(BIBLE, 'c1', REFS)
        self.assertEqual([(e['ref_name'], e['kind'], e['detours']) for e in scope['episodics']],
                         [('Akiro-Kurosava', 'person', ['c1#001~1']), ('Okinawa-Coast', 'place', ['c1#001~1'])])

    def test_detours_are_the_chapter_s_with_ref_names(self):
        (d,) = cast.story_scope(BIBLE, 'c1', REFS)['detours']
        self.assertEqual((d['where'], d['who']), (['Okinawa-Coast'], ['Akiro-Kurosava', 'Dzhoshua']))

    def test_an_older_bible_has_no_detour_list(self):
        old = {k: v for k, v in BIBLE.items() if k != 'detours'}
        self.assertIsNone(cast.story_scope(old, 'c1', REFS)['detours'])
        self.assertIsNone(detour_ids_of(cast.story_scope(old, 'c1', REFS)))

    def test_no_bible_no_scope(self):
        self.assertEqual((cast.story_scope(None, 'c1', REFS), cast.story_block({})), ({}, ''))

    def test_the_plan_brief_carries_both_blocks(self):
        brief, _ = episodes_brief({}, {'format': {'panel_count_options': [6]}}, REFS, cast.story_scope(BIBLE, 'c1', REFS))
        self.assertIn('EPISODICS', brief)
        self.assertIn('"id": "c1#001~1"', brief)


def _plan(*scenes):
    return {'episodes': [{'episode_id': 1, 'scenes': [
        {'scene_local_id': i, 'location': 'X', 'transition_in': 'new_location',
         'environment': {'kind': 'single', 'places': ['X']}, **s} for i, s in enumerate(scenes, 1)]}]}


class DetourLintTests(unittest.TestCase):
    def _messages(self, plan, ids=frozenset({'c1#001~1'})):
        return [i.message for i in ledger.screenplay_issues(plan, None, ids) if 'detour_id' in i.message]

    def test_a_detour_scene_naming_a_bible_detour_passes(self):
        self.assertEqual(self._messages(_plan({'detour': 'flashback', 'detour_id': 'c1#001~1'})), [])

    def test_an_invented_or_unnamed_detour_is_an_issue(self):
        self.assertEqual(len(self._messages(_plan({'detour': 'flashback', 'detour_id': 'made-up'},
                                                  {'detour': 'vision'}))), 2)

    def test_present_scenes_are_not_checked(self):
        self.assertEqual(self._messages(_plan({'detour': 'none'})), [])

    def test_no_bible_list_no_check(self):
        self.assertEqual(self._messages(_plan({'detour': 'flashback'}), ids=None), [])


if __name__ == '__main__':
    unittest.main()


class EmptyPlaceTests(unittest.TestCase):
    """Oldie scene 7: location '' and places [''] went through to a scene staged on the wrong place's view."""

    def _empty(self, **scene):
        return [i for i in ledger.screenplay_issues(_plan(scene)) if 'empty place' in i.message]

    def test_an_empty_location_or_place_is_an_issue(self):
        self.assertEqual(len(self._empty(location='', environment={'kind': 'single', 'places': ['']})), 1)
        self.assertEqual(len(self._empty(location='Hall', environment={'kind': 'area', 'places': ['Hall', ' ']})), 1)

    def test_a_named_place_passes(self):
        self.assertEqual(self._empty(location='Okinawa-Coast', environment={'kind': 'single', 'places': ['Okinawa-Coast']}),
                         [])
