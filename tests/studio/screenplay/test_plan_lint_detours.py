"""Plan lint detours behavior."""
import unittest
from lib.studio.qa import plan_lint


def _scene(sid: int, location: str, detour: str = 'none', detour_id: str = '', transition: str = 'new_location') -> dict:
    return {'scene_local_id': sid, 'location': location, 'detour': detour, 'detour_id': detour_id,
            'transition_in': transition, 'scene_instructions': ''}


class DetourMarkupTests(unittest.TestCase):
    def test_one_moment_is_one_timeline(self):
        """E02: the present EP1's lecture went on in EP2 as a flashback of the same hall, 'new_location'."""
        plan = {'episodes': [{'episode_id': 1, 'scenes': [_scene(1, 'Hall')]},
                             {'episode_id': 2, 'scenes': [_scene(1, 'Hall', 'flashback', 'd1')]}]}
        [issue] = plan_lint.detour_issues(plan)
        self.assertEqual(issue.scene_id, '2.1')
        plan['episodes'][1]['scenes'][0]['transition_in'] = 'time_skip'
        self.assertEqual(plan_lint.detour_issues(plan), [])

    def test_the_present_resumes_continuous_after_a_detour(self):
        plan = {'episodes': [{'episode_id': 1, 'scenes': [
            _scene(1, 'Slopes'), _scene(2, 'Ruins', 'flashback', 'd1', 'time_skip'), _scene(3, 'Slopes', transition='continuous')]}]}
        self.assertEqual(plan_lint.detour_issues(plan), [])

    def test_an_id_on_the_present_and_one_id_under_two_kinds(self):
        plan = {'episodes': [{'episode_id': 1, 'scenes': [
            _scene(1, 'A', detour_id='d1'), _scene(2, 'B', 'flashback', 'd2', 'time_skip'),
            _scene(3, 'C', 'vision', 'd2', 'time_skip')]}]}
        self.assertEqual([i.scene_id for i in plan_lint.detour_issues(plan)], ['1.1', '1.3'])
