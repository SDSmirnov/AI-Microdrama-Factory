"""Story bible: setup notes, canon, conflicts and grounded facts."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from lib.core.schemas import (
    BIBLE_CHUNK_SCHEMA, BIBLE_COMPLEX_SCHEMA, BIBLE_ENRICH_BATCH_SCHEMA, BIBLE_ENRICH_SCHEMA, BIBLE_GANG_SCHEMA, BIBLE_GLEAN_SCHEMA, BIBLE_RESOLVE_SCHEMA,
    BIBLE_SETUP_BATCH_SCHEMA, BIBLE_TIMELINE_SCHEMA, ROOM_DETAIL_SCHEMA, ROOM_VOCABULARY_CRITIQUE_SCHEMA, ROOM_VOCABULARY_SCHEMA,
)
from lib.studio.bible import bible_llm, enrichment, extraction, source_text
from lib.studio.bible.archivist import (
    build_bible,
)


CH = {
    's01e001': 'Иван Петрович вошёл в свой кабинет и надел пальто.',
    's01e002': 'Через неделю Петрович сел в коричневую машину, того же цвета, что его пальто и ботинки.',
    's01e003': 'Он вспомнил детство. Он достал револьвер из сейфа, встроенного в стену кабинета.',
}


def ent(ref_name, etype, names, *facts):
    return {'ref_name': ref_name, 'names': names, 'type': etype, 'role': ref_name,
            'facts': [{'kind': k, 'fact': f, 'quote': q, 'explicit': True} for k, f, q in facts]}


def t(label):
    return {'cues': [], 'label': label, 'season': 'autumn', 'month': '', 'time_of_day': '', 'weather': 'rain',
            'detour': 'none', 'setting': ''}


FIRST_READ = {
    's01e001#001': {'time': t('start'), 'entities': [
        ent('Ivan-Petrov', 'Character', ['Иван Петрович'], ('wardrobe', 'wears a coat', 'надел пальто')),
        ent('Detective-Office', 'Room', ['кабинет'], ('layout', 'his own office', 'свой кабинет'))]},
    's01e002#001': {'time': t('a week later'), 'entities': [
        ent('Petrovich', 'Character', ['Петрович'],
            ('wardrobe', 'brown coat and brown shoes', 'того же цвета, что его пальто и ботинки')),
        ent('Petrovich-Car', 'Vehicle', ['машина'], ('appearance', 'brown paint', 'коричневую машину'))]},
    's01e003#001': {'time': t('same week'), 'entities': [
        ent('Ivan-Petrov', 'Character', ['Он'], ('carried', 'revolver', 'достал револьвер'))]},
}


GLEAN = {  # the first read of chapter 3 missed the safe; the re-read finds it (and a bogus quote)
    's01e003#001': [{'entities': [ent('Detective-Office', 'Room', ['кабинет'],
                                      ('fixture', 'steel safe built into the wall', 'сейфа, встроенного в стену'),
                                      ('prop', 'green desk lamp', 'зелёная лампа'))]}],
}


SETUP_READ = {'time': t(''), 'entities': [  # the logic step's appendix: sizes the novel never gives
    ent('Detective-Office', 'Room', ['Кабинет'], ('layout', 'room 4 x 5 x 3 m', 'Кабинет: 4 × 5 × 3 м'))]}


TIMELINE = {'periods': [
    {'id': 'T01', 'order': 1, 'label': 'Week 1', 'season': 'autumn', 'month': '', 'weather': '', 'detour': 'none',
     'setting': ''},
    {'id': 'T02', 'order': 2, 'label': 'Week 2', 'season': 'autumn', 'month': '', 'weather': 'rain',
     'detour': 'none', 'setting': ''},
]}


ASSIGN = {'s01e001#001': 'T01', 's01e002#001': 'T02', 's01e003#001': 'T09'}  # T09 unknown → inherits T02


def enrich_for(name, prompt):
    ids = {f: r for r, f in re.findall(r'^  (\S+/\d+) \| \S+ \| \w+ \| \w+ \| (.*?) \|', prompt, re.M)}
    if name == 'Detective-Office':
        return {'visual_desc': 'Small office.', 'conflicts': [], 'variants': [], 'features': [
            {'id': 'Wall Safe', 'description': 'steel safe in the left wall', 'applies_from': 'T01', 'until': '',
             'source': 'stated', 'reason': '', 'refs': [ids.get('steel safe built into the wall', 'r0'), 'r999']}]}
    if name == 'Ivan-Petrov':
        return {'visual_desc': 'Detective.', 'conflicts': [{'description': 'x', 'refs': ['r999']}], 'features': [],
                'variants': [{'label': 'Brown Coat', 'variance': 'brown coat', 'context': 'outdoors',
                              'description': 'Detective in a brown coat and brown shoes.',
                              'time_context': {'from': 'T02', 'to': 'T77'}, 'refs': list(ids.values())}]}
    return {'visual_desc': name, 'features': [], 'variants': [], 'conflicts': []}


class FakeLLM:
    def __init__(self, fail_enrich=False, complexes=()):
        self.calls, self.fail_enrich, self.glean_round = [], fail_enrich, {}
        self.complexes = list(complexes)

    def make_json(self, prompt, schema):
        self.calls.append((schema, prompt))
        if schema is BIBLE_CHUNK_SCHEMA:
            cid = re.search(r'<FRAGMENT id="([^"]+)"', prompt)[1]
            return json.loads(json.dumps(FIRST_READ[cid] if '@setup' not in cid else SETUP_READ))
        if schema is BIBLE_SETUP_BATCH_SCHEMA:
            return {'notes': [{'id': cid, 'entities': json.loads(json.dumps(SETUP_READ['entities']))}
                              for cid in re.findall(r'<FRAGMENT id="([^"]+)"', prompt)]}
        if schema is BIBLE_GLEAN_SCHEMA:
            cid = re.search(r'<FRAGMENT id="([^"]+)"', prompt)[1]
            i = self.glean_round[cid] = self.glean_round.get(cid, -1) + 1
            rounds = GLEAN.get(cid, [])
            return json.loads(json.dumps(rounds[i])) if i < len(rounds) else {'entities': []}
        if schema is BIBLE_TIMELINE_SCHEMA:
            ids = re.findall(r'^  (s\d+e\d+#\d+) \|', prompt, re.M)
            return {**TIMELINE, 'chunks': [{'chunk': c, 'period': ASSIGN[c]} for c in ids]}
        if schema is BIBLE_RESOLVE_SCHEMA:
            return {'merges': [{'ref_name': 'Ivan-Petrov', 'keys': ['ivan-petrov', 'petrovich', 'ghost']}]}
        if schema is BIBLE_ENRICH_SCHEMA:
            if self.fail_enrich:
                return None
            return enrich_for(re.search(r'references? (?:for|of) (\S+) \(', prompt)[1], prompt)
        if schema is BIBLE_ENRICH_BATCH_SCHEMA:
            if self.fail_enrich:
                return None
            return {'entities': [{'key': m[1], **enrich_for(m[2], b)} for b in self.blocks(prompt)
                                 if (m := re.match(r'ENTITY (\S+): (\S+) \(', b))]}
        if schema is BIBLE_GANG_SCHEMA:
            return {'gangs': []}
        if schema is BIBLE_COMPLEX_SCHEMA:
            return {'complexes': json.loads(json.dumps(self.complexes)), 'duplicates': []}
        if schema is ROOM_VOCABULARY_SCHEMA:
            return {'named_positions': [{'id': 'desk', 'description': 'desk'}]}
        if schema is ROOM_VOCABULARY_CRITIQUE_SCHEMA:
            return None
        if schema is ROOM_DETAIL_SCHEMA:
            return {'enriched_visual_desc': ''}
        raise AssertionError(schema)

    def count(self, schema):
        return sum(s is schema for s, _ in self.calls)

    @staticmethod
    def blocks(prompt):
        return re.findall(r'^ENTITY .*?(?=^ENTITY |^SOURCE EXCERPTS)', prompt, re.M | re.S)

    def enrich_prompts(self):
        """Every description prompt, single or batched."""
        return [p for s, p in self.calls if s in (BIBLE_ENRICH_SCHEMA, BIBLE_ENRICH_BATCH_SCHEMA)]


def write_chapters(root: Path) -> list[Path]:
    paths = []
    for cid, text in CH.items():
        (root / f'{cid}.txt').write_text(text, encoding='utf-8')
        paths.append(root / f'{cid}.txt')
    return paths


class BibleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = write_chapters(self.root)
        self.bible_dir = self.root / 'story_bible'

    def build(self, llm=None, **kw):
        llm = llm or FakeLLM()
        bible, failed = build_bible(self.paths, llm, self.bible_dir, workers=1, **kw)
        return bible, failed, llm

    def appendices(self, *chapters):
        (self.root / 'appendix').mkdir(exist_ok=True)
        for ch in chapters:
            (self.root / 'appendix' / f'{ch}.md').write_text('Кабинет: 4 × 5 × 3 м (оценка).', encoding='utf-8')

    def test_setup_notes_are_read_together_and_answer_as_alone(self):
        self.appendices('s01e001', 's01e003')
        bible, _, llm = self.build()
        setup_alone = [p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA and '@setup' in p]
        self.assertEqual((llm.count(BIBLE_SETUP_BATCH_SCHEMA), setup_alone), (1, []))
        batch = next(p for s, p in llm.calls if s is BIBLE_SETUP_BATCH_SCHEMA)
        self.assertEqual(batch.count('NOT story text'), 2)
        self.assertIn('- Detective-Office (Room): кабинет', batch)
        self.bible_dir = self.root / 'solo'
        with mock.patch.object(extraction, 'SETUP_BATCH', 1):
            solo, _, llm = self.build()
        self.assertEqual(llm.count(BIBLE_SETUP_BATCH_SCHEMA), 0)
        self.assertEqual(bible['entities'], solo['entities'])
        _, _, llm = self.build()  # the solo answers serve the batch: one cache entry per note
        self.assertEqual(llm.calls, [])

    def test_a_setup_note_that_fails_only_warns_and_is_read_next_run(self):
        self.appendices('s01e001', 's01e003')

        class NoNotes(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                return None if schema is BIBLE_SETUP_BATCH_SCHEMA or '@setup' in prompt and \
                    schema is BIBLE_CHUNK_SCHEMA and 's01e003@setup' in prompt else reply
        with self.assertLogs('lib.studio.bible', 'WARNING') as logs:
            bible, failed, _ = self.build(NoNotes())
        self.assertEqual(failed, [])
        self.assertTrue(any('s01e003@setup#001: setup note not read' in m for m in logs.output))
        self.assertNotIn('s01e003@setup#001', {r['chunk'] for e in bible['entities'].values() for r in e['refs']})
        bible, failed, llm = self.build()
        self.assertEqual(failed, [])
        self.assertEqual([re.search(r'<FRAGMENT id="([^"]+)"', p)[1] for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA],
                         ['s01e003@setup#001'])
        self.assertIn('s01e003@setup#001', {r['chunk'] for e in bible['entities'].values() for r in e['refs']})

    def test_setup_notes_reply_on_a_smaller_budget(self):
        self.appendices('s01e001', 's01e003')
        seen = []

        class Budgeted(FakeLLM):
            def make_json(self, prompt, schema, max_tokens=0, reasoning_tokens=0):
                kind = 'batch' if schema is BIBLE_SETUP_BATCH_SCHEMA else 'note' if '@setup' in prompt and \
                    schema is BIBLE_CHUNK_SCHEMA else 'other'
                seen.append((kind, max_tokens))
                return super().make_json(prompt, schema)
        self.build(Budgeted())
        with mock.patch.object(extraction, 'SETUP_BATCH', 1):
            self.bible_dir = self.root / 'solo'
            self.build(Budgeted())
        self.assertEqual(set(seen), {('batch', 2 * extraction.SETUP_REPLY_TOKENS), ('note', extraction.SETUP_REPLY_TOKENS),
                                     ('other', bible_llm.MAX_REPLY_TOKENS)})

    def test_a_note_the_setup_batch_drops_is_read_alone(self):
        self.appendices('s01e001', 's01e003')

        class DropsOne(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_SETUP_BATCH_SCHEMA:
                    reply['notes'] = [n for n in reply['notes'] if n['id'] != 's01e003@setup#001']
                return reply
        bible, _, llm = self.build(DropsOne())
        alone = re.findall(r'<FRAGMENT id="([^"]+@setup[^"]*)"',
                           '\n'.join(p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA))
        self.assertEqual(alone, ['s01e003@setup#001'])
        self.assertEqual({r['chunk'] for r in bible['entities']['detective-office']['refs'] if r['origin'] == 'setup'},
                         {'s01e001@setup#001', 's01e003@setup#001'})
        _, _, llm = self.build(force=True)  # forced: each note still read once
        self.assertEqual((llm.count(BIBLE_SETUP_BATCH_SCHEMA),
                          sum('@setup' in p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA)), (1, 0))

    def test_setup_appendix_is_a_timeless_outranked_source(self):
        appendix = self.root / 'appendix'
        appendix.mkdir()
        (appendix / 's01e003.md').write_text('Кабинет: 4 × 5 × 3 м (оценка).', encoding='utf-8')
        bible, _, llm = self.build()
        setup = [r for r in bible['entities']['detective-office']['refs'] if r['origin'] == 'setup']
        self.assertEqual([(r['chunk'], r['chapter'], r['period'], r['explicit'], r['offset']) for r in setup],
                         [('s01e003@setup#001', 's01e003', 'T02', False, None)])
        self.assertNotIn('s01e003@setup#001', bible['chapters'][2]['chunks'])
        timeline = next(p for s, p in llm.calls if s is BIBLE_TIMELINE_SCHEMA)
        self.assertNotIn('@setup', timeline)
        office = next(p for p in llm.enrich_prompts() if 'Detective-Office' in p)
        self.assertIn('| layout | setup | room 4 x 5 x 3 m |', office)
        self.assertIn("production consultant's notes", office)
        chunk = next(p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA and '@setup' in p)
        self.assertIn('NOT story text', chunk)
        self.assertIn('- Detective-Office (Room): кабинет', chunk)  # the chapter's story cast, gleaned one included
        self.assertEqual(llm.count(BIBLE_GLEAN_SCHEMA), 4)          # notes are read once

    def test_a_setup_note_never_adds_an_entity(self):
        appendix = self.root / 'appendix'
        appendix.mkdir()
        for ch in ('s01e002', 's01e003'):
            (appendix / f'{ch}.md').write_text('Герой стоит босиком.', encoding='utf-8')
        hero = {**SETUP_READ, 'entities': SETUP_READ['entities'] + [
            ent('Hero', 'Character', ['Герой'], ('appearance', 'barefoot', 'босиком'))]}

        class NoCarChapter(FakeLLM):
            def make_json(self, prompt, schema):
                if schema is BIBLE_CHUNK_SCHEMA and '@setup' in prompt:
                    self.calls.append((schema, prompt))
                    return json.loads(json.dumps(hero))
                if schema is BIBLE_CHUNK_SCHEMA and 's01e002#001' in prompt:
                    raise ValueError('cut off')
                return super().make_json(prompt, schema)
        with self.assertLogs('lib.studio.bible', 'WARNING') as logs:
            bible, _, llm = self.build(NoCarChapter())
        self.assertNotIn('hero', bible['entities'])
        self.assertIn('setup notes of s01e002 wait for their story chunks', '\n'.join(logs.output))
        self.assertEqual([re.search(r'id="([^"]+)"', p)[1] for s, p in llm.calls
                          if s is BIBLE_CHUNK_SCHEMA and '@setup' in p], ['s01e003@setup#001'])

    def test_canon_fills_story_entities_where_the_story_first_shows_them_and_adds_none(self):
        read = {'time': t(''), 'entities': [
            ent('Petrovich-Car', 'Vehicle', ['Volga'], ('appearance', 'chrome bumpers', 'chrome bumpers')),
            ent('Stranger', 'Character', ['stranger'], ('appearance', 'tall', 'tall'))]}

        class Canon(FakeLLM):
            def make_json(self, prompt, schema):
                if schema is BIBLE_CHUNK_SCHEMA and 'id="canon#' in prompt:
                    self.calls.append((schema, prompt))
                    return json.loads(json.dumps(read))
                return super().make_json(prompt, schema)
        bible, failed, llm = self.build(Canon(), canon='The car is a Volga with chrome bumpers. A tall stranger.')
        self.assertEqual(failed, [])
        car = bible['entities']['petrovich-car']
        self.assertEqual([(r['chapter'], r['period'], r['origin'], r['offset']) for r in car['refs']
                          if r['origin'] == 'canon'], [('s01e002', 'T02', 'canon', None)])
        self.assertEqual(car['chapters'], ['s01e002'])
        self.assertNotIn('stranger', bible['entities'])
        chunk = next(p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA and 'id="canon#' in p)
        self.assertIn("the story's canon", chunk)
        self.assertIn('- Ivan-Petrov (Character)', chunk)  # every chapter's cast
        self.assertIn('- Petrovich-Car (Vehicle)', chunk)
        self.assertIn('| appearance | canon | chrome bumpers |', next(p for p in llm.enrich_prompts() if 'Petrovich-Car' in p))
        self.assertEqual(llm.count(BIBLE_SETUP_BATCH_SCHEMA), 0)

    def test_only_a_clash_of_two_story_facts_from_two_quotes_is_a_conflict(self):
        from lib.studio.bible.enrichment import _check_enrich
        refs = [{'id': i, 'period': 'T01', 'fact': f, 'quote': q, 'origin': o} for i, f, q, o in [
            ('a', 'blue eyes', 'голубые глаза', 'story'), ('b', 'brown eyes', 'карие глаза', 'story'),
            ('c', 'Blue eyes.', 'синие глаза', 'story'), ('d', 'forgot his whips', 'Карие глаза!', 'story'),
            ('s', 'grey eyes', 'серые глаза', 'setup')]]
        result = {'features': [], 'variants': [], 'conflicts': [
            {'description': 'eye colour', 'refs': ['a', 'b']},
            {'description': 'None identified. Only one reference exists.', 'refs': ['a', 'b']},
            {'description': 'single', 'refs': ['b']}, {'description': 'same fact', 'refs': ['a', 'c']},
            {'description': 'one sentence cited twice', 'refs': ['b', 'd']},
            {'description': 'setup clash', 'refs': ['a', 's']},
            {'description': 'setup states grey eyes', 'refs': ['a', 'b', 's']}, {'description': '', 'refs': ['a', 'b']}]}
        out = _check_enrich('Ivan', result, refs, {'T01': 0}, 'T01', 'T01')
        self.assertEqual(out['conflicts'], [{'description': 'eye colour', 'refs': ['a', 'b']}])

    def test_descriptions_never_say_what_the_text_does_not(self):
        from lib.studio.bible.enrichment import _check_enrich
        desc = ('Elderly monk. Shaved head. Clothing: not specified in the references; robes implied. '
                'Carried items: none permanently carried. No scars or build are specified in the sources. '
                'He does not sob. Clothing is not described in the references.')
        out = _check_enrich('Issen', {'visual_desc': desc, 'features': [], 'conflicts': [], 'variants': [
            {'label': 'wet', 'description': 'Soaked robe. Footwear is not mentioned.', 'time_context': {}}]},
            [], {'T01': 0}, 'T01', 'T01')
        self.assertEqual(out['visual_desc'], 'Elderly monk. Shaved head. Robes implied. He does not sob.')
        self.assertEqual(out['variants'][0]['description'], 'Soaked robe.')
        for given, kept in [  # clause by clause; what is said stays, punctuated
            ('A knife. No handle colour is stated in the source; it is carried by Raiden.', 'A knife. It is carried by Raiden.'),
            ('Muramasa (occult; no manifestation described). A scabbard.', 'Muramasa (occult). A scabbard.'),
            ('A bowl; the salt is dry, the bowl is small, and its colour is not stated.', 'A bowl; the salt is dry, the bowl is small.'),
            ('Its material, colour, and position are not specified.', ''),
            ('A wooden stick with no stated length, swung at the fence.', 'A wooden stick with no stated length, swung at the fence.')]:
            self.assertEqual(enrichment._said(given), kept)

    def test_conflicts_go_to_the_later_chapters_never_inside_one(self):
        from lib.studio.bible.archivist import conflicts_by_chapter
        refs = [{'id': 'a', 'chapter': 'c1', 'quote': 'голубые глаза', 'fact': 'blue eyes', 'origin': 'story'},
                {'id': 'b', 'chapter': 'c3', 'quote': 'карие глаза', 'fact': 'brown eyes', 'origin': 'story'},
                {'id': 's', 'chapter': 'c2', 'quote': 'x', 'fact': 'grey eyes', 'origin': 'setup'}]
        entities = {'ivan': {'ref_name': 'Ivan', 'refs': refs, 'conflicts': [
            {'description': 'eye colour', 'refs': ['b', 'a', 's']},
            {'description': 'inside c3 only', 'refs': ['b']}, {'description': 'uncited', 'refs': []}]}}
        out = conflicts_by_chapter(entities, ['c1', 'c2', 'c3'])
        self.assertEqual(list(out), ['c3'])
        [first] = out['c3']  # the one inside c3 has no canon: left to a human, not the fixer
        self.assertEqual(([r['quote'] for r in first['canon']], [r['quote'] for r in first['fix']]),
                         (['голубые глаза'], ['карие глаза']))

    def test_a_looping_reply_fails_its_chunk_not_the_build(self):
        class Looping(FakeLLM):
            def make_json(self, prompt, schema):
                if schema is BIBLE_CHUNK_SCHEMA and 's01e002#001' in prompt:
                    raise json.JSONDecodeError('Cannot extract JSON from LLM response', '{"fixture": "none", ', 0)
                return super().make_json(prompt, schema)
        with self.assertLogs('lib.studio.bible', 'ERROR'):
            bible, failed, _ = self.build(Looping())
        self.assertEqual(failed, ['s01e002#001'])
        self.assertIn('detective-office', bible['entities'])      # the other chunks made it
        self.assertNotIn('petrovich-car', bible['entities'])      # only chapter 2 had the car
        _, failed, _ = self.build()                                # re-run retries only the failed chunk
        self.assertEqual(failed, [])

    def test_reply_and_thinking_budgets_go_to_backends_that_take_them(self):
        seen = []

        class Budgeted(FakeLLM):
            def make_json(self, prompt, schema, max_tokens=0, reasoning_tokens=0):
                seen.append((max_tokens, reasoning_tokens))
                return super().make_json(prompt, schema)
        self.build(Budgeted())
        self.assertEqual(set(seen), {(bible_llm.MAX_REPLY_TOKENS, bible_llm.REASONING_TOKENS)})
        self.build(force=True)  # FakeLLM takes neither: no unexpected keyword

    def test_an_unusable_reply_is_drawn_once_more(self):
        class Flaky(FakeLLM):
            bad = 1

            def make_json(self, prompt, schema):
                if schema is BIBLE_CHUNK_SCHEMA and 's01e002#001' in prompt and self.bad:
                    self.bad -= 1
                    raise json.JSONDecodeError('Unterminated string', '{"entities": [', 14)
                return super().make_json(prompt, schema)
        with self.assertLogs('lib.studio.bible', 'ERROR'):
            bible, failed, llm = self.build(Flaky())
        self.assertEqual(failed, [])
        self.assertIn('petrovich-car', bible['entities'])

    def test_a_failed_re_read_is_reported_and_not_cached(self):
        class FailedGlean(FakeLLM):
            def make_json(self, prompt, schema):
                return None if schema is BIBLE_GLEAN_SCHEMA and 's01e003#001' in prompt else \
                    super().make_json(prompt, schema)
        with self.assertLogs('lib.studio.bible', 'ERROR') as logs:
            bible, failed, _ = self.build(FailedGlean())
        self.assertEqual(failed, ['s01e003#001'])
        self.assertIn('a re-read failed', '\n'.join(logs.output))
        self.assertIn('ivan-petrov', bible['entities'])  # the first read is used
        _, failed, llm = self.build()                     # and the chunk is read again next time
        self.assertEqual(failed, [])
        self.assertEqual([re.search(r'id="([^"]+)"', p)[1] for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA],
                         ['s01e003#001'])

    def test_placeholder_facts_are_dropped(self):
        from lib.studio.bible.name_merge import _references
        c = source_text.Chunk('c1#001', 'c1', 0, 'Нет, я дознаватель.')
        e = ent('Investigator', 'Character', ['я'], ('carried', 'identifies as investigator', 'я дознаватель'))
        e['facts'] += [{'kind': 'fixture', 'fact': 'none', 'quote': '', 'explicit': False}] * 50 + [
            {'kind': 'appearance', 'fact': 'no facial or hair details are given', 'quote': '', 'explicit': False},
            {'kind': 'appearance', 'fact': 'no beard', 'quote': '', 'explicit': False}]
        refs, _ = _references([c], {c.id: {'entities': [e]}}, {c.id: 'T01'})
        self.assertEqual([r['fact'] for r in refs], ['identifies as investigator', 'no beard'])

    def test_names_the_fragment_does_not_contain_are_dropped(self):
        from lib.studio.bible.name_merge import _references
        c = source_text.Chunk('c1#001', 'c1', 0, 'Иван Петрович говорил с Петровичем-младшим.')
        e = ent('Ivan', 'Character', ['Иван Петрович', 'Петрович', 'Ivan-Father', 'Петрович +2', '+1', 'Иван?'],
                ('appearance', 'talks', 'говорил'))
        _, cands = _references([c], {c.id: {'entities': [e]}}, {c.id: 'T01'})
        self.assertEqual(cands['ivan']['names'], {'Иван Петрович', 'Петрович', 'Иван?'})  # inflected, punctuated

    def test_a_factless_entity_joins_the_one_entity_holding_its_names(self):
        from lib.studio.bible.name_merge import _absorb_bare

        def cand(names, refs=(), etype='Character', role=''):
            return {'ref_name': names[0], 'types': {etype: 1}, 'names': set(names), 'roles': [role] if role else [],
                    'refs': list(refs)}
        cands = {'hideo': cand(['Хидео', 'Хидео-сан'], ['r1']), 'torymon': cand(['Торюмон Хидео']),
                 'toriiomon-hideo': cand(['Торюмоном Хидео', 'Хидео-сан']),
                 'seki': cand(['Сэки']),                                          # two holders: ambiguous
                 'seki-osamu': cand(['Сэки Осаму'], ['r2']), 'seki-ryo': cand(['Сэки Рё'], ['r3']),
                 'mizuki-san': cand(['Мизуки-сан']),                              # no holder
                 'hideo-house': cand(['Хидео'], etype='Room'),                    # another kind
                 'izao': cand(['Изао']), 'izao-father': cand(['Изао', 'отец'])}  # holders without facts
        groups = {k: {'ref_name': k, 'keys': [k]} for k in cands if k not in ('torymon',)}
        groups['hideo']['keys'].append('torymon')  # resolve merged it: its names count for the group
        _absorb_bare(groups, cands)
        self.assertEqual(sorted(groups), ['hideo', 'hideo-house', 'izao', 'izao-father', 'mizuki-san', 'seki',
                                          'seki-osamu', 'seki-ryo'])
        self.assertEqual(groups['hideo'], {'ref_name': 'hideo', 'keys': ['hideo', 'torymon', 'toriiomon-hideo']})

    def test_bible_names_have_one_owner(self):
        class Misread(FakeLLM):  # Ivan also called 'кабинет'; ch2 names Ivan and the car again with no facts
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_CHUNK_SCHEMA and 'id="s01e001#001"' in prompt:
                    reply['entities'][0]['names'].append('кабинет')
                if schema is BIBLE_CHUNK_SCHEMA and 'id="s01e002#001"' in prompt:
                    reply['entities'] += [ent('Petrovitch', 'Character', ['Петрович']),
                                          ent('Petrovich-Brown-Car', 'Vehicle', ['машину'])]
                if schema is BIBLE_RESOLVE_SCHEMA:
                    reply['names'] = [{'key': 'petrovich-brown-car', 'ref_name': 'Brown-Car'}]
                return reply
        bible, _, _ = self.build(Misread())
        e = bible['entities']
        self.assertEqual(sorted(e), ['detective-office', 'ivan-petrov', 'petrovich-car'])
        self.assertEqual(e['petrovich-car']['ref_name'], 'Petrovich-Car')  # the absorbed spelling never names it
        self.assertEqual(e['petrovich-car']['aliases'], ['машина', 'машину'])
        self.assertIn('Петрович', e['ivan-petrov']['aliases'])
        self.assertNotIn('кабинет', e['ivan-petrov']['aliases'] + e['detective-office']['aliases'])

    def test_a_feature_is_stated_only_when_it_cites_a_located_story_quote(self):
        from lib.studio.bible.enrichment import _check_enrich
        refs = [{'id': 'q', 'period': 'T01', 'explicit': True}, {'id': 's', 'period': 'T01', 'explicit': False},
                {'id': 'd', 'period': 'T01', 'explicit': False}]
        features = [{'id': i, 'description': i, 'source': 'stated', 'refs': r}
                    for i, r in [('quoted', ['q', 's']), ('setup', ['s']), ('setup-and-deduced', ['s', 'd']),
                                 ('foreign', ['r9'])]]
        out = _check_enrich('Issen', {'features': features, 'variants': [], 'conflicts': []}, refs,
                            {'T01': 0}, 'T01', 'T01')
        self.assertEqual([f['source'] for f in out['features']], ['stated', 'inferred', 'inferred', 'inferred'])

    def test_an_alias_two_entities_hold_names_neither(self):
        from lib.studio.bible.archivist import _drop_shared_aliases
        from lib.studio.bible.bible_query import find_entity
        entities = {'reiden': {'key': 'reiden', 'ref_name': 'Reiden', 'aliases': ['Рэйден', 'я', 'Мать']},
                    'hideo': {'key': 'hideo', 'ref_name': 'Hideo', 'aliases': ['Хидео', 'Я', 'О-Сузу']},
                    'o-suzu': {'key': 'o-suzu', 'ref_name': 'O-Suzu', 'aliases': ['О-Сузу']},
                    'hitomi': {'key': 'hitomi', 'ref_name': 'Hitomi', 'aliases': ['мать', 'Хитоми']}}
        _drop_shared_aliases(entities)
        self.assertEqual({k: e['aliases'] for k, e in entities.items()},
                         {'reiden': ['Рэйден'], 'hideo': ['Хидео'], 'o-suzu': [], 'hitomi': ['Хитоми']})
        self.assertIsNone(find_entity({'entities': entities}, 'Я'))
        self.assertEqual(find_entity({'entities': entities}, 'O-Suzu')['key'], 'o-suzu')

    def test_the_setup_note_sees_every_name_of_the_cast(self):
        appendix = self.root / 'appendix'
        appendix.mkdir()
        (appendix / 's01e001.md').write_text('Кабинет: 4 × 5 × 3 м.', encoding='utf-8')
        CH_NAMES = 'Иван Петрович, Петрович, Ванька, Иван, сыщик, начальник надел пальто.'
        self.paths[0].write_text(CH_NAMES, encoding='utf-8')
        names = ['Иван Петрович', 'Петрович', 'Ванька', 'Иван', 'сыщик', 'начальник']

        class ManyNames(FakeLLM):
            def make_json(self, prompt, schema):
                if schema is BIBLE_CHUNK_SCHEMA and 'id="s01e001#001"' in prompt:
                    self.calls.append((schema, prompt))
                    return {'time': t('start'), 'entities': [
                        ent('Ivan-Petrov', 'Character', names, ('wardrobe', 'wears a coat', 'надел пальто'))]}
                return super().make_json(prompt, schema)
        _, _, llm = self.build(ManyNames())
        note = next(p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA and '@setup' in p)
        self.assertIn(f"- Ivan-Petrov (Character): {', '.join(names)}\n", note)
