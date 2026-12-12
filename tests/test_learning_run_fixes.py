"""Fixes from the Learning to Be Me run: 'Gang-Boy' named the Gang; a father on an ottoman faced the window, not his
son; 'beside' on a sofa along the depth sat across its cushion; an ECU of a hug left out the father it had to show; a
named close camera at standing height looked down at a girl lying on the sand; a sofa backed onto its own end."""
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.studio.blocking import Camera
from lib.studio.positions import Pose, persons_named, resolve
from lib.studio.room_blocking import panel_blocking
from lib.core.prompts import load_prompts
from lib.animation.prompt_builder import _spatial_blocking
from lib.studio.room_blocking import _mannequin, _off_side, annotate, blocking_block, off_frame_fixtures, stale_background
from lib.studio.room_plan import _bedside_issues
from lib.studio.room_sketch import build_sketch_spec
from test_placement_semantics import ROOM_VIEWS, actor, panel

# The living room, cut down: a sofa along the left wall, an ottoman and an armchair across the room.
LIVING = {'room_m': [4.5, 5.5], 'room_height_m': 2.6, 'objects': [
    {'id': 'oatmeal-sofa', 'label': 'Oatmeal three-seat sofa', 'x': 0.11, 'y': 0.49, 'z': 0.15, 'width_x': 0.21,
     'depth_y': 0.36, 'height_m': 0.85, 'facing_degrees_y': 90},
    {'id': 'sage-ottoman', 'label': 'Sage velvet ottoman', 'x': 0.66, 'y': 0.59, 'z': 0.08, 'width_x': 0.1,
     'depth_y': 0.08, 'height_m': 0.42, 'facing_degrees_y': 125}],
    'zones': [{'id': 'sofa-front-zone', 'x': 0.3, 'y': 0.49}]}
LIVING_REFS = {f'Living-{v}': {'type': 'Room', **({'anchor_points': LIVING} if v == 'View-From-Entrance' else {})}
               for v in ROOM_VIEWS}
PARK = {'room_m': [14, 13], 'objects': [], 'zones': [{'id': 'path', 'x': 0.43, 'y': 0.15}]}


def on(name, anchor, gaze='', **kw):
    return actor(name, anchor, 'on', gaze=gaze, posture='seated', **kw)


class NameTests(unittest.TestCase):
    def test_a_hyphenated_name_is_not_its_first_word(self):
        self.assertEqual(persons_named('Gang-Boy', ['Gang', 'Gang-Boy']), ['Gang-Boy'])
        self.assertEqual(persons_named('the gang', ['Gang', 'Gang-Boy']), ['Gang'])
        self.assertEqual(persons_named('Martin-Age-6', ['Martin', 'Eva']), ['Martin'])

    def test_one_faces_the_boy_he_looks_at_not_the_gang_behind_him(self):
        """S2P1: Martin between the gang and the boy faced the gang (270°) for a gaze at 'Gang-Boy'."""
        poses = resolve(panel(actor('Gang', relation='left-of', target='Martin', distance=0.5, gaze='Martin'),
                              actor('Martin', 'path', gaze='Gang-Boy'),
                              actor('Gang-Boy', relation='right-of', target='Martin', distance=1.5, gaze='Martin'),
                              ref='Park-View-Primary'), PARK)
        self.assertEqual(poses['Martin'].looks_at, 'Gang-Boy')
        self.assertAlmostEqual(poses['Martin'].facing_deg, 90, delta=5)


class SeatTests(unittest.TestCase):
    def test_a_sitter_on_an_ottoman_faces_whom_they_look_at(self):
        """S3: Father on the ottoman, its facing 125°, faced the window instead of Martin on the sofa."""
        poses = resolve(panel(on('Martin', 'oatmeal-sofa'), on('Father', 'sage-ottoman', gaze='Martin'),
                              ref='Living-View-From-Entrance'), LIVING)
        f, m = poses['Father'], poses['Martin']
        bearing = math.degrees(math.atan2((m.x - f.x) * 4.5, -(m.y - f.y) * 5.5)) % 360
        self.assertAlmostEqual(f.facing_deg, bearing, delta=5)

    def test_beside_someone_on_a_sofa_runs_along_its_length(self):
        """S3P8: 'beside Martin' on a sofa along the depth sat in front of him, across the cushion."""
        poses = resolve(panel(on('Martin', 'oatmeal-sofa'),
                              actor('Father', relation='beside', target='Martin', distance=0.45, posture='seated',
                                    gaze='Martin'), ref='Living-View-From-Entrance'), LIVING)
        f, m = poses['Father'], poses['Martin']
        self.assertEqual(f.anchor, 'oatmeal-sofa')
        self.assertLess(abs(f.x - m.x) * 4.5, 0.05)
        self.assertGreater(abs(f.y - m.y) * 5.5, 0.4)


class SketchTests(unittest.TestCase):
    def test_a_sofa_backs_onto_its_wall_and_an_ottoman_has_no_back(self):
        objects = {o['id']: o for o in build_sketch_spec(LIVING, [], {})['objects']}
        sofa = objects['oatmeal-sofa']
        self.assertEqual(sofa['yaw_degrees'], 90.0)  # front toward x=1, the back on the left wall
        self.assertGreater(sofa['size_m'][0], sofa['size_m'][1])  # local: long across the seats
        self.assertTrue(objects['sage-ottoman'].get('backless'))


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


def bedroom(table_x, table_y):
    """3.6 x 4 m: a single bed against the left wall, headboard at the far wall, and a bedside table."""
    anchors = {'room_m': [3.6, 4.0], 'room_height_m': 2.6, 'objects': [
        {'id': 'bed', 'label': 'Single bed', 'x': 0.14, 'y': 0.72, 'z': 0, 'width_x': 0.25, 'depth_y': 0.5,
         'height_m': 0.5, 'facing_degrees_y': 0},
        {'id': 'bedside-table', 'label': 'Bedside table', 'x': table_x, 'y': table_y, 'z': 0, 'width_x': 0.12,
         'depth_y': 0.1, 'height_m': 0.55, 'facing_degrees_y': 0}]}
    return _bedside_issues(anchors, build_sketch_spec(anchors, [], {}))


class BedsideTests(unittest.TestCase):
    def test_a_bedside_table_stands_against_the_head_of_its_bed(self):
        """Learning: the bedside table stood 1.3 m off the bed by the door; the father crossed the room to it."""
        self.assertEqual(bedroom(0.36, 0.9), [])
        self.assertIn('1.', bedroom(0.6, 0.3)[0])
        self.assertIn('beside the foot', bedroom(0.36, 0.52)[0])


# Martin's bedroom: the bed's head at the left wall, its foot toward the right; the door at the entrance, the window
# on the far wall
BEDROOM = {'room_m': [3.8, 3.4], 'room_height_m': 2.6, 'objects': [
    {'id': 'martin-bed', 'label': 'Single bed', 'x': 0.23, 'y': 0.79, 'z': 0, 'width_x': 0.46, 'depth_y': 0.27,
     'height_m': 0.55, 'facing_degrees_y': 90},
    {'id': 'entrance-door', 'label': 'Door', 'category': 'door', 'x': 0.8, 'y': 0.0, 'z': 0, 'width_x': 0.22,
     'depth_y': 0.02, 'height_m': 2.0},
    {'id': 'far-wall-window', 'label': 'Window', 'category': 'window', 'x': 0.75, 'y': 1.0, 'z': 0.9,
     'width_x': 0.3, 'depth_y': 0.02, 'height_m': 1.2}],
    'zones': [{'id': 'center-rug', 'x': 0.5, 'y': 0.4}]}
BEDROOM_REFS = {f'Bedroom-{v}': {'type': 'Room', **({'anchor_points': BEDROOM} if v == 'View-From-Entrance' else {})}
                for v in ROOM_VIEWS}


def boy_on_bed(**kw):
    return panel(on('Martin', 'martin-bed', gaze='[center-rug]'), ref='Bedroom-View-From-Right-Wall', scale='CU',
                 drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Martin'}}, **kw)


class BedEdgeTests(unittest.TestCase):
    def test_one_seated_on_a_bed_sits_on_its_open_edge_facing_the_room(self):
        """S1P3: Martin sat mid-mattress facing the bed's foot; a CU from the foot showed the headboard at his back."""
        pose = panel_blocking(boy_on_bed(), None, BEDROOM_REFS.get, '16:9').poses['Martin']
        x, y = pose.metres(BEDROOM['room_m'])
        self.assertAlmostEqual(y, 0.79 * 3.4 - 0.27 * 3.4 / 2 + 0.2, delta=0.05)  # the entrance-side edge
        self.assertAlmostEqual(x, 0.23 * 3.8, delta=0.05)
        self.assertLess(abs((pose.facing_deg + 180) % 360 - 180), 61)  # toward the room, not the bed's foot


class OffFrameTests(unittest.TestCase):
    def test_a_fixture_the_motion_names_off_frame_is_kept_out_of_the_video_prompt(self):
        """S1P5/P6: an off-frame window and door the motion named were built into the wall by the video model."""
        p = boy_on_bed(motion_prompt='0s→2s: Martin turns his head toward far-wall-window; Mother walks to '
                                     'entrance-door. Martin stays on martin-bed.')
        b = panel_blocking(p, None, BEDROOM_REFS.get, '16:9')
        off = off_frame_fixtures(p, b)
        self.assertEqual(off, ['entrance-door', 'far-wall-window'])  # not the bed he sits on below the frame edge
        annotate([{'scene_id': 1, 'panels': [p]}], BEDROOM_REFS.get)
        self.assertEqual(p['state'].get('off_frame_anchors'), off)
        text = _spatial_blocking({'panel': p, 'vs_clean': '', 'anchor_refs': ['martin-bed', *off]})
        locked = next(line for line in text.splitlines() if line.startswith('Locked'))
        self.assertEqual(locked, 'Locked in place for the entire shot, do not shift: martin-bed.')
        self.assertIn('Outside this shot: entrance-door, far-wall-window.', text)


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

    def test_one_lying_alone_keeps_the_body_along_the_facing(self):
        pose = resolve(panel(actor('Eva', 'path', posture='lying'), ref='Park-View-Primary'), PARK)['Eva']
        self.assertIsNone(pose.body_deg)
        self.assertEqual(pose.axis_deg, pose.facing_deg)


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


class LineTests(unittest.TestCase):
    ROOM = (4.5, 5.5)
    POSES = {'Father': Pose(2.97 / 4.5, 3.24 / 5.5, 283, 'seated', None, 'placement'),
             'Martin': Pose(0.49 / 4.5, 2.69 / 5.5, 103, 'seated', None, 'placement')}

    def off(self, x, y):
        return _off_side(Camera((x, y, 0.5), (2.97, 3.24, 1.2), 40, 25), 'Father', 'Martin', self.POSES, self.ROOM)

    def test_a_reverse_over_the_partners_head_crosses_no_line(self):
        """S3P6: the left-wall CU of Father, 13° off his eyeline to Martin, was turned to a profile from the entrance."""
        self.assertFalse(self.off(1.72, 3.24))

    def test_a_single_well_across_the_line_still_crosses_it(self):
        self.assertTrue(self.off(2.97, 4.49))  # the far-wall camera, 103° off the eyeline
        self.assertFalse(self.off(2.97, 2.0))  # the entrance side


class StaleBackgroundTests(unittest.TestCase):
    TEXT = ('CU 58mm eye-level cam@center-area-rug\nFather: seated, gaze:Martin\n'
            'BG: built-in-oak-bookshelf heavy-bokeh, closed entrance-door\nLIGHT: warm 3000K')

    def run_with(self, depths):
        b = mock.Mock(anchors={'objects': [{'id': 'built-in-oak-bookshelf'}, {'id': 'entrance-door'}]})
        with mock.patch('lib.studio.room_blocking._projected',
                        return_value={i: [(0.5, 0.5, d)] for i, d in depths.items()}):
            return stale_background(self.TEXT, b)

    def test_a_background_behind_the_camera_is_dropped(self):
        """S3P6: To-Entrance turned From-Entrance kept the entrance door as BG; the render shot it from the far wall."""
        self.assertEqual(self.run_with({'built-in-oak-bookshelf': 2.0, 'entrance-door': -1.4}),
                         'CU 58mm eye-level cam@center-area-rug\nFather: seated, gaze:Martin\nLIGHT: warm 3000K')

    def test_a_background_ahead_of_the_camera_stays(self):
        self.assertEqual(self.run_with({'built-in-oak-bookshelf': 2.0, 'entrance-door': 3.1}), self.TEXT)


class SettleTests(unittest.TestCase):
    def test_annotate_stores_the_view_the_render_computes(self):
        """S4P11: the pass widened an ECU to a CU and kept its view; the next run, and the render, turned the CU to
        Martin's face (Primary → Ortho-Opposite), so the render warned of a stored view positions had just written."""
        p = {'panel_index': 11, 'scale': 'ECU', 'location_references': ['Beach-View-Primary'], 'state': {'actors': []}}
        steps = iter([('CU', 'Beach-View-Primary', 'ECU → CU'), ('CU', 'Beach-View-Ortho-Opposite', 'turned')])

        def one_pass(scenes, *_):
            scale, view, note = next(steps, (p['scale'], p['location_references'][0], None))
            p.update(scale=scale, location_references=[view])
            return {'camera_fixed': [(1, 11, note)] if note else [], 'conflicts': []}

        with mock.patch('lib.studio.room_blocking._annotate_pass', side_effect=one_pass) as run:
            stats = annotate([{'scene_id': 1, 'panels': [p]}], BEDROOM_REFS.get)
        self.assertEqual(run.call_count, 3)  # two that change, one that confirms
        self.assertEqual(p['location_references'], ['Beach-View-Ortho-Opposite'])
        self.assertEqual([n for *_, n in stats['camera_fixed']], ['ECU → CU', 'turned'])


class PromptTests(unittest.TestCase):
    def test_every_style_stages_violence_against_a_child_around_the_blow(self):
        for style in ('vertical_9_16_microdrama', 'vertical_9_16_long_arc', 'vertical_9_16_generic',
                      'action_movie_9_16', 'action_movie_16_9_wide'):
            prompts, _ = load_prompts(style)
            self.assertIn('VIOLENCE AGAINST A CHILD', prompts['pass1_architecture'], style)


if __name__ == '__main__':
    unittest.main()
