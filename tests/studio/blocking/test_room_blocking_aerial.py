"""Room blocking: aerial shots and over-the-shoulder heights."""
import dataclasses
import unittest

from lib.studio.geometry.blocking.blocking import is_aerial, on_frame, pitch_down, project
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.car_track import Spot
from tests.support import CAFE_ANCHORS as ANCHORS, CAFE_REFS as REFS, blocking_actor as actor, blocking_panel as panel
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.camera_rig import panel_camera
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking


class AerialShotTests(unittest.TestCase):
    """An indoor wide shot from above keeps its world disposition but gets no eye-level blocking block or sketch."""
    SEATED = 'Seated in the [chair on street side of key table]'

    def _blocked(self, **extra):
        from lib.studio.geometry.blocking.blocking_sketch import panel_blocking as render_blocking
        return render_blocking(panel(actor('Janet', self.SEATED), **extra), None, REFS.get)

    def test_shots_from_above_skip_the_blocking(self):
        for extra in ({'drama_requirements': {'camera_angle': "Bird's-eye"}},
                      {'camera_position': 'drone high above the cafe roof'},
                      {'camera_position': "bird's-eye crane over the tables"}):
            with self.subTest(extra):
                self.assertTrue(is_aerial(panel(actor('Janet', self.SEATED), **extra)))
                self.assertIsNone(self._blocked(**extra))

    def test_camera_z_alone_is_no_aerial_shot(self):
        """camera_z is annotate's output: read back, a high-angle outdoor WS turned aerial on the next run."""
        self.assertFalse(is_aerial(panel(actor('Janet', self.SEATED), camera_z=0.85,
                                         location_references=['Square-View-Primary'])))

    def test_eye_level_wide_and_tight_overhead_keep_it(self):
        self.assertIsNotNone(self._blocked(camera_z=0.55, camera_position='near entrance-door'))
        self.assertIsNotNone(self._blocked(scale='MS', drama_requirements={'camera_angle': "Bird's-eye"}))

    def test_a_high_camera_indoors_keeps_it(self):
        """Lincor S1P7: a 'High-angle' WS from the screen of a 2.6 m control room, camera_z 0.8, lost its blocking;
        the panel camera takes the height, scaled under the ceiling."""
        b = self._blocked(camera_z=0.85, drama_requirements={'camera_angle': 'High-angle'})
        self.assertIsNotNone(b)
        self.assertLessEqual(b.camera.position[2], 3.0)

    def test_a_crane_with_a_stated_high_angle_keeps_it(self):
        """Eagan S2P1: a 'High-angle' WS 'crane near entrance-door' lost its sketch; the angle sets the height."""
        high = {'camera_position': 'crane near entrance-door', 'drama_requirements': {'camera_angle': 'High-angle'}}
        self.assertFalse(is_aerial(panel(actor('Janet', self.SEATED), **high)))
        self.assertIsNotNone(self._blocked(**high))
        self.assertTrue(is_aerial(panel(actor('Janet', self.SEATED), camera_position='crane over the tables')))

    def test_annotate_places_people_and_keeps_the_text_camera(self):
        p = panel(actor('Janet', self.SEATED), camera_x=0.5, camera_y=0.1, camera_z=0.9,
                  camera_position='drone over the tables')
        annotate([{'panels': [p]}], REFS.get)
        self.assertIn('pos', p['state']['actors'][0])
        self.assertIn('key-table', p['visual_disposition'])
        self.assertEqual(p['camera_z'], 0.9)
        self.assertNotIn('camera_look_x', p)


class OutdoorAerialTests(unittest.TestCase):
    """The Prize of Peril: the studio helicopter films Raeder in the ravine, the gang on both ridges."""
    WOODS = {'Woods-View-Primary': {'name': 'Woods-View-Primary', 'type': 'Outdoor', 'anchor_points': {
        'room_m': [60, 90], 'zones': [{'id': i, 'x': x, 'y': .5} for i, x in (('west-ridge', .25), ('east-ridge', .75))],
        'objects': []}}}

    def _shot(self, position, angle='High-angle', objects=(), aspect=(16, 9), cars=()):
        view = self.WOODS['Woods-View-Primary']
        refs = {c['name']: {'name': c['name'], 'type': 'Vehicle', 'visual_desc': 'a racing car'} for c in cars} | {
            'Woods-View-Primary': {**view, 'anchor_points': {**view['anchor_points'], 'objects': list(objects)}}}
        p = panel(actor('Jim', 'at [west-ridge]'), actor('Red', 'at [east-ridge]'), camera_position=position,
                  location_references=['Woods-View-Primary'], drama_requirements={'camera_angle': angle})
        p['state']['props'] = list(cars)
        return p, panel_blocking(p, None, refs.get, aspect), refs

    def test_a_helicopter_looks_down_at_a_slant_and_holds_everyone(self):
        for aspect in ((16, 9), (9, 16)):
            with self.subTest(aspect):
                _, b, _ = self._shot('from the helicopter, over the woods', aspect=aspect)
                self.assertAlmostEqual(pitch_down(b.camera), 45, delta=1)
                self.assertTrue(all(on_frame(project(b.camera, (*q.metres(b.room_m), 0))) for q in b.poses.values()))
                self.assertIn('looks 45° down', blocking_block(b))

    def test_a_birds_eye_looks_straight_down_and_sees_no_faces(self):
        _, b, _ = self._shot('high over the woods', "Bird's-eye")
        text = blocking_block(b)
        self.assertGreater(pitch_down(b.camera), 85)
        self.assertIn('looks straight down', text)
        self.assertIn('the crown of the head', text)
        self.assertNotIn('toward the camera', text)

    def test_a_steep_crane_shot_is_not_called_aerial(self):
        _, b, _ = self._shot('high over the woods', "Bird's-eye")
        self.assertNotIn('Aerial shot', blocking_block(dataclasses.replace(b, aerial=False)))
        _, crane, _ = self._shot('crane at [west-ridge]')
        self.assertFalse(crane.aerial)

    def test_a_tall_solid_before_someone_steepens_the_look(self):
        tower = {'id': 'tower', 'placement': 'floor', 'x': .25, 'y': .42, 'width_x': .3, 'depth_y': .05, 'height_m': 12}
        _, b, _ = self._shot('from the helicopter, over the woods', objects=[tower])
        self.assertGreater(pitch_down(b.camera), 50)

    def test_every_moving_car_is_held(self):
        cars = [{'name': 'Maserati', 'position': 'at [west-ridge], driving toward [east-ridge]', 'state': 'moving'},
                {'name': 'Jaguar', 'position': '12 m behind Maserati', 'state': 'moving'}]
        _, b, _ = self._shot('drone shot, following the cars', cars=cars)
        self.assertEqual(len(b.traffic), 2)
        for _, _, box, _ in b.traffic:
            car = Spot.of_box(box, b.room_m)
            self.assertTrue(on_frame(project(b.camera, (car.x, car.y, 0))))

    def test_annotate_writes_the_computed_lens(self):
        p, _, refs = self._shot('from the helicopter, over the woods')
        annotate([{'panels': [p]}], refs.get)
        self.assertGreater(p['camera_z_m'], 10)
        self.assertIn('camera_look_x', p)


class OverShoulderHeightTests(unittest.TestCase):
    """WWIMF S2P3: a deep-focus MS on a seated man over a standing woman's shoulder."""
    ROOM_M = (8.0, 9.5)
    PANEL = {'scale': 'MS', 'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {
        'primary_target': 'Man', 'focus_depth': 'Deep'}},
             'state': {'actors': [{'name': n, 'in_frame': n != 'Bride'} for n in ('Man', 'Bride', 'Evelin')]}}

    def poses(self):
        return {'Man': Pose(0.5, 0.755, 339.2, 'seated', 'sofa', 'placement', looks_at='Bride'),
                'Bride': Pose(0.288, 0.284, 32.2, 'standing', 'side-zone', 'placement', looks_at=''),
                'Evelin': Pose(0.5, 0.389, 180.0, 'standing', 'center-zone', 'placement', looks_at='Man')}

    def shot(self):
        from lib.studio.geometry.blocking.in_frame import _edge_of_frame
        poses = self.poses()
        camera, _, _, ots = panel_camera(self.PANEL, 'View-From-Entrance', poses, self.ROOM_M, 4.0, (9, 16),
                                         {'room_m': list(self.ROOM_M)})
        return camera, ots, _edge_of_frame(camera, poses['Evelin'], self.ROOM_M)

    def test_standing_partner_keeps_her_shoulder_in_frame(self):
        camera, ots, edge = self.shot()
        self.assertEqual(ots, 'Evelin')
        self.assertIsNotNone(edge)
        self.assertGreater(camera.position[2], 1.3)  # her shoulder, not the seated man's eye level

    def test_a_partner_against_the_wall_is_no_over_the_shoulder(self):
        poses = {'Ann': Pose(0.5, 0.05, 180, 'standing', None, 'placement'),
                 'Max': Pose(0.5, 0.5, 0, 'standing', None, 'placement')}
        p = panel(actor('Ann', ''), actor('Max', ''), scale='MCU',
                  drama_requirements={'focus_priority': {'primary_target': 'Max'}})
        self.assertIsNone(panel_camera(p, 'View-From-Entrance', poses, (10, 4), 3.0, (9, 16), ANCHORS)[3])
