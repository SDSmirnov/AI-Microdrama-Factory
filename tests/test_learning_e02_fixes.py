"""Fixes from the Learning E02 run: a camera named at the ceiling panels; a standing head cut over an MS aimed at a
lying patient; the therapist's monitor across the middle of a two-shot; a must_show lecturer behind the camera; the
essay on the tutor's terminal filmed from across the room; detour markup that split one moment in two timelines."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.studio.blocking import Camera, project, screen_device
from lib.studio.positions import screen_viewer
from lib.studio.render3d.shapes import LENS_CLEAR_M, blocks_lens
from lib.studio.room_blocking import _hold_heads, _intent, camera_header, panel_blocking, repoint_camera
from lib.studio.screenwriter import plan_lint
from test_placement_semantics import ROOM_VIEWS, actor, panel

# A lecture hall cut down: the entrance end at y=0, a lectern at the far end, ceiling panels over the middle.
HALL = {'room_m': [8.0, 10.0], 'room_height_m': 4.0, 'objects': [
    {'id': 'lectern', 'x': 0.5, 'y': 0.92, 'z': 0.15, 'width_x': 0.08, 'depth_y': 0.05, 'height_m': 1.1,
     'facing_degrees_y': 0},
    {'id': 'ceiling-led-panels', 'x': 0.5, 'y': 0.5, 'z': 0.99, 'width_x': 1.0, 'depth_y': 1.0, 'height_m': 0.05,
     'facing_degrees_y': -1, 'placement': 'ceiling'}],
    'zones': [{'id': 'seat-zone', 'x': 0.5, 'y': 0.3}, {'id': 'stage-zone', 'x': 0.5, 'y': 0.9},
              {'id': 'aisle-zone', 'x': 0.2, 'y': 0.5}]}
HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


def _blocking(x: float, y: float, z: float = 1.5) -> SimpleNamespace:
    return SimpleNamespace(camera=SimpleNamespace(position=(x, y, z)), room_m=(8.0, 10.0), room_h=4.0, anchors=HALL,
                           turned=None)


class CeilingAnchorTests(unittest.TestCase):
    def test_a_camera_never_stands_at_a_ceiling_anchor(self):
        """S3P1: 'cam@ceiling-led-panels', the grid over the whole hall the nearest anchor to every camera."""
        b = SimpleNamespace(**{**vars(_blocking(4.0, 5.0)), 'scale': 'WS',
                               'camera': Camera((4.0, 5.0, 1.5), (4.0, 9.0, 1.5), 60, 40)})
        self.assertNotIn('ceiling', camera_header({}, b))
        panel_ = {'camera_position': 'near ceiling-led-panels, Martin from behind'}
        repoint_camera(panel_, _blocking(1.6, 5.0))
        self.assertEqual(panel_['camera_position'], 'near aisle-zone, Martin from behind')


class HeadHoldTests(unittest.TestCase):
    def test_a_standing_head_beside_a_lying_body_is_kept_in_frame(self):
        """S7P2/P4: an MS aimed between a patient on a gurney and the anaesthetist standing at it cut his head."""
        camera = Camera((2.45, 0.1, 0.98), (2.45, 2.1, 0.68), 61.5, 37.0)
        crown, low = (3.3, 2.0, 1.72), (2.0, 2.0, 0.35)
        self.assertLess(project(camera, crown)[1], 0)
        held = _hold_heads(camera, low, [crown], (16, 9))
        self.assertGreaterEqual(project(held, crown)[1], 0)
        self.assertLessEqual(project(held, low)[1], 1)

    def test_heads_already_in_frame_leave_the_camera_alone(self):
        camera = Camera((0.0, 0.0, 1.6), (0.0, 4.0, 1.5), 60.0, 36.0)
        self.assertIs(_hold_heads(camera, (0.0, 4.0, 1.2), [(0.3, 4.0, 1.72)], (16, 9)), camera)


class LensClearTests(unittest.TestCase):
    MONITOR = {'id': 'monitor', 'category': 'monitor', 'center_m': [3.2, 2.5, 0.97], 'size_m': [0.24, 0.55, 0.45],
               'yaw_degrees': 0.0}

    def test_furniture_on_the_line_up_to_the_people_is_struck(self):
        """S10P2: the therapist's monitor, 0.7 m from a right-wall camera, stood in the middle of the two-shot."""
        lens = ((3.9, 2.5, 1.2), (1.92, 2.5, 0.9))
        self.assertFalse(blocks_lens(self.MONITOR, *lens))
        self.assertTrue(blocks_lens(self.MONITOR, *lens, reach=1.2))

    def test_a_doorway_framing_the_shot_stays(self):
        door = {**self.MONITOR, 'id': 'door', 'category': 'door'}
        self.assertFalse(blocks_lens(door, (3.9, 2.5, 1.2), (1.92, 2.5, 0.9), reach=1.2))
        self.assertEqual(LENS_CLEAR_M, 0.5)


class MustShowViewTests(unittest.TestCase):
    def test_a_wide_shot_turns_to_hold_the_person_it_must_show(self):
        """S3P1: the lecturer, must_show, behind a View-Center-To-Entrance camera that saw only Martin's back."""
        p = panel(actor('Martin', 'seat-zone', gaze='[lectern]', posture='seated'),
                  actor('Lecturer', 'stage-zone', gaze='Martin'), ref='Hall-View-Center-To-Entrance', scale='WS',
                  drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Martin'}})
        p['state']['must_show'] = ['Lecturer']
        b = panel_blocking(p, None, HALL_REFS.get, '16:9')
        self.assertIn('Lecturer', b.framed)


class ScreenInsertTests(unittest.TestCase):
    STATE = {'actors': [{'name': 'Martin', 'gaze_target': '[tutor-computer-terminal]'},
                        {'name': 'Tutor', 'gaze_target': '[tutor-computer-terminal]'}],
             'props': [{'name': 'Martin-Essay', 'position': 'on [tutor-desk], shown on [tutor-computer-terminal] screen'},
                       {'name': 'tutor-computer-terminal', 'position': 'on [tutor-desk] in front of Tutor'}]}

    def _panel(self, camera_position: str, scale: str = 'ECU') -> dict:
        return {'state': self.STATE, 'camera_position': camera_position, 'scale': scale,
                'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Martin-Essay'}}}

    def test_the_framed_device_wins_over_the_content_it_shows(self):
        """S1P3: the essay on the tutor's terminal went to Martin, 2.9 m off, the monitor's back to the lens."""
        p = self._panel('near central-aisle, tutor-computer-terminal screen on tutor-desk filling frame')
        device = screen_device(p)
        self.assertIn('tutor-computer-terminal', device)
        self.assertEqual(screen_viewer(self.STATE, device, ['Martin', 'Tutor']), 'Tutor')

    def test_a_device_the_camera_stands_by_is_no_insert(self):
        for where in ('center console', 'near the monitor, eye level'):
            self.assertNotEqual(screen_device(self._panel(where)), where)

    def test_a_props_name_names_nobody(self):
        """'Martin-Essay' as the focus put the camera on Martin alone."""
        show, _ = _intent(self._panel('near central-aisle', 'CU') | {'state': {**self.STATE, 'must_show': []}})
        self.assertNotIn('Martin', show)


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


if __name__ == '__main__':
    unittest.main()
