"""A film told in several chapters (config `film`): the style frame per mode, and the previous chapter's summary."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lib.commands import screenplay
from lib.core.prompts import FILM_SHAPE, PROMPTING_DIR, _substitute
from lib.studio.screenwriter import cast, previously, review
from tests.studio.screenplay.test_script_review import CONFIG, PROMPTS, FakeLLM, episode

BIBLE = {'chapters': [{'id': 's01e001', 'path': 'book-split/s01e001.txt', 'sha': 'sha1'},
                      {'id': 's01e002', 'path': 'book-split/s01e002.txt', 'sha': 'sha2'}]}
SUMMARY = {'plot_state': 'the bet is struck: finger against Cadillac', 'cliffhanger_chain': {'last_type': 'revelation'},
           'source': 's01e001.txt', 'source_sha256': 'sha1'}


class FilmFrameTests(unittest.TestCase):
    def test_the_wide_style_reads_as_one_film_by_default_and_as_a_part_in_multi_episode_mode(self):
        style = PROMPTING_DIR / 'action_movie_16_9_wide'
        system, plan = (style / 'screenplay.md').read_text(), (style / 'screenplay_episodes.patch.md').read_text()
        self.assertIn('# ONE FILM:', _substitute(system, {}))
        self.assertIn(FILM_SHAPE['single'], _substitute(plan, {}))
        part = {'film': {'mode': 'multi-episode'}}
        self.assertIn('# ONE PART OF A FILM:', _substitute(system, part))
        self.assertNotIn('beginning, a middle and an ending', _substitute(system + plan, part))
        self.assertIn('no invented resolution, no invented hook', _substitute(plan, part))

    def test_an_unknown_mode_fails_at_load(self):
        with self.assertRaises(ValueError):
            _substitute('{{FILM_SCOPE}}', {'film': {'mode': 'serial'}})


class PreviouslyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.doc = Path(self._tmp.name) / 'chapter_summary.txt'

    def tearDown(self):
        self._tmp.cleanup()

    def config(self, mode='multi-episode', summary=SUMMARY):
        if summary is not None:
            self.doc.write_text(json.dumps(summary), encoding='utf-8')
        return {'film': {'mode': mode, 'prev_summary_doc': str(self.doc)}}

    def test_a_first_chapter_has_no_previous_one_whatever_the_doc_holds(self):
        self.assertEqual(previously.load(self.config(), BIBLE, 's01e001', 'sha1'), '')

    def test_a_later_chapter_gets_the_summary_without_its_hook_advice(self):
        block = previously.load(self.config(), BIBLE, 's01e002', 'sha2')
        self.assertIn('PREVIOUS CHAPTER (s01e001.txt)', block)
        self.assertIn('finger against Cadillac', block)
        self.assertNotIn('cliffhanger', block)
        self.assertNotIn('sha1', block)
        self.assertIn('cliffhanger', previously.load(self.config('single'), BIBLE, 's01e002', 'sha2'))

    def test_a_missing_stale_or_own_summary_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, 'make summary NOVEL=book-split/s01e001.txt'):
            previously.load({'film': {'mode': 'multi-episode'}}, BIBLE, 's01e002', 'sha2')
        with self.assertRaisesRegex(ValueError, 'missing'):
            previously.load(self.config(summary=None), BIBLE, 's01e002', 'sha2')
        with self.assertRaisesRegex(ValueError, 'not the previous chapter s01e001'):
            previously.load(self.config(summary={**SUMMARY, 'source_sha256': 'sha0'}), BIBLE, 's01e002', 'sha2')
        with self.assertRaisesRegex(ValueError, 'this chapter itself'):
            previously.load(self.config(summary={**SUMMARY, 'source_sha256': 'sha2'}), None, None, 'sha2')

    def test_single_mode_without_a_doc_is_as_before(self):
        self.assertEqual(previously.load({}, BIBLE, 's01e002', 'sha2'), '')

    def test_the_plan_and_the_critic_of_the_first_episode_see_the_previous_chapter(self):
        self.assertTrue(cast.story_block({'previously': 'PREVIOUS CHAPTER x'}).startswith('PREVIOUS CHAPTER x'))
        llm, seen = FakeLLM(), []
        make_json = llm.make_json
        llm.make_json = lambda prompt, schema: seen.append(prompt) or make_json(prompt, schema)
        review.review({'episodes': [episode(1), episode(2)]}, PROMPTS, CONFIG, llm,
                      scope={'previously': 'PREVIOUS CHAPTER x'})
        critic = {json.loads(p.split('EPISODE:\n', 1)[1])['episode_id']: p for p in seen if 'SCRIPT REVIEW' in p
                  and 'ISSUES:' not in p}
        self.assertIn('BEFORE (the previous chapter):\nPREVIOUS CHAPTER x', critic[1])
        self.assertNotIn('PREVIOUS CHAPTER x', critic[2])


class SummaryLanguageTests(unittest.TestCase):
    def test_the_summary_of_a_russian_chapter_is_asked_for_in_english(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            novel, out = root / 's01e001.txt', root / 'chapter_summary.txt'
            novel.write_text('Джо стоял у стола.', encoding='utf-8')
            project = SimpleNamespace(output_dir=root, ref_dir=root / 'refs', state_path=lambda: root / 'state.json')
            llm = mock.Mock()
            llm.make_json.return_value = {'plot_state': 'Joe waits'}
            with mock.patch.object(screenplay, 'load_project', return_value=(project, {}, {})), \
                    mock.patch.object(screenplay, '_make_llm', return_value=llm):
                screenplay.cmd_summary(SimpleNamespace(style=None, llm='debug', novel=str(novel), output=str(out)))
            prompt = llm.make_json.call_args.args[0]
            self.assertIn('CONTENTS IN ENGLISH', prompt)
            self.assertNotIn('RUSSIAN', prompt.upper())
            self.assertEqual(json.loads(out.read_text(encoding='utf-8'))['plot_state'], 'Joe waits')
