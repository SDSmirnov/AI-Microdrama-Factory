"""Dubbing must fail instead of exporting a silent track with a 'Done' log."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.audio import dubbing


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


if __name__ == '__main__':
    unittest.main()
