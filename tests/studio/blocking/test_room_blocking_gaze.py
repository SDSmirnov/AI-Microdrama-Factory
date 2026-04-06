"""Room blocking gaze behavior."""
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.mannequins import gaze_target
from tests.support import PORTICO, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


class GazeTests(unittest.TestCase):
    def test_the_eyeline_names_the_declared_target_not_the_person_in_between(self):
        poses = resolve(panel(actor('Crowd', 'paved-forecourt'),
                              actor('Groom', 'forecourt-center-approach', gaze='Crowd'),
                              actor('Bride', relation='behind', target='Groom', distance=1.0, gaze='the Crowd')),
                        PORTICO)
        self.assertEqual(gaze_target('Bride', poses, PORTICO['room_m']), 'Crowd')

    def test_a_landmark_gaze_names_nobody(self):
        poses = resolve(panel(actor('Groom', 'entrance-threshold', gaze='[grand-staircase]'),
                              actor('Bride', 'hall-centre')), HALL)
        self.assertIsNone(gaze_target('Groom', poses, HALL['room_m']))


    def test_a_gaze_at_no_person_names_nobody_in_line(self):
        """The Reporter speaks into the TV lens; the Crowd stands on her bearing but is not who she looks at."""
        poses = resolve(panel(actor('Reporter', 'forecourt-center-approach', gaze='the CN NEWS lens'),
                              actor('Crowd', 'paved-forecourt')), PORTICO)
        self.assertIsNone(gaze_target('Reporter', poses, PORTICO['room_m']))


    def test_a_glance_aside_turns_the_head_and_whoever_is_behind_stays_behind_the_body(self):
        """Prize-v2 S1P2: Raeder, running, looked at a house beside the path; his pursuers stood 16 m off it, in the wood."""
        runner = {**actor('Groom', 'hall-centre', gaze='[side-lamp]'), 'chest_direction': 'toward [entrance-threshold]'}
        hall = {**HALL, 'objects': [*HALL['objects'], {'id': 'side-lamp', 'x': 0.95, 'y': 0.367}]}
        poses = resolve(panel(runner, actor('Bride', relation='behind', target='Groom', distance=4.0)), hall)
        self.assertAlmostEqual(poses['Groom'].facing_deg, 90, delta=1)
        self.assertAlmostEqual(poses['Groom'].body_deg % 360, 0, delta=1)
        self.assertAlmostEqual(abs(poses['Bride'].x - 0.5) * hall['room_m'][0], 0.5, places=2)  # a step off his line
        self.assertGreater(poses['Bride'].y, 0.6)
        for still in ({**runner, 'gaze_target': '[entrance-threshold]'}, {**runner, 'pose': 'lying on his back'}):
            pose = resolve(panel(still), hall)['Groom']
            self.assertEqual(pose.axis_deg, pose.facing_deg)
        over = resolve(panel({**runner, 'chest_direction': 'toward [entrance-threshold]', 'gaze_target': '[grand-staircase]'}), hall)
        self.assertAlmostEqual(abs((over['Groom'].body_deg - over['Groom'].facing_deg + 180) % 360 - 180), 100, delta=1)

    def test_whoever_follows_someone_along_a_path_is_on_it(self):
        """Prize-v2 S1P3: Raeder ran at a pole beside the path, and Boz, 15 m behind him, was 4 m off it."""
        path = {'id': 'footpath', 'x': 0.5, 'y': 0.5, 'width_x': 0.1, 'depth_y': 1.0, 'height_m': 0.05}
        wood = {'room_m': [20, 50], 'objects': [path, {'id': 'far-pole', 'x': 0.8, 'y': 0.96}],
                'zones': [{'id': 'by-house', 'x': 0.5, 'y': 0.76}]}
        runner = actor('Raeder', 'by-house', gaze='[far-pole]')
        for relation, y in (('behind', 23), ('in-front-of', 49.75)):
            x, got = resolve(panel(runner, actor('Boz', relation=relation, target='Raeder', distance=15.0)), wood)['Boz'].metres((20, 50))
            self.assertAlmostEqual(x, 10, delta=0.55)
            self.assertAlmostEqual(got, y, delta=0.5)

    def test_so_many_metres_away_from_someone_is_a_distance_not_a_turned_back(self):
        """Prize-v2 S4P1-P6: 'behind Raeder, 20m away from Jim-Raeder' turned the gunmen's backs on the man they chase."""
        def facing(position: str) -> float:
            groom = {**actor('Groom', 'hall-centre', gaze='Bride'), 'position': position}
            return resolve(panel(groom, actor('Bride', 'entrance-threshold')), HALL)['Groom'].facing_deg % 360

        for said in ('4m away from Bride', '4 m away from Bride', 'ten metres away from Bride'):
            self.assertAlmostEqual(facing(f'on [hall-centre], {said}'), 0, delta=1, msg=said)
        for said in ('away from Bride', 'steps away from Bride', 'turned from Bride'):
            self.assertAlmostEqual(facing(f'on [hall-centre], {said}'), 180, delta=1, msg=said)

    def test_a_reflection_is_looked_at_in_the_mirror(self):
        """WWIMF fresh run S2 P7-9: 'The-Man's reflection in [full-length-mirror]' turned Evelin's back to the mirror."""
        loft = {'room_m': [6, 8], 'objects': [{'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.0,
                                               'y': 0.3125, 'width_x': 0.01, 'depth_y': 0.1, 'facing_degrees_y': 90}],
                'zones': [{'id': 'mirror-zone', 'x': 0.133, 'y': 0.3125}, {'id': 'behind-zone', 'x': 0.2, 'y': 0.3125}]}
        for gaze in ("The-Man's reflection in [full-length-mirror]", 'the eyes of The-Man in the mirror'):
            poses = resolve(panel(actor('Evelin', 'mirror-zone', gaze=gaze), actor('The-Man', 'behind-zone')), loft)
            self.assertAlmostEqual(poses['Evelin'].facing_deg % 360, 270, delta=10)
        poses = resolve(panel(actor('Evelin', 'mirror-zone', gaze='The-Man'), actor('The-Man', 'behind-zone')), loft)
        self.assertAlmostEqual(poses['Evelin'].facing_deg % 360, 90, delta=10)
