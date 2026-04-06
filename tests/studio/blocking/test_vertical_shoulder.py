"""An over-the-shoulder shot in a 9:16 strip: the shoulder is really in the frame, or the shot is a single that still
sees the face (Sevens.07 S5P6: a CU 13° wide with its partner's shoulder 24° off the axis)."""
import dataclasses
import math
import unittest

from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.blocking import Camera, eyeline
from lib.studio.geometry.blocking.camera_rig import _back_to, _faces, panel_camera
from lib.studio.geometry.blocking.in_frame import _EDGE_MIN_AREA, _edge_of_frame, _edge_share
from lib.studio.geometry.blocking.panel_checks import camera_notes
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions.positions import Pose
from tests.support import CAFE_ANCHORS as ANCHORS, CAFE_REFS as REFS, blocking_actor as actor, blocking_panel as panel

ROOM_M = tuple(ANCHORS['room_m'])


def pair(gap):
    """Ann and Max face to face across the entrance view, `gap` metres apart."""
    w, x = ROOM_M[0], 0.5
    return {'Ann': Pose(x - gap / 2 / w, 0.5, 90, 'standing', None, 'placement'),
            'Max': Pose(x + gap / 2 / w, 0.5, 270, 'standing', None, 'placement')}


def over(gap):
    """Max nearer the entrance lens, facing Ann, `gap` metres deeper."""
    return {'Ann': Pose(0.5, 0.5 + gap / 2 / ROOM_M[1], 0, 'standing', None, 'placement'),
            'Max': Pose(0.5, 0.5 - gap / 2 / ROOM_M[1], 180, 'standing', None, 'placement')}


def talk(scale, subject='Ann', **kw):
    drama = {'focus_priority': {'primary_target': subject}, 'composition_style': 'Over-the-shoulder', **kw}
    return panel(actor('Ann', '', gaze_target='Max'), actor('Max', '', gaze_target='Ann'), scale=scale,
                 drama_requirements=drama)


class VerticalShoulderTests(unittest.TestCase):
    def test_a_named_partner_covers_a_real_share_of_the_strip(self):
        for scale in ('MCU', 'CU'):
            for gap in (0.8, 1.2, 1.8, 2.1):  # a CU over the last two needs the lens stepped back (_OTS_STEPS)
                poses = over(gap)
                camera, _, _, ots = panel_camera(talk(scale), 'View-From-Entrance', poses, ROOM_M, 3.0, (9, 16), ANCHORS)
                with self.subTest(scale=scale, gap=gap):
                    self.assertEqual(ots, 'Max')
                    self.assertTrue(_faces(camera, poses, ['Ann'], ROOM_M))
                    self.assertGreaterEqual(_edge_share(camera, poses['Max'], ROOM_M)[0], _EDGE_MIN_AREA)

    def test_a_sliver_is_out_of_frame(self):
        poses = pair(1.2)
        (ax, ay), (mx, my) = (poses[n].metres(ROOM_M) for n in ('Ann', 'Max'))
        shares = []
        for deg in range(0, 60, 2):  # the lens pans off Max
            a = math.atan2(mx - ax, 2.5) + math.radians(deg)
            camera = Camera((ax, ay - 2.5, 1.5), (ax + math.sin(a), ay - 2.5 + math.cos(a), 1.5), 25.0, 43.0)
            share, _ = _edge_share(camera, poses['Max'], ROOM_M)
            shares.append(share)
            if 0 < share < _EDGE_MIN_AREA:
                self.assertFalse(_edge_of_frame(camera, poses['Max'], ROOM_M), deg)
        self.assertTrue(any(0 < s < _EDGE_MIN_AREA for s in shares))
        self.assertEqual(shares[-1], 0)


class TieTests(unittest.TestCase):
    def test_two_who_look_at_each_other_down_the_lens_look_opposite_ways(self):
        """Billionaire S3P7: the lens on the speakers' own line sent both eyelines to one side."""
        ann, max_, line = (0.0, 0.0, 1.6), (2.0, 0.0, 1.6), (0.0, -1.0)
        on_ann = eyeline(Camera((3.0, 0.0, 1.6), ann, 30.0, 50.0), ann, max_, 0, 'Max', line)
        on_max = eyeline(Camera((-1.0, 0.0, 1.6), max_, 30.0, 50.0), max_, ann, 0, 'Ann', line)
        side = lambda text: 'right' if 'right' in text else 'left' if 'left' in text else text
        self.assertEqual({side(on_ann), side(on_max)}, {'left', 'right'})


class TwoShotTests(unittest.TestCase):
    def test_the_one_it_is_about_does_not_show_their_back(self):
        """Sevens.07 S2P11: the two-shot looked over the speaker's back."""
        p = panel(actor('Ann', 'standing at the [long-sofa]', gaze_target='Max'),
                  actor('Max', 'standing in front of Ann', gaze_target='Ann'), scale='MS',
                  drama_requirements={'focus_priority': {'primary_target': 'Ann'}})
        for view in ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall'):
            b = panel_blocking({**p, 'location_references': [f'Cafe-{view}']}, None, REFS.get, '9:16')
            if b and not b.ots and {'Ann', 'Max'} <= b.framed:
                self.assertFalse(_back_to(b.camera, b.poses['Ann'], b.room_m), view)


class CameraNoteTests(unittest.TestCase):
    def _blocking(self, **kw):
        p = {**panel(actor('Ann', 'standing at the [long-sofa]'), scale='MCU',
                     drama_requirements={'focus_priority': {'primary_target': 'Ann'}, **kw}), 'panel_index': 1}
        return p, panel_blocking(p, None, REFS.get, '9:16')

    def test_a_high_angle_under_its_subject_is_noted(self):
        p, b = self._blocking(camera_angle='High-angle')
        self.assertEqual(camera_notes(p, b), [])
        x, y, z = b.camera.position
        low = dataclasses.replace(b, camera=dataclasses.replace(b.camera, position=(x, y, 0.4)))
        self.assertIn('below', camera_notes(p, low)[0])

    def test_a_dot_and_a_repeated_camera_are_noted(self):
        p, b = self._blocking()
        wide = dataclasses.replace(b, camera=dataclasses.replace(b.camera, hfov=150.0, vfov=170.0))
        self.assertIn('of the frame high', camera_notes(p, wide)[0])
        self.assertEqual(camera_notes({**p, 'panel_index': 2}, b, (p, b)), ["repeats panel 1's camera"])

    def test_annotate_reports_them(self):
        p, _ = self._blocking()
        scene = {'scene_id': 1, 'panels': [p, {**p, 'panel_index': 2, 'state': {**p['state']}}]}
        self.assertEqual(annotate([scene], REFS.get)['notes'], [(1, 2, "repeats panel 1's camera")])


class RaisedHighAngleTests(unittest.TestCase):
    def test_a_high_angle_stands_over_people_up_on_a_wire(self):
        """Sevens.07 S3P4: a 'High-angle' WS under fighters 14 m up."""
        anchors = {**ANCHORS, 'room_height_m': 18.0}
        up = {n: dataclasses.replace(q, floor_m=12.0) for n, q in pair(1.2).items()}
        p = talk('WS', camera_angle='High-angle')
        p['drama_requirements']['composition_style'] = 'Centered'
        camera, *_ = panel_camera(p, 'View-From-Entrance', up, ROOM_M, 18.0, (9, 16), anchors)
        self.assertGreater(camera.position[2], up['Ann'].head_z)
        self.assertLess(camera.position[2], 18.0)
