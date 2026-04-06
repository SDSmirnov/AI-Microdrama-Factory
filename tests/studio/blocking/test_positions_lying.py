"""Positions lying behavior."""
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.mannequins import _face_up, _mannequin
from tests.support import placement_actor as actor, placement_panel as panel


PARK = {'room_m': [14, 13], 'objects': [], 'zones': [{'id': 'path', 'x': 0.43, 'y': 0.15}]}


class LyingTests(unittest.TestCase):
    def test_a_couple_lying_face_to_face_lies_side_by_side(self):
        """S4P9: Martin and Eva on a beach blanket, each lying 'facing' the other, were laid head to head, legs apart."""
        poses = resolve(panel(actor('Martin', 'path', gaze='Eva', posture='lying'),
                              actor('Eva', relation='right-of', target='Martin', distance=0.4, gaze='Martin',
                                    posture='lying'), ref='Park-View-Primary'), PARK)
        m, e = poses['Martin'], poses['Eva']
        self.assertEqual((round(m.facing_deg), round(e.facing_deg)), (90, 270))  # the faces turn to each other
        self.assertEqual((m.axis_deg, e.axis_deg), (180, 180))  # the bodies lie parallel, across the line between
        man = _mannequin('Martin', m, poses, PARK['room_m'])
        self.assertAlmostEqual(abs(man['yaw_pitch'][0] - man['body_yaw']) % 360, 90)  # the head turned to her

    def test_a_couple_lying_looking_at_the_sky_lies_side_by_side(self):
        """S4P1-P3: both on their backs gazing at the night sky were still laid head to head, legs apart."""
        poses = resolve(panel(actor('Martin', 'path', gaze='night sky', posture='lying'),
                              actor('Eva', relation='right-of', target='Martin', distance=0.4, gaze='night sky',
                                    posture='lying'), ref='Park-View-Primary'), PARK)
        m, e = poses['Martin'], poses['Eva']
        self.assertEqual(m.axis_deg, e.axis_deg)  # parallel
        self.assertEqual((m.facing_deg, e.facing_deg), (m.axis_deg, e.axis_deg))  # the head along the body

    def test_one_on_the_back_alone_looks_at_the_sky(self):
        def face_up(pose):
            man = {**actor('Raeder', 'path', posture='lying'), 'pose': pose}
            return _face_up(resolve(panel(man, ref='Park-View-Primary'), PARK)['Raeder'])
        self.assertTrue(face_up('lying flat on his back among the shrubs'))
        self.assertTrue(face_up('on his back, arms flung'))
        self.assertFalse(face_up('lying among the shrubs with head lifted'))
        self.assertFalse(face_up('lying on his stomach, a hand on his back'))

    def test_one_lying_alone_keeps_the_body_along_the_facing(self):
        pose = resolve(panel(actor('Eva', 'path', posture='lying'), ref='Park-View-Primary'), PARK)['Eva']
        self.assertIsNone(pose.body_deg)
        self.assertEqual(pose.axis_deg, pose.facing_deg)
