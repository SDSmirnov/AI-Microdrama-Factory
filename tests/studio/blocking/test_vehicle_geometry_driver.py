"""Vehicle geometry driver behavior."""
import unittest


class AtTheWheelTests(unittest.TestCase):
    def test_the_cab_driver_takes_the_free_wheel(self):
        """Sevens.07: Cab-Driver sat in front-passenger in every cab scene, nobody at the wheel."""
        from lib.studio.geometry.vehicles.car_drivers import at_the_wheel
        refs = {'Cab-Driver': {'type': 'Character', 'logline_subject_info': 'A sardonic New York cab driver'},
                'Stanton-Frelaine': {'type': 'Character', 'role': 'clothier'}}
        state = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'rear-right'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'front-passenger'}]
        self.assertEqual(at_the_wheel(state, refs), ['Cab-Driver'])
        self.assertEqual(state[1]['vehicle_position'], 'driver')
        taken = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'driver'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'front-passenger'}]  # someone drives: left as written
        self.assertEqual(at_the_wheel(taken, refs), [])

    def test_a_hero_driving_himself_takes_the_wheel_and_no_cabbie_drives_his_car(self):
        from lib.studio.geometry.vehicles.car_drivers import at_the_wheel, driver_ref, said_driving
        refs = {'Cab-Driver': {'type': 'Character', 'logline_subject_info': 'A sardonic New York cab driver'},
                'Stanton-Frelaine': {'type': 'Character', 'role': 'clothier'}}
        state = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'front-passenger'},
                 {'character': 'Janet-Marie-Patzig', 'vehicle_position': 'rear-right'}]
        self.assertEqual(at_the_wheel(state, refs, 'Frelaine sits behind the wheel of his Buick.'), ['Stanton-Frelaine'])
        self.assertFalse(said_driving('Stanton-Frelaine', 'Frelaine watches the cab driving past.'))
        self.assertEqual(driver_ref('Buick', refs, ('Stanton-Frelaine',), 'They ride north.'), 'Driver')
        self.assertEqual(driver_ref('Cab', refs, ('Stanton-Frelaine',)), 'Cab-Driver')
