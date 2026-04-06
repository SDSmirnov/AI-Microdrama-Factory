"""WRITE_FAST_PLAY_YOUNG=1: one pass, with a re-ask only for an answer that would lose its scene."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lib.studio.continuity.ledger import Issue
from lib.studio.screenwriter import enforce, episodes, pipeline
from lib.studio.screenwriter.fast_play import FAST_PLAY_ENV

BAD, GOOD = {'panels': [{'panel_index': 1}]}, {'panels': [{'panel_index': 1}, {'panel_index': 2}]}


def short(result):
    return [Issue(1, 'scene', '', 'short')] if len(result['panels']) != 2 else []


def enforced(**kwargs):
    rerun = mock.Mock(return_value=GOOD)
    return enforce._enforce_lint(BAD, rerun, short, 'Pass', **kwargs), rerun.call_count


@mock.patch.dict('os.environ', {FAST_PLAY_ENV: '1'})
class FastPlayTests(unittest.TestCase):
    def test_a_faulty_pass_is_logged_and_kept(self):
        with self.assertLogs('lib.studio.screenwriter.enforce', 'WARNING') as logs:
            self.assertEqual(enforced(severe=lambda i: True), (BAD, 0))
        self.assertIn('short', logs.output[0])

    def test_an_answer_that_would_lose_the_scene_is_asked_again(self):
        self.assertEqual(enforced(vital=lambda i: True), (GOOD, 1))
        self.assertEqual(enforced(severe=lambda i: True, vital=lambda i: False), (BAD, 0))

    def test_continuity_issues_are_logged_not_retried(self):
        rerun = mock.Mock()
        with mock.patch.object(enforce, '_ledger_issues', return_value=[Issue(1, 1, 'Ann', 'moved')]):
            self.assertIs(enforce._enforce_ledger(BAD, rerun, {}, None, set()), BAD)
        rerun.assert_not_called()

    def test_the_plan_is_asked_once(self):
        llm = mock.Mock()
        llm.make_json.return_value = {'title': 'T', 'episodes': [{'episode_id': 1, 'raw_narrative': 'x', 'scenes': []}]}
        with mock.patch.object(episodes.plan_lint, 'plan_issues', return_value=['a script error']), \
                mock.patch.object(episodes.plan_lint, 'uncovered', return_value=''):
            episodes.analyze_episodes_master('x', {}, {'format': {'panel_count_options': [4]}}, llm)
        self.assertEqual(llm.make_json.call_count, 1)

    def test_the_script_review_is_skipped(self):
        plan = {'episodes': [{'episode_id': 1, 'scenes': []}]}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pipeline, 'review') as review, \
                mock.patch.object(pipeline, 'analyze_episodes_master', return_value=plan):
            pipeline.analyze_scenes_master('x', {}, {}, mock.Mock(), output_dir=Path(d), episodes_only=True)
            self.assertEqual(json.loads((Path(d) / 'animation_episodes.json').read_text()), plan)
        review.assert_not_called()


class FullPlayTests(unittest.TestCase):
    def test_unset_or_zero_keeps_the_retries(self):
        for value in ('', '0'):
            with mock.patch.dict('os.environ', {FAST_PLAY_ENV: value}):
                self.assertEqual(enforced(), (GOOD, 1))
