"""Room blocking car off behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.street_cars import _CAR_SKIN_M, _off_car
from lib.studio.geometry.render3d.lens_lines import blocks_lens


ROOM = (18.0, 45.0)


CAB = {'x': 10.8 / 18.0, 'y': 12.78 / 45.0, 'yaw': 180}  # along the street, 4.5 m long


class OffCarTests(unittest.TestCase):
    def test_a_closer_street_lens_never_stands_in_the_car(self):
        """S2P8: an MS from the cab's trunk; the sketch struck the cab and left its riders in the air."""
        shot = (Camera((10.84, 10.94, 1.4), (10.84, 12.62, 1.1), 50.0, 30.0), None, 0.0, None)
        moved = _off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M)[0]
        x, y, _ = moved.position
        self.assertTrue(abs(x - 10.8) > 1.8 / 2 or abs(y - 12.78) > 4.5 / 2, moved.position)
        self.assertEqual(moved.target, shot[0].target)

    def test_a_closer_lens_in_the_car_may_look_out_of_it(self):
        """The over-the-shoulder out of the rear window at Janet at the cafe stands in the cab."""
        shot = (Camera((11.2, 12.4, 1.2), (16.5, 14.8, 1.2), 50.0, 30.0), None, 0.0, None)
        self.assertIs(_off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M), shot)

    def test_a_lens_already_off_the_car_stays(self):
        shot = (Camera((10.8, 9.0, 1.4), (10.8, 12.6, 1.1), 50.0, 30.0), None, 0.0, None)
        self.assertIs(_off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M), shot)

    def test_the_car_a_lens_backed_off_from_is_drawn(self):
        """Billionaire S4P1: 0.49 m off the bumper, clear of the car yet in the space the sketch strikes it from."""
        shot = (Camera((10.84, 10.04, 1.4), (10.84, 12.62, 1.1), 50.0, 30.0), None, 0.0, None)
        camera = _off_car(shot, CAB, 'sedan car', ROOM, {}, None, _CAR_SKIN_M)[0]
        car = {'category': 'vehicle', 'center_m': [10.8, 12.78, 0.85], 'size_m': [1.8, 4.5, 1.5], 'yaw_degrees': 180.0}
        self.assertTrue(blocks_lens(car, shot[0].position, shot[0].target))
        self.assertFalse(blocks_lens(car, camera.position, camera.target))
