"""Who rides an animal sits on its back and goes its way."""
import unittest

from lib.studio.geometry.blocking.mannequins import _linked
from lib.studio.geometry.blocking.people_lines import _stance
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.rooms.room_models import BACK, animal_size_m

TRAIL = {'room_m': [20, 40], 'objects': [], 'zones': [{'id': 'trail-zone', 'x': 0.4, 'y': 0.5},
                                                    {'id': 'ridge-zone', 'x': 0.9, 'y': 0.5}]}


def actor(name, position='', pose='', gaze=None, **placement):
    return {'name': name, 'position': position, 'pose': pose, 'gaze_target': gaze,
            'placement': {'anchor': '', 'relation': 'at', 'target': '', 'distance_m': 0, 'posture': 'standing', **placement}}


def poses(*actors):
    return resolve({'state': {'actors': list(actors)}}, TRAIL)


MARE = actor('Albino-Mare', 'at [trail-zone]', gaze='[ridge-zone]', anchor='trail-zone')


class RiderTests(unittest.TestCase):
    def test_a_rider_sits_on_the_animals_back_facing_its_way(self):
        p = poses(MARE, actor('Munny', 'in the saddle of Albino-Mare', 'seated', target='Albino-Mare', relation='on',
                              posture='seated'))
        mare, munny = p['Albino-Mare'], p['Munny']
        self.assertAlmostEqual(mare.facing_deg, 90)
        self.assertEqual((munny.x, munny.y, munny.body_deg), (mare.x, mare.y, mare.facing_deg))
        self.assertEqual((munny.posture, munny.mount), ('seated', 'Albino-Mare'))
        self.assertAlmostEqual(munny.floor_m + 0.45, BACK * animal_size_m('Albino-Mare')[2])
        self.assertGreater(munny.head_z, mare.head_z)
        self.assertIn('astride Albino-Mare', _stance(munny))
        self.assertTrue(_linked(munny, mare, 'Munny', 'Albino-Mare'))

    def test_the_text_alone_mounts_a_rider(self):
        for position, pose in (('in the saddle of Albino-Mare', 'seated'), ('at [trail-zone]', 'riding Albino-Mare')):
            p = poses(MARE, actor('Ned', position, pose, anchor='trail-zone', posture='seated'))
            self.assertEqual(p['Ned'].mount, 'Albino-Mare', position)

    def test_a_rider_turns_the_head_to_whom_they_look_at_not_the_body(self):
        p = poses(MARE, actor('Munny', 'in the saddle of Albino-Mare', gaze='Kid', target='Albino-Mare', relation='on'),
                  actor('Kid', '3 m from Munny', target='Munny', relation='left-of', distance_m=3))
        self.assertEqual(p['Munny'].body_deg, p['Albino-Mare'].facing_deg)
        self.assertNotEqual(p['Munny'].facing_deg, p['Munny'].body_deg)

    def test_beside_or_leading_an_animal_is_no_rider(self):
        for position in ('beside Albino-Mare, holding the reins', 'leading Albino-Mare',
                         'riding in the wagon behind Albino-Mare'):
            p = poses(MARE, actor('Kid', position, 'standing', target='Albino-Mare', relation='beside', distance_m=1))
            self.assertEqual((p['Kid'].mount, p['Kid'].floor_m), ('', 0.0), position)

    def test_someone_slung_over_a_horse_or_on_a_person_is_no_rider(self):
        p = poses(MARE, actor('Body', 'on Albino-Mare', 'lying across the saddle', target='Albino-Mare', relation='on'))
        self.assertEqual(p['Body'].mount, '')


class AnimalWordTests(unittest.TestCase):
    def test_a_species_word_sizes_the_animal(self):
        self.assertEqual(animal_size_m('Albino-Mare'), animal_size_m('Horse'))
        self.assertGreater(animal_size_m('Gelding')[2], 1.8)
        for name in ('Hog', 'Calf', 'Snapping-Turtle'):
            self.assertIsNotNone(animal_size_m(name), name)
        for name in ('Horse-Trader', 'Hawk', 'Colt'):  # people
            self.assertIsNone(animal_size_m(name), name)
