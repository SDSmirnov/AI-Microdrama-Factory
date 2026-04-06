"""Story bible: enrichment calls, batching and cache invalidation."""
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
from lib.studio.bible import enrichment, extraction, name_merge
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

    def test_enrich_reads_source_excerpts(self):
        _, _, llm = self.build()
        prompt = next(p for p in llm.enrich_prompts() if 'Detective-Office' in p)
        self.assertIn('Он достал револьвер из сейфа, встроенного в стену кабинета.', prompt)
        self.assertIn('ENTITY detective-office: Detective-Office (Room); role: Detective-Office; BASE period: T01',
                      prompt)
        with mock.patch.object(enrichment, 'ENRICH_BATCH', 1):
            _, _, llm = self.build(force=True)
        prompt = next(p for s, p in llm.calls if s is BIBLE_ENRICH_SCHEMA and 'for Detective-Office' in p)
        self.assertIn('Он достал револьвер из сейфа, встроенного в стену кабинета.', prompt)
        self.assertIn('BASE period (T01)', prompt)

    def test_big_entity_is_enriched_in_parts_then_merged(self):
        with mock.patch.object(enrichment, 'ENRICH_BUDGET', 60):
            bible, _, llm = self.build()
        prompts = [p for s, p in llm.calls if s is BIBLE_ENRICH_SCHEMA and 'Ivan-Petrov' in p]
        self.assertTrue(any('PART 1 of' in p for p in prompts))
        self.assertTrue(any('merging partial versioned references' in p for p in prompts))
        self.assertEqual(bible['entities']['ivan-petrov']['variants'][0]['label'], 'brown-coat')
        # only the base period's part holds the base: another part's outfit is a variant, and the merge keeps that
        # part's base (Kerk's part 2 opened in the boarding spacesuit and made it his base look)
        parts = [p for p in prompts if 'PART ' in p and ' of ' in p and 'merging' not in p]
        self.assertGreater(len(parts), 1)
        self.assertEqual([enrichment._OTHER_PART in p for p in parts], [False] + [True] * (len(parts) - 1))
        self.assertTrue(all("the part's holding the BASE period (T01)" in p for p in prompts if 'merging' in p))

    def test_character_base_period_is_its_first_grown_up_present_one(self):
        """Learning to Be Me: childhood was a present period, and the hero of 28 was cast as a boy of six."""
        refs = [{'period': p, 'fact': f} for p, f in (
            ('T04', 'Is 30 years old in a dream.'), ('T01', 'Six years old when told about the jewel.'),
            ('T01', 'Twenty-four years old when he marries.'), ('T02', 'Has a six-year-old son.'),
            ('T03', 'Is 28 years old.'))]
        self.assertEqual(enrichment._base_period('Character', refs, {'T04'}), 'T02')  # his son's age is not his
        self.assertEqual(enrichment._base_period('Room', refs, {'T04'}), 'T01')
        self.assertEqual(enrichment._base_period('Character', refs[1:2] + refs[3:4], set()), 'T01')  # a child lead
        self.assertEqual(enrichment._base_period('Character', refs[:1], {'T04'}), 'T04')  # only a detour

    def test_base_part_holds_the_base_period(self):
        refs = [{'period': p} for p in ('T01', 'T02', 'T03')]
        s = enrichment.Subject('k', 'K', 'Character', '', {}, refs, first='T03', parts=[refs[:2], refs[2:]])
        self.assertEqual(enrichment._base_part(s), 1)

    def test_second_run_is_fully_cached_and_change_reruns_its_chunk(self):
        bible, _, _ = self.build()
        self.assertIn('s01e003#001/2', {r['id'] for r in bible['entities']['detective-office']['refs']})
        _, _, llm = self.build()
        self.assertEqual(llm.calls, [])
        self.paths[0].write_text(CH['s01e001'] + ' Дождь.', encoding='utf-8')
        _, _, llm = self.build()
        reread = [p for s, p in llm.calls if s is BIBLE_CHUNK_SCHEMA]
        self.assertEqual(len(reread), 1)
        self.assertIn('<FRAGMENT id="s01e001#001"', reread[0])
        # chapter 1 changed: the office's references elsewhere keep their ids, so only entities whose
        # chapter-1 excerpt changed are re-enriched — the car (chapter 2 only) is not
        enriched = llm.enrich_prompts()
        self.assertTrue(any('Detective-Office' in p for p in enriched))
        self.assertFalse(any('Petrovich-Car' in p for p in enriched))

    def test_failed_merge_keeps_the_parts(self):
        class NoMerge(FakeLLM):
            def make_json(self, prompt, schema):
                return None if 'merging partial versioned references' in prompt else super().make_json(prompt, schema)
        with mock.patch.object(enrichment, 'ENRICH_BUDGET', 60), self.assertLogs('lib.studio.bible', 'ERROR'):
            bible, _, _ = self.build(NoMerge())
        ivan = bible['entities']['ivan-petrov']
        self.assertGreater(ivan['parts'], 1)
        self.assertFalse(ivan['consolidated'])
        self.assertEqual(ivan['visual_desc'], 'Detective.')                 # a part's description, not raw facts
        self.assertIn('brown-coat', [v['label'] for v in ivan['variants']])

    def test_a_changed_re_read_prompt_re_reads_every_chunk(self):
        self.build()
        reword = extraction._glean_prompt
        with mock.patch.object(extraction, '_glean_prompt', lambda c, found: 'Reworded. ' + reword(c, found)):
            _, _, llm = self.build()
        self.assertEqual(llm.count(BIBLE_CHUNK_SCHEMA), 3)

    def test_a_changed_resolve_prompt_resolves_again(self):
        self.build()
        reword = name_merge._resolve_prompt
        with mock.patch.object(name_merge, '_resolve_prompt', lambda *a: 'Reworded. ' + reword(*a)):
            _, _, llm = self.build()
        self.assertEqual(llm.count(BIBLE_RESOLVE_SCHEMA), 1)

    def test_failed_enrich_keeps_raw_references(self):
        bible, _, _ = self.build(FakeLLM(fail_enrich=True))
        office = bible['entities']['detective-office']
        self.assertFalse(office['consolidated'])
        self.assertTrue(any('safe' in f['description'] for f in office['features']))

    def test_small_entities_share_one_call_and_describe_as_alone(self):
        bible, _, llm = self.build()
        self.assertEqual((llm.count(BIBLE_ENRICH_BATCH_SCHEMA), llm.count(BIBLE_ENRICH_SCHEMA)), (1, 0))
        self.assertEqual(len(llm.blocks(llm.enrich_prompts()[0])), 3)
        self.bible_dir = self.root / 'solo'
        with mock.patch.object(enrichment, 'ENRICH_BATCH', 1):
            solo, _, llm = self.build()
        self.assertEqual((llm.count(BIBLE_ENRICH_BATCH_SCHEMA), llm.count(BIBLE_ENRICH_SCHEMA)), (0, 3))
        self.assertEqual(bible['entities'], solo['entities'])

    def test_a_batch_answer_and_a_solo_answer_are_one_cache_entry(self):
        self.build()
        with mock.patch.object(enrichment, 'ENRICH_BATCH', 1):
            _, _, llm = self.build()
        self.assertEqual(llm.enrich_prompts(), [])
        self.bible_dir = self.root / 'solo-first'
        with mock.patch.object(enrichment, 'ENRICH_BATCH', 1):
            self.build()
        _, _, llm = self.build()
        self.assertEqual(llm.enrich_prompts(), [])

    def test_batches_hold_at_most_enrich_batch_entities_within_the_budget(self):
        bible, _, _ = self.build()
        cost = {k: sum(map(enrichment._cost, e['refs'])) for k, e in bible['entities'].items()}
        self.bible_dir = self.root / 'two'
        with mock.patch.object(enrichment, 'ENRICH_BATCH', 2):
            _, _, llm = self.build()
        batch = next(p for s, p in llm.calls if s is BIBLE_ENRICH_BATCH_SCHEMA)
        self.assertEqual(re.findall(r'^ENTITY (\S+):', batch, re.M), ['detective-office', 'ivan-petrov'])
        self.assertEqual([p for s, p in llm.calls if s is BIBLE_ENRICH_SCHEMA and 'for Petrovich-Car' in p],
                         [p for s, p in llm.calls if s is BIBLE_ENRICH_SCHEMA])  # the lone one goes alone
        self.bible_dir = self.root / 'tight'
        budget = max(cost.values()) + min(cost.values())
        with mock.patch.object(enrichment, 'ENRICH_BUDGET', budget):
            _, _, llm = self.build()
        for p in llm.enrich_prompts():
            keys = re.findall(r'^ENTITY (\S+):', p, re.M)
            self.assertLessEqual(sum(cost[k] for k in keys), budget)

    def test_an_entity_the_batch_drops_or_garbles_is_described_alone(self):
        class Sloppy(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_ENRICH_BATCH_SCHEMA:
                    reply['entities'] = [{**e, 'features': 'safe'} if e['key'] == 'detective-office' else e
                                         for e in reply['entities'] if e['key'] != 'petrovich-car']
                    reply['entities'].append({'key': 'ghost', 'visual_desc': 'Ghost.'})
                return reply
        bible, _, llm = self.build(Sloppy())
        alone = re.findall(r'references? for (\S+) \(', '\n'.join(p for s, p in llm.calls if s is BIBLE_ENRICH_SCHEMA))
        self.assertEqual(sorted(alone), ['Detective-Office', 'Petrovich-Car'])
        self.assertEqual(bible['entities']['petrovich-car']['visual_desc'], 'Petrovich-Car')
        self.assertEqual(bible['entities']['detective-office']['features'][0]['id'], 'wall-safe')
        self.assertNotIn('ghost', bible['entities'])

    def test_a_failed_batch_falls_back_to_one_call_each(self):
        class NoBatch(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                return None if schema is BIBLE_ENRICH_BATCH_SCHEMA else reply
        bible, _, llm = self.build(NoBatch())
        self.assertEqual((llm.count(BIBLE_ENRICH_BATCH_SCHEMA), llm.count(BIBLE_ENRICH_SCHEMA)), (1, 3))
        self.assertFalse(any(e.get('consolidated') is False for e in bible['entities'].values()))

    def test_a_batch_item_resting_on_another_entitys_references_is_dropped(self):
        class Swapped(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_ENRICH_BATCH_SCHEMA:
                    ids = {re.match(r'ENTITY (\S+):', b)[1]: re.findall(r'^  (\S+/\d+) \|', b, re.M)
                           for b in self.blocks(prompt)}
                    office = next(e for e in reply['entities'] if e['key'] == 'detective-office')
                    feature = {'description': 'brown coat', 'applies_from': 'T01', 'until': '', 'source': 'stated',
                               'reason': ''}
                    office['features'] += [{**feature, 'id': 'moved', 'refs': ids['ivan-petrov']},
                                           {**feature, 'id': 'mixed', 'refs': ids['ivan-petrov'][:1]
                                            + ids['detective-office'][:1]}]
                return reply
        with self.assertLogs('lib.studio.bible', 'WARNING') as logs:
            bible, _, _ = self.build(Swapped())
        office = bible['entities']['detective-office']
        own = {r['id'] for r in office['refs']}
        self.assertEqual([f['id'] for f in office['features']], ['wall-safe', 'mixed'])
        self.assertTrue(set(office['features'][1]['refs']) <= own)
        self.assertTrue(any("1 item(s) resting on another entity's references dropped" in m for m in logs.output))

    def test_forced_run_describes_each_entity_once(self):
        self.build()
        _, _, llm = self.build(force=True)
        self.assertEqual((llm.count(BIBLE_ENRICH_BATCH_SCHEMA), llm.count(BIBLE_ENRICH_SCHEMA)), (1, 0))

    def test_reworded_period_labels_do_not_redescribe_entities(self):
        class Reworded(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_TIMELINE_SCHEMA:
                    reply['periods'] = [{**p, 'label': f"{p['label']} (reworded)"} for p in reply['periods']]
                return reply
        self.build()
        for f in (self.bible_dir / '.cache' / 'timeline').iterdir():
            f.unlink()
        bible, _, llm = self.build(Reworded())
        self.assertEqual(llm.count(BIBLE_TIMELINE_SCHEMA), 1)
        self.assertEqual(llm.enrich_prompts(), [])
        self.assertEqual(bible['periods'][0]['label'], 'Week 1 (reworded)')

    def test_an_ungrounded_reply_is_drawn_again_then_fails_its_chunk(self):
        loop = {'time': t('a week later'), 'entities': [ent('Petrovich', 'Character', ['Петрович'], *(
            ('carried', f'holds item {i}', f'сейф в стене {i}') for i in range(4)))]}

        class Looping(FakeLLM):
            def __init__(self, bad):
                super().__init__()
                self.bad = bad

            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_CHUNK_SCHEMA and '<FRAGMENT id="s01e002#001"' in prompt and self.bad:
                    self.bad -= 1
                    return json.loads(json.dumps(loop))
                return reply
        with mock.patch.object(extraction, 'GROUNDED_MIN', 3):
            with self.assertLogs('lib.studio.bible', 'ERROR') as logs:
                bible, failed, llm = self.build(Looping(1))
            self.assertEqual(failed, [])
            self.assertTrue(any('s01e002#001: ungrounded reply 1/2 (0/4 quotes in the text)' in m for m in logs.output))
            self.assertIn('petrovich-car', bible['entities'])
            self.bible_dir = self.root / 'loops'
            with self.assertLogs('lib.studio.bible', 'ERROR'):
                bible, failed, _ = self.build(Looping(2))
        self.assertEqual(failed, ['s01e002#001'])
        self.assertNotIn('petrovich-car', bible['entities'])
        self.assertFalse((self.bible_dir / '.cache' / 'chunks' / 's01e002_001.json').exists())

    def appendices(self, *chapters):
        (self.root / 'appendix').mkdir(exist_ok=True)
        for ch in chapters:
            (self.root / 'appendix' / f'{ch}.md').write_text('Кабинет: 4 × 5 × 3 м (оценка).', encoding='utf-8')

    def test_a_recomputed_timeline_keeps_the_last_builds_period_ids(self):
        class Reuses(FakeLLM):  # returns no periods of its own: assigns the known ones
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_TIMELINE_SCHEMA:
                    self.timeline_prompt, reply['periods'] = prompt, []
                return reply
        self.build()
        for f in (self.bible_dir / '.cache' / 'timeline').iterdir():
            f.unlink()
        llm = Reuses()
        bible, _, _ = self.build(llm)
        self.assertIn('T02 | 2 | Week 2 | autumn |  | rain', llm.timeline_prompt)
        self.assertEqual([(p['id'], p['label']) for p in bible['periods']], [('T01', 'Week 1'), ('T02', 'Week 2')])
        self.assertEqual(bible['entities']['petrovich-car']['refs'][0]['period'], 'T02')
        (self.bible_dir / 'story_bible.json').unlink()  # the cached timeline needs no old bible
        bible, _, llm = self.build()
        self.assertEqual((llm.count(BIBLE_TIMELINE_SCHEMA), [p['id'] for p in bible['periods']]), (0, ['T01', 'T02']))

    def test_resolve_sees_the_last_builds_merges_as_a_hint(self):
        self.build()
        for f in (self.bible_dir / '.cache' / 'resolve').iterdir():
            f.unlink()
        _, _, llm = self.build()
        prompt = next(p for s, p in llm.calls if s is BIBLE_RESOLVE_SCHEMA)
        self.assertIn('The previous build merged (keep a group unless these rows show it is wrong):\n'
                      '  ivan-petrov + petrovich', prompt)
        self.bible_dir = self.root / 'first'
        _, _, llm = self.build()
        self.assertNotIn('previous build', next(p for s, p in llm.calls if s is BIBLE_RESOLVE_SCHEMA))

    def test_the_world_anchor_reaches_every_read_and_description_and_its_keys(self):
        self.appendices('s01e001', 's01e003')
        world = '- **Analog**: Russia, 1990s\n- **Not in this world**: smartphones'
        with mock.patch.object(enrichment, 'ENRICH_BUDGET', 60):  # Ivan in parts + merge: every prompt kind
            _, _, llm = self.build(world=world)
            self.assertTrue(all(llm.count(k) for k in (BIBLE_CHUNK_SCHEMA, BIBLE_GLEAN_SCHEMA,
                                                       BIBLE_SETUP_BATCH_SCHEMA, BIBLE_ENRICH_SCHEMA)))
            for s, p in llm.calls:
                if s not in (BIBLE_TIMELINE_SCHEMA, BIBLE_RESOLVE_SCHEMA):
                    self.assertIn('STORY WORLD — the real place and time this novel builds on:\n' + world, p)
            self.assertTrue(any('merging partial' in p and 'STORY WORLD' in p for p in llm.enrich_prompts()))
            _, _, llm = self.build(world=world)
            self.assertEqual(llm.calls, [])
            _, _, llm = self.build(world=world.replace('1990s', '2020s'))
        self.assertEqual(llm.count(BIBLE_CHUNK_SCHEMA), 3)
        self.assertTrue(any('PART 1 of' in p for p in llm.enrich_prompts()))  # the parts, not only the merges
        self.bible_dir = self.root / 'batched'  # default budget: entities described in a batch
        _, _, llm = self.build(world=world)
        batch = [p for s, p in llm.calls if s is BIBLE_ENRICH_BATCH_SCHEMA]
        self.assertTrue(batch and all('STORY WORLD' in p for p in batch))
        _, _, llm = self.build(world=world.replace('1990s', '2020s'))
        self.assertEqual(llm.count(BIBLE_ENRICH_BATCH_SCHEMA), 1)
        self.bible_dir = self.root / 'no-world'
        _, _, llm = self.build()
        self.assertFalse(any('STORY WORLD' in p for _, p in llm.calls))
