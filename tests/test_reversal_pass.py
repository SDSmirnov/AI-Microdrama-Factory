"""Reversal pass: each panel keeps its own duration, explicit fields reach the panel dict,
and a panel whose state still describes the pre-reversal start gets no blocking sketch."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import blocking_sketch
from lib.studio.artist import panels as artist_panels
from lib.studio.screenwriter.reversal import apply_reversal_pass


class StubLLM:
    def __init__(self, items):
        self.items = items
        self.calls = []

    def make_json(self, prompt, schema):
        self.calls.append((prompt, schema))
        return self.items


def scene(*panels):
    return {'scene_id': 1, 'panels': list(panels)}


def panel(index, duration=None, **extra):
    p = {
        'panel_index': index,
        'is_reversed': True,
        'motion_prompt': f'forward {index}',
        'visual_start': f'start {index}',
        'visual_end': f'end {index}',
    }
    if duration is not None:
        p['duration'] = duration
    p.update(extra)
    return p


def result(index, reversed_prompt='reverse', explicit_start='explicit end'):
    return {
        'panel_index': index,
        'motion_prompt_reversed': reversed_prompt,
        'visual_start_explicit': explicit_start,
    }


class ReversalDurationTests(unittest.TestCase):
    def test_each_panel_gets_its_own_duration_in_the_prompt(self):
        llm = StubLLM([result(1), result(2)])
        apply_reversal_pass(scene(panel(1, 9), panel(2, 4)), {},
                            {'format': {'panel_duration_s': 6}}, llm)
        prompt = llm.calls[0][0]
        self.assertIn('panel 1 = 9s', prompt)
        self.assertIn('panel 2 = 4s', prompt)
        self.assertNotIn('Duration: 6s', prompt)

    def test_a_panel_without_a_duration_uses_the_configured_fallback(self):
        llm = StubLLM([result(3)])
        apply_reversal_pass(scene(panel(3)), {}, {'format': {'panel_duration_s': 7}}, llm)
        self.assertIn('panel 3 = 7s', llm.calls[0][0])


class ReversalPersistenceTests(unittest.TestCase):
    def test_reversed_panel_persists_the_explicit_fields_and_marks_state_stale(self):
        llm = StubLLM([result(1, 'reverse 1', 'explicit end 1')])
        s = scene(panel(1, 9))
        apply_reversal_pass(s, {}, {'format': {}}, llm)
        p = s['panels'][0]

        self.assertEqual(p['motion_prompt_reversed'], 'reverse 1')
        self.assertEqual(p['motion_prompt'], 'reverse 1')
        self.assertEqual(p['motion_prompt_original'], 'forward 1')
        self.assertEqual(p['visual_start_explicit'], 'explicit end 1')
        self.assertEqual(p['visual_start'], 'explicit end 1')
        self.assertEqual(p['visual_end'], 'start 1')
        self.assertIs(p['state_matches_visual_start'], False)

    def test_a_panel_with_no_reversal_result_is_left_alone(self):
        llm = StubLLM([result(2)])
        s = scene(panel(1, 9))
        apply_reversal_pass(s, {}, {'format': {}}, llm)
        p = s['panels'][0]
        self.assertEqual(p['visual_start'], 'start 1')
        self.assertEqual(p['visual_end'], 'end 1')
        self.assertNotIn('state_matches_visual_start', p)


class StaleBlockingTests(unittest.TestCase):
    def test_stale_reversed_panels_are_skipped_by_scene_blockings(self):
        stale = panel(1, state_matches_visual_start=False)
        with mock.patch.object(blocking_sketch, 'panel_blocking') as panel_blocking:
            found = blocking_sketch.scene_blockings([scene(stale)], None, '9:16')
        self.assertEqual(found, [])
        panel_blocking.assert_not_called()

    def test_a_panel_whose_state_still_matches_still_gets_a_sketch(self):
        current = panel(2)
        with mock.patch.object(blocking_sketch, 'panel_blocking', return_value='blocking'):
            found = blocking_sketch.scene_blockings([scene(current)], None, '9:16')
        self.assertEqual(found, [(1, 2, 'blocking')])

    def test_panel_context_keeps_the_text_but_drops_the_stale_sketch(self):
        stale = panel(1, state_matches_visual_start=False)
        with mock.patch.object(artist_panels, 'blocking_mode', return_value='sketch'), \
                mock.patch.object(artist_panels, '_panel_anchor_context', return_value=''), \
                mock.patch('lib.studio.blocking_sketch.panel_blocking', return_value='blocking'), \
                mock.patch('lib.studio.blocking_sketch.panel_sketch') as panel_sketch, \
                mock.patch('lib.studio.blocking_sketch.block_text', return_value='blocking text'), \
                mock.patch('lib.studio.blocking_sketch.label', return_value='Room view'):
            context, sketch = artist_panels._panel_blocking_context(
                scene(stale), stale, mock.Mock(), '9:16')
        self.assertEqual(context, 'blocking text')
        self.assertIsNone(sketch)
        panel_sketch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
