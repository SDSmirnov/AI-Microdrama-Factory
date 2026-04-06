"""Vehicle geometry visibility behavior."""
import unittest

from lib.studio.geometry.vehicles import car_body, car_people


class CabDriverTests(unittest.TestCase):
    def test_a_hidden_person_the_frame_text_never_names_gets_no_do_not_draw_line(self):
        """S6P1: ten 'out of frame — do not draw' lines for performers waiting off the sand, named nowhere else."""
        from lib.studio.geometry.blocking.room_blocking import _mentioned
        panel = {'visual_start': 'Swordsman: standing, gaze:[arena-chalk-circle]\n'
                                 'PROP: Revolver at Stanton-Frelaine\'s left breast pocket\n'
                                 'BGD: busy arena spectators\nCONTEXT: Netman falls; attendants watch'}
        names = frozenset({'Arena-Attendant', 'Stanton-Frelaine', 'Netman', 'Saber-Duelist'})
        self.assertEqual(_mentioned(panel, names), {'Netman'})  # a name is capitalised: 'attendants' names no one
        self.assertIsNone(_mentioned({}, names))

    def test_the_render_and_qa_drop_the_prop_lines_of_whom_the_blocking_framed_out(self):
        from lib.animation.prompt_builder import without_unseen
        panel = {'visual_start': "Swordsman: standing\nPROP: Revolver at Stanton-Frelaine's left breast pocket",
                 'state': {'actors': [{'name': 'Swordsman', 'in_frame': True},
                                      {'name': 'Stanton-Frelaine', 'in_frame': False}]}}
        self.assertEqual(without_unseen(panel)['visual_start'], 'Swordsman: standing')

    def test_a_driver_just_past_the_frame_edge_is_drawn(self):
        """S2P2: a CU through the rear window on the rear-right passenger left the driver 5° past the edge; the render
        framed wider and drew the cab with no one at the wheel, or him without his reference."""
        from lib.studio.geometry.vehicles import vehicle_geometry as vg
        from lib.studio.geometry.blocking.blocking import Camera
        body = car_body.BODIES['sedan']
        cam = Camera((0.0, -3.13, 1.08), (0.44, -1.04, 0.96), 28.0, 16.0)
        driver, rear = car_people.Occupant('Cab-Driver', 'driver'), car_people.Occupant('Stanton', 'rear-right')
        self.assertEqual(vg._placement(cam, driver, body, 'lhd')[:2],
                         ('at the frame-left edge, at the wheel, cut by the frame', True))
        self.assertTrue(vg._placement(cam, rear, body, 'lhd')[2])
        wide_of = Camera((0.0, -3.13, 1.08), (1.6, -1.04, 0.96), 28.0, 16.0)  # far past the edge: still out
        self.assertFalse(vg._placement(wide_of, driver, body, 'lhd')[1])
