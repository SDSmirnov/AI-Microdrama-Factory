"""Enforce lint behavior."""
import json
import unittest
from unittest import mock


class LostPanelTests(unittest.TestCase):
    """S4: Pass 1 wrote 2 of the plan's 3 panels and lost 'Just for the moment'; a retry fixing the count but adding a
    minor issue lost to it."""

    def test_the_panel_count_outweighs_other_issues_and_earns_a_second_retry(self):
        from lib.studio.continuity.ledger import Issue
        from lib.studio.screenwriter.enforce import _enforce_lint
        two, three = {'panels': [{'panel_index': 1}, {'panel_index': 2}]}, {'panels': [{}, {}, {}]}
        replies = iter([two, three])

        def lint(r):
            count = [Issue(4, 'scene', '', '2 panels: write exactly 3')] if len(r['panels']) != 3 else []
            return count + ([Issue(4, 1, '', 'minor')] * (2 if r is three else 0))

        kept = _enforce_lint(two, lambda block: next(replies), lint, 'Pass 1', patch=False,
                             severe=lambda i: i.message.endswith('write exactly 3'))
        self.assertIs(kept, three)


class FailedRetryTests(unittest.TestCase):
    """Prize-v2: three unreadable retry replies lost an episode whose first answer was whole."""

    def test_the_first_answer_stands_when_the_retry_call_fails(self):
        from lib.studio.continuity.ledger import Issue
        from lib.studio.screenwriter.enforce import _enforce_lint
        first = {'panels': [{'panel_index': 1}, {'panel_index': 2}]}
        for panel in (1, 2):  # a whole retry, a patch
            kept = _enforce_lint(first, mock.Mock(side_effect=json.JSONDecodeError('bad', '', 0)),
                                 lambda r: [Issue(1, panel, '', 'minor')], 'Pass 1')
            self.assertIs(kept, first)

    def test_a_spend_limit_still_stops_the_run(self):
        from lib.studio.continuity.ledger import Issue
        from lib.studio.screenwriter.enforce import _enforce_lint
        with self.assertRaises(SystemExit):
            _enforce_lint({'panels': [{'panel_index': 1}]}, mock.Mock(side_effect=SystemExit('402')),
                          lambda r: [Issue(1, 1, '', 'minor')], 'Pass 1')
