"""Positions relative behavior."""
import math
import unittest
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.positions.positions import keep_sides, resolve
from tests.support import PORTICO, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


def metres(pose, room_m):
    return pose.x * room_m[0], pose.y * room_m[1]


class RelativeTests(unittest.TestCase):
    def test_behind_a_zone_is_deeper_from_the_entrance(self):
        """WWIMF S1: 'behind' a zone near the entrance put the Man between it and the entrance."""
        y = {rel: resolve(panel(actor('Man', 'ceremonial-path', rel, distance=0.6)), HALL)['Man'].y
             for rel in ('behind', 'in-front-of')}
        self.assertGreater(y['behind'], 0.25)
        self.assertLess(y['in-front-of'], 0.25)

    def test_whoever_follows_is_not_in_single_file(self):
        """Prize-v2 S1P1: two gunmen 13 and 15 m behind a running man hid each other from a camera behind them."""
        road = {'room_m': [12, 40], 'objects': [], 'zones': [{'id': 'road-end', 'x': 0.5, 'y': 0.9}, {'id': 'far-end', 'x': 0.5, 'y': 1.0}]}

        def across(*followers, posture='standing'):
            man = actor('Raeder', 'road-end', gaze='[far-end]', posture=posture)
            poses = resolve(panel(man, *(actor(n, relation='behind', target='Raeder', distance=m) for n, m in followers)), road)
            return [round((poses[n].x - poses['Raeder'].x) * 12, 1) for n, _ in followers]
        self.assertEqual(sorted(across(('Boz', 15), ('Harry', 13))), [-0.5, 0.5])
        self.assertEqual(across(('Harry', 0.6)), [0])  # held from behind
        for gaze, off in (('[far-end]', 0.5), ('Raeder', 0)):  # leading him, or face to face
            man, boz = actor('Raeder', 'road-end', gaze='[far-end]'), actor('Boz', relation='in-front-of', target='Raeder', distance=2, gaze=gaze)
            self.assertAlmostEqual(abs(resolve(panel(man, boz), road)['Boz'].x - 0.5) * 12, off, places=1)

    def test_someone_from_far_aside_comes_behind_not_beside(self):
        road = {'room_m': [20, 40], 'objects': [], 'zones': [{'id': 'road-end', 'x': 0.5, 'y': 0.8}, {'id': 'far-end', 'x': 0.5, 'y': 1.0}]}
        for distance, off in ((1, 0.6), (15, 1.5)):
            boz = actor('Boz', relation='behind', target='Raeder', distance=distance)
            boz['placement']['aside'] = [9.0, -3.0]
            poses = resolve(panel(actor('Raeder', 'road-end', gaze='[far-end]'), boz), road)
            self.assertAlmostEqual((poses['Boz'].x - poses['Raeder'].x) * 20, off, places=1)

    def test_a_run_on_one_scene_remembers_the_ones_before(self):
        refs = {'Wood-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [20, 40], 'objects': [], 'zones': [
            {'id': 'road-end', 'x': 0.5, 'y': 0.8}, {'id': 'far-end', 'x': 0.5, 'y': 1.0}]}}}

        def scene(sid, *names):
            return {'scene_id': sid, 'panels': [panel(actor('Raeder', 'road-end', gaze='[far-end]'), *(
                actor(n, relation='behind', target='Raeder', distance=5) for n in names), ref='Wood-View-Primary')]}

        def harry(story, run):
            annotate(run(story), refs.get, story=story)
            return story[1]['panels'][0]['state']['actors'][1]['pos']['x']
        both = harry([scene(1, 'Boz', 'Harry'), scene(2, 'Harry')], lambda story: story)
        self.assertEqual(harry([scene(1, 'Boz', 'Harry'), scene(2, 'Harry')], lambda story: story[1:]), both)
        self.assertNotEqual(harry([scene(1, 'Boz'), scene(2, 'Harry')], lambda story: story[1:]), both)  # alone: the other side

    def test_who_was_on_the_left_stays_on_the_left(self):
        """S1P1, S1P3: Harry, left of Boz on the woods' path, was right of him by the house, told from Boz, not from Raeder."""
        def road(name, turned=False):
            ends = [{'id': 'road-end', 'x': 0.5, 'y': 0.9}, {'id': 'far-end', 'x': 0.5, 'y': 1.0}, {'id': 'side-house', 'x': 0.0, 'y': 0.9}]
            if turned:  # the next place's road runs across it
                ends = [{'id': 'road-end', 'x': 0.8, 'y': 0.5}, {'id': 'far-end', 'x': 1.0, 'y': 0.5}, {'id': 'side-house', 'x': 0.8, 'y': 0.0}]
            return {f'{name}-View-Primary': {'type': 'Outdoor', 'anchor_points': {'room_m': [40, 40], 'objects': [], 'zones': ends}}}
        refs = {**road('Wood'), **road('Lane', turned=True)}

        def of(place, *others):
            return panel(actor('Raeder', 'road-end', gaze='[far-end]'), *others, ref=f'{place}-View-Primary')

        def follower(name, distance, relation='behind', target='Raeder'):
            return actor(name, relation=relation, target=target, distance=distance, gaze='[far-end]')
        both = of('Wood', follower('Boz', 15), follower('Harry', 13))
        told_otherwise = of('Wood', follower('Harry', 13), follower('Boz', 2, target='Harry'))
        alone = of('Wood', follower('Harry', 13))
        led = of('Wood', follower('Boz', 15), follower('Harry', 2, 'in-front-of', 'Boz'))
        round_the_corner, looking_back = (of('Lane', follower('Harry', 13), follower('Boz', 15)) for _ in range(2))
        glance = of('Wood', follower('Boz', 15), follower('Harry', 13))  # he looks aside, running on
        for p in (glance, looking_back):
            p['state']['actors'][0] |= {'gaze_target': '[side-house]', 'chest_direction': 'toward [far-end]'}
        panels = [both, told_otherwise, alone, led, glance, looking_back, round_the_corner]
        keep_sides([{'scene_id': 1, 'panels': panels}], refs.get)

        def side(p, name, axis):  # metres off Raeder's line, by the road's right
            poses = resolve(p, refs[p['location_references'][0]]['anchor_points'])
            return round((getattr(poses[name], axis) - getattr(poses['Raeder'], axis)) * 40, 1) * (1 if axis == 'x' else -1)
        harry, boz = side(both, 'Harry', 'x'), side(both, 'Boz', 'x')
        self.assertEqual(sorted((harry, boz)), [-0.5, 0.5])
        for p, axis in ((told_otherwise, 'x'), (led, 'x'), (looking_back, 'y'), (round_the_corner, 'y')):
            self.assertEqual((side(p, 'Harry', axis), side(p, 'Boz', axis)), (harry, boz))
        self.assertEqual(side(alone, 'Harry', 'x'), harry)

    def test_a_kiss_is_not_split_across_the_stairs(self):
        """Pass 1B: the Groom at the landing, the Bride 0.15 m in front of him. Settling pushed him off the 'door'
        staircase on his own, 2.1 m from her."""
        poses = resolve(panel(actor('Bride', relation='in-front-of', target='Groom', distance=0.15),
                              actor('Groom', 'portico-landing', gaze='Bride'), ref='Portico-View-Primary'), PORTICO)
        self.assertLess(math.dist(metres(poses['Bride'], PORTICO['room_m']), metres(poses['Groom'], PORTICO['room_m'])),
                        0.6)

    def test_in_front_of_someone_follows_their_gaze(self):
        """The Groom at a zone, looking toward the stairs: in front of him is the stairs side, not the doors he
        came through (his facing before the gaze pointed at the zone point under his feet)."""
        poses = resolve(panel(actor('Groom', 'entrance-threshold', gaze='[grand-staircase]'),
                              actor('Bride', relation='in-front-of', target='Groom', distance=0.6)), HALL)
        self.assertGreater(poses['Bride'].y, poses['Groom'].y)

    def test_seated_beside_someone_on_a_bed_sits_on_it(self):
        """Learning S1P1: Mother 'right-of' Martin on the bed was pushed off its foot by settling, 1.2 m away."""
        bedroom = {'room_m': [3.8, 3.4], 'objects': [
            {'id': 'martin-bed', 'label': "Single child's bed", 'x': 0.23, 'y': 0.794, 'width_x': 0.461,
             'depth_y': 0.265, 'height_m': 0.85, 'facing_degrees_y': 90}]}
        poses = resolve(panel(actor('Martin', 'martin-bed', 'on', posture='seated'),
                              actor('Mother', relation='right-of', target='Martin', distance=0.5, posture='seated'),
                              ref='Bedroom-View-From-Entrance'), bedroom)
        mother = metres(poses['Mother'], bedroom['room_m'])
        self.assertEqual(poses['Mother'].anchor, 'martin-bed')
        self.assertLess(mother[0], 0.461 * 3.8)  # on the mattress, short of its foot
        self.assertLess(math.dist(mother, metres(poses['Martin'], bedroom['room_m'])), 0.8)

    def test_seated_beside_someone_in_an_armchair_takes_no_share_of_it(self):
        room = {'room_m': [5, 5], 'objects': [{'id': 'armchair', 'label': 'Armchair', 'x': 0.5, 'y': 0.5,
                                               'width_x': 0.16, 'depth_y': 0.16, 'facing_degrees_y': 0}]}
        poses = resolve(panel(actor('Host', 'armchair', 'on', posture='seated'),
                              actor('Guest', relation='right-of', target='Host', distance=0.5, posture='seated'),
                              ref='Den-View-From-Entrance'), room)
        self.assertIsNone(poses['Guest'].anchor)

    def test_someone_in_front_of_a_raised_person_shares_their_floor(self):
        poses = resolve(panel(actor('Groom', 'portico-landing', 'on'),
                              actor('Bride', relation='in-front-of', target='Groom', distance=0.2)), PORTICO)
        self.assertEqual(poses['Bride'].floor_m, poses['Groom'].floor_m)
