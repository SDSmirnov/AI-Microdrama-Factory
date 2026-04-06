"""A group is one actor of several people (a card's headcount): drawn, counted and named as that many."""
import math
import unittest

from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec

ANCHORS = {'room_m': [30, 50], 'zones': [{'id': 'lawn', 'x': 0.5, 'y': 0.5}, {'id': 'reeds-spot', 'x': 0.2, 'y': 0.5}], 'objects': [
    {'id': 'reeds', 'category': 'hedge', 'x': 0.2, 'y': 0.5, 'width_x': 0.2, 'depth_y': 0.4, 'height_m': 2},
    {'id': 'bench', 'category': 'bench', 'x': 0.55, 'y': 0.5, 'width_x': 0.05, 'depth_y': 0.02, 'height_m': 0.9}]}


def bodies(headcount, worn=None, at='lawn'):
    refs = {'Gang': {'name': 'Gang', 'type': 'Character', 'headcount': headcount},
            'Gang-Wet': {'name': 'Gang-Wet', 'type': 'Character', 'character_ref': 'Gang', 'headcount': worn},
            **{f'Park-{s}': {'name': f'Park-{s}', 'type': 'Outdoor'} for s in ('View-Primary', 'View-Opposite')}}
    refs['Park-View-Primary']['anchor_points'] = ANCHORS
    gang = {'name': 'Gang', 'visual_ref': 'Gang-Wet' if worn else 'Gang', 'in_frame': True, 'pose': 'standing',
            'placement': {'anchor': at, 'relation': 'at', 'posture': 'standing'}}
    b = panel_blocking({'panel_index': 1, 'scale': 'WS', 'location_references': ['Park-View-Primary'],
                        'state': {'actors': [gang]}, 'drama_requirements': {'focus_priority': {'primary_target': 'Gang'}}},
                       None, refs.get, '16:9')
    return b, sketch_spec(b)['views'][0]['mannequins']


class GroupTests(unittest.TestCase):
    def test_a_gang_of_three_is_three_mannequins_of_one_colour_abreast(self):
        b, three = bodies(3)
        self.assertEqual(len({m['id'] for m in three}), 3)
        self.assertEqual(len({tuple(m['color']) for m in three}), 1)
        first, *rest = (m['hip'] for m in three)
        self.assertEqual([round(math.dist(first, p), 2) for p in rest], [0.6, 0.6])
        self.assertIn('(3 people, standing', blocking_block(b))
        self.assertIn('Frame inventory: 3 people', blocking_block(b))

    def test_one_person_and_a_card_without_a_headcount_are_one(self):
        for headcount in (1, None):
            b, one = bodies(headcount)
            self.assertEqual(len(one), 1)
            self.assertNotIn('people, standing', blocking_block(b))

    def test_a_look_that_forgot_the_headcount_is_as_many_as_its_base(self):
        self.assertEqual(len(bodies(3, worn=1)[1]), 3)

    def test_a_crowd_is_not_drawn_whole(self):
        self.assertEqual(len(bodies(40)[1]), 5)



class GreeneryTests(unittest.TestCase):
    def test_reeds_are_drawn_unless_someone_is_in_them(self):
        """Drawn over whoever hides in them; without the rule Oldie.Carp's pines were gone from every sketch."""
        drawn = [{o['id'] for o in sketch_spec(bodies(1, at=at)[0])['objects']} for at in ('lawn', 'reeds-spot')]
        self.assertEqual([('reeds' in ids, 'bench' in ids) for ids in drawn], [(True, True), (False, True)])
