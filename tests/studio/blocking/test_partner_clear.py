"""Shekley S8: two people side by side on a couch. A close shot of one looked over the other's crown, whose head
filled the bottom of the frame or the mouth of an ECU."""
import unittest


from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.camera_rig import _HEAD_CLEAR_M, panel_camera
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _near_line
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.room_blocking import panel_blocking

ROOM_M = (5.5, 7.0)
ANCHORS = {'room_m': list(ROOM_M), 'objects': [
    {'id': 'couch-by-far-wall', 'label': 'Couch', 'x': 0.5, 'y': 0.94, 'z': 0.15, 'height_m': 0.9, 'width_x': 0.364,
     'depth_y': 0.129, 'facing_degrees_y': 0, 'category': 'sofa', 'placement': 'floor'},
    {'id': 'doorway-to-kitchen', 'label': 'Doorway', 'x': 0.0, 'y': 0.786, 'z': 0.35, 'height_m': 2.1, 'width_x': 0.0,
     'depth_y': 0.129, 'facing_degrees_y': 90, 'category': 'door', 'placement': 'wall'},
    {'id': 'floor-lamp', 'label': 'Floor lamp', 'x': 0.85, 'y': 0.92, 'z': 0.267, 'height_m': 1.6, 'width_x': 0.064,
     'depth_y': 0.05, 'facing_degrees_y': -1, 'category': 'lamp', 'placement': 'floor'}]}
REFS = {f'Flat-{s}': {'name': f'Flat-{s}', 'type': 'Room', **({'anchor_points': ANCHORS} if s == 'View-From-Entrance' else {})}
        for s in ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall')}
POSES = {'Zhanet': Pose(0.609, 0.94, 270, 'seated', 'couch-by-far-wall', 'placement'),  # turned to him
         'Stenton': Pose(0.5, 0.94, 60, 'seated', 'couch-by-far-wall', 'placement')}
SEATS = {'Stenton': {'anchor': 'couch-by-far-wall', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'},
         'Zhanet': {'anchor': '', 'relation': 'beside', 'target': 'Stenton', 'distance_m': 0.4, 'posture': 'seated'}}


def close(scale, subject, camera_position=''):
    return {'panel_index': 1, 'scale': scale, 'camera_position': camera_position,
            'location_references': ['Flat-View-From-Left-Wall'],
            'state': {'actors': [{'name': n, 'visual_ref': n, 'in_frame': True, 'placement': SEATS[n],
                                  'position': 'seated on [couch-by-far-wall]',
                                  'gaze_target': next(o for o in SEATS if o != n)} for n in SEATS]},
            'drama_requirements': {'focus_priority': {'primary_target': subject}}}


class PartnerClearTests(unittest.TestCase):
    def test_a_single_looks_past_the_partners_head_not_over_it(self):
        for scale, subject, named in (('ECU', 'Stenton', ''), ('ECU', 'Zhanet', ''),
                                      ('CU', 'Zhanet', 'near [couch-by-far-wall], her face with Stenton beside her')):
            camera, _, _, ots = panel_camera(close(scale, subject, named), 'View-From-Left-Wall' if subject == 'Zhanet'
                                             else 'View-From-Right-Wall', POSES, ROOM_M, 2.8, (9, 16), ANCHORS)
            other = next(n for n in POSES if n != subject)
            gap = _near_line(_head(POSES[other], ROOM_M), camera.position, camera.target)
            if ots != other:  # an over-the-shoulder passes the shoulder by design
                self.assertGreaterEqual(gap, _HEAD_CLEAR_M - 1e-6, (scale, subject, named))

    def test_head_clearance_spares_an_embrace_and_the_default(self):
        lens, her = (2.35, 6.58, 1.5), _head(POSES['Zhanet'], ROOM_M)
        self.assertEqual(_blocked_by(lens, her, POSES, ROOM_M, 'Zhanet'), [])  # over the crown: no body crossed
        self.assertEqual(_blocked_by(lens, her, POSES, ROOM_M, 'Zhanet', _HEAD_CLEAR_M), ['Stenton'])
        hug = {**POSES, 'Stenton': Pose(0.573, 0.94, 60, 'seated', 'couch-by-far-wall', 'placement')}  # cheek to cheek
        front = (3.35, 5.6, 1.5)  # his head 0.2 m off the line, beside hers
        self.assertEqual(_blocked_by(front, her, hug, ROOM_M, 'Zhanet', _HEAD_CLEAR_M), [])

    def test_a_partner_kept_in_frame_never_hides_the_subject(self):
        """S8P3: widened to hold Stenton (must_show), the shot stood behind his back and lost Zhanet's face."""
        p = close('CU', 'Zhanet', 'near [couch-by-far-wall], her face with Stenton beside her')
        p['state']['must_show'] = ['Stenton']
        b = panel_blocking(p, None, REFS.get, '9:16')
        self.assertEqual(b.poses['Zhanet'].posture, 'seated')
        self.assertEqual(_blocked_by(b.camera.position, _head(b.poses['Zhanet'], ROOM_M), b.poses, ROOM_M, 'Zhanet'), [])


