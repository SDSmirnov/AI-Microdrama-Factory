"""Room consistency: QA result normalization, severity and fix routing."""
import unittest
from lib.studio.geometry.views import view_refs
from lib.studio.qa import room_critic


class BandingTests(unittest.TestCase):
    def test_action_bands(self):
        self.assertEqual(room_critic.decide_room_view_action(4), 'regenerate')
        self.assertEqual(room_critic.decide_room_view_action(5), 'regenerate_with_instructions')
        self.assertEqual(room_critic.decide_room_view_action(7), 'regenerate_with_instructions')
        self.assertEqual(room_critic.decide_room_view_action(8), 'targeted_edit')
        self.assertEqual(room_critic.decide_room_view_action(9), 'accept')
        self.assertEqual(room_critic.decide_room_view_action(10), 'accept')

    def test_threshold_must_be_nine_for_edit_band(self):
        # A pass threshold of 7 would accept before the edit band is reachable.
        self.assertEqual(
            room_critic.decide_room_view_action(7, pass_threshold=7), 'accept'
        )


class NormalizeTests(unittest.TestCase):
    def test_old_schema_is_normalized(self):
        result = room_critic.normalize_room_view_qa({
            'consistency_score': 10,
            'geometry_score': 10,
            'needs_regeneration': False,
            'issues': [],
            'regeneration_prompt': '',
        }, pass_threshold=9)
        self.assertEqual(result['style_score'], 10)
        self.assertEqual(result['architecture_score'], 10)
        self.assertEqual(result['geometry_score'], 10)
        self.assertEqual(result['overall_score'], 10)
        self.assertEqual(result['action'], 'accept')
        self.assertFalse(result['needs_regeneration'])

    def test_overall_is_minimum(self):
        result = room_critic.normalize_room_view_qa({
            'style_score': 9,
            'architecture_score': 6,
            'geometry_score': 8,
        }, pass_threshold=9)
        self.assertEqual(result['overall_score'], 6)
        self.assertEqual(result['action'], 'regenerate_with_instructions')
        self.assertEqual(result['consistency_score'], 6)

    def test_structured_issues_keep_text_compatibility(self):
        result = room_critic.normalize_room_view_qa({
            'style_score': 5,
            'architecture_score': 5,
            'geometry_score': 5,
            'issues': [{
                'category': 'style', 'severity': 'high', 'object': 'floor',
                'expected': 'dark concrete', 'observed': 'light parquet',
            }],
        }, pass_threshold=9)
        self.assertIn('[style]', result['issues'][0])
        self.assertIn('dark concrete', result['issues'][0])
        self.assertEqual(result['issue_details'][0]['object'], 'floor')

    def test_api_error_blocks_without_regeneration(self):
        result = room_critic.normalize_room_view_qa(
            {'api_error': True, 'issues': ['boom']}, pass_threshold=9
        )
        self.assertEqual(result['action'], 'blocked')
        self.assertEqual(result['status'], 'blocked')
        self.assertFalse(result['needs_regeneration'])


_EDIT = {'op': 'remove', 'target': 'clipboard', 'from': 'entrance wall', 'to': '', 'details': ''}


class LocalFixRoutingTests(unittest.TestCase):
    def _norm(self, score, edits, issues=()):
        return room_critic.normalize_room_view_qa({
            'style_score': score, 'architecture_score': score, 'geometry_score': score,
            'issues': list(issues), 'edit_instructions': edits,
        }, pass_threshold=9)

    def test_local_defect_in_instruction_band_is_edited(self):
        issue = {'category': 'architecture', 'severity': 'high', 'object': 'clipboard',
                 'expected': 'one', 'observed': 'two'}
        self.assertEqual(self._norm(7, [_EDIT], [issue])['action'], 'targeted_edit')
        self.assertEqual(self._norm(5, [_EDIT])['action'], 'targeted_edit')

    def test_global_or_wide_defects_still_regenerate(self):
        style = {'category': 'style', 'severity': 'high', 'object': 'floor',
                 'expected': 'concrete', 'observed': 'parquet'}
        self.assertEqual(self._norm(7, [_EDIT], [style])['action'],
                         'regenerate_with_instructions')
        too_many = [_EDIT] * (room_critic.ROOM_QA_MAX_LOCAL_EDITS + 1)
        self.assertEqual(self._norm(7, too_many)['action'], 'regenerate_with_instructions')
        self.assertEqual(self._norm(7, [])['action'], 'accept')  # nothing reported: nothing to fix
        self.assertEqual(self._norm(4, [_EDIT])['action'], 'regenerate')


class SeverityTests(unittest.TestCase):
    def _norm(self, score, severities, **extra):
        issues = [{'category': 'architecture', 'severity': sev, 'object': 'x',
                   'expected': 'a', 'observed': 'b'} for sev in severities]
        return room_critic.normalize_room_view_qa({
            'style_score': score, 'architecture_score': score, 'geometry_score': score,
            'issues': issues, **extra,
        }, pass_threshold=9)

    def test_only_low_issues_at_seven_pass(self):
        result = self._norm(7, ['low', 'low'])
        self.assertEqual((result['action'], result['status']), ('accept', 'passed'))
        self.assertFalse(result['needs_regeneration'])

    def test_medium_issue_or_low_score_still_fails(self):
        self.assertNotEqual(self._norm(7, ['low', 'medium'])['action'], 'accept')
        self.assertNotEqual(self._norm(6, ['low'])['action'], 'accept')

    def test_api_error_is_never_accepted(self):
        self.assertEqual(self._norm(7, ['low'], api_error=True)['action'], 'blocked')


class RenderDescTests(unittest.TestCase):
    def test_corrections_are_composed_without_mutating_visual_desc(self):
        data = {'visual_desc': 'Steel room.', 'qa_corrections': ['Fix the floor.']}
        composed = view_refs.compose_render_desc(data)
        self.assertIn('Steel room.', composed)
        self.assertIn('PERSISTED QA CORRECTIONS', composed)
        self.assertIn('Fix the floor.', composed)
        self.assertEqual(data['visual_desc'], 'Steel room.')
