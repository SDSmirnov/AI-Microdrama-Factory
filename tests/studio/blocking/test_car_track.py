"""The riders' car keeps its spot from panel to panel while it stands, and is in the street only while it is there."""
import unittest

from lib.studio.geometry.blocking.car_track import LANE_M, Spot, bearing, car_spot

STREET = {'room_m': [18, 40], 'objects': [
    {'id': 'cafe-tables', 'label': 'Cafe tables', 'x': 0.8, 'y': 0.25},
    {'id': 'shop-door', 'label': 'Shop door', 'x': 0.9, 'y': 0.75},
    {'id': 'far-facade', 'label': 'Far facade', 'x': 0.05, 'y': 0.5, 'width_x': 0.1, 'depth_y': 1.0},
]}
CAFE_Y, SHOP_Y = 10, 30


def rider(position='in the rear right seat', anchor=None, seat='rear-right', name='Stenton'):
    return {'name': name, 'vehicle_position': seat, 'position': position,
            **({'placement': {'anchor': anchor}} if anchor else {})}


def walker(anchor):
    return rider(f'on the sidewalk by [{anchor}]', anchor, 'none')


def panels(*specs):
    """(actor, motion_action[, state fields]) per panel."""
    return [{'panel_index': i, 'motion_action': action, 'state': {'actors': [actor], **(more[0] if more else {})}}
            for i, (actor, action, *more) in enumerate(specs, 1)]


def track(*specs):
    """The car's y in metres in each panel, None when it is not in the street."""
    ps = panels(*specs)
    spots = [car_spot(p, STREET, 'lhd', 'Taksi', {'panels': ps}) for p in ps]
    return [s and s[1] for s in spots]


def spots(*specs):
    ps = panels(*specs)
    return [car_spot(p, STREET, 'lhd', 'Taksi', {'panels': ps}) for p in ps]


class StandingTests(unittest.TestCase):
    def test_a_standing_car_keeps_its_spot_whatever_anchor_a_later_panel_names(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'Stenton nods'),
                               (rider(anchor='shop-door'), 'Stenton looks at the shop')), [CAFE_Y, CAFE_Y])

    def test_a_panel_that_places_no_one_in_it_keeps_it_there(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'Stenton nods'),
                               (rider(), 'Stenton nods again'),
                               (walker('shop-door'), 'Stenton walks to the shop')), [CAFE_Y] * 3)

    def test_it_waits_where_it_stopped(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'The Taksi crawls past the cafe'),
                               (rider(anchor='shop-door'), 'The driver brakes the Taksi to a stop'),
                               (walker('cafe-tables'), 'Stenton walks to the cafe')), [CAFE_Y, SHOP_Y, SHOP_Y])

    def test_a_time_cut_forgets_it(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'Stenton nods'),
                               (rider(anchor='shop-door'), 'Stenton nods', {'time_cut': True}),
                               (walker('cafe-tables'), 'Stenton waits', {'time_cut': True})), [CAFE_Y, SHOP_Y, None])


class DrivingTests(unittest.TestCase):
    def test_a_driven_car_is_where_each_panel_puts_it(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'The Taksi rolls past the cafe'),
                               (rider(anchor='shop-door'), 'Stenton leans back')), [CAFE_Y, SHOP_Y])

    def test_the_driver_moves_it(self):
        self.assertEqual(track((rider(anchor='cafe-tables', seat='driver', name='Mihail'), 'Mihail drives on'),
                               (rider(anchor='shop-door', seat='driver', name='Mihail'), 'Mihail nods')), [CAFE_Y, SHOP_Y])

    def test_a_hand_on_the_steering_wheel_does_not(self):
        self.assertEqual(track((rider(anchor='cafe-tables', seat='driver', name='Mihail'),
                                'Mihail taps the steering wheel'),
                               (rider(anchor='shop-door', seat='driver', name='Mihail'), 'Mihail nods')), [CAFE_Y, CAFE_Y])


class PresenceTests(unittest.TestCase):
    def test_no_car_follows_a_walker_before_it_comes(self):
        """The taxi walked 27 m down the street with its future rider."""
        self.assertEqual(track((walker('cafe-tables'), 'Stenton walks past the cafe'),
                               (walker('shop-door'), 'Stenton stops at the corner'),
                               (walker('shop-door'), 'He raises his arm and the Taksi stops beside him')),
                         [None, None, SHOP_Y])

    def test_one_that_drove_off_is_gone(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'Stenton steps out and the Taksi pulls away'),
                               (walker('shop-door'), 'Stenton walks to the shop'),
                               (walker('shop-door'), 'Stenton looks after the Taksi')), [CAFE_Y, None, None])

    def test_it_comes_back_where_its_riders_are(self):
        self.assertEqual(track((rider(anchor='cafe-tables'), 'The Taksi pulls away'),
                               (walker('shop-door'), 'Stenton waits'),
                               (rider(anchor='shop-door'), 'Stenton leans back')), [CAFE_Y, None, SHOP_Y])

    def test_a_panel_without_its_scene_stands_on_its_own_text(self):
        p, = panels((rider(anchor='shop-door'), 'Stenton nods'))
        self.assertEqual(car_spot(p, STREET, 'lhd', 'Taksi')[1], SHOP_Y)


class TurnedTests(unittest.TestCase):
    def test_a_car_across_the_road_stands_over_its_middle(self):
        for said in ('parked across the roadway by [cafe-tables]', 'stopped sideways by [cafe-tables]',
                     'by [cafe-tables], blocking the [street-asphalt]'):
            spot, = spots((walker('shop-door'), '', {'props': [{'name': 'Taksi-Exterior', 'position': said}]}))
            self.assertEqual(spot, Spot(9, CAFE_Y, 270), said)

    def test_its_front_at_an_anchor(self):
        spot, = spots((rider('in the Taksi, its nose toward [far-facade]', 'cafe-tables'), ''))
        self.assertEqual((spot.x, spot.yaw), (9 + LANE_M, 270))  # squarely, not at the facade's middle

    def test_a_turn_in_the_action_shows_in_the_next_panel_and_lasts_while_it_stands(self):
        yaws = [s.yaw for s in spots((rider(anchor='cafe-tables'), 'The Taksi skids across the road'),
                                     (rider(anchor='cafe-tables'), 'Stenton gasps'),
                                     (rider(anchor='cafe-tables'), 'The Taksi drives on'),
                                     (rider(anchor='cafe-tables'), 'Stenton leans back'))]
        self.assertEqual(yaws, [180, 270, 270, 180])

    def test_people_who_turn_or_stand_do_not_turn_it(self):
        for said in ('Stenton leans sideways in the Taksi', 'Mihail turns toward [far-facade]',
                     'Stenton leaves the Taksi and with a wave to Janet stands across the street'):
            self.assertEqual([s.yaw for s in spots((rider(anchor='cafe-tables', seat='driver', name='Mihail'), said),
                                                   (rider(anchor='cafe-tables', seat='driver', name='Mihail'), ''))],
                             [180, 180], said)


class SpotTests(unittest.TestCase):
    def test_right_and_ahead_follow_the_front(self):
        for yaw, right, ahead in ((180, (1, 0), (0, 1)), (0, (-1, 0), (0, -1)), (90, (0, -1), (1, 0))):
            spot = Spot(5, 5, yaw)
            self.assertEqual((spot.turned(1, 0), spot.turned(0, 1)), (right, ahead), yaw)
            self.assertEqual(bearing(*ahead), yaw)

    def test_local_undoes_at(self):
        spot = Spot(5, 7, 37)
        for got, want in zip(spot.local(*spot.at(0.4, -1.2)), (0.4, -1.2)):
            self.assertAlmostEqual(got, want)
