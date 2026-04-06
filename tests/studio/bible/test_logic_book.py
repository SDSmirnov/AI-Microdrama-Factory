"""logic book mode: raw episodes → fixed prose + setup appendix, cached; bible conflicts applied once."""
import tempfile
import unittest
from pathlib import Path


from unittest import mock

from lib.studio.bible import fixer
from lib.studio.bible.fixer import _CLAIMS_MARK, _REGISTRY_MARK, _TEXT_MARK, fix_book, fix_book_conflicts

RAW = ('Джо стоял у стола. В следующий миг он прыгнул на пять метров прямо в Джека и отбросил его на три метра '
       'в дверь. Джек застонал. ' + 'Дождь шёл весь вечер. ' * 20)


class FakeLLM:
    def __init__(self, mode='ok'):
        self.mode, self.calls = mode, []

    def make_text(self, prompt, system_prompt=None):
        self.calls.append(prompt)
        text = prompt.rsplit('Text of the episode:\n\n', 1)[1]
        if 'Decorations Master' in (system_prompt or ''):
            size = '9 × 9 × 9' if 'APPROVED LOCATIONS' in prompt else '4 × 5 × 3'
            return f'Office: {size} m (estimate). A door in the far wall.\n{_REGISTRY_MARK}\n- Office: {size} m'
        if 'contradictions between episode' in prompt:
            fixed = text if self.mode != 'rewrite' else 'Совсем другой текст. ' * 30
            if self.mode == 'stray':  # an uncited sentence changed too
                fixed = fixed.replace('Джек застонал.', 'Джек застонало.')
            return f"{_TEXT_MARK}\n{fixed.replace('у стола', 'у окна')}\n{_CLAIMS_MARK}\nстол → окно"
        if self.mode == 'nomarks':
            return text
        if self.mode == 'mixed':  # a decoding slip: Latin letters inside a Russian word
            return f"{_TEXT_MARK}\n{text.replace('Джек застонал', 'Джек zaстонал')}\n{_CLAIMS_MARK}\n"
        if self.mode == 'short':
            return f"{_TEXT_MARK}\nДжо ударил Джека.\n{_CLAIMS_MARK}\n"
        if self.mode == 'translated':
            return f"{_TEXT_MARK}\n{'It rained all evening long. ' * 20}\n{_CLAIMS_MARK}\n"
        fixed = text.replace('прыгнул на пять метров прямо в Джека и отбросил его на три метра в дверь',
                             'в два шага сократил дистанцию и впечатал Джека спиной в дверь')
        return f"{_TEXT_MARK}\n{fixed}\n{_CLAIMS_MARK}\n«прыгнул на пять метров» → a two-stride lunge"


class LogicBookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw, self.out = Path(tmp.name) / 'raw', Path(tmp.name) / 'book'
        self.raw.mkdir()
        (self.raw / 's01e001.txt').write_text(RAW, encoding='utf-8')

    def test_prose_appendix_and_claims_are_separate_files(self):
        self.assertEqual(fix_book(self.raw, self.out, FakeLLM(), workers=1), [])
        prose = (self.out / 's01e001.txt').read_text(encoding='utf-8')
        self.assertIn('в два шага сократил дистанцию', prose)
        self.assertNotIn(_TEXT_MARK, prose)
        self.assertNotIn('→', prose)  # claims stay out of the prose
        self.assertIn('4 × 5 × 3 m', (self.out / 'appendix' / 's01e001.md').read_text(encoding='utf-8'))
        self.assertIn('a two-stride lunge', (self.out / 'appendix' / 's01e001.claims.md').read_text(encoding='utf-8'))

    def test_rerun_is_cached_and_keeps_later_edits_until_raw_changes(self):
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        prose = self.out / 's01e001.txt'
        prose.write_text(prose.read_text(encoding='utf-8') + ' Правка конфликта.', encoding='utf-8')
        llm = FakeLLM()
        fix_book(self.raw, self.out, llm, workers=1)
        self.assertEqual(llm.calls, [])
        self.assertIn('Правка конфликта.', prose.read_text(encoding='utf-8'))
        (self.raw / 's01e001.txt').write_text(RAW + ' Новый абзац.', encoding='utf-8')
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        self.assertNotIn('Правка конфликта.', prose.read_text(encoding='utf-8'))

    def test_a_word_in_two_scripts_is_put_back(self):
        with self.assertLogs('lib.studio.bible.fixer', 'WARNING') as logs:
            self.assertEqual(fix_book(self.raw, self.out, FakeLLM('mixed'), workers=1), [])
        self.assertIn('Джек застонал.', (self.out / 's01e001.txt').read_text(encoding='utf-8'))
        self.assertIn("'zaстонал' → 'застонал'", logs.output[0])

    def test_unusable_fix_is_not_written_or_cached(self):
        for mode in ('nomarks', 'short', 'translated'):
            self.assertEqual(fix_book(self.raw, self.out, FakeLLM(mode), workers=1), ['s01e001'])
            self.assertFalse((self.out / 's01e001.txt').exists())
        self.assertEqual(fix_book(self.raw, self.out, FakeLLM(), workers=1), [])  # retried, now fine

    def test_a_translated_chapter_keeps_its_own_text(self):
        llm = mock.Mock(spec=['make_text'])
        llm.make_text.side_effect = ['It rained all evening long. ' * 20, 'Office: 4 × 5 × 3 m']
        out = fixer.fix_novel(RAW, llm, max_workers=1)
        self.assertIn('Джек застонал.', out)
        self.assertNotIn('It rained', out)
        self.assertIn('Office: 4 × 5 × 3 m', out)

    def test_only_the_prose_keeps_the_source_language(self):
        self.assertIn('never translate it', fixer._ZANUDA_SYSTEM)
        self.assertIn('claims in English', fixer._OUTPUT_RULES)
        self.assertIn('Write in English', fixer._APPENDIX_SYSTEM)

    def test_conflicts_are_applied_once_and_bounded(self):
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        bible = {'conflicts_by_chapter': {'s01e001': [{
            'entity': 'Joe', 'description': 'stands by the window in s01e000',
            'canon': [{'chapter': 's01e000', 'quote': 'у окна', 'fact': 'by the window'}],
            'fix': [{'chapter': 's01e001', 'quote': 'стоял у стола', 'fact': 'by the desk'}]}]}}
        llm = FakeLLM()
        self.assertEqual(fix_book_conflicts(self.out, bible, llm, workers=1), (['s01e001'], []))
        self.assertIn('CANON', llm.calls[0])
        self.assertIn('стоял у окна', (self.out / 's01e001.txt').read_text(encoding='utf-8'))
        self.assertIn('Conflicts with other episodes', (self.out / 'appendix' / 's01e001.claims.md').read_text(encoding='utf-8'))
        llm = FakeLLM()
        self.assertEqual(fix_book_conflicts(self.out, bible, llm, workers=1), ([], []))  # applied before
        self.assertEqual(llm.calls, [])
        bible['conflicts_by_chapter']['s01e001'][0]['description'] = 'other'
        self.assertEqual(fix_book_conflicts(self.out, bible, FakeLLM('rewrite'), workers=1), ([], ['s01e001']))

    BIBLE = {'conflicts_by_chapter': {'s01e001': [{
        'entity': 'Joe', 'description': 'stands by the window in s01e000',
        'canon': [{'chapter': 's01e000', 'quote': 'у окна', 'fact': 'by the window'}],
        'fix': [{'chapter': 's01e001', 'quote': 'стоял у стола', 'fact': 'by the desk'}]}]}}

    def test_a_conflict_fix_changes_only_the_cited_sentences(self):
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        with self.assertLogs('lib.studio.bible.fixer', 'WARNING') as logs:
            self.assertEqual(fix_book_conflicts(self.out, self.BIBLE, FakeLLM('stray'), workers=1), (['s01e001'], []))
        text = (self.out / 's01e001.txt').read_text(encoding='utf-8')
        self.assertIn('Джо стоял у окна.', text)
        self.assertIn('Джек застонал.', text)
        self.assertTrue(any('1 change(s) outside the cited sentences put back' in m for m in logs.output))

    def test_prose_rewritten_by_logic_gets_its_conflicts_again(self):
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        fix_book_conflicts(self.out, self.BIBLE, FakeLLM(), workers=1)
        (self.raw / 's01e001.txt').write_text(RAW + ' Новый абзац.', encoding='utf-8')
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        self.assertIn('у стола', (self.out / 's01e001.txt').read_text(encoding='utf-8'))
        self.assertEqual(fix_book_conflicts(self.out, self.BIBLE, FakeLLM(), workers=1), (['s01e001'], []))
        self.assertIn('у окна', (self.out / 's01e001.txt').read_text(encoding='utf-8'))

    def test_reply_and_thinking_budgets_go_to_backends_that_take_them(self):
        from lib.studio.bible import fixer
        seen = []

        class Budgeted(FakeLLM):
            def make_text(self, prompt, system_prompt=None, max_tokens=0, reasoning_tokens=0):
                seen.append((max_tokens, reasoning_tokens))
                return super().make_text(prompt, system_prompt)
        fix_book(self.raw, self.out, Budgeted(), workers=1)
        fix_book_conflicts(self.out, self.BIBLE, Budgeted(), workers=1)
        self.assertEqual((len(seen), set(seen)), (3, {(fixer.LOGIC_REPLY_TOKENS, fixer.LOGIC_REASONING_TOKENS)}))

    def test_appendices_hold_to_earlier_episodes_rooms(self):
        """Martin's office was 3×3 in one episode and 3.5×4 in the next."""
        (self.raw / 's01e002.txt').write_text(RAW, encoding='utf-8')
        llm = FakeLLM()
        fix_book(self.raw, self.out, llm, workers=2)
        second = next(c for c in llm.calls if 'episode s01e002 compile' in c)
        self.assertIn('APPROVED LOCATIONS of earlier episodes', second)
        self.assertIn('- Office: 4 × 5 × 3 m', second)
        self.assertNotIn('APPROVED LOCATIONS', next(c for c in llm.calls if 'episode s01e001 compile' in c))

    def test_an_appendix_prompt_change_keeps_the_prose(self):
        fix_book(self.raw, self.out, FakeLLM(), workers=1)
        prose = self.out / 's01e001.txt'
        prose.write_text(prose.read_text(encoding='utf-8') + ' Правка конфликта.', encoding='utf-8')
        llm = FakeLLM()
        with mock.patch.object(fixer, '_APPENDIX_SYSTEM', fixer._APPENDIX_SYSTEM + ' Новое правило.'):
            fix_book(self.raw, self.out, llm, workers=1)
        self.assertEqual(len(llm.calls), 1)  # the appendix alone
        self.assertIn('Правка конфликта.', prose.read_text(encoding='utf-8'))

    def test_appendix_rules_one_choice_and_the_story_world(self):
        self.assertIn('"(assumed)"', fixer._APPENDIX_SYSTEM)
        self.assertIn('stage blood', fixer._APPENDIX_SYSTEM)
        self.assertIn('One location is one enclosed room', fixer._APPENDIX_SYSTEM)

    def test_a_stated_time_is_never_changed(self):
        """Prize: a five-hour countdown came out as 'a few minutes' in one episode and four hours in the next."""
        text = ('Jim ran for the gully. "Only five more hours, Jim!" the radio said. He leaped ten metres over it. '
                + 'The rain went on. ' * 20)

        class Editor:
            def make_text(self, prompt, system_prompt=None):
                fixed = text.replace('five more hours', 'a few more minutes').replace('leaped ten metres over', 'scrambled across')
                return f'{_TEXT_MARK}\n{fixed}\n{_CLAIMS_MARK}\n'
        fixed = fixer.fix_episode(text, 's01e001', Editor())['text']
        self.assertIn('five more hours', fixed)
        self.assertIn('scrambled across', fixed)

    def test_times_are_read_in_both_languages(self):
        for a, b in (('осталось пять часов', 'осталось два часа'), ('в 14:30', 'в 15:30'), ('через неделю и два дня', 'через неделю'),
                     ('four hours left', 'three hours left'), ('at ten o\'clock', 'at noon'), ('half an hour', 'a minute')):
            self.assertNotEqual(fixer._times(a), fixer._times(b), (a, b))
        for text in ('две части двери', 'семья часто брала деньги', 'one of them had seen daylight', 'пять годных досок'):
            self.assertEqual(fixer._times(text), [], text)

    def test_a_reply_without_a_registry_is_asked_for_again(self):
        """Prize-v2: 'Compiling your Place Setup … for s01e002' was saved as the appendix."""
        chatter, whole = 'Compiling your Place Setup.', f'Road.\n{_REGISTRY_MARK}\n- Road: 12 × 50 × 5 m'
        bare = 'Road: 12 × 50 × 5 m, birches on both sides.'
        for replies, kept in (((chatter, whole), whole), ((chatter, chatter), None), (('', whole), whole), ((bare, bare), bare),
                              ((bare, chatter), bare)):
            llm = mock.Mock(make_text=mock.Mock(side_effect=replies))
            self.assertEqual(fixer.appendix_episode('They raced.', 's01e001', llm), kept)

    def test_a_place_kilometres_long_is_asked_for_again(self):
        class Consultant:
            prompts = []

            def make_text(self, prompt, system_prompt=None):
                self.prompts.append(prompt)
                size = '12 × 32,187 × 5' if len(self.prompts) == 1 else '12 × 150 × 5'
                return f'Road.\n{_REGISTRY_MARK}\n- Race-Road: {size} m'
        llm = Consultant()
        self.assertIn('12 × 150', fixer.appendix_episode('They raced.', 's01e001', llm))
        self.assertIn('Race-Road: 12 × 32,187', llm.prompts[1])

    def test_only_a_side_counts_as_a_size(self):
        for line, big in (('Yard: 25,5 × 18 × 5 m', False), ('Flat 301: 5 × 4 × 2.7 m, built in 1957', False),
                          ('Road: 12 × 32187 × 5 m', True), ('Берег: 40 × 300 м', True)):
            with self.subTest(line):
                self.assertEqual(bool(fixer._oversized(f'{_REGISTRY_MARK}\n- {line}')), big)

    def test_registry_lines(self):
        appendix = f'- Не реестр: 1 м\n{_REGISTRY_MARK}\n- Палата 12: 4 × 6 × 3 м\n  - Коридор: 2,5 × 15 × 3 м\n'
        self.assertEqual(fixer.registry_lines(appendix), {'палата 12': '- Палата 12: 4 × 6 × 3 м',
                                                          'коридор': '- Коридор: 2,5 × 15 × 3 м'})

    def test_no_raw_episodes_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            fix_book(self.out, self.out, FakeLLM(), workers=1)


