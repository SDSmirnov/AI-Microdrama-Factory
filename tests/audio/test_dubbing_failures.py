"""Dubbing must fail instead of exporting a silent track with a 'Done' log."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from lib.audio import dubbing
from lib.llm.openrouter import OpenRouterLLM


class _BrokenLLM:
    def make_json(self, prompt, schema=None):
        return "not a list of splits"


SEGMENTS = [{'start': 0.0, 'end': 1.0, 'original_text': 'Hello there',
             'words': [{'word': 'Hello', 'start': 0.0, 'end': 0.5},
                       {'word': 'there', 'start': 0.5, 'end': 1.0}]}]


class TranslationFailureTests(unittest.TestCase):
    def test_unparseable_translation_raises(self):
        with self.assertRaisesRegex(RuntimeError, 'translation'):
            dubbing.analyze_and_translate(SEGMENTS, llm=_BrokenLLM())


class TranslationTests(unittest.TestCase):
    PLAN = [{'id': 0, 'splits': [
        {'word_start_idx': 0, 'word_end_idx': 0, 'dub_text': 'Привет', 'tone': 'warm', 'voice_type': 'male_hero', 'speaker_id': 'a'},
        {'word_start_idx': 1, 'word_end_idx': 1, 'dub_text': 'всем', 'tone': 'flat', 'voice_type': 'female_soft', 'speaker_id': 'b'}]}]

    def _dubbed(self, reply):
        llm = OpenRouterLLM(api_key='k', text_model='deepseek/x', image_model='google/y')
        with mock.patch.object(llm, '_post_capped', return_value={}) as post, \
                mock.patch.object(llm, '_extract_text', return_value=json.dumps(reply)):
            out = dubbing.analyze_and_translate(SEGMENTS, llm)
        return out, post.call_args.args[0]

    def test_the_plan_is_asked_for_as_an_object_and_split_by_speaker(self):
        out, payload = self._dubbed({'segments': self.PLAN})
        self.assertEqual(payload['response_format']['type'], 'json_schema')
        self.assertEqual([(s['dub_text'], s['speaker_id'], s['start'], s['end']) for s in out],
                         [('Привет', 'a', 0.0, 0.5), ('всем', 'b', 0.5, 1.0)])

    def test_a_bare_array_from_a_weak_model_is_accepted(self):
        self.assertEqual([s['dub_text'] for s in self._dubbed(self.PLAN)[0]], ['Привет', 'всем'])

    def test_an_id_written_as_a_string_still_finds_its_segment(self):
        out, _ = self._dubbed({'segments': [{**self.PLAN[0], 'id': '0'}]})
        self.assertEqual([s['dub_text'] for s in out], ['Привет', 'всем'])

    def test_a_plan_that_translates_nothing_raises(self):
        for plan in ([], [{'id': 0, 'splits': []}], [{**self.PLAN[0], 'id': 7}]):
            with self.subTest(plan), self.assertRaisesRegex(RuntimeError, 'none of the 1 segments'):
                self._dubbed({'segments': plan})

    def test_a_skipped_segment_is_logged_and_keeps_its_text(self):
        llm = mock.Mock(make_json=mock.Mock(return_value={'segments': self.PLAN}))
        with self.assertLogs(dubbing.logger, 'WARNING') as log:
            out = dubbing.analyze_and_translate(SEGMENTS * 2, llm)
        self.assertIn('[1]', log.output[0])
        self.assertEqual(out[-1]['dub_text'], 'Hello there')


class SilentTrackTests(unittest.TestCase):
    def test_no_synthesized_segment_raises(self):
        plan = [{**SEGMENTS[0], 'dub_text': 'Привет', 'voice_type': 'narrator', 'tone': 'neutral'}]
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(dubbing, 'generate_audio_segment', lambda *a, **k: False):
                with self.assertRaisesRegex(RuntimeError, 'silent track'):
                    dubbing.assemble_audio(plan, 1.0, Path(tmp) / 'seg', llm=object())



class OverlapTests(unittest.TestCase):
    def test_a_segment_pushed_past_its_predecessor_keeps_its_length(self):
        """The predecessor is too short to trim, so the next segment moves; it kept its old end, an empty slot."""
        prev, cur = dubbing._resolve_overlaps([{'start': 0.0, 'end': 0.6}, {'start': 0.3, 'end': 0.6}])
        self.assertNotIn('adjusted_end', prev)
        self.assertAlmostEqual(cur['adjusted_start'], 0.65)
        self.assertAlmostEqual(cur['adjusted_end'] - cur['adjusted_start'], 0.3)

    def test_a_trimmed_predecessor_leaves_the_next_segment_as_it_was(self):
        prev, cur = dubbing._resolve_overlaps([{'start': 0.0, 'end': 2.0}, {'start': 1.5, 'end': 3.1}])
        self.assertAlmostEqual(prev['adjusted_end'], 1.45)
        self.assertEqual((cur['adjusted_start'], cur['adjusted_end']), (1.5, 3.1))


