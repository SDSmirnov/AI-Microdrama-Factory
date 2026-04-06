"""A gang is people told apart: up to six all of them, a bigger one its leader, two henchmen and a crowd."""
import json
import tempfile
import unittest
from pathlib import Path

from lib.studio.bible.bible_query import needs_ref, part_of_another
from lib.studio.bible.gangs import _gangs, cast_gangs, known_gangs
from lib.studio.casting.bible_casting import plan
from lib.studio.geometry.positions.people_names import persons_named
from lib.studio.qa.panel_lint import gang_issues
from lib.studio.screenwriter import cast

ORDER = ['c1', 'c2']


def person(name, *facts, chapter='c1', aliases=(), etype='Character'):
    key = name.lower()
    return {'key': key, 'ref_name': name, 'type': etype, 'aliases': list(aliases), 'role': 'Hunts Raeder.', 'chapters': [chapter],
            'periods': ['T01'], 'refs': [{'id': f'{key}/{i}', 'key': key, 'chapter': chapter, 'fact': f, 'offset': i, 'quote': f}
                                         for i, f in enumerate(facts)],
            'visual_desc': '', 'features': [], 'variants': [], 'conflicts': []}


def member(nickname='', key='', look='a broken nose'):
    return {'key': key, 'nickname': nickname, 'role': 'gunman', 'look': look}


class GangTests(unittest.TestCase):
    """The Prize of Peril: the Thompson gang had one card, its killers one face."""

    def setUp(self):
        self.entities = {e['key']: e for e in (
            person('Thompson-Gang', 'killers', aliases=['the gang']),
            person('Two-Gang-Men', 'two on the stairs', chapter='c2', aliases=['blank-faced men']),
            person('Claude-Thompson', 'thin, clean-shaved'), person('Jim-Raeder', 'runs'), person('Audience', 'claps'))}

    def cast(self, size, *members, keys=('thompson-gang', 'two-gang-men')):
        cast_gangs([{'keys': list(keys), 'size': size, 'members': list(members)}], self.entities, ORDER)
        return self.entities['thompson-gang']

    def refs(self):
        refs = {e['ref_name']: {'name': e['ref_name'], 'type': 'Character', 'bible_key': k}
                for k, e in self.entities.items() if needs_ref(e) or k == 'jim-raeder'}
        cast.annotate(refs, {'entities': self.entities}, 'c1')
        return refs

    def test_a_small_gang_is_each_of_its_people(self):
        gang = self.cast(4, member(key='claude-thompson'), member('Mugsy'), member('Lefty'), member('Dutch'))
        self.assertEqual(gang['members'], ['claude-thompson', 'mugsy', 'lefty', 'dutch'])
        self.assertNotIn('two-gang-men', self.entities)
        self.assertEqual((gang['chapters'], gang['aliases']), (ORDER, ['the gang', 'blank-faced men']))
        self.assertTrue(part_of_another(gang))
        self.assertFalse(needs_ref(gang))
        for k in gang['members']:
            self.assertTrue(needs_ref(self.entities[k]))
        self.assertEqual(self.entities['claude-thompson']['features'][-1]['source'], 'inferred')
        mugsy = self.entities['mugsy']
        self.assertEqual([s.name for s in plan({'entities': self.entities, 'periods': [{'id': 'T01', 'label': 'Day'}]}, mugsy, None)],
                         ['Mugsy'])

    def test_a_member_with_a_row_keeps_their_chapters(self):
        """Prize-v2: a one-scene cuadrilla put six people in every chapter Raeder is in."""
        self.entities['claude-thompson']['chapters'] = ['c2']
        self.cast(2, member(key='claude-thompson'), member('Mugsy'), keys=('thompson-gang',))
        self.assertEqual([self.entities[k]['chapters'] for k in ('thompson-gang', 'claude-thompson', 'mugsy')],
                         [['c1'], ['c2'], ['c1']])

    def test_a_big_gang_is_leader_two_henchmen_and_a_crowd(self):
        gang = self.cast(20, member(key='claude-thompson'), *(member(n) for n in ('Mugsy', 'Lefty', 'Dutch', 'Red')))
        self.assertEqual(gang['members'], ['claude-thompson', 'mugsy', 'lefty'])
        self.assertTrue(gang['crowd'])
        self.assertFalse(part_of_another(gang))
        self.assertIn('faceless crowd behind Claude-Thompson', gang['role'])

    def test_no_more_than_six_and_nobody_twice(self):
        gang = self.cast(6, member(key='claude-thompson'), *(member(n) for n in ('A', 'A', 'B', 'C', 'D', 'E', 'F', 'G')))
        self.assertEqual(len(gang['members']), 6)
        self.assertEqual(len(set(gang['members'])), 6)

    def test_a_weak_models_types_do_not_stop_the_build(self):
        gang = self.cast('5', member(key='claude-thompson'), {'key': None, 'nickname': 7, 'look': None}, member('Lefty'))
        self.assertEqual((gang['members'], gang['crowd']), (['claude-thompson', '7', 'lefty'], False))

    def test_a_text_that_names_one_of_them_names_nobody_else(self):
        gang = self.cast(3, member(key='claude-thompson'), member('Mugsy'), member('Lefty'))
        names = [self.entities[k]['ref_name'] for k in gang['members']]
        for text, who in (("aims at Thompson", 'Claude-Thompson'), ("the gun in Mugsy's hand", 'Mugsy')):
            self.assertEqual(persons_named(text, names), [who])

    def test_the_gangs_old_card_and_name_leave_the_roster(self):
        self.cast(3, member(key='claude-thompson'), member('Mugsy'), member('Lefty'))
        refs = {e['ref_name']: {'name': e['ref_name'], 'type': 'Character', 'bible_key': k} for k, e in self.entities.items()}
        bible = {'entities': self.entities, 'detours': [{'id': 'd', 'what': '', 'chapter': 'c1', 'where': [], 'who': list(self.entities)}]}
        cast.annotate(refs, bible, 'c1')
        self.assertNotIn('Thompson-Gang', cast.scoped(refs, {'scene_instructions': 'The gang waits.'}))
        self.assertNotIn('Thompson-Gang', cast.visible(refs))
        self.assertNotIn('Thompson-Gang', cast.story_scope(bible, 'c1', refs)['detours'][0]['who'])

    def test_a_person_in_the_gang_is_never_merged_into_it(self):
        self.cast(3, member(key='claude-thompson'), member('Mugsy'), keys=('thompson-gang', 'claude-thompson'))
        self.assertIn('claude-thompson', self.entities)

    def test_a_group_nobody_was_told_apart_in_stays_one(self):
        before = json.dumps(self.entities)
        self.cast(3, member(key='claude-thompson'))
        self.assertEqual(json.dumps(self.entities), before)

    def test_the_answer_is_cached_and_names_are_offered_again(self):
        class LLM:
            prompts = []

            def make_json(self, prompt, schema):
                self.prompts.append(prompt)
                return {'gangs': [{'keys': ['thompson-gang'], 'size': 2, 'members': [member('Mugsy'), member('Lefty')]}]}

        fresh = json.dumps(self.entities)
        with tempfile.TemporaryDirectory() as d:
            for force in (False, False, True):
                entities = json.loads(fresh)
                _gangs(entities, ORDER, LLM(), Path(d), force, known=known_gangs(self.entities))
                self.entities = entities
                self.assertIn('mugsy', entities)
        self.assertEqual(len(LLM.prompts), 2)
        self.assertIn('Thompson-Gang: Mugsy — a broken nose', LLM.prompts[1])

    def test_a_scene_that_names_the_gang_gets_all_of_it(self):
        self.cast(3, member(key='claude-thompson'), member('Mugsy'), member('Lefty'))
        refs = self.refs()
        got = cast.scoped(refs, {'scene_instructions': 'The gang closes in on Jim-Raeder.'})
        self.assertEqual(set(got), {'Claude-Thompson', 'Mugsy', 'Lefty', 'Jim-Raeder'})
        self.assertEqual(cast.entries(refs)['person'][0]['gang'], 'Thompson-Gang')
        plan_ = {'episodes': [{'episode_id': 1, 'scenes': [{'cast_requests': [{'name': 'Thompson-Gang', 'type': 'Character'}]}]}]}
        self.assertEqual(cast.requested_casting(plan_, {'entities': self.entities}, refs), {})

    def test_a_whole_gang_as_one_actor_is_sent_back(self):
        self.cast(3, member(key='claude-thompson'), member('Mugsy'), member('Lefty'))
        refs, p1a = self.refs(), {'panels': [{'panel_index': i, 'state': {'actors': [{'name': 'Thompson-Gang'}, {'name': 'Jim-Raeder'}]}}
                                             for i in (1, 2)]}
        issues = gang_issues(p1a, 's1', lambda n: cast.split_gang(n, refs))
        self.assertEqual(len(issues), 1)
        self.assertIn('Claude-Thompson, Mugsy, Lefty', issues[0].message)

    def test_a_crowd_may_be_one_actor(self):
        self.cast(20, member(key='claude-thompson'), member('Mugsy'), member('Lefty'))
        self.assertEqual(cast.split_gang('Thompson-Gang', self.refs()), [])
