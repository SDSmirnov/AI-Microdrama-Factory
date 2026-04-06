"""Moving cars other than the riders' own: a race's rivals, a pursuer."""
import unittest

from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from lib.studio.geometry.vehicles.car_body import INTERIOR_SUFFIXES

TRACK = {'room_m': [12, 180], 'objects': [], 'zones': [
    {'id': 'straight', 'x': 0.5, 'y': 0.3}, {'id': 'lead-mark', 'x': 0.5, 'y': 0.4}, {'id': 'finish', 'x': 0.5, 'y': 0.9}]}
BEND = {'room_m': [80, 60], 'objects': [], 'zones': [
    {'id': 'entry', 'x': 0.2, 'y': 0.3}, {'id': 'apex', 'x': 0.5, 'y': 0.6}, {'id': 'exit', 'x': 0.8, 'y': 0.3}]}
VIEWS = ('View-Primary', 'View-Opposite')
REFS = {**{f'{p}-{v}': {'name': f'{p}-{v}', 'type': 'Outdoor', 'anchor_points': a}
           for p, a in (('Track', TRACK), ('Bend', BEND)) for v in VIEWS},
        **{n: {'name': n, 'type': 'Vehicle', 'visual_desc': d} for n, d in (
            ('Maserati', 'A red racing car.'), ('Jaguar', 'A green racing car.'), ('Alfa', 'A white racing car.'),
            ('Studio-Helicopter', 'A small helicopter.'), ('Cab-Exterior', 'A yellow sedan taxi.'),
            *((f'Cab{s}', 'A taxi.') for s in INTERIOR_SUFFIXES))},
        **{n: {'name': n, 'type': 'Character'} for n in ('Marshal', 'Jim')}}


def car(name, position, state='moving', **extra):
    return {'name': name, 'position': position, 'state': state, 'prop_change': '', **extra}


def marshal(anchor='finish'):
    return {'name': 'Marshal', 'in_frame': True, 'position': f'at [{anchor}]', 'vehicle_position': 'none',
            'placement': {'anchor': anchor, 'relation': 'at', 'target': '', 'distance_m': 0, 'posture': 'standing'}}


def blocking(*props, actors=(marshal(),), place='Track', view='View-Primary', focus='Marshal', scene=None):
    return panel_blocking({'panel_index': 1, 'scale': 'WS', 'location_references': [f'{place}-{view}'],
                           'state': {'actors': list(actors), 'props': list(props)},
                           'drama_requirements': {'shot_scale': 'WS', 'focus_priority': {'primary_target': focus}}},
                          scene, REFS.get, '16:9')


def spots(b):
    """{car: (x, y in metres, yaw)}."""
    return {n: (s['x'] * b.room_m[0], s['y'] * b.room_m[1], round(s['yaw'])) for n, _, s, _ in b.traffic}


MASERATI = car('Maserati', 'at [straight], driving toward [finish]', speed_kmh=180)


class TrafficTests(unittest.TestCase):
    def test_every_moving_car_is_drawn_on_its_side_of_the_road_its_front_the_way_it_drives(self):
        b = blocking(MASERATI, car('Jaguar', 'at [finish], driving toward [straight]'))
        (mx, my, mway), (jx, _, jway) = (spots(b)[n] for n in ('Maserati', 'Jaguar'))
        self.assertEqual((my, mway, jway), (54, 180, 0))
        self.assertTrue(mx > 6 > jx)
        self.assertEqual(len([o for o in sketch_spec(b)['objects'] if o['id'].startswith('lost-')]), 2)

    def test_a_car_named_off_another_keeps_its_gap_or_its_side(self):
        s = spots(blocking(car('Jaguar', '8 m behind Maserati'), car('Alfa', 'alongside Maserati, on its left'), MASERATI))
        self.assertAlmostEqual(s['Maserati'][1] - s['Jaguar'][1], 8 + 4.5, delta=1)
        self.assertGreater(abs(s['Alfa'][0] - s['Maserati'][0]), 1.8)
        self.assertEqual({way for *_, way in s.values()}, {180})

    def test_two_at_one_anchor_do_not_share_a_spot(self):
        s = spots(blocking(MASERATI, car('Jaguar', 'at [straight], driving toward [finish]')))
        self.assertGreater(abs(s['Maserati'][1] - s['Jaguar'][1]), 4.5)

    def test_a_car_stops_short_of_someone_on_foot(self):
        walker = marshal('straight')
        walker['placement'] |= {'relation': 'right-of', 'distance_m': 1.8}
        b = blocking(MASERATI, actors=(walker,))
        x, y, _ = spots(b)['Maserati']
        px, py = b.poses['Marshal'].metres(b.room_m)
        self.assertTrue(abs(x - px) > 0.9 or abs(y - py) > 2.25)

    def test_in_the_open_a_car_is_at_its_anchor_facing_where_it_drives(self):
        b = blocking(car('Maserati', 'at [apex], driving toward [exit]'), actors=(marshal('entry'),), place='Bend')
        self.assertEqual(spots(b)['Maserati'], (40, 36, 53))

    def test_the_block_says_where_it_is_and_how_fast(self):
        line = next(l for l in block_text(blocking(MASERATI, focus='Maserati and Marshal')).splitlines()
                    if l.startswith('- Maserati'))
        self.assertIn('driving away from the lens at 180 km/h', line)

    def test_a_shot_of_cars_alone_has_a_camera_on_the_one_in_focus(self):
        b = blocking(car('Maserati', 'at [apex], driving toward [exit]'), actors=(), place='Bend', focus='Maserati')
        self.assertTrue(0 < project(b.camera, (40, 36, 0.7))[0] < 1)
        self.assertIsNone(blocking(MASERATI, actors=(), focus='the crowd'))

    def test_a_parked_car_and_a_helicopter_are_no_traffic(self):
        b = blocking(car('Maserati', 'parked at [straight]', 'resting'), car('Studio-Helicopter', 'above [lead-mark]'))
        self.assertEqual(b.traffic, ())

    def test_a_name_inside_another_word_or_a_worded_speed_is_no_focus_and_no_crash(self):
        cab = car('Cab', 'at [straight], driving toward [finish]', speed_kmh='fast')
        self.assertIsNone(blocking(cab, actors=(), focus='Cabinet-Minister'))
        self.assertEqual(blocking(cab, actors=(), focus='the Cab').traffic[0][3], 0)

    def test_the_riders_car_is_drawn_once_and_its_pursuer_behind_it(self):
        jim = {'name': 'Jim', 'visual_ref': 'Jim', 'in_frame': True, 'position': 'at the wheel', 'vehicle_position': 'driver',
               'placement': {'anchor': 'lead-mark', 'relation': 'at'}}
        b = blocking(car('Cab', 'at [lead-mark]'), car('Jaguar', '10 m behind Cab'), actors=(jim,), view='View-Opposite',
                     focus='Jim', scene={'location': 'Track', 'environment': {'kind': 'area', 'places': ['Track', 'Cab']}})
        self.assertEqual([n for n, *_ in b.carried], ['Cab-Exterior'])
        self.assertEqual(list(spots(b)), ['Jaguar'])
        self.assertLess(spots(b)['Jaguar'][1], 72 - 10)
