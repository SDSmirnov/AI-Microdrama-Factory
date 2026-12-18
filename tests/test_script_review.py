import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.core.schemas import SCRIPT_CRITIQUE_SCHEMA
from lib.studio.screenwriter import pipeline, review

CONFIG = {'format': {'panel_count_options': [4, 6, 9]}}
PROMPTS = {'script_critic': 'SCRIPT REVIEW'}


def episode(i, panels=9):
    return {'episode_id': i, 'raw_narrative': f'source {i}', 'rewritten_condensed_narrative': f'story {i}',
            'scenes': [{'scene_local_id': 1, 'location': 'Slopes', 'panel_count': panels}]}


class FakeLLM:
    """Faults episode 2 only; the editor cuts its scene to 6 panels (or returns `edited`)."""

    def __init__(self, edited=...):
        self.edited, self.edits = edited, []

    def make_json(self, prompt, schema):
        if schema is SCRIPT_CRITIQUE_SCHEMA:
            ep = json.loads(prompt.split('EPISODE:\n', 1)[1])['episode_id']
            return {'issues': [{'problem': 'Scene 1 too long', 'fix': 'Cut scene 1 to 6 panels'}] if ep == 2 else []}
        self.edits.append(prompt)
        return {'episodes': [{**episode(99, 6), 'raw_narrative': 'retyped'}]} if self.edited is ... else self.edited


class ReviewTests(unittest.TestCase):
    def test_only_a_faulted_episode_is_rewritten_and_keeps_its_id(self):
        llm, draft = FakeLLM(), {'title': 'T', 'episodes': [episode(1), episode(2), episode(3)]}
        fixed, report = review.review(draft, PROMPTS, CONFIG, llm)
        self.assertEqual([(e['episode_id'], e['scenes'][0]['panel_count']) for e in fixed['episodes']],
                         [(1, 9), (2, 6), (3, 9)])
        self.assertEqual(fixed['episodes'][1]['raw_narrative'], 'source 2')
        self.assertEqual((fixed['title'], [r['episode_id'] for r in report], report[1]['issues'][0]['fix']),
                         ('T', [1, 2, 3], 'Cut scene 1 to 6 panels'))
        [prompt] = llm.edits
        self.assertIn('Scene 1 too long → Cut scene 1 to 6 panels', prompt)
        self.assertIn('EPISODE 2', prompt)

    def test_the_critic_sees_the_neighbouring_episodes(self):
        llm, seen = FakeLLM(), []
        make_json = llm.make_json
        llm.make_json = lambda prompt, schema: seen.append(prompt) or make_json(prompt, schema)
        review.review({'episodes': [episode(1), episode(2), episode(3)]}, PROMPTS, CONFIG, llm)
        middle = next(p for p in seen if '"episode_id": 2' in p.split('EPISODE:', 1)[-1] and 'SCRIPT REVIEW' in p)
        self.assertIn('BEFORE (episode 1): story 1', middle)
        self.assertIn('AFTER (episode 3): story 3', middle)

    def test_the_draft_stands_without_a_rewrite_or_when_it_breaks_continuity(self):
        draft = {'episodes': [episode(1), episode(2)]}
        for edited in (None, {'episodes': []}, {'episodes': [{'episode_id': 2, 'scenes': []}]}):
            fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM(edited))
            self.assertEqual(fixed['episodes'][1], episode(2), edited)
        with mock.patch.object(review.ledger, 'screenplay_issues',
                               side_effect=lambda sp, refs=None, detour_ids=None: [] if sp['episodes'][1]['episode_id'] == 2
                               and sp['episodes'][1]['scenes'][0]['panel_count'] == 9 else ['contradiction']):
            fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM())
        self.assertEqual(fixed['episodes'][1], episode(2))

    def test_a_rewrite_that_drops_the_cliffhanger_leaves_the_draft(self):  # Seventh E3: P12 became 'reversal'
        def ending(hook):
            return {**episode(2), 'scenes': [{**episode(2)['scenes'][0],
                                              'scene_instructions': f"P9 [{hook} | ECU | Slopes]:\nACTION: x"}]}
        draft = {'episodes': [episode(1), ending('cliffhanger')]}
        fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM({'episodes': [ending('reversal_climax')]}))
        self.assertEqual(fixed['episodes'][1], ending('cliffhanger'))
        fixed, _ = review.review(draft, PROMPTS, CONFIG, FakeLLM({'episodes': [ending('cliffhanger')]}))
        self.assertIs(review._cliffhanger(fixed['episodes'][1]), True)

    def test_a_rejected_rewrite_is_asked_again_with_its_reason(self):
        """Sevens.07: one fix outside the rules threw away the four good ones; the editor now hears why, once."""
        def ending(hook):
            return {**episode(2), 'scenes': [{**episode(2)['scenes'][0],
                                              'scene_instructions': f"P9 [{hook} | ECU | Slopes]:\nACTION: x"}]}
        llm = FakeLLM()
        replies = iter([{'episodes': [ending('reversal_climax')]}, {'episodes': [ending('cliffhanger')]}])
        llm.make_json = lambda prompt, schema: (
            FakeLLM().make_json(prompt, schema) if schema is SCRIPT_CRITIQUE_SCHEMA
            else llm.edits.append(prompt) or next(replies))
        fixed, _ = review.review({'episodes': [episode(1), ending('cliffhanger')]}, PROMPTS, CONFIG, llm)
        self.assertIs(review._cliffhanger(fixed['episodes'][1]), True)
        self.assertNotIn('REJECTED', llm.edits[0])
        self.assertIn("YOUR LAST REWRITE WAS REJECTED: drops the draft's cliffhanger", llm.edits[1])
        llm.edits.clear()
        replies = iter([{'episodes': [ending('reversal_climax')]}] * 2)
        fixed, report = review.review({'episodes': [episode(1), ending('cliffhanger')]}, PROMPTS, CONFIG, llm)
        self.assertEqual((report[1]['kept'], report[1]['rejected']), ('draft', ["drops the draft's cliffhanger"] * 2))
        self.assertEqual((report[0]['kept'], 'rejected' in report[0]), ('draft', False))

    def test_the_critic_sees_the_bible_detours(self):
        seen = []
        llm = FakeLLM()
        make_json = llm.make_json
        llm.make_json = lambda prompt, schema: seen.append(prompt) or make_json(prompt, schema)
        review.review({'episodes': [episode(1)]}, PROMPTS, CONFIG, llm, scope={'detours': []})
        self.assertIn('BIBLE DETOURS', seen[0])
        self.assertIn('PANELS PER SCENE: [4, 6, 9]', seen[0])  # Sevens.07: a split P20 took a 20-panel scene to 22

    def test_a_failing_critic_or_editor_leaves_the_draft(self):
        draft = {'episodes': [episode(1), episode(2)]}
        for broken in ('critic', 'editor'):
            llm = FakeLLM()
            make_json = llm.make_json

            def failing(prompt, schema, broken=broken):
                if (schema is SCRIPT_CRITIQUE_SCHEMA) == (broken == 'critic'):
                    raise ValueError('bad JSON')
                return make_json(prompt, schema)

            llm.make_json = failing
            fixed, report = review.review(draft, PROMPTS, CONFIG, llm)
            self.assertEqual(fixed['episodes'], draft['episodes'], broken)
        with self.assertRaises(SystemExit):
            llm = FakeLLM()
            llm.make_json = mock.Mock(side_effect=SystemExit('402'))
            review.review(draft, PROMPTS, CONFIG, llm)


class PipelineReviewTests(unittest.TestCase):
    def run_phase_1(self, review_script):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pipeline, 'analyze_episodes_master',
                                  return_value={'episodes': [episode(1), episode(2)]}), \
                mock.patch.object(pipeline, 'review', wraps=review.review) as reviewed:
            pipeline.analyze_scenes_master('text', PROMPTS, CONFIG, FakeLLM(), output_dir=Path(d),
                                           episodes_only=True, review_script=review_script)
            files = {p.name: json.loads(p.read_text()) for p in Path(d).glob('*.json')}
        return reviewed.called, files

    def test_the_breakdown_is_reviewed_and_both_versions_kept(self):
        called, files = self.run_phase_1(True)
        self.assertTrue(called)
        self.assertEqual(files['animation_episodes.draft.json']['episodes'][1]['scenes'][0]['panel_count'], 9)
        self.assertEqual(files['animation_episodes.json']['episodes'][1]['scenes'][0]['panel_count'], 6)
        self.assertEqual([r['episode_id'] for r in files['animation_episodes.critique.json']], [1, 2])

    def test_no_review_writes_the_breakdown_as_it_came(self):
        called, files = self.run_phase_1(False)
        self.assertFalse(called)
        self.assertEqual(sorted(files), ['animation_episodes.json'])


if __name__ == '__main__':
    unittest.main()
