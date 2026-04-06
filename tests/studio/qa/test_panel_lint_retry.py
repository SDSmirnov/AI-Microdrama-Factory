"""Panel lint: enforcement retries and panel count repairs."""
import unittest
from lib.studio.qa import panel_lint
from lib.studio.continuity.ledger import Issue
from lib.studio.screenwriter.enforce import _enforce_lint, _retry
from lib.studio.screenwriter.passes import _merge_scene_passes


def p2(*panels):
    return {'panels': [{'panel_index': i, 'visual_start': vs, 'visual_end': ve} for i, (vs, ve) in enumerate(panels, 1)]}


class EnforceLintTests(unittest.TestCase):
    BAD, GOOD = p2(('tears stream', '')), p2(('jaw clenches 2 mm', ''))

    def lint(self, r):
        return panel_lint.visual_issues(r, None, 1)

    def test_retry_with_fewer_issues_wins_and_gets_the_issue_list(self):
        seen = []
        out = _enforce_lint(self.BAD, lambda c: seen.append(c) or self.GOOD, self.lint, 'Pass 2')
        self.assertIs(out, self.GOOD)
        self.assertIn('tears stream', seen[0])

    def test_no_retry_when_clean_and_first_kept_when_retry_is_no_better(self):
        self.assertIs(_enforce_lint(self.GOOD, lambda c: self.fail('retried'), self.lint, 'Pass 2'), self.GOOD)
        self.assertIs(_enforce_lint(self.BAD, lambda c: self.BAD, self.lint, 'Pass 2'), self.BAD)


class CountTests(unittest.TestCase):
    def test_a_pass_1_off_the_scene_count_is_rewritten_whole(self):
        six = {'panels': [{'panel_index': i} for i in range(1, 7)]}
        self.assertEqual(panel_lint.count_issues(six, 6, 1), [])
        [issue] = panel_lint.count_issues({'panels': six['panels'] + [{'panel_index': 7}]}, 6, 1)
        self.assertEqual((issue.panel_index, issue.message), ('scene', '7 panels: write exactly 6'))

    def test_a_panel_pass_2_never_drew_is_dropped(self):
        stubs = {'panels': [{'panel_index': i, 'dialogue_seed': f'seed {i}'} for i in (1, 2, 3)]}
        drawn = {'panels': [{'panel_index': i, 'visual_start': 'v'} for i in (1, 2)]}
        with self.assertLogs('lib.studio.screenwriter.passes', 'WARNING') as logs:
            merged = _merge_scene_passes({}, stubs, None, drawn, {'panels': []})
        self.assertIn('Pass 2 drew no panel [3]', logs.output[0])
        self.assertEqual([(p['panel_index'], p['dialogue_seed']) for p in merged['panels']],
                         [(1, 'seed 1'), (2, 'seed 2')])


class PatchRetryTests(unittest.TestCase):
    FIRST = p2(('a', ''), ('b', ''), ('c', ''), ('d', ''))

    def retry(self, issues, patch=True):
        seen = []

        def rerun(correction):
            seen.append(correction)
            return p2(*[('fixed', '')] * 4)
        out = _retry(self.FIRST, issues, 'ISSUES', rerun, patch)
        return [p['visual_start'] for p in out['panels']], seen[0]

    def test_panels_from_the_first_named_on_are_asked_and_merged(self):
        starts, asked = self.retry([Issue(1, 4, '', 'y'), Issue(1, 3, '', 'x')])
        self.assertIn('RETURN ONLY PANELS 3, 4,', asked)
        self.assertIn('"visual_start": "c"', asked)
        self.assertNotIn('"visual_start": "b"', asked)
        self.assertEqual(starts, ['a', 'b', 'fixed', 'fixed'])

    def test_whole_answer_otherwise(self):
        for issues, patch in (([Issue(1, 'scene', '', 'x')], True), (["visual_ref 'X' names no ref"], True),
                              ([Issue(1, 9, '', 'x')], True), ([Issue(1, 1, '', 'x')], True),
                              ([Issue(1, 3, '', 'x')], False)):
            self.assertEqual(self.retry(issues, patch), (['fixed'] * 4, 'ISSUES'))

    def test_a_reply_without_panels_is_no_answer(self):
        for reply in ({'panels': []}, None):
            self.assertIsNone(_retry(self.FIRST, [Issue(1, 2, '', 'x')], 'ISSUES', lambda c, r=reply: r))
