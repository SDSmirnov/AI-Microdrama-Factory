"""Room blocking shot framing behavior."""
import math
import unittest
from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.place_lines import prop_lines
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The palazzo enfilade, cut down: the pair at the first hall's centre, the vault arch ahead of them.
SUITES = {'room_m': [6, 20], 'room_height_m': 4, 'objects': [
    {'id': 'vault-archway', 'label': 'Archway', 'x': 0.5, 'y': 1.0, 'width_x': 0.3, 'depth_y': 0.02, 'height_m': 3,
     'facing_degrees_y': 180}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.03}, {'id': 'hall-left', 'x': 0.45, 'y': 0.1},
              {'id': 'hall-right', 'x': 0.6, 'y': 0.1}, {'id': 'near-spot', 'x': 0.5, 'y': 0.1},
              {'id': 'far-spot', 'x': 0.5, 'y': 0.185}, {'id': 'doorstep', 'x': 0.62, 'y': 0.09},
              {'id': 'by-arch', 'x': 0.5, 'y': 0.97}, {'id': 'wine-row', 'x': 0.5, 'y': 0.9}]}


SUITES_REFS = {f'Suites-{v}': {'type': 'Room', **({'anchor_points': SUITES} if v == 'View-From-Entrance' else {})}
               for v in ROOM_VIEWS}


MONTRESOR = actor('Montresor', 'hall-left', gaze='[vault-archway]')


FORTUNATO = actor('Fortunato', 'hall-right', gaze='[vault-archway]')


def wide(camera_position, *actors):
    p = panel(*actors, ref='Suites-View-From-Entrance', scale='WS', camera_position=camera_position,
              drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Montresor'}})
    p['state']['must_show'] = [a['name'] for a in actors]
    return p


class PairFromBehindTests(unittest.TestCase):
    def test_a_pair_from_behind_is_no_point_of_view(self):
        """S2P1: 'Montresor and Fortunato from behind … toward vault-archway' put the lens 0.7 m behind Montresor's
        head; Fortunato beside him was out of frame."""
        b = panel_blocking(wide('at entrance-threshold, Montresor and Fortunato from behind facing toward '
                                'vault-archway', MONTRESOR, FORTUNATO), None, SUITES_REFS.get, '16:9')
        self.assertEqual(b.framed, {'Montresor', 'Fortunato'})
        self.assertEqual(b.pov, '')

    def test_one_person_from_behind_keeps_the_point_of_view(self):
        b = panel_blocking(wide('Montresor from behind toward vault-archway', MONTRESOR), None, SUITES_REFS.get, '16:9')
        self.assertIn('Montresor →', b.pov)


class NamedShoulderTests(unittest.TestCase):
    def test_over_a_shoulder_at_an_anchor_keeps_the_shoulder(self):
        """S1P9: 'at cobblestone-roadway, over Fortunato's shoulder onto Montresor' put the lens at the roadway;
        Fortunato was dropped from the shot."""
        p = panel(actor('Montresor', 'far-spot', gaze='Fortunato'), actor('Fortunato', 'near-spot', gaze='Montresor'),
                  ref='Suites-View-From-Entrance', scale='CU',
                  camera_position="at doorstep, over Fortunato's shoulder onto Montresor",
                  drama_requirements={'shot_scale': 'CU', 'composition_style': 'Over-the-shoulder', 'focus_priority': {
                      'primary_target': 'Montresor', 'secondary_target': 'Fortunato'}})
        p['state']['must_show'] = ['Fortunato']
        b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
        self.assertEqual((b.ots, b.framed), ('Fortunato', {'Montresor', 'Fortunato'}))


def angled(scale, angle, camera_position=''):
    return panel(actor('Montresor', 'far-spot'), ref='Suites-View-From-Entrance', scale=scale,
                 camera_position=camera_position, drama_requirements={
                     'shot_scale': scale, 'camera_angle': angle, 'focus_priority': {'primary_target': 'Montresor'}})


class CameraAngleTests(unittest.TestCase):
    def test_a_close_shot_takes_its_angle(self):
        """S1P7 High-angle CU, S1P11 Low-angle CU: camera_z == camera_look_z."""
        cams = {a: panel_blocking(angled('CU', a), None, SUITES_REFS.get, '16:9').camera
                for a in ('Low-angle', 'Eye-level', 'High-angle')}
        self.assertLess(cams['Low-angle'].position[2], cams['Low-angle'].target[2] - 0.3)
        self.assertAlmostEqual(cams['Eye-level'].position[2], cams['Eye-level'].target[2])
        self.assertGreater(cams['High-angle'].position[2], cams['High-angle'].target[2] + 0.3)

    def test_an_angled_face_still_shows_its_features(self):
        """Sevens.07 S2P6, S3P2: a high ECU showed the crown, a low one the chest over the chin."""
        for at in ('', 'at doorstep'):
            for angle in ('Low-angle', 'High-angle'):
                cam = panel_blocking(angled('ECU', angle, at), None, SUITES_REFS.get, '9:16').camera
                rise = abs(cam.position[2] - cam.target[2])
                self.assertGreater(rise, 0.1, (at, angle))
                self.assertLessEqual(math.degrees(math.atan2(rise, math.dist(cam.position[:2], cam.target[:2]))), 36, (at, angle))

    def test_a_named_camera_takes_its_angle(self):
        low = panel_blocking(angled('WS', 'Low-angle', 'at doorstep'), None, SUITES_REFS.get, '16:9').camera
        self.assertLess(low.position[2], 1.0)


class WallWideShotTests(unittest.TestCase):
    def test_a_wide_shot_named_at_a_wall_backs_off_behind_it(self):
        """S7P1: WS 'near far-masonry-wall' with Montresor 0.5 m ahead: the wall stopped the camera, the head was
        at the frame's top edge, the legs off it."""
        p = panel(actor('Montresor', 'by-arch'), ref='Suites-View-To-Entrance', scale='WS',
                  camera_position='near vault-archway, Montresor from the front',
                  drama_requirements={'shot_scale': 'WS', 'focus_priority': {'primary_target': 'Montresor'}})
        b = panel_blocking(p, None, SUITES_REFS.get, '16:9')
        pose = b.poses['Montresor']
        x, y = pose.metres(b.room_m)
        for z in (pose.head_z + 0.1, 0.5):  # head to knees: a wide shot aims at the chest
            self.assertTrue(0 <= project(b.camera, (x, y, z))[1] <= 1, z)
        self.assertGreater(b.cut_back, 0)


class DistantPropTests(unittest.TestCase):
    def shot(self, scale):
        p = angled(scale, 'Eye-level')
        p['state']['props'] = [{'name': 'Medoc-Bottle', 'position': 'resting upright on [wine-row]'}]
        p['references'] = ['Montresor', 'Medoc-Bottle']
        return p

    def test_a_close_shot_drops_a_prop_resting_far_off(self):
        """S4P7/P8: CU on Montresor 13–19 m past the bottles; the bottle ref went to the image model."""
        p = self.shot('CU')
        annotate([{'scene_id': 1, 'panels': [p]}], SUITES_REFS.get, '16:9')
        self.assertNotIn('Medoc-Bottle', p['references'])
        self.assertEqual(prop_lines(panel_blocking(p, None, SUITES_REFS.get, '16:9')), [])

    def test_a_wide_shot_keeps_it(self):
        p = self.shot('WS')
        annotate([{'scene_id': 1, 'panels': [p]}], SUITES_REFS.get, '16:9')
        self.assertIn('Medoc-Bottle', p['references'])
