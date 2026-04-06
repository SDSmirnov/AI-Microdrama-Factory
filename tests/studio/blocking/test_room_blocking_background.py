"""Room blocking background behavior."""
import unittest
from unittest import mock
from lib.studio.geometry.blocking.background_lines import background_line
from lib.studio.geometry.blocking.mannequins import head_pitch
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from tests.support import PORTICO, placement_actor as actor, placement_panel as panel, portico_refs


class SceneOneReviewTests(unittest.TestCase):
    """S1 review: a steep look down hid the face in the sketch; outdoor views had no background line."""
    FRONT = {**PORTICO, 'objects': [
        *PORTICO['objects'],
        {'id': 'mansion-entrance-double-doors', 'label': 'Double Entrance Doors', 'x': 0.5, 'y': 0.985,
         'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2},
        {'id': 'mansion-main-facade', 'label': 'Main Facade', 'x': 0.5, 'y': 0.99, 'width_x': 0.56, 'depth_y': 0.02,
         'height_m': 14.0},
        {'id': 'upper-portico-balcony', 'label': 'Second-Storey Balcony', 'x': 0.5, 'y': 0.975, 'z': 0.66,
         'width_x': 0.25, 'depth_y': 0.02, 'height_m': 1.6}]}  # over the axis, not over the Groom

    def close_up(self):
        p = panel(actor('Groom', 'portico-landing', 'on', gaze='Bride'),
                  actor('Bride', target='Groom', relation='in-front-of', gaze='Groom', in_frame=False,
                        pose='cradled in his arms'),
                  ref='Portico-View-Primary', scale='CU', drama_requirements={'shot_scale': 'CU'})
        return panel_blocking(p, None, portico_refs(self.FRONT).get)

    def test_a_steep_look_down_tilts_the_mannequin_head_no_more_than_a_neck_can(self):
        b = self.close_up()
        self.assertLess(gaze_pitch := head_pitch('Groom', b.poses, b.room_m), -35)  # the eyeline stays true
        pitches = {m['id']: m['yaw_pitch'][1] for m in sketch_spec(b)['views'][0]['mannequins']}
        self.assertEqual(pitches['groom'], -35)
        self.assertLess(gaze_pitch, pitches['groom'])

    def test_outdoor_background_is_what_the_axis_crosses_not_underfoot_or_overhead(self):
        line = background_line(self.close_up())
        self.assertEqual(line, 'Background behind the subject: [mansion-entrance-double-doors], then [mansion-main-facade].')
        # an object the frame inventory places is not named again
        with mock.patch('lib.studio.geometry.blocking.background_lines._inventory',
                        return_value=[(0.5, 9.0, 'mansion-entrance-double-doors', False)]):
            self.assertEqual(background_line(self.close_up()), 'Background behind the subject: [mansion-main-facade].')
