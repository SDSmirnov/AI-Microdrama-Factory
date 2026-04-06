"""Screen device viewer behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import screen_device
from lib.studio.geometry.positions.prop_holders import screen_viewer
from lib.studio.geometry.blocking.room_blocking import _intent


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
