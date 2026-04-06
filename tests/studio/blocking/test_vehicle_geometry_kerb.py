"""Vehicle geometry kerb behavior."""
import unittest


class KerbSideTests(unittest.TestCase):
    def test_a_rider_the_text_sits_on_the_sidewalk_side_sits_there(self):
        """Sevens.07 S2: 'on the sidewalk side' with rear-left; the cab passed the cafe with him at the far window."""
        from lib.studio.geometry.vehicles.car_drivers import kerb_riders as seated_riders
        refs = {'Cab-Exterior': {'type': 'Vehicle'}}
        state = [{'character': 'Stanton-Frelaine', 'vehicle_position': 'rear-left'},
                 {'character': 'Cab-Driver', 'vehicle_position': 'driver'}]
        text = 'Frelaine sits in the rear seat of the cab, on the sidewalk side. The Cab-Driver sits at the wheel.'
        self.assertEqual(seated_riders(state, refs, text, 'Cab'), ['Stanton-Frelaine'])
        self.assertEqual(state[0]['vehicle_position'], 'rear-right')
        pair = [{'character': 'Stan', 'vehicle_position': 'rear-right'}, {'character': 'Janet', 'vehicle_position': 'rear-left'}]
        seated_riders(pair, refs, 'Stan sits on the road side, Janet on the sidewalk side.', 'Cab')
        self.assertEqual([i['vehicle_position'] for i in pair], ['rear-left', 'rear-right'])
