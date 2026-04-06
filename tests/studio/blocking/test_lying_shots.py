"""Shekley S3: a man lying on his back in a corner bed. The CUs looked past his crown, the MSs up his legs."""
import json
import math
import unittest

from lib.core.prompts import MANNEQUIN_LEGEND, POSTURE_CLASSES
from lib.core.schemas import PASS1B_SCHEMA
from lib.studio.geometry.blocking.lens_clearance import _BODY_TOP
from lib.studio.geometry.blocking.mannequins import _HANDS_Z_M, _mannequin, _model_yaw
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.positions import positions
from lib.studio.geometry.render3d.bodies import _crawling, _skeleton

ANCHORS = {'room_m': [5, 7], 'objects': [
    {'id': 'bed', 'label': 'Bed', 'x': 0.1, 'y': 0.857, 'z': 0.09, 'height_m': 0.6, 'width_x': 0.2, 'depth_y': 0.286,
     'facing_degrees_y': 0, 'category': 'bed'},
    {'id': 'door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.18, 'depth_y': 0.0},
]}
VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall', 'View-By-Far-Wall')
REFS = {f'Hotel-{s}': {'name': f'Hotel-{s}', 'type': 'Room', **({'anchor_points': ANCHORS} if s == VIEWS[0] else {})}
        for s in VIEWS}


def shot(scale):
    p = {'panel_index': 1, 'scale': scale, 'location_references': ['Hotel-View-By-Far-Wall'],
         'state': {'actors': [{'name': 'Stenton', 'visual_ref': 'Stenton', 'in_frame': True,
                               'position': 'lying on his back on the [bed]'}]},
         'drama_requirements': {'focus_priority': {'primary_target': 'Stenton'}}}
    return panel_blocking(p, None, REFS.get, '9:16')


class LyingShotTests(unittest.TestCase):
    def test_close_shots_look_across_the_body_from_above_on_the_rooms_side(self):
        for scale in ('ECU', 'CU', 'MS'):
            b = shot(scale)
            pose, (cx, cy, cz) = b.poses['Stenton'], b.camera.position
            hx, hy = pose.metres(ANCHORS['room_m'])
            rad = math.radians(pose.axis_deg)
            along = ((cx - hx) * math.sin(rad) - (cy - hy) * math.cos(rad)) / math.hypot(cx - hx, cy - hy)
            self.assertLess(abs(along), 0.2, scale)  # neither past the crown nor between the feet
            self.assertGreater(cx, hx, scale)  # the bed's other side is the wall
            self.assertEqual(b.suffix, 'View-From-Right-Wall', scale)
            self.assertAlmostEqual(b.camera.target[2], pose.head_z, 2, scale)  # a lying chest is level with the head
            # from ~45° above, over a nightstand at the bed's head: the face is to the sky
            self.assertGreaterEqual(cz - b.camera.target[2], 0.8 * math.hypot(cx - hx, cy - hy), scale)

    def test_the_block_and_the_mannequin_put_the_face_to_the_sky(self):
        b = shot('CU')
        pose = b.poses['Stenton']
        self.assertIn('face up, seen from above', blocking_block(b))
        self.assertNotIn('back of the head', blocking_block(b))
        yaw, pitch = _mannequin('Stenton', pose, b.poses, b.room_m)['yaw_pitch']
        self.assertEqual(pitch, 90.0)
        self.assertAlmostEqual(yaw, _model_yaw(pose.facing_deg + 180))  # the crown to the pillow, not the feet




GROUND = {'room_m': [30, 50], 'objects': [], 'zones': [{'id': 'leaves', 'x': 0.5, 'y': 0.5}]}
OUTSIDE = {f'Woods-{s}': {'name': f'Woods-{s}', 'type': 'Outdoor', **({'anchor_points': GROUND} if s == 'View-Primary' else {})}
           for s in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def prone(pose, angle='Eye-level', scale='CU'):
    p = {'panel_index': 1, 'scale': scale, 'location_references': ['Woods-View-Primary'],
         'state': {'actors': [{'name': 'Jim', 'visual_ref': 'Jim', 'in_frame': True, 'pose': pose,
                               'placement': {'anchor': 'leaves', 'relation': 'at', 'posture': 'lying'}}]},
         'drama_requirements': {'focus_priority': {'primary_target': 'Jim'}, 'camera_angle': angle}}
    return panel_blocking(p, None, OUTSIDE.get, '16:9')


class ProneShotTests(unittest.TestCase):
    """Prize S2-S5: every close shot of a man hiding on his stomach showed the crown of a man on his back."""

    def test_a_lifted_face_is_filmed_from_the_front_at_its_height(self):
        b = prone('propped on his forearms in the leaves, face lifted toward the sky')
        self.assertFalse(b.poses['Jim'].face_down)
        self.assertIn('face toward the camera', blocking_block(b))
        self.assertAlmostEqual(b.camera.position[2], b.poses['Jim'].head_z, 1)

    def test_a_hidden_face_is_filmed_across_the_body(self):
        b = prone('lying prone, head down among the leaves')
        pose, (cx, cy, _) = b.poses['Jim'], b.camera.position
        hx, hy = pose.metres(b.room_m)
        rad = math.radians(pose.axis_deg)
        self.assertIn('face down, the face not visible', blocking_block(b))
        self.assertLess(abs((cx - hx) * math.sin(rad) - (cy - hy) * math.cos(rad)) / math.hypot(cx - hx, cy - hy), 0.2)
        self.assertEqual(_mannequin('Jim', pose, b.poses, b.room_m)['yaw_pitch'][1], -90.0)

    def test_a_low_angle_keeps_the_lens_over_the_ground(self):
        for scale in ('CU', 'MCU', 'MS'):
            self.assertGreater(prone('lying prone, chin raised', 'Low-angle', scale).camera.position[2], 0, scale)

    def test_a_prone_man_who_looks_at_something_has_a_face(self):
        """Sniper S1P1-P4: he eats, smokes and watches the skyline lying prone; Eagan S4P5 lies on his back."""
        def pose(text, gaze):
            man = {'name': 'Jim', 'pose': text, 'gaze_target': gaze,
                   'placement': {'anchor': 'leaves', 'relation': 'at', 'posture': 'lying'}}
            p = positions.resolve({'state': {'actors': [man]}}, GROUND)['Jim']
            return p.prone, p.face_down
        self.assertEqual(pose('lying prone, a cigarette between his lips', 'the skyline'), (True, False))
        self.assertEqual(pose('lying prone, motionless', None), (True, True))
        self.assertEqual(pose('prone face-down on the flagstones', 'the street'), (True, True))
        self.assertEqual(pose('lying flat on his chest, cheek pressed to the earth', None), (True, False))
        self.assertEqual(pose('lying face down, forearms crossed over his head', None), (True, True))
        self.assertEqual(pose('lying propped on forearms', None), (True, False))
        self.assertEqual(pose('lying on his back, his left hand resting on his stomach', None), (False, False))


class CrawlingTests(unittest.TestCase):
    def test_a_crawling_man_is_on_hands_and_knees_whatever_the_placement_says(self):
        """Prize S7P5-S8P5: drawn kneeling upright, his head at 1 m."""
        for text in ('crawling low on hands and left knee, right leg trailing', 'on all fours in the leaves'):
            man = {'name': 'Jim', 'pose': text, 'placement': {'anchor': 'leaves', 'relation': 'at', 'posture': 'kneeling'}}
            pose = positions.resolve({'state': {'actors': [man]}}, GROUND)['Jim']
            self.assertEqual(pose.posture, 'crawling')
            self.assertLess(pose.head_z, 0.8)

    def test_every_posture_is_known_everywhere_it_is_looked_up(self):
        for posture in positions.POSTURES:
            self.assertIn(posture, positions.HEAD_Z)
            self.assertIn(posture, _HANDS_Z_M)
            self.assertIn(posture, _BODY_TOP)
            self.assertIn(posture, json.dumps(PASS1B_SCHEMA))
            self.assertIn(posture, POSTURE_CLASSES)
            self.assertIn(posture, MANNEQUIN_LEGEND)

    def test_the_drawn_body_and_its_stand_in_run_back_from_the_head_near_the_ground(self):
        torso, joints, _ = _skeleton('crawling', 0.45, 0.7)
        self.assertTrue(all(centre[1] < 0 and centre[2] < 0.7 for _, centre, *_ in torso))
        self.assertLess(max(joints['wrist'][2], joints['knee'][2]), 0.1)
        self.assertLess(max(c[2] + size[2] / 2 for _, c, size, *_ in _crawling(0.7)), 0.8)
