"""Positions gaze behavior."""
import math
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.people_lines import world_disposition


# The run's loft living room, cut down: the mirror on the left wall, the door in the entrance wall.
LOFT = {'room_m': [7, 9], 'room_height_m': 3, 'objects': [
    {'id': 'exit-doorway', 'label': 'Exit Doorway', 'x': 0.5, 'y': 0.0, 'width_x': 0.157, 'depth_y': 0.05,
     'height_m': 2.1, 'facing_degrees_y': 180},
    {'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.01, 'y': 0.444, 'width_x': 0.02,
     'depth_y': 0.111, 'height_m': 1.9, 'facing_degrees_y': 90},
    {'id': 'floor-carpet', 'label': 'Floor Carpet', 'x': 0.536, 'y': 0.5, 'width_x': 0.5, 'depth_y': 0.556,
     'height_m': 0.01}],
    'zones': [{'id': 'carpet-center', 'x': 0.536, 'y': 0.5}, {'id': 'mirror-front', 'x': 0.107, 'y': 0.444},
              {'id': 'doorway-threshold', 'x': 0.5, 'y': 0.03}, {'id': 'window-side', 'x': 0.55, 'y': 0.3}]}


VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall')


REFS = {f'Loft-{v}': {'type': 'Room', **({'anchor_points': LOFT} if v == 'View-From-Entrance' else {})}
        for v in VIEWS}


def actor(name, anchor, gaze='', in_frame=True, relation='at', distance=0, position='', pose=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'position': position or f'at [{anchor}]', 'pose': pose,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': distance,
                          'posture': 'standing'}}


def panel(*actors, view='View-From-Entrance', scale='MS', focus=None, props=()):
    return {'panel_index': 1, 'scale': scale, 'location_references': [f'Loft-{view}'],
            'drama_requirements': {'focus_priority': focus or {}},
            'state': {'actors': list(actors), 'props': list(props)}}


def facing(pose):
    rad = math.radians(pose.facing_deg)
    return math.sin(rad), -math.cos(rad)


class GazeTests(unittest.TestCase):
    def test_a_gaze_at_oneself_looks_into_the_mirror(self):
        """S2P7-P9: Pass 1A wrote gaze_target 'Evelin' for Evelin; she turned to the Groom, the sketch drew her
        back, and the judge failed S2P8 for a profile 'flipped relative to the mirror'."""
        p = panel(actor('Evelin', 'mirror-front', gaze='Evelin'), actor('Groom', 'carpet-center', gaze='Evelin'))
        poses = resolve(p, LOFT)
        self.assertLess(facing(poses['Evelin'])[0], -0.9)  # toward the left wall, 0.43 m off
        self.assertEqual(poses['Evelin'].looks_at, '')
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('Evelin standing at [mirror-front], facing [full-length-mirror]', world_disposition(b, p['state']['actors']))

    def test_a_back_turned_in_the_pose_beats_a_gaze_at_that_person(self):
        """S2P5: 'standing frozen with back turned to Evelin' and gaze_target 'Evelin' faced her."""
        p = panel(actor('Groom', 'doorway-threshold', gaze='Evelin', pose='standing frozen with back turned to Evelin'),
                  actor('Evelin', 'carpet-center', gaze='Groom'))
        poses = resolve(p, LOFT)
        to_evelin = (poses['Evelin'].x - poses['Groom'].x) * 7, (poses['Evelin'].y - poses['Groom'].y) * 9
        self.assertLess(sum(a * b for a, b in zip(facing(poses['Groom']), to_evelin)), 0)
        self.assertEqual(poses['Groom'].looks_at, '')

    def test_someone_who_left_the_room_is_not_placed_in_it(self):
        gone = actor('Bride', 'exit-doorway', in_frame=False, relation='behind', distance=3.0,
                     position='in the outer hallway beyond [exit-doorway], outside Loft')
        self.assertNotIn('Bride', resolve(panel(gone, actor('Evelin', 'carpet-center')), LOFT))
        self.assertIn('Bride', resolve(panel({**gone, 'in_frame': True}, actor('Evelin', 'carpet-center')), LOFT))

    def test_someone_departed_is_not_placed_even_in_frame(self):
        """Sevens S1P8: 'cab departed, not in scene' kept its anchor and in_frame, and was drawn at the curb table."""
        for position in ('cab departed, not in scene', 'gone', 'has left the room'):
            gone = actor('Bride', 'exit-doorway', position=position)
            self.assertNotIn('Bride', resolve(panel(gone, actor('Evelin', 'carpet-center')), LOFT), position)
        for position in ('at [exit-doorway], not in the scene light', 'at [exit-doorway], left hand on the frame'):
            stays = actor('Bride', 'exit-doorway', position=position)
            self.assertIn('Bride', resolve(panel(stays, actor('Evelin', 'carpet-center')), LOFT), position)

    def test_the_disposition_names_whom_they_look_at_not_who_stands_in_line(self):
        """S2P5: 'Evelin … facing Bride' while her gaze was the Groom."""
        p = panel(actor('Evelin', 'carpet-center', gaze='Groom'), actor('Groom', 'doorway-threshold'),
                  actor('Bride', 'window-side'))
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('Evelin standing at [carpet-center], facing Groom', world_disposition(b, p['state']['actors']))

    def test_the_disposition_measures_distance_with_height(self):
        """A walker on a wire 14 m up was '0.5 m from' the man on the sand under her."""
        platform = {'id': 'high-platform', 'label': 'High Platform', 'x': 0.5, 'y': 0.5, 'width_x': 0.2, 'depth_y': 0.2,
                    'height_m': 14, 'facing_degrees_y': 0}
        arena = {**LOFT, 'room_height_m': 18, 'objects': [*LOFT['objects'], platform]}
        p = panel(actor('Janet', 'high-platform', relation='on'), actor('Guard', 'carpet-center'))
        b = panel_blocking(p, None, {**REFS, 'Loft-View-From-Entrance': {'type': 'Room', 'anchor_points': arena}}.get)
        self.assertEqual((b.poses['Janet'].floor_m, b.poses['Guard'].floor_m), (14, 0))
        self.assertIn('14.0 m from Guard', world_disposition(b, p['state']['actors']))

    def test_sprawled_on_a_sofa_with_crossed_legs_sits(self):
        """S2P2: 'sprawled indolently on [leather-sofa] with one leg crossed' laid the Groom inside the sofa."""
        sofa = {**LOFT, 'objects': [*LOFT['objects'], {'id': 'leather-sofa', 'label': 'Leather Sofa', 'x': 0.929,
                                                       'y': 0.5, 'width_x': 0.143, 'depth_y': 0.289, 'height_m': 0.8,
                                                       'facing_degrees_y': 270}]}
        groom = actor('Groom', 'leather-sofa', relation='on',
                      pose='sprawled indolently on [leather-sofa] with one leg crossed over the other')
        groom['placement']['posture'] = 'seated'
        self.assertEqual(resolve(panel(groom), sofa)['Groom'].posture, 'seated')
        groom['pose'] = 'sprawled flat on the floor'
        self.assertEqual(resolve(panel(groom), sofa)['Groom'].posture, 'lying')
