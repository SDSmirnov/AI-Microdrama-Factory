"""Room blocking framing behavior."""
import unittest
from lib.studio.geometry.blocking.camera_rig import _faces
from lib.studio.geometry.blocking.lens_clearance import _clear_view, _unblock
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.room_blocking import _required, panel_blocking
from lib.studio.geometry.blocking.prompt_block import blocking_block
from tests.support import LIVING, ROOM_VIEWS, on, placement_actor as actor, placement_panel as panel


LIVING_REFS = {f'Living-{v}': {'type': 'Room', **({'anchor_points': LIVING} if v == 'View-From-Entrance' else {})}
               for v in ROOM_VIEWS}


PARK = {'room_m': [14, 13], 'objects': [], 'zones': [{'id': 'path', 'x': 0.43, 'y': 0.15}]}


class MustShowTests(unittest.TestCase):
    def test_a_close_shot_widens_until_whom_it_must_show_is_in_it(self):
        """S3P8: an ECU of Martin in his father's hug, must_show Father, left the father out of frame."""
        p = panel(on('Martin', 'oatmeal-sofa', gaze='[sofa-front-zone]'),
                  actor('Father', relation='beside', target='Martin', distance=0.45, posture='seated', gaze='Martin'),
                  ref='Living-View-From-Right-Wall', scale='ECU',
                  drama_requirements={'shot_scale': 'ECU', 'camera_angle': 'Eye-level',
                                      'focus_priority': {'primary_target': 'Martin'}})
        p['state']['must_show'] = ['Father']
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertIn('Father', b.framed)
        self.assertIn(b.scale, ('CU', 'MCU', 'MS'))


class ReactionPartnerTests(unittest.TestCase):
    def pivot(self, **state):
        p = panel(on('Martin', 'oatmeal-sofa', gaze='Father'),
                  actor('Father', relation='in-front-of', target='Martin', distance=1.0, gaze='Martin'),
                  ref='Living-View-From-Right-Wall', scale='ECU',
                  camera_position='Martin in profile facing Father',
                  drama_requirements={'shot_scale': 'ECU', 'camera_angle': 'Eye-level',
                                      'focus_priority': {'primary_target': 'Martin', 'secondary_target': 'Father'}})
        p['state'].update(state)
        return p

    def test_an_ecu_is_not_widened_for_whom_its_subject_reacts_to(self):
        """Billionaire S3P7: the pivot's ECU, its partner 1 m off the secondary target, became P8's two-shot."""
        b = panel_blocking(self.pivot(must_show=[]), None, LIVING_REFS.get, '9:16')
        self.assertEqual(b.scale, 'ECU')
        self.assertIn('Martin', b.framed)

    def test_an_ecu_sees_the_face_though_the_turn_loses_the_partner(self):
        b = panel_blocking(self.pivot(must_show=[]), None, LIVING_REFS.get, '9:16')
        self.assertEqual(_faces(b.camera, b.poses, ['Martin'], b.room_m), 1)

    def test_a_partner_just_behind_the_lens_does_not_turn_it_off_the_face(self):
        """Billionaire S3P7: partners 0.7 m apart, the ECU's lens between them went round to an ear."""
        poses = {'Ann': Pose(0.5, 0.5, 180.0, 'standing', None, 'text'), 'Bob': Pose(0.5, 0.57, 0.0, 'standing', None, 'text')}
        room = (10.0, 10.0)
        head = _head(poses['Ann'], room)
        pos = _clear_view(5.0, 5.41, 1.6, (0.0, -1.0), poses, room, 'Ann', True, target=head)
        self.assertEqual(_unblock(pos, head, poses, room, 3.0, 'Ann', 0.3), pos)
        self.assertAlmostEqual(pos[0], 5.0)
        self.assertTrue(5.3 <= pos[1] <= 5.41)

    def test_required_is_the_primary_focus_and_must_show(self):
        self.assertEqual(_required(self.pivot(must_show=[])), {'Martin'})
        self.assertEqual(_required(self.pivot(must_show=['Father'])), {'Martin', 'Father'})
        self.assertEqual(_required(self.pivot(must_show=['Father'], must_hide=['Father'])), {'Martin'})


class CloseHeightTests(unittest.TestCase):
    def test_a_named_close_camera_takes_its_height_from_the_seated_eye(self):
        """S3P8: a named Eye-level CU of a seated boy stood at 1.55 m and looked down."""
        p = panel(on('Martin', 'oatmeal-sofa', gaze='[sofa-front-zone]'), ref='Living-View-From-Right-Wall',
                  scale='CU', camera_position='at sofa-front-zone, looking at Martin on oatmeal-sofa',
                  drama_requirements={'shot_scale': 'CU', 'camera_angle': 'Eye-level',
                                      'focus_priority': {'primary_target': 'Martin'}})
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertAlmostEqual(b.camera.position[2], b.camera.target[2], delta=0.1)


class HandsTests(unittest.TestCase):
    def test_a_shot_held_on_fingers_aims_at_the_lap_and_draws_no_face(self):
        """S1P4: 'Hold tightly on Martin's fingers twisting the bedsheet' aimed at his head and read as a face."""
        p = panel(on('Martin', 'oatmeal-sofa', gaze='[sofa-front-zone]'), ref='Living-View-From-Right-Wall',
                  scale='ECU', drama_requirements={
                      'shot_scale': 'ECU', 'focus_priority': {'primary_target': 'Martin'},
                      'movement_intent': {'target_trajectory': "Hold tightly on Martin's fingers twisting the cushion"}})
        b = panel_blocking(p, None, LIVING_REFS.get, '16:9')
        self.assertEqual(b.scale, 'HANDS')
        self.assertLess(b.camera.target[2], 0.9)
        text = blocking_block(b)
        self.assertIn('extreme close-up of the hands', text)
        self.assertIn('no face', text)

    def test_a_face_target_keeps_the_face(self):
        p = panel(on('Martin', 'oatmeal-sofa'), ref='Living-View-From-Right-Wall', scale='ECU', drama_requirements={
            'shot_scale': 'ECU', 'focus_priority': {'primary_target': "Martin's eyes"},
            'movement_intent': {'target_trajectory': 'Hold on his eyes, then on his hands'}})
        self.assertEqual(panel_blocking(p, None, LIVING_REFS.get, '16:9').scale, 'ECU')


class GroupShotTests(unittest.TestCase):
    def test_an_outdoor_group_ms_backs_off_past_the_edge_to_hold_them(self):
        """S2P4: the Park MS stood 1.2 m off inside the edge with the MS lens; Gang-Boy and the Gang fell off both
        edges and the view was turned to the Opposite one."""
        refs = {f'Park-{v}': {'type': 'Outdoor', **({'anchor_points': PARK} if v == 'View-Primary' else {})}
                for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}
        p = panel(actor('Martin', 'path', gaze='Gang-Boy'),
                  actor('Gang', relation='left-of', target='Martin', distance=0.7, gaze='Gang-Boy'),
                  actor('Gang-Boy', relation='right-of', target='Martin', distance=1.2, gaze='Martin'),
                  ref='Park-View-Primary', scale='MS',
                  drama_requirements={'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Gang-Boy'}})
        p['state']['must_show'] = ['Martin', 'Gang']
        b = panel_blocking(p, None, refs.get, '16:9')
        self.assertEqual(b.suffix, 'View-Primary')
        self.assertEqual(b.framed, {'Martin', 'Gang', 'Gang-Boy'})
        self.assertLess(b.camera.position[1], 0)  # on the open ground before the place's edge
