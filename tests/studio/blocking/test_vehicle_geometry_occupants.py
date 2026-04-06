"""Vehicle geometry occupants behavior."""
import unittest
from lib.studio.geometry.vehicles import car_body, car_people


class CabGazeTests(unittest.TestCase):
    def panel(self, **rider) -> dict:
        return {'state': {'actors': [
            {'name': 'Stanton', 'vehicle_position': 'rear-right', 'gaze_target': 'Janet', **rider},
            {'name': 'Janet', 'vehicle_position': 'outside', 'in_frame': True,
             'position': 'visible through [cab side window], at a cafe table'}]}}

    def test_a_rider_looking_at_someone_outside_looks_out_of_the_window(self):
        body = car_body.BODIES['sedan']
        rider = car_people.occupants(self.panel(), 'lhd', body)[0]
        self.assertEqual((rider.name, rider.gaze), ('Stanton', 'window'))
        turned = car_people.occupants(self.panel(gaze_target='the street', head_direction='toward [cab side window]'),
                                            'lhd', body)[0]
        self.assertEqual(turned.gaze, 'window')
