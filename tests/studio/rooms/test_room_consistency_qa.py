"""Room consistency: QA loop, targeted edits and judging."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from PIL import Image
from lib.core.project import Project
from lib.studio.geometry.rooms import view_qa_loop


def _png_bytes(color=(10, 20, 30), size=(32, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', size, color).save(buf, format='PNG')
    return buf.getvalue()


_EDIT = {'op': 'remove', 'target': 'clipboard', 'from': 'entrance wall', 'to': '', 'details': ''}


class _ProjectMixin:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir
        self.base = 'Test-Room'
        self.vfe = f'{self.base}-View-From-Entrance'
        self.vte = f'{self.base}-View-To-Entrance'
        self.vte_json = self.ref_dir / 'test-room-view-to-entrance.json'
        self.vte_png = self.ref_dir / 'test-room-view-to-entrance.png'

    def write_view(self, name, color, size=(32, 32), **extra):
        data = {'name': name, 'type': 'Room', 'visual_desc': 'Steel room.',
                'style_reference': '', **extra}
        safe = name.lower()
        (self.ref_dir / f'{safe}.json').write_text(json.dumps(data))
        (self.ref_dir / f'{safe}.png').write_bytes(_png_bytes(color, size))
        return data


class FakeQA:
    """Vision judge with a scripted sequence of responses."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []
        self.edits = []

    def analyze_image(self, image, prompt, schema=None):
        self.prompts.append(prompt)
        response = self.responses.pop(0) if self.responses else self.responses_last
        self.responses_last = response
        if isinstance(response, Exception):
            raise response
        return response

    def edit_image(self, src_img, prompt, refs=None, **kwargs):
        self.edits.append(prompt)
        return _png_bytes((200, 10, 10))


def _qa(score, action=None, **extra):
    return {
        'style_score': score,
        'architecture_score': score,
        'geometry_score': score,
        'issues': [],
        'regeneration_prompt': '',
        'edit_instructions': [],
        'edit_prompt': '',
        **extra,
    }


class QaLoopTests(_ProjectMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_view(self.vfe, (10, 10, 10))
        self.write_view(self.vte, (20, 20, 20))

    def test_targeted_edit_commits_only_better_candidate(self):
        llm = FakeQA([_qa(8, edit_prompt='Remove the extra chair.'), _qa(10)])
        summary = view_qa_loop.run_view_qa_loop(
            self.project, llm, self.vte, config={}, threshold=9, max_attempts=2
        )
        self.assertEqual(summary['status'], 'passed')
        self.assertEqual(len(llm.edits), 1)
        # The accepted candidate replaced the live PNG.
        with Image.open(self.vte_png) as img:
            self.assertEqual(img.getpixel((0, 0)), (200, 10, 10))
        data = json.loads(self.vte_json.read_text())
        self.assertEqual(data['qa']['status'], 'passed')
        self.assertEqual(data['qa']['scores']['overall'], 10)

    def test_passed_view_is_not_rejudged_until_its_image_changes(self):
        view_qa_loop.run_view_qa_loop(self.project, FakeQA([_qa(10)]), self.vte, config={}, threshold=9)
        idle = FakeQA([])
        summary = view_qa_loop.run_view_qa_loop(self.project, idle, self.vte, config={}, threshold=9)
        self.assertEqual((summary['status'], idle.prompts), ('passed', []))
        self.vte_png.write_bytes(_png_bytes((1, 2, 3)))
        changed = FakeQA([_qa(10)])
        view_qa_loop.run_view_qa_loop(self.project, changed, self.vte, config={}, threshold=9)
        self.assertEqual(len(changed.prompts), 1)

    def test_api_error_never_overwrites_live_png(self):
        before = self.vte_png.read_bytes()
        llm = FakeQA([RuntimeError('network down')])
        summary = view_qa_loop.run_view_qa_loop(
            self.project, llm, self.vte, config={}, threshold=9, max_attempts=2
        )
        self.assertEqual(summary['status'], 'blocked')
        self.assertEqual(self.vte_png.read_bytes(), before)
        data = json.loads(self.vte_json.read_text())
        self.assertEqual(data['qa']['status'], 'blocked')

    def test_corrections_are_replaced_not_accumulated(self):
        class SameScoreLLM(FakeQA):
            def make_image(self, prompt, refs=None, **kwargs):
                return _png_bytes((99, 99, 99))

        data = json.loads(self.vte_json.read_text())
        data['qa_corrections'] = ['Stale fix A.', 'Stale fix B.']
        self.vte_json.write_text(json.dumps(data))
        llm = SameScoreLLM([  # the better re-render replaces the live PNG; its verdict asks for fix two
            _qa(6, regeneration_prompt='Fix one.'), _qa(7, regeneration_prompt='Fix two.'), _qa(7),
        ])
        view_qa_loop.run_view_qa_loop(
            self.project, llm, self.vte, config={}, threshold=9,
            max_attempts=3, edit_attempts=0,
        )
        self.assertEqual(json.loads(self.vte_json.read_text())['qa_corrections'], ['Fix two.'])

    def test_failed_edits_escalate_to_rerender(self):
        class NoGainLLM(FakeQA):
            def __init__(self, responses):
                super().__init__(responses)
                self.renders = []

            def make_image(self, prompt, refs=None, **kwargs):
                self.renders.append(prompt)
                return _png_bytes((99, 99, 99))

        high = {'category': 'architecture', 'severity': 'high', 'object': 'clipboard', 'expected': 'none',
                'observed': 'one'}  # a high defect: a 7 without one keeps its layout after failed edits
        local = _qa(7, edit_instructions=[_EDIT], edit_prompt='Remove the clipboard.', issues=[high])
        # attempt 1: local fix → edit scores no better; attempt 2: same verdict
        # must re-render instead of editing again.
        no_gain = _qa(7, issues=[high])  # the edit leaves the defect
        llm = NoGainLLM([local, no_gain, local, no_gain])
        view_qa_loop.run_view_qa_loop(
            self.project, llm, self.vte, config={}, threshold=9,
            max_attempts=3, edit_attempts=1,
        )
        self.assertEqual(len(llm.edits), 1)
        self.assertEqual(len(llm.renders), 1)
        self.assertIn('Remove the clipboard.', llm.renders[0])

    def test_failed_instructed_render_keeps_live_png(self):
        class SameScoreLLM(FakeQA):
            def make_image(self, prompt, refs=None, **kwargs):
                return _png_bytes((99, 99, 99))

        before = self.vte_png.read_bytes()
        llm = SameScoreLLM([_qa(6, regeneration_prompt='Fix the floor.')] * 3)
        summary = view_qa_loop.run_view_qa_loop(
            self.project, llm, self.vte, config={}, threshold=9,
            max_attempts=2, edit_attempts=0,
        )
        self.assertEqual((summary['status'], summary['warnings']), ('accepted', ['stop_after_max_attempts']))
        self.assertEqual(self.vte_png.read_bytes(), before)
        data = json.loads(self.vte_json.read_text())
        self.assertEqual((data['qa']['status'], data['qa']['warnings']), ('accepted', ['stop_after_max_attempts']))
        self.assertTrue(data['qa_corrections'])

    def test_an_accepted_view_is_not_rejudged_until_its_image_changes(self):
        """room-views judged a view that had spent its attempts again on every run, three attempts at a time."""
        class SameScoreLLM(FakeQA):
            def make_image(self, prompt, refs=None, **kwargs):
                return _png_bytes((99, 99, 99))

        view_qa_loop.run_view_qa_loop(self.project, SameScoreLLM([_qa(6)] * 9), self.vte, config={}, threshold=9,
                                 max_attempts=2, edit_attempts=0)
        idle = FakeQA([])
        summary = view_qa_loop.run_view_qa_loop(self.project, idle, self.vte, config={}, threshold=9, max_attempts=2)
        self.assertEqual((summary['status'], idle.prompts), ('accepted', []))
        self.vte_png.write_bytes(_png_bytes((1, 2, 3)))  # re-rendered (FORCE=1): judged afresh
        changed = FakeQA([_qa(10)])
        self.assertEqual(view_qa_loop.run_view_qa_loop(self.project, changed, self.vte, config={}, threshold=9)['status'],
                         'passed')
        self.assertEqual(json.loads(self.vte_json.read_text())['qa']['warnings'], [])

    def test_a_failed_record_from_before_accepted_is_settled_while_its_png_is_untouched(self):
        data = json.loads(self.vte_json.read_text())
        data['qa'] = {'status': 'failed', 'attempts': 3, 'updated_at': '2099-01-01T00:00:00+00:00'}
        self.vte_json.write_text(json.dumps(data))
        idle = FakeQA([])
        self.assertEqual(view_qa_loop.run_view_qa_loop(self.project, idle, self.vte, config={}, threshold=9)['status'],
                         'accepted')
        qa = json.loads(self.vte_json.read_text())['qa']
        self.assertEqual((qa['status'], qa['warnings'], idle.prompts), ('accepted', ['stop_after_max_attempts'], []))
        self.assertIn('png_sha256', qa)
        data['qa']['updated_at'] = '2001-01-01T00:00:00+00:00'  # the PNG changed after that QA: judged again
        self.vte_json.write_text(json.dumps(data))
        fresh = FakeQA([_qa(10)])
        view_qa_loop.run_view_qa_loop(self.project, fresh, self.vte, config={}, threshold=9)
        self.assertEqual(len(fresh.prompts), 1)

    def test_an_unchanged_live_image_is_judged_once(self):
        """Judging the same PNG again each attempt only drew another score (a corridor: 8, then 6)."""
        class WorseLLM(FakeQA):
            def make_image(self, prompt, refs=None, **kwargs):
                return _png_bytes((99, 99, 99))

        llm = WorseLLM([_qa(6, regeneration_prompt='Fix.'), _qa(5), _qa(5), _qa(5)])
        view_qa_loop.run_view_qa_loop(self.project, llm, self.vte, config={}, threshold=9, max_attempts=3, edit_attempts=0)
        self.assertEqual(len(llm.prompts), 3)  # the live once, two re-renders; never the live again

    def test_a_view_down_a_long_room_is_judged_by_wall_order(self):
        anchors = {'anchor_points': {'room_m': [2, 9]}}
        self.write_view(self.vfe, (10, 10, 10), **anchors)
        llm = FakeQA([_qa(10)])
        view_qa_loop.run_view_qa_loop(self.project, llm, self.vte, config={}, threshold=9)
        self.assertIn('LONG SPACE', llm.prompts[0])
        self.write_view(self.vfe, (10, 10, 10), anchor_points={'room_m': [5, 6]})
        self.vte_png.write_bytes(_png_bytes((5, 5, 5)))
        square = FakeQA([_qa(10)])
        view_qa_loop.run_view_qa_loop(self.project, square, self.vte, config={}, threshold=9)
        self.assertNotIn('LONG SPACE', square.prompts[0])

    def test_accept_persists_without_rendering(self):
        llm = FakeQA([_qa(9)])
        summary = view_qa_loop.run_view_qa_loop(
            self.project, llm, self.vte, config={}, threshold=9, max_attempts=2
        )
        self.assertEqual(summary['status'], 'passed')
        self.assertEqual(llm.edits, [])
        self.assertEqual(len(llm.prompts), 1)
