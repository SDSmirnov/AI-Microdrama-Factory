"""Story bible: chunked collection, resolution, story-time variants and consumers."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from lib.core.project import Project
from lib.core.schemas import (
    BIBLE_CHUNK_SCHEMA, BIBLE_COMPLEX_SCHEMA, BIBLE_ENRICH_BATCH_SCHEMA, BIBLE_ENRICH_SCHEMA, BIBLE_GANG_SCHEMA, BIBLE_GLEAN_SCHEMA, BIBLE_RESOLVE_SCHEMA,
    BIBLE_SETUP_BATCH_SCHEMA, BIBLE_TIMELINE_SCHEMA, ROOM_DETAIL_SCHEMA, ROOM_VOCABULARY_CRITIQUE_SCHEMA, ROOM_VOCABULARY_SCHEMA,
)
from lib.studio.bible import archivist, enrichment, extraction, name_merge, source_text
from lib.studio.bible.source_text import _locate, chunk_chapter
from lib.studio.bible.archivist import build_bible
from lib.studio.bible.bible_query import chapter_window, entity_block, foreshadowed, load_bible, place_block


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


class ChunkTests(unittest.TestCase):
    def test_paragraph_aligned_with_short_overlap_and_long_paragraph_cut(self):
        text = '\n\n'.join(['Абзац один. ' * 3, 'Короткий.', 'Длинный абзац ' * 20, 'Конец.'])
        chunks = chunk_chapter('c1', text, size=80)
        self.assertEqual([c.id for c in chunks][:2], ['c1#001', 'c1#002'])
        for c in chunks:
            self.assertEqual(text[c.start:c.start + len(c.text)], c.text)
            self.assertLessEqual(len(c.text), 80 + 80 // 4 + 2)
        self.assertIn('Конец.', chunks[-1].text)
        self.assertTrue(chunks[1].text.startswith('Короткий.'))  # a short last paragraph is repeated

    def test_locate_ignores_punctuation_case_and_yo(self):
        text = 'Он достал револьвер из сейфа, встроенного в стену.'
        self.assertEqual(_locate(text, 'СЕЙФА встроенного   в стену'), text.index('сейфа'))
        self.assertEqual(_locate('ещё раз', 'еще раз'), 0)
        self.assertIsNone(_locate(text, 'зелёная лампа'))
        self.assertEqual(_locate(text, 'достал револьвер... в стену'), text.index('достал'))
        self.assertIsNone(_locate(text, 'в стену… достал'))  # pieces out of order

    def test_placeholders_and_one_off_extras_get_no_ref(self):
        from lib.studio.bible.name_merge import _references
        from lib.studio.bible.bible_query import needs_ref
        c = source_text.Chunk('c1#001', 'c1', 0, 'Гонец пришёл.')
        extracted = {c.id: {'entities': [ent('None', 'Vehicle', [], ('appearance', 'no car', 'x')),
                                         ent('Messenger', 'Character', ['гонец'], ('appearance', 'came', 'Гонец'))]}}
        refs, cands = _references([c], extracted, {c.id: 'T01'})
        self.assertEqual(list(cands), ['messenger'])
        self.assertFalse(needs_ref({'refs': refs, 'chapters': ['c1'], 'type': 'Character', 'aliases': ['гонец']}))
        self.assertTrue(needs_ref({'refs': refs * 3, 'chapters': ['c1'], 'type': 'Character', 'aliases': ['гонец']}))

    def test_a_fact_copied_from_another_person_is_dropped(self):
        """Meta got Yason's spacesuit list, quotes and all, though its sentences name Kerk and Yason or nobody: the
        run goes. Judged per source: Lena, named where she shares Yason's headphones, keeps them, and loses the
        spacesuit she shares with Kerk on his sentence alone; a room shares its furniture's facts by design."""
        from lib.studio.bible.name_merge import _references
        c = source_text.Chunk('c1#001', 'c1', 0, 'Мета осталась у пульта. Керк и Ясон надели скафандры. '
                                                'Стекла шлемов темнели. Лена и Ясон надели наушники.')
        suit = ('carried', 'wears a spacesuit', 'Керк и Ясон надели скафандры')
        glass = ('carried', 'helmet glass darkens', 'Стекла шлемов темнели')
        phones = ('carried', 'wears headphones', 'надели наушники')
        extracted = {c.id: {'entities': [
            ent('Yason', 'Character', ['Ясон'], suit, glass, phones),
            ent('Kerk', 'Character', ['Керк'], suit),
            ent('Meta', 'Character', ['Мета'], ('furniture', 'stands at the console', 'Мета осталась у пульта'),
                suit, glass),
            ent('Lena', 'Character', ['Лена'], suit, phones),
            ent('Ship-Bridge', 'Room', ['пульт'], suit)]}}
        refs, _ = _references([c], extracted, {c.id: 'T01'})
        facts = {k: [r['fact'] for r in refs if r['key'] == k] for k in ('yason', 'kerk', 'meta', 'lena', 'ship-bridge')}
        self.assertEqual(facts['meta'], ['stands at the console'])
        self.assertEqual(facts['lena'], ['wears headphones'])
        self.assertEqual(facts['yason'], ['wears a spacesuit', 'helmet glass darkens', 'wears headphones'])
        self.assertEqual(facts['kerk'], ['wears a spacesuit'])
        self.assertEqual(facts['ship-bridge'], ['wears a spacesuit'])  # not a person: never judged
        self.assertEqual([r['id'] for r in refs if r['key'] == 'lena'], ['c1#001/9'])  # the others keep their ids

    def test_a_lead_named_often_gets_a_ref_without_description(self):
        """A person named twice is no extra (Doppelganger: Kolya, two mentions, half of every two-shot); a thing needs
        more (Evelin's cane, six)."""
        from lib.studio.bible.bible_query import MENTIONS, mentions, needs_ref
        groom = {'refs': [1], 'chapters': ['c1'], 'type': 'Character', 'aliases': ['Жених', 'Жениха']}
        texts = {'c1': 'Жених вошёл. Женихов не было.'}
        self.assertEqual(mentions(groom, texts), 1)  # «Женихов» is another word
        self.assertFalse(needs_ref(groom, texts))
        texts['c1'] += ' Невеста ждала жениха.'
        self.assertEqual(MENTIONS['Character'], mentions(groom, texts))
        self.assertTrue(needs_ref(groom, texts))
        cane = {**groom, 'type': 'Object'}
        self.assertFalse(needs_ref(cane, texts))
        texts['c1'] += ' Жених.' * (MENTIONS['Object'] - 2)
        self.assertTrue(needs_ref(cane, texts))
        self.assertFalse(needs_ref({**groom, 'type': 'Room'}, texts))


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

    def test_gleaning_finds_what_the_first_read_missed_and_stops(self):
        bible, failed, llm = self.build()
        self.assertEqual(failed, [])
        self.assertEqual(bible['entities']['detective-office']['features'][0]['id'], 'wall-safe')
        # ch3: one gain then an empty re-read; ch1 and ch2: one empty re-read each
        self.assertEqual(llm.count(BIBLE_GLEAN_SCHEMA), 4)
        _, _, llm = self.build(gleanings=0, force=True)
        self.assertEqual(llm.count(BIBLE_GLEAN_SCHEMA), 0)

    def test_quote_not_in_text_is_deduced_and_located_quotes_have_offsets(self):
        bible, _, _ = self.build()
        refs = {r['fact']: r for r in bible['entities']['detective-office']['refs']}
        self.assertFalse(refs['green desk lamp']['explicit'])
        self.assertIsNone(refs['green desk lamp']['offset'])
        safe = refs['steel safe built into the wall']
        self.assertTrue(safe['explicit'])
        self.assertTrue(CH['s01e003'][safe['offset']:].startswith('сейфа,'))

    def test_timeline_assigns_periods_and_unknown_period_inherits(self):
        bible, _, _ = self.build()
        self.assertEqual([p['id'] for p in bible['periods']], ['T01', 'T02'])
        self.assertEqual({c['id']: c['periods'] for c in bible['chapters']},
                         {'s01e001': ['T01'], 's01e002': ['T02'], 's01e003': ['T02']})

    def test_resolve_merges_names_and_ignores_unknown_keys(self):
        bible, _, _ = self.build()
        self.assertEqual(set(bible['entities']), {'ivan-petrov', 'detective-office', 'petrovich-car'})
        ivan = bible['entities']['ivan-petrov']
        self.assertEqual(ivan['chapters'], ['s01e001', 's01e002', 's01e003'])
        self.assertIn('Петрович', ivan['aliases'])

    def test_proper_names_in_source_script_give_one_key_and_a_latin_display_name(self):
        class SourceScript(FakeLLM):  # every chunk copies the name, no chunk transliterates it
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                if schema is BIBLE_RESOLVE_SCHEMA:
                    return {'merges': [{'ref_name': 'Иван-Петров', 'keys': ['ivan-petrov', 'petrovich']}]}
                for e in (reply or {}).get('entities') or [] if schema is not BIBLE_ENRICH_BATCH_SCHEMA else []:
                    e['ref_name'] = {'Ivan-Petrov': 'Иван-Петров', 'Petrovich': 'Иван-Петров',
                                     'Petrovich-Car': 'Петрович-Car'}.get(e['ref_name'], e['ref_name'])
                return reply
        bible, failed, _ = self.build(SourceScript())
        self.assertEqual(failed, [])
        self.assertEqual(set(bible['entities']), {'ivan-petrov', 'detective-office', 'petrovich-car'})
        self.assertEqual(bible['entities']['ivan-petrov']['ref_name'], 'Ivan-Petrov')
        self.assertEqual(bible['entities']['ivan-petrov']['chapters'], ['s01e001', 's01e002', 's01e003'])
        self.assertEqual(bible['entities']['petrovich-car']['ref_name'], 'Petrovich-Car')

    def test_name_without_latin_or_cyrillic_letters_is_dropped_with_a_warning(self):
        class Kanji(FakeLLM):
            def make_json(self, prompt, schema):
                reply = super().make_json(prompt, schema)
                for e in (reply or {}).get('entities') or [] if schema is not BIBLE_ENRICH_BATCH_SCHEMA else []:
                    e['ref_name'] = '本願寺' if e['ref_name'] == 'Petrovich-Car' else e['ref_name']
                return reply
        with self.assertLogs('lib.studio.bible', 'WARNING') as logs:
            bible, _, _ = self.build(Kanji())
        self.assertNotIn('petrovich-car', bible['entities'])
        self.assertTrue(any('本願寺' in m and 'dropped' in m for m in logs.output))

    def test_resolve_rows_hint_at_names_shared_across_inflections(self):
        from lib.studio.bible.name_merge import _resolve
        cand = lambda *names: {'ref_name': names[0], 'types': {'Character': 1}, 'names': set(names), 'roles': [],
                               'refs': []}
        cands = {'investigator': cand('дознавателя'), 'seki-osamu': cand('Сэки Осаму', 'Дознаватель'),
                 'hideo': cand('Хидео')}
        llm = FakeLLM()
        _resolve(cands, llm, self.bible_dir / '.cache', force=False)
        prompt = llm.calls[0][1]
        self.assertRegex(prompt, r'investigator \| .* \| seki-osamu\n')
        self.assertRegex(prompt, r'seki-osamu \| .* \| investigator\n')
        self.assertRegex(prompt, r'hideo \| Хидео \| Хидео \|  \| 0 \| \n')

    def test_rooms_and_outdoor_places_are_resolved_together_with_spelling_hints(self):
        from lib.studio.bible.name_merge import _resolve
        cand = lambda name, t: {'ref_name': name, 'types': {t: 1}, 'names': {name}, 'roles': [], 'refs': []}
        cands = {'toryumon-house-yard': cand('Торюмон-House-Yard', 'Room'),
                 'toryomon-house-yard': cand('Toryomon-House-Yard', 'Outdoor'), 'ivan': cand('Иван', 'Character')}
        llm = FakeLLM()
        _resolve(cands, llm, self.bible_dir / '.cache', force=False)
        place = next(p for _, p in llm.calls if 'place (room or outdoor area) list' in p)
        self.assertRegex(place, r'toryumon-house-yard \| .* \| toryomon-house-yard\n')
        self.assertRegex(place, r'toryomon-house-yard \| .* \| toryumon-house-yard\n')
        self.assertNotIn('ivan', place)

    def test_resolve_names_common_nouns_and_bare_keys_but_never_twice(self):
        from lib.studio.bible.name_merge import _resolve
        cand = lambda name, n: {'ref_name': name, 'types': {'Room': 1}, 'names': {name}, 'roles': [],
                                'refs': [None] * n}
        cands = {'sad': cand('Сад', 3), 'podval': cand('Подвал', 2), 'kryltso': cand('Крыльцо', 1),
                 'toryumon-garden': cand('Toryumon-Garden', 1), 'pech': cand('Печь', 1)}

        class Names(FakeLLM):
            def make_json(self, prompt, schema):
                self.calls.append((schema, prompt))
                return {'merges': [{'ref_name': 'sad', 'keys': ['sad', 'toryumon-garden']}],
                        'names': [{'key': 'podval', 'ref_name': 'Basement'},
                                  {'key': 'kryltso', 'ref_name': 'Toryumon-Garden'},  # taken by the garden
                                  {'key': 'pech', 'ref_name': 'stove'}, {'key': 'ghost', 'ref_name': 'Ghost'}]}
        groups = _resolve(cands, Names(), self.bible_dir / '.cache', force=False)
        self.assertEqual({k: g['ref_name'] for k, g in groups.items()},
                         {'sad': 'Toryumon-Garden', 'podval': 'Basement', 'kryltso': 'Крыльцо', 'pech': 'Печь'})
        self.assertEqual(groups['sad']['keys'], ['sad', 'toryumon-garden'])

    def test_safe_named_in_week_2_is_drawn_from_week_1(self):
        bible, _, _ = self.build()
        office = bible['entities']['detective-office']
        safe = office['features'][0]
        self.assertEqual((safe['applies_from'], safe['first_stated']), ('T01', 'T02'))
        self.assertEqual(len(safe['refs']), 1)  # r999 is not a reference of this entity
        self.assertEqual(foreshadowed(office, {'T01': 0, 'T02': 1}), [safe])
        loaded = load_bible(self.bible_dir)
        block = entity_block(loaded, loaded['entities']['detective-office'], chapter_window(loaded, 's01e001'))
        self.assertIn('[wall-safe]', block)
        self.assertIn('first named later (Week 2), must already be visible', block)
        self.assertIn('[wall-safe]', place_block(bible, 'Detective-Office-View-From-Entrance'))

    def test_variant_is_versioned_by_story_time(self):
        bible, _, _ = self.build()
        ivan = bible['entities']['ivan-petrov']
        v = ivan['variants'][0]
        self.assertEqual((v['label'], v['time_context']), ('brown-coat', {'from': 'T02', 'to': 'T02'}))
        self.assertEqual(ivan['conflicts'], [])  # cites no reference of his: no clash
        self.assertNotIn('brown-coat', entity_block(bible, ivan, chapter_window(bible, 's01e001')))  # week 1
        self.assertIn('variant brown-coat', entity_block(bible, ivan, chapter_window(bible, 's01e002')))

    def test_duplicate_chapters_and_missing_bible(self):
        with self.assertRaises(ValueError):
            build_bible(self.paths + self.paths[:1], FakeLLM(), self.bible_dir, workers=1)
        bible, _, _ = self.build()
        self.assertIsNone(chapter_window(bible, 's09e009'))
        self.assertEqual(place_block(bible, 'Nowhere'), '')

    def test_progress_logs_counters_found_items_and_cache_hits(self):
        with self.assertLogs('lib.studio.bible', level='INFO') as logs:
            self.build()
        out = '\n'.join(logs.output)
        self.assertRegex(out, r'\[chunks 3/3 · \d+m\d\ds · ETA ')
        self.assertIn('s01e003#001: 2 entities, 3 facts (re-reads +3 +0)', out)
        self.assertIn('new: Ivan-Petrov, Detective-Office', out)
        self.assertRegex(out, r'\[time 1/1 .*2 new period\(s\): T01 Week 1, T02 Week 2')
        self.assertRegex(out, r'\[resolve 1/1 .*Character: 2 name\(s\), 1 merge group')
        self.assertIn('Detective-Office (Room): 3 refs → 1 features (1 ⏪), 0 variants, 0 conflicts', out)
        self.assertRegex(out, r'\[enrich 3/3 ')
        with self.assertLogs('lib.studio.bible', level='INFO') as logs:
            self.build()
        self.assertRegex('\n'.join(logs.output), r'\[chunks 1/3 · .* · ETA \?\] 💾 ')

    def test_bible_command_runs_under_its_own_system_prompt(self):
        from types import SimpleNamespace
        from lib.commands import setup
        args = SimpleNamespace(style=None, llm='debug', chapters=[str(p) for p in self.paths], force=False,
                               chunk_chars=source_text.CHUNK_CHARS, gleanings=0)
        project = SimpleNamespace(bible_dir=self.bible_dir, max_workers=1)
        with mock.patch.object(setup, 'load_project', return_value=(project, {'screenplay': 'FILM RULES'}, {})), \
                mock.patch.object(setup, '_make_llm', return_value=FakeLLM()) as make:
            setup.cmd_bible(args)
        self.assertEqual(make.call_args.kwargs['system_prompt'], archivist.SYSTEM_PROMPT)

    def test_markdown(self):
        self.build()
        md = (self.bible_dir / 'story_bible.md').read_text(encoding='utf-8')
        self.assertIn('⏪ `wall-safe`', md)
        self.assertIn('`brown-coat` | T02–T02', md)


class FlashbackLLM(FakeLLM):
    """Chapter 3 opens with a childhood memory: «Он вспомнил детство.» shows Ivan as a boy in a sailor suit."""
    FLASHBACK = {'kind': 'flashback', 'starts_at': 'Он вспомнил детство', 'ends_at': 'вспомнил детство', 'cues': [],
                 'label': 'flashback: childhood', 'season': '', 'month': '', 'time_of_day': '', 'weather': '',
                 'setting': 'Leningrad, 1950s'}

    def make_json(self, prompt, schema):
        if schema is BIBLE_TIMELINE_SCHEMA:
            self.calls.append((schema, prompt))
            ids = re.findall(r'^  (s\d+e\d+#\d+(?:~\d+)?) \|', prompt, re.M)
            child = {'id': 'T03', 'order': 0.5, 'label': 'Flashback: childhood', 'season': '', 'month': '',
                     'weather': '', 'detour': 'flashback', 'setting': 'Leningrad, 1950s'}
            return {'periods': TIMELINE['periods'] + [child],
                    'chunks': [{'chunk': c, 'period': 'T03' if '~' in c else ASSIGN[c]} for c in ids]}
        r = super().make_json(prompt, schema)
        if schema is BIBLE_CHUNK_SCHEMA and 'id="s01e003#001"' in prompt:
            r['detours'] = [self.FLASHBACK, {**self.FLASHBACK, 'starts_at': 'не в этом тексте'}]
            r['entities'].append(ent('Ivan-Petrov', 'Character', ['Он'],
                                     ('appearance', 'a boy in a sailor suit', 'вспомнил детство')))
        return r


class FlashbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bible, _ = build_bible(write_chapters(self.root), llm := FlashbackLLM(), self.root / 'story_bible',
                                    workers=1, gleanings=0)
        self.llm = llm

    def test_a_flashback_passage_gets_its_own_period(self):
        self.assertEqual([p['id'] for p in self.bible['periods']], ['T03', 'T01', 'T02'])  # story order
        self.assertEqual(self.bible['periods'][0]['detour'], 'flashback')
        self.assertEqual(self.bible['periods'][0]['setting'], 'Leningrad, 1950s')
        self.assertEqual(self.bible['periods'][1]['detour'], 'none')
        timeline = next(p for s, p in self.llm.calls if s is BIBLE_TIMELINE_SCHEMA)
        self.assertIn('  s01e003#001~1 | ', timeline)
        self.assertIn('| Leningrad, 1950s | flashback', timeline)
        self.assertNotIn('#001~2', timeline)  # its quotes are not in the text: dropped
        ivan = {r['fact']: r['period'] for r in self.bible['entities']['ivan-petrov']['refs']}
        self.assertEqual(ivan['a boy in a sailor suit'], 'T03')
        self.assertEqual(ivan['revolver'], 'T02')  # same chunk, outside the passage
        self.assertEqual(self.bible['chapters'][2]['periods'], ['T02', 'T03'])

    def test_the_base_look_is_the_first_present_day_one(self):
        prompt = next(p for p in self.llm.enrich_prompts() if 'Ivan-Petrov (Character)' in p)
        self.assertRegex(prompt, r'(?s)Ivan-Petrov \(Character\).*?BASE period(: | \()T01')
        self.assertIn('T03 | Flashback: childhood | flashback | Leningrad, 1950s', prompt)  # described, as a variant
        self.assertIn('T01 | Week 1 | present | book setting', prompt)
        self.assertEqual(self.bible['entities']['ivan-petrov']['setting'], '')  # the base look: the book's world

    def test_settings_come_from_the_timeline(self):
        from lib.studio.bible.archivist import _settings
        periods = [{'id': 'T01', 'setting': ''}, {'id': 'T02', 'setting': 'Los Angeles, 2029: machine war'}]
        ents = {'t-800': {'variants': [{'time_context': {'from': 'T02', 'to': 'T02'}},
                                       {'time_context': {'from': 'T01', 'to': 'T01'}}]}}
        _settings(ents, {'t-800': 'T01'}, periods)
        self.assertEqual(ents['t-800']['setting'], '')
        self.assertEqual([v['setting'] for v in ents['t-800']['variants']], ['Los Angeles, 2029: machine war', ''])

    def test_setup_refs_take_their_entitys_only_period_in_the_chapter(self):
        """Learning to Be Me: a note staging a flashback's room gave it the chapter's later period (T06 for T07)."""
        ref = lambda key, ch, period, origin: {'key': key, 'chapter': ch, 'period': period, 'origin': origin}
        refs = [ref('beach', 'e4', 'T07', 'story'), ref('beach', 'e4', 'T06', 'setup'),
                ref('ward', 'e4', 'T06', 'story'), ref('ward', 'e4', 'T07', 'story'), ref('ward', 'e4', 'T06', 'setup'),
                ref('desk', 'e4', 'T06', 'setup')]
        name_merge._setup_periods(refs)
        self.assertEqual([r['period'] for r in refs if r['origin'] == 'setup'], ['T07', 'T06', 'T06'])

    def test_a_feature_applies_no_later_than_first_stated(self):
        refs = [{'id': 'a/1', 'period': 'T07', 'explicit': True, 'fact': 'scar', 'quote': 'scar'}]
        rank = {'T07': 0, 'T06': 1}
        out = enrichment._check_enrich('M', {'visual_desc': '', 'features': [
            {'id': 'scar', 'applies_from': 'T06', 'refs': ['a/1']}]}, refs, rank, 'T06', 'T06')
        self.assertEqual(out['features'][0]['applies_from'], 'T07')

    def test_aliases_hold_no_pronouns_crew_words_or_setup_forms(self):
        """Learning to Be Me: Martin's aliases held 'he', 'him' and the setup note's 'актёра', 'отца'."""
        story = source_text.Chunk('e1#001', 'e1', 0, 'Martin smiled; he saw Cathy. Him again, said the hero. The man, a fat man, '
                                  'мужчину видели.')
        note = source_text.Chunk('e1@setup#001', 'e1', 0, 'Кэти и отца играет актёра.', setup=True)
        ent = lambda names: {'entities': [{'ref_name': 'Martin', 'type': 'Character', 'names': names, 'facts': []}]}
        _, cands = name_merge._references([story, note], {
            story.id: ent(['Martin', 'he', 'Him', 'hero', 'man', 'The man', 'мужчину', 'fat man']), note.id: ent(['отца', 'актёра'])},
            {story.id: 'T01', note.id: 'T01'})
        self.assertEqual(cands['martin']['names'], {'Martin', 'hero', 'fat man'})

    def test_the_man_is_the_name_of_whoever_has_no_other(self):
        """WWIMF: its hero is only ever 'Мужчина', in the script's cues 'МУЖЧИНА'."""
        story = source_text.Chunk('e1#001', 'e1', 0, 'Мужчина вошёл. МУЖЧИНА: Ты кто?')
        for ref_name, kept in (('The-Man', {'Мужчина', 'МУЖЧИНА'}), ('Groom', {'МУЖЧИНА'})):
            said = {'entities': [{'ref_name': ref_name, 'type': 'Character', 'names': ['Мужчина', 'МУЖЧИНА'], 'facts': []}]}
            _, cands = name_merge._references([story], {story.id: said}, {story.id: 'T01'})
            self.assertEqual([c['names'] for c in cands.values()], [kept])

    def test_a_short_quote_found_twice_has_no_offset(self):
        """Learning to Be Me: the unswitched therapist's quote 'she' took the lecturer's offset 1540."""
        text = 'The lecturer said she knew. The therapist frowned; she was unswitched.'
        c = source_text.Chunk('e1#001', 'e1', 100, text)
        facts = [{'fact': 'frowns', 'quote': 'she', 'explicit': True},
                 {'fact': 'frowns', 'quote': 'The therapist frowned', 'explicit': True},
                 {'fact': 'unswitched', 'quote': 'unswitched', 'explicit': True}]
        refs, _ = name_merge._references([c], {c.id: {'entities': [
            {'ref_name': 'Therapist', 'type': 'Character', 'names': [], 'facts': facts}]}}, {c.id: 'T01'})
        self.assertEqual([(r['offset'], r['explicit']) for r in refs],
                         [(None, True), (100 + text.index('The therapist'), True), (100 + text.index('unswitched'), True)])

    def test_a_setup_note_is_read_as_one_choice_in_the_story_world(self):
        note = source_text.Chunk('e1@setup#001', 'e1', 0, 'Кровь: бутафорская. Сиденья вдоль или поперёк.', setup=True)
        prompt = extraction._chunk_prompt(note)
        self.assertIn('take the first, never both', prompt)
        self.assertIn('prop blood is blood', prompt)
        self.assertIn("never its neighbour's", prompt)
        self.assertNotIn('prop blood is blood', extraction._chunk_prompt(source_text.Chunk('e1#001', 'e1', 0, 'x')))

    def test_a_places_base_look_names_no_time_of_day(self):
        """Learning to Be Me: the beach, at night in T01 and at blinding noon in T04, was 'seen at night' as base."""
        self.assertIn("never a time of day or one scene's sky", enrichment._ENRICH_RULES)

    def test_a_chapter_window_is_its_periods_not_the_range_between(self):
        self.assertEqual(chapter_window(self.bible, 's01e003'), frozenset({0, 2}))  # T03 and T02, not T01


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.project = Project()
        self.project.ref_dir, self.project.bible_dir, self.project.max_workers = root / 'refs', root / 'bible', 1
        self.project.ref_dir.mkdir()
        build_bible(write_chapters(root), FakeLLM(), self.project.bible_dir, workers=1)

    def test_detail_rooms_gets_features_and_warns_on_uncovered(self):
        from lib.studio.artist.room_detail import detail_room_refs
        (self.project.ref_dir / 'detective-office-view-from-entrance.json').write_text(json.dumps({
            'name': 'Detective-Office-View-From-Entrance', 'type': 'Room',
            'visual_desc': 'Small office.', 'style_reference': ''}))
        llm = FakeLLM()
        with self.assertLogs('lib.studio.artist.room_detail', level='WARNING') as logs:
            detail_room_refs(CH['s01e001'], llm, self.project)
        self.assertTrue(any('without a named position: wall-safe' in m for m in logs.output))
        self.assertIn('[wall-safe]', next(p for s, p in llm.calls if s is ROOM_VOCABULARY_SCHEMA))
