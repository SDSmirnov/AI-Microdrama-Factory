"""Placement semantics and group framing, from the Match.In.Hell S01E01 run: a kiss split 2.1 m across a staircase,
'on the staircase' at its foot, zones offset from their own point, a two-shot down the line where one back hides
the other, a crowd 12 m away framed as part of a medium shot, an eyeline naming the person in between."""
import dataclasses
import math
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.artist.view_geometry import _VIEW_CAMERA
from lib.studio.positions import resolve, ungrounded
from lib.studio.room_blocking import (
    _group, _hidden, _subject, background_line, blocking_block, gaze_target, head_pitch, panel_blocking, sketch_spec,
)
from lib.studio.room_models import classify_object, walkable_floor_m
from lib.studio.room_plan import validate_plan

# The forecourt of Match.In.Hell, cut down: stairs whose label says "Entrance", the landing above them.
PORTICO = {'room_m': [36, 35], 'room_height_m': 14, 'station': [0.5, 0.714], 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Granite Entrance Staircase', 'x': 0.5, 'y': 0.893,
     'width_x': 0.25, 'depth_y': 0.043, 'height_m': 0.6, 'facing_degrees_y': 0},
    {'id': 'portico-landing', 'label': 'Top Portico Stone Landing', 'x': 0.5, 'y': 0.945,
     'width_x': 0.25, 'depth_y': 0.086, 'height_m': 0.6, 'facing_degrees_y': 0}],
    'zones': [{'id': 'forecourt-center-approach', 'x': 0.5, 'y': 0.78},
              {'id': 'paved-forecourt', 'x': 0.5, 'y': 0.416}]}
# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}
ROOM_VIEWS = [s for s in _VIEW_CAMERA if not s.startswith(('View-Primary', 'View-Opposite', 'View-Ortho'))
              and not s.startswith(('Exterior', 'Interior'))]
HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}
# Scene 2 panel 4: the entrance doors the Bride turns her back to.
HALL_P4 = {**HALL, 'objects': [*HALL['objects'],
                               {'id': 'inner-double-doors', 'label': 'Inner Double Doors', 'x': 0.5, 'y': 0.0,
                                'width_x': 0.167, 'depth_y': 0.067, 'height_m': 3, 'facing_degrees_y': 0}],
           'zones': [*HALL['zones'], {'id': 'bouquet-drop-zone', 'x': 0.5, 'y': 0.2}]}
HALL_P4_REFS = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': HALL_P4}}


def actor(name, anchor='', relation='at', target='', distance=0, gaze='', in_frame=True, posture='standing',
          position='', pose=''):
    a = {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
         'placement': {'anchor': anchor, 'relation': relation, 'target': target, 'distance_m': distance,
                       'posture': posture}}
    if position:
        a['position'] = position
    if pose:
        a['pose'] = pose
    return a


def panel(*actors, ref='Hall-View-From-Entrance', scale='MS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref], 'state': {'actors': list(actors)}, **extra}


def portico_refs(anchors):
    return {f'Portico-{v}': {'type': 'Outdoor', **({'anchor_points': anchors} if v == 'View-Primary' else {})}
            for v in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def metres(pose, room_m):
    return pose.x * room_m[0], pose.y * room_m[1]


class WalkableTests(unittest.TestCase):
    def test_an_entrance_staircase_is_no_door(self):
        stairs = PORTICO['objects'][0]
        self.assertEqual(classify_object(stairs), 'staircase')
        self.assertAlmostEqual(walkable_floor_m(stairs), 0.3)  # mid-flight
        landing = PORTICO['objects'][1]
        self.assertEqual(classify_object(landing), 'platform')
        self.assertAlmostEqual(walkable_floor_m(landing), 0.6)  # on top of the landing
        self.assertEqual(classify_object({'id': 'landing-door'}), 'door')
        self.assertIsNone(walkable_floor_m({'id': 'bar-stool', 'height_m': 0.75}))
        self.assertEqual(classify_object({'id': 'wheelchair-access-ramp'}), 'platform')
        self.assertEqual(classify_object({'id': 'wheelchair'}), 'wheelchair')

    def test_on_the_staircase_stands_on_it_raised_and_at_it_stands_at_its_foot(self):
        on = resolve(panel(actor('Bride', 'grand-staircase', 'on')), HALL)['Bride']
        self.assertAlmostEqual(on.y * 15, 9.75)
        self.assertAlmostEqual(on.floor_m, 1.35)
        self.assertGreater(on.head_z, 2.9)
        at = resolve(panel(actor('Bride', 'grand-staircase', 'at')), HALL)['Bride']
        self.assertLess(at.y * 15, 6.0)  # the entrance side of the first step
        self.assertEqual(at.floor_m, 0.0)

    def test_a_zone_is_its_own_point(self):
        pose = resolve(panel(actor('Groom', 'entrance-threshold')), HALL)['Groom']
        self.assertAlmostEqual(pose.y * 15, 1.5)


class RelativeTests(unittest.TestCase):
    def test_behind_a_zone_is_deeper_from_the_entrance(self):
        """WWIMF S1: 'behind' a zone near the entrance put the Man between it and the entrance."""
        y = {rel: resolve(panel(actor('Man', 'ceremonial-path', rel, distance=0.6)), HALL)['Man'].y
             for rel in ('behind', 'in-front-of')}
        self.assertGreater(y['behind'], 0.25)
        self.assertLess(y['in-front-of'], 0.25)

    def test_a_kiss_is_not_split_across_the_stairs(self):
        """Pass 1B: the Groom at the landing, the Bride 0.15 m in front of him. Settling pushed him off the 'door'
        staircase on his own, 2.1 m from her."""
        poses = resolve(panel(actor('Bride', relation='in-front-of', target='Groom', distance=0.15),
                              actor('Groom', 'portico-landing', gaze='Bride'), ref='Portico-View-Primary'), PORTICO)
        self.assertLess(math.dist(metres(poses['Bride'], PORTICO['room_m']), metres(poses['Groom'], PORTICO['room_m'])),
                        0.6)

    def test_in_front_of_someone_follows_their_gaze(self):
        """The Groom at a zone, looking toward the stairs: in front of him is the stairs side, not the doors he
        came through (his facing before the gaze pointed at the zone point under his feet)."""
        poses = resolve(panel(actor('Groom', 'entrance-threshold', gaze='[grand-staircase]'),
                              actor('Bride', relation='in-front-of', target='Groom', distance=0.6)), HALL)
        self.assertGreater(poses['Bride'].y, poses['Groom'].y)

    def test_seated_beside_someone_on_a_bed_sits_on_it(self):
        """Learning S1P1: Mother 'right-of' Martin on the bed was pushed off its foot by settling, 1.2 m away."""
        bedroom = {'room_m': [3.8, 3.4], 'objects': [
            {'id': 'martin-bed', 'label': "Single child's bed", 'x': 0.23, 'y': 0.794, 'width_x': 0.461,
             'depth_y': 0.265, 'height_m': 0.85, 'facing_degrees_y': 90}]}
        poses = resolve(panel(actor('Martin', 'martin-bed', 'on', posture='seated'),
                              actor('Mother', relation='right-of', target='Martin', distance=0.5, posture='seated'),
                              ref='Bedroom-View-From-Entrance'), bedroom)
        mother = metres(poses['Mother'], bedroom['room_m'])
        self.assertEqual(poses['Mother'].anchor, 'martin-bed')
        self.assertLess(mother[0], 0.461 * 3.8)  # on the mattress, short of its foot
        self.assertLess(math.dist(mother, metres(poses['Martin'], bedroom['room_m'])), 0.8)

    def test_seated_beside_someone_in_an_armchair_takes_no_share_of_it(self):
        room = {'room_m': [5, 5], 'objects': [{'id': 'armchair', 'label': 'Armchair', 'x': 0.5, 'y': 0.5,
                                               'width_x': 0.16, 'depth_y': 0.16, 'facing_degrees_y': 0}]}
        poses = resolve(panel(actor('Host', 'armchair', 'on', posture='seated'),
                              actor('Guest', relation='right-of', target='Host', distance=0.5, posture='seated'),
                              ref='Den-View-From-Entrance'), room)
        self.assertIsNone(poses['Guest'].anchor)

    def test_someone_in_front_of_a_raised_person_shares_their_floor(self):
        poses = resolve(panel(actor('Groom', 'portico-landing', 'on'),
                              actor('Bride', relation='in-front-of', target='Groom', distance=0.2)), PORTICO)
        self.assertEqual(poses['Bride'].floor_m, poses['Groom'].floor_m)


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


class FaceTurnTests(unittest.TestCase):
    def test_a_face_turn_keeps_someone_the_own_view_shows(self):
        """The Groom watches the Bride climb the stairs: his back, her beyond him, not his face without her."""
        p = panel(actor('Groom', 'entrance-threshold', gaze='Bride'), actor('Bride', 'grand-staircase', 'on'),
                  drama_requirements={'focus_priority': {'primary_target': 'Groom'}})
        b = panel_blocking(p, None, HALL_REFS.get)
        self.assertEqual(b.suffix, 'View-From-Entrance')
        self.assertIsNone(b.turned)

    def test_a_close_up_turns_to_the_face_even_losing_someone(self):
        """Run 2 S2 P4: the emotional-capture CU on the Groom kept his back to keep the Bride beyond him."""
        p = panel(actor('Groom', 'entrance-threshold', gaze='Bride'), actor('Bride', 'grand-staircase', 'on'),
                  scale='CU', drama_requirements={'focus_priority': {'primary_target': 'Groom'}})
        b = panel_blocking(p, None, HALL_REFS.get)
        self.assertGreater(b.camera.position[1], b.camera.target[1])  # looking back at his face
        self.assertEqual(b.turned, "does not see Groom's face")

    def test_alone_in_frame_the_close_shot_still_turns_to_the_face(self):
        p = panel(actor('Groom', 'entrance-threshold', gaze='Bride'),
                  actor('Bride', 'grand-staircase', 'on', in_frame=False), scale='CU')
        self.assertNotEqual(panel_blocking(p, None, HALL_REFS.get).suffix, 'View-From-Entrance')


class LandmarkTests(unittest.TestCase):
    """Scene 3: the Bride turns from the Groom to the staircase. The face turn put the doors behind her."""

    def bride(self, **extra):
        return panel(actor('Bride', 'hall-centre', gaze='the crimson runner of the [grand-staircase]'),
                     ref='Hall-View-Center-To-Entrance', scale='CU', **extra)

    def test_a_camera_asked_behind_her_keeps_the_landmark(self):
        b = panel_blocking(self.bride(camera_position='behind her at ceremonial-path'), None, HALL_REFS.get)
        self.assertLess(b.camera.position[1], b.camera.target[1])  # looking toward the far wall
        self.assertIn('[grand-staircase]', background_line(b))

    def test_a_named_anchor_alone_is_no_intent(self):
        """Run 2 S2 P9: Pass 1B wrote 'near entrance-threshold' on 6 of 9 panels; the cliffhanger ECU showed an ear."""
        b = panel_blocking(self.bride(camera_position='near ceremonial-path'), None, HALL_REFS.get)
        self.assertGreater(b.camera.position[1], b.camera.target[1])  # looking back at her face

    def test_a_focus_on_the_landmark_keeps_it(self):
        b = panel_blocking(self.bride(drama_requirements={'focus_priority': {
            'primary_target': 'Bride', 'secondary_target': 'grand-staircase'}}), None, HALL_REFS.get)
        self.assertIn('[grand-staircase]', background_line(b))

    def test_without_either_the_close_shot_shows_her_face(self):
        b = panel_blocking(self.bride(), None, HALL_REFS.get)
        self.assertGreater(b.camera.position[1], b.camera.target[1])  # looking back at her face
        self.assertNotIn('[grand-staircase]', background_line(b))

    def test_looking_along_the_stairs_she_stands_on(self):
        p = panel(actor('Bride', 'grand-staircase', 'on', gaze='the [grand-staircase] top landing'),
                  ref='Hall-View-Center-To-Entrance', camera_position='ceremonial-path')
        b = panel_blocking(p, None, HALL_REFS.get)
        self.assertLess(b.camera.position[1], b.camera.target[1])  # behind her, up the flight


class CarryTests(unittest.TestCase):
    """Scene 1 panels 8-9, scene 2 panel 1: the bridal carry. The Bride was 'lying' 0.8 m from the Groom, her head
    0.35 m off the floor, or a separate standing person 0.45 m in front of him."""

    def carry(self, **bride):
        groom = actor('Groom', 'entrance-threshold', gaze='[grand-staircase]')
        groom['pose'] = 'standing, cradling the Bride'
        b = actor('Bride', relation='in-front-of', target='Groom', distance=0.2, **bride)
        b['pose'] = 'cradled horizontally in his arms, arm hooked at his neck'
        return panel(groom, b)

    def test_the_carried_lie_in_the_carriers_arms(self):
        poses = resolve(self.carry(gaze='Groom'), HALL)
        bride, groom = poses['Bride'], poses['Groom']
        self.assertEqual(bride.carried_by, 'Groom')
        self.assertEqual(bride.posture, 'lying')
        self.assertLess(math.dist(metres(bride, HALL['room_m']), metres(groom, HALL['room_m'])), 0.4)
        self.assertAlmostEqual(bride.head_z, 1.2)
        self.assertAlmostEqual(abs(bride.facing_deg - groom.facing_deg) % 180, 90)  # across his front
        self.assertEqual(gaze_target('Bride', poses, HALL['room_m']), 'Groom')

    def test_the_text_says_carried_and_neither_hides_the_other(self):
        b = panel_blocking(self.carry(), None, HALL_REFS.get)
        self.assertIn("Bride (carried in Groom's arms", blocking_block(b))
        self.assertEqual(_hidden(b.camera, b.poses, ['Groom', 'Bride'], b.room_m), 0)

    def test_the_carrier_doing_the_carrying_is_not_carried(self):
        poses = resolve(self.carry(), HALL)
        self.assertIsNone(poses['Groom'].carried_by)

    def test_the_carried_name_inside_the_carrier_pose_does_not_make_the_carrier_carried(self):
        """Scene 1 panels 8-11: 'standing, Bride cradled in both arms' is the Groom carrying her, not the Bride
        carrying him: the mutual carry laid both on the floor."""
        groom = actor('Groom', 'entrance-threshold', gaze='Bride',
                      pose='standing, Bride cradled in both arms, hips and feet still pointed toward the foyer')
        bride = actor('Bride', relation='on', target='Groom', posture='lying', gaze='Groom',
                      pose="cradled, right arm around Groom's neck, body oriented toward the foyer")
        poses = resolve(panel(groom, bride), HALL)
        self.assertIsNone(poses['Groom'].carried_by)
        self.assertEqual(poses['Groom'].posture, 'standing')
        self.assertEqual(poses['Bride'].carried_by, 'Groom')
        self.assertEqual(poses['Bride'].posture, 'lying')

    def test_a_pose_that_says_standing_overrides_a_lying_placement(self):
        """Scene 1 panel 7: Pass 1B wrote posture 'lying' for the Bride while her pose and the visual say standing."""
        bride = actor('Bride', relation='on', target='Groom', posture='lying', gaze='the TV-Camera lens',
                      pose='standing, arms still half-raised from the kiss, hands on the Wedding-Bouquet stems')
        poses = resolve(panel(actor('Groom', 'entrance-threshold'), bride), HALL)
        self.assertEqual(poses['Bride'].posture, 'standing')


class DirectionTests(unittest.TestCase):
    def test_toward_an_anchor_from_the_target_places_the_actor_on_that_side(self):
        """Scene 2 panel 4: the Groom 1 m toward the inner doors from the Bride, not on the hall-centre side."""
        p = panel(actor('Groom', relation='in-front-of', target='Bride', distance=1.0, gaze='Bride',
                        position='on the hall axis between [hall-centre] and [bouquet-drop-zone], about 1m toward '
                                 '[inner-double-doors] from Bride'),
                  actor('Bride', 'bouquet-drop-zone', gaze='Groom'), scale='CU',
                  drama_requirements={'focus_priority': {'primary_target': 'Bride', 'secondary_target': 'Groom'}})
        poses = resolve(p, HALL_P4)
        self.assertLess(poses['Groom'].y, poses['Bride'].y)
        self.assertAlmostEqual(metres(poses['Groom'], HALL_P4['room_m'])[1], 1.8, places=1)
        b = panel_blocking(p, None, HALL_P4_REFS.get)
        self.assertEqual(b.suffix, 'View-From-Entrance')
        self.assertIn('[grand-staircase]', background_line(b))


class DeepFocusTests(unittest.TestCase):
    def test_a_deep_focus_partner_far_off_is_the_foreground_shoulder(self):
        """Scene 2 panel 9: the Bride on the path, 'the Groom frozen small at the entrance-threshold' 4 m behind the
        camera side. The 3 m group reach made it a close shot on her with the Groom behind the lens."""
        p = panel(actor('Bride', 'hall-centre', gaze='Groom'), actor('Groom', 'entrance-threshold', gaze='Bride'),
                  drama_requirements={'focus_priority': {'primary_target': 'Bride', 'secondary_target': 'Groom small',
                                                         'focus_depth': 'Deep'}})
        b = panel_blocking(p, None, HALL_REFS.get)
        self.assertEqual(b.ots, 'Groom')
        self.assertIn('over-the-shoulder foreground', blocking_block(b))

    def test_a_shoulder_facing_the_lens_is_no_back(self):
        """WWIMF S2P4: the Man walks out toward the camera, his back to Evelin; 'face toward the camera; over-the-
        shoulder foreground: their back' drew him facing her."""
        p = panel(actor('Bride', 'hall-centre', gaze='Groom'), actor('Groom', 'entrance-threshold', gaze='Bride'),
                  drama_requirements={'focus_priority': {'primary_target': 'Bride', 'secondary_target': 'Groom small',
                                                         'focus_depth': 'Deep'}})
        b = panel_blocking(p, None, HALL_REFS.get)

        def groom():
            return next(ln for ln in blocking_block(b).splitlines() if ln.startswith('- Groom'))
        self.assertIn('their back and shoulder', groom())
        b.poses['Groom'] = dataclasses.replace(b.poses['Groom'], facing_deg=0.0)  # turned to the doors behind the lens
        self.assertIn('face toward the camera', groom())
        self.assertIn('their face and shoulder', groom())

    def test_without_deep_focus_a_far_partner_is_no_shoulder(self):
        p = panel(actor('Bride', 'hall-centre', gaze='Groom'), actor('Groom', 'entrance-threshold', gaze='Bride'))
        self.assertIsNone(panel_blocking(p, None, HALL_REFS.get).ots)


class GroupTests(unittest.TestCase):
    def test_a_crowd_far_behind_is_no_part_of_a_medium_shot(self):
        p = panel(actor('Reporter', 'forecourt-center-approach', gaze='Crowd'), actor('Crowd', 'paved-forecourt'),
                  drama_requirements={'focus_priority': {'primary_target': 'Reporter'}})
        poses = resolve(p, PORTICO)
        self.assertEqual(_group(p, poses, 'Reporter', PORTICO['room_m']), ['Reporter'])

    def test_a_two_shot_down_their_line_turns_to_a_view_that_shows_both(self):
        p = panel(actor('Groom', 'entrance-threshold', gaze='Bride'),
                  actor('Bride', relation='in-front-of', target='Groom', distance=0.6, gaze='Groom'))
        b = panel_blocking(p, None, HALL_REFS.get)
        framed = ['Groom', 'Bride']
        self.assertNotEqual(b.suffix, 'View-From-Entrance')
        self.assertEqual(_hidden(b.camera, b.poses, framed, b.room_m), 0)
        self.assertIn('behind another', b.turned)

    def test_a_raised_mannequin_stands_on_its_floor(self):
        b = panel_blocking(panel(actor('Bride', 'grand-staircase', 'on'), scale='WS'), None, HALL_REFS.get)
        man = sketch_spec(b)['views'][0]['mannequins'][0]
        self.assertAlmostEqual(man['floor_z'], 1.35)
        self.assertAlmostEqual(man['head'][2], 1.6 + 1.35)


class PlanFacingTests(unittest.TestCase):
    def test_a_facing_that_contradicts_its_notes_is_sent_back(self):
        from lib.studio.room_sketch import build_sketch_spec
        anchors = {'room_m': [12, 15], 'room_height_m': 8, 'zones': [], 'objects': [
            {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'z': 0.17, 'width_x': 0.25,
             'depth_y': 0.5, 'height_m': 2.7, 'facing_degrees_y': 180,
             'notes': 'Ascends toward the far wall; faces the entrance (front of flight toward the entrance side).'},
            {'id': 'inner-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02,
             'height_m': 3, 'facing_degrees_y': 0}]}
        issues = validate_plan(anchors, build_sketch_spec(anchors, [], {}))
        self.assertTrue(any('grand-staircase has facing_degrees_y=180' in i for i in issues), issues)
        anchors['objects'][0]['facing_degrees_y'] = 0
        issues = validate_plan(anchors, build_sketch_spec(anchors, [], {}))
        self.assertFalse(any('facing_degrees_y' in i for i in issues), issues)


if __name__ == '__main__':
    unittest.main()


class FlightTests(unittest.TestCase):
    """Match.In.Hell S2 P5-9: a Bride climbing the stairs was placed between the Groom and the entrance."""

    def test_on_a_flight_distance_is_climbed_from_its_foot(self):
        low = resolve(panel(actor('Bride', 'grand-staircase', 'on', distance=0.75)), HALL)['Bride']
        self.assertAlmostEqual(low.y * 15, 6.75)  # the foot is at 6.0 m, the flight rises toward the far wall
        self.assertAlmostEqual(low.floor_m, 0.27)
        top = resolve(panel(actor('Bride', 'grand-staircase', 'on', distance=30)), HALL)['Bride']
        self.assertAlmostEqual(top.y * 15, 13.5)  # past the run: the top step, no farther
        self.assertAlmostEqual(top.floor_m, 2.7)

    def test_a_flight_turned_around_has_its_foot_at_the_far_end(self):
        hall = {**HALL, 'objects': [{**HALL['objects'][0], 'facing_degrees_y': 180}]}
        pose = resolve(panel(actor('Bride', 'grand-staircase', 'on', distance=0.75)), hall)['Bride']
        self.assertAlmostEqual(pose.y * 15, 12.75)

    def test_text_on_the_treads_overrides_at(self):
        bride = actor('Bride', 'grand-staircase', 'at', distance=1.6, position='on the lower treads of [grand-staircase]')
        pose = resolve(panel(bride), HALL)['Bride']
        self.assertGreater(pose.y * 15, 6.0)
        self.assertGreater(pose.floor_m, 0.0)

    def test_beside_the_treads_stays_on_the_floor(self):
        bride = actor('Bride', 'grand-staircase', 'at', distance=1,
                      position='at the ascent position beside the lower treads of [grand-staircase]')
        pose = resolve(panel(bride), HALL)['Bride']
        self.assertLess(pose.y * 15, 6.0)
        self.assertEqual(pose.floor_m, 0.0)

    def test_a_mic_angled_up_toward_the_landing_stays_at_the_foot(self):
        reporter = actor('Reporter', 'grand-staircase', 'at', position='on the forecourt at the foot of [grand-staircase]',
                         pose='standing, right arm raised with the mic head angled up toward the landing')
        pose = resolve(panel(reporter), HALL)['Reporter']
        self.assertLess(pose.y * 15, 6.0)
        self.assertEqual(pose.floor_m, 0.0)

    def test_at_a_door_on_the_landing_stands_on_the_landing(self):
        """S1 P6-9: pushed off the landing behind the door leaves, nobody was in the sketch."""
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'mansion-entrance-double-doors', 'label': 'Double Entrance Doors',
                                           'x': 0.5, 'y': 0.985, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2,
                                           'facing_degrees_y': 0}]}
        groom = resolve(panel(actor('Groom', 'mansion-entrance-double-doors')), portico)['Groom']
        self.assertLess(groom.y * 35, 34.3)  # in front of the doors, not behind them
        self.assertAlmostEqual(groom.floor_m, 0.6)  # on the landing

    def test_toward_an_anchor_from_him_is_from_the_target(self):
        """S1 P6: the Bride ended up between the Groom and the doors."""
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'mansion-entrance-double-doors', 'label': 'Double Entrance Doors',
                                           'x': 0.5, 'y': 0.985, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2}]}
        groom = actor('Groom', 'mansion-entrance-double-doors')  # facing the doors he stands at
        bride = actor('Bride', target='Groom', relation='in-front-of', distance=0.3,
                      position='on [portico-landing] directly in front of the Groom, 30cm toward [grand-staircase] from him')
        poses = resolve(panel(groom, bride), portico)
        self.assertLess(poses['Bride'].y, poses['Groom'].y)  # the stairs side

    def test_a_camera_never_stands_inside_a_column(self):
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'portico-right-column-pair', 'label': 'Right Pair of Fluted Columns',
                                           'x': 0.585, 'y': 0.925, 'width_x': 0.055, 'depth_y': 0.03, 'height_m': 7.8}]}
        refs = portico_refs(portico)
        p = panel(actor('Groom', 'portico-landing', 'on', gaze='Bride'),
                  actor('Bride', target='Groom', relation='in-front-of', distance=0.15, gaze='Groom'),
                  ref='Portico-View-Ortho-Opposite', drama_requirements={'shot_scale': 'MS'})
        x, y, _ = panel_blocking(p, None, refs.get).camera.position
        self.assertFalse(abs(x - 21.06) < 1.09 and abs(y - 32.375) < 0.625, (x, y))

    def test_a_balcony_overhead_is_no_obstacle(self):
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'upper-portico-balcony', 'label': 'Second-Storey Balcony',
                                           'x': 0.5, 'y': 0.935, 'z': 0.66, 'width_x': 0.25, 'depth_y': 0.08,
                                           'height_m': 1.6}]}
        groom = resolve(panel(actor('Groom', 'portico-landing', 'on')), portico)['Groom']
        self.assertAlmostEqual(groom.y, 0.945)

    def test_someone_else_on_the_treads_does_not_raise_the_speaker(self):
        groom = actor('Groom', 'grand-staircase', 'at', position='at [grand-staircase], Bride on the lower treads')
        bride = actor('Bride', 'grand-staircase', 'on', in_frame=False)
        self.assertEqual(resolve(panel(groom, bride), HALL)['Groom'].floor_m, 0.0)

    def test_paving_is_no_flight(self):
        yard = {**HALL, 'objects': [{'id': 'paved-forecourt', 'label': 'Honed Granite Forecourt Terrace', 'x': 0.5, 'y': 0.2,
                                     'width_x': 1.0, 'depth_y': 0.4, 'height_m': 0.05}]}
        walker = actor('Groom', 'paved-forecourt', 'at', distance=1, position='at [paved-forecourt], up the steps')
        self.assertEqual(classify_object(yard['objects'][0]), 'platform')
        at = resolve(panel(actor('Groom', 'paved-forecourt', 'at', distance=1)), yard)['Groom']
        self.assertAlmostEqual(resolve(panel(walker), yard)['Groom'].y, at.y)

    def test_a_climber_faces_up_the_flight_and_a_stander_down_it(self):
        up = resolve(panel(actor('Bride', 'grand-staircase', 'on', pose='climbing, skirt gathered')), HALL)['Bride']
        self.assertAlmostEqual(up.facing_deg, 180)  # toward the far wall
        down = resolve(panel(actor('Bride', 'grand-staircase', 'on', pose='standing')), HALL)['Bride']
        self.assertAlmostEqual(down.facing_deg, 0)

    def test_back_to_someone_faces_away_from_them(self):
        groom = actor('Groom', 'hall-centre', gaze='Bride')
        away = actor('Bride', 'ceremonial-path', position='on [ceremonial-path], back to Groom')
        self.assertAlmostEqual(resolve(panel(groom, away), HALL)['Bride'].facing_deg, 0)  # Groom is up-hall
        toward = actor('Bride', 'ceremonial-path', position='on [ceremonial-path], walks back to Groom')
        self.assertAlmostEqual(resolve(panel(groom, toward), HALL)['Bride'].facing_deg, 180)

    def test_his_close_up_watching_her_climb_shows_the_entrance_behind_him(self):
        p = panel(actor('Groom', 'hall-centre', gaze='Bride'),
                  actor('Bride', 'grand-staircase', 'at', distance=1.6, in_frame=False,
                        position='on the lower treads of [grand-staircase], back to Groom', pose='climbing'),
                  ref='Hall-View-Center-To-Far', scale='CU',
                  drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Groom'}})
        b = panel_blocking(p, None, HALL_REFS.get)
        self.assertEqual(b.poses['Groom'].facing_deg, 180)
        self.assertGreater(b.camera.position[1], b.camera.target[1])  # looking back toward the entrance
        self.assertNotIn('[grand-staircase]', background_line(b) or '')


class SceneOneReviewTests(unittest.TestCase):
    """S1 review: a steep look down hid the face in the sketch; outdoor views had no background line."""
    FRONT = {**PORTICO, 'objects': [
        *PORTICO['objects'],
        {'id': 'mansion-entrance-double-doors', 'label': 'Double Entrance Doors', 'x': 0.5, 'y': 0.985,
         'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2},
        {'id': 'mansion-main-facade', 'label': 'Main Facade', 'x': 0.5, 'y': 0.99, 'width_x': 0.56, 'depth_y': 0.02,
         'height_m': 14.0},
        {'id': 'upper-portico-balcony', 'label': 'Second-Storey Balcony', 'x': 0.5, 'y': 0.975, 'z': 0.66,
         'width_x': 0.25, 'depth_y': 0.02, 'height_m': 1.6}]}  # over the axis, not over the Groom

    def close_up(self):
        p = panel(actor('Groom', 'portico-landing', 'on', gaze='Bride'),
                  actor('Bride', target='Groom', relation='in-front-of', gaze='Groom', in_frame=False,
                        pose='cradled in his arms'),
                  ref='Portico-View-Primary', scale='CU', drama_requirements={'shot_scale': 'CU'})
        return panel_blocking(p, None, portico_refs(self.FRONT).get)

    def test_a_steep_look_down_tilts_the_mannequin_head_no_more_than_a_neck_can(self):
        b = self.close_up()
        self.assertLess(gaze_pitch := head_pitch('Groom', b.poses, b.room_m), -35)  # the eyeline stays true
        pitches = {m['id']: m['yaw_pitch'][1] for m in sketch_spec(b)['views'][0]['mannequins']}
        self.assertEqual(pitches['groom'], -35)
        self.assertLess(gaze_pitch, pitches['groom'])

    def test_outdoor_background_is_what_the_axis_crosses_not_underfoot_or_overhead(self):
        line = background_line(self.close_up())
        self.assertEqual(line, 'Background behind the subject: [mansion-entrance-double-doors], then [mansion-main-facade].')
        # an object the frame inventory places is not named again
        with mock.patch('lib.studio.room_blocking._inventory',
                        return_value=[(0.5, 9.0, 'mansion-entrance-double-doors', False)]):
            self.assertEqual(background_line(self.close_up()), 'Background behind the subject: [mansion-main-facade].')


class FeetInsertTests(unittest.TestCase):
    """S2 P2: an ECU of the Bride's stiletto was framed on her face."""

    def shot(self, secondary):
        p = panel(actor('Bride', 'ceremonial-path'), ref='Hall-View-From-Entrance', scale='ECU',
                  drama_requirements={'shot_scale': 'ECU', 'focus_priority': {
                      'primary_target': 'Bride', 'secondary_target': secondary}})
        return panel_blocking(p, None, HALL_REFS.get)

    def test_a_close_shot_on_her_heel_frames_the_feet_from_above(self):
        b = self.shot('one gold confetti flake beside her heel')
        self.assertAlmostEqual(b.camera.target[2], 0.1)
        self.assertGreater(b.camera.position[2], b.camera.target[2])
        block = blocking_block(b)
        self.assertIn('extreme close-up of the feet', block)
        self.assertIn('only the feet and shoes', block)

    def test_a_close_shot_on_her_face_stays_on_the_face(self):
        b = self.shot('the chandelier above')
        self.assertGreater(b.camera.target[2], 1.4)
        self.assertIn('eyes, nose and mouth', blocking_block(b))


class MannequinColourTests(unittest.TestCase):
    def test_a_colour_keeps_when_someone_leaves_the_scene(self):
        """WWIMF S2: the Man's mannequin turned from blue to red once the Bride left."""
        both = panel(actor('Man', 'hall-centre'), actor('Bride', 'ceremonial-path'))
        alone = {**panel(actor('Man', 'hall-centre')), 'panel_index': 2}
        scene = {'panels': [both, alone]}
        colours = [panel_blocking(p, scene, HALL_REFS.get).colors()['Man'] for p in (both, alone)]
        self.assertEqual(colours[0], colours[1])


class FrontalShoulderTests(unittest.TestCase):
    def test_a_partner_facing_the_lens_keeps_the_face_in_frame(self):
        """WWIMF S2P4: the Man walking out toward the lens was cut by the frame edge at the nose."""
        from lib.studio.blocking import project
        from lib.studio.room_blocking import _head
        p = panel(actor('Groom', 'entrance-threshold', gaze='inner-double-doors'), actor('Bride', 'hall-centre', gaze='Groom'),
                  drama_requirements={'shot_scale': 'MS', 'focus_priority': {
                      'primary_target': 'Bride', 'secondary_target': 'Groom', 'focus_depth': 'Deep'}})
        b = panel_blocking(p, None, HALL_P4_REFS.get)
        self.assertEqual(b.ots, 'Groom')
        self.assertTrue(0.15 < project(b.camera, _head(b.poses['Groom'], b.room_m))[0] < 0.85)


class MirrorTests(unittest.TestCase):
    def test_a_close_shot_at_a_mirror_turns_to_the_face(self):
        """WWIMF S2P7/P9: Evelin at the right-wall mirror, shot in profile from View-To-Entrance."""
        anchors = {**HALL, 'objects': [*HALL['objects'], {'id': 'wall-mirror', 'label': 'Wall Mirror', 'x': 0.98,
                                                          'y': 0.25, 'width_x': 0.02, 'depth_y': 0.1,
                                                          'facing_degrees_y': 270}]}
        refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': anchors}}
        p = panel(actor('Bride', 'ceremonial-path', gaze='her reflection in the wall-mirror'), scale='ECU',
                  ref='Hall-View-To-Entrance', drama_requirements={'shot_scale': 'ECU'})
        b = panel_blocking(p, None, refs.get)
        self.assertEqual(round(b.poses['Bride'].facing_deg), 90)
        # looking at her face from the mirror's side; mid-room, the center station's background matches the ECU
        self.assertEqual(b.suffix, 'View-Center-To-Left')


class HeldPropFocusTests(unittest.TestCase):
    """S2 P6: an MCU on the bouquet in the Bride's fist left her out of frame, and the bouquet floated."""

    def setUp(self):
        self.p = panel(actor('Groom', 'entrance-threshold', gaze='Wedding-Bouquet'),
                       actor('Bride', 'ceremonial-path', gaze='Groom', in_frame=False),
                       scale='MCU', drama_requirements={'shot_scale': 'MCU', 'focus_priority': {
                           'primary_target': 'Wedding-Bouquet', 'secondary_target': 'Groom'}})
        self.p['state']['props'] = [{'name': 'Wedding-Bouquet', 'position': "in the Bride's left fist above the path"}]

    def test_the_holder_is_put_in_frame(self):
        from lib.studio.screenwriter.enforce import frame_focus_holders
        frame_focus_holders({'panels': [self.p]}, {'panels': [self.p]})
        self.assertTrue(next(a for a in self.p['state']['actors'] if a['name'] == 'Bride')['in_frame'])

    def test_the_holder_is_the_subject(self):
        next(a for a in self.p['state']['actors'] if a['name'] == 'Bride')['in_frame'] = True
        b = panel_blocking(self.p, None, HALL_REFS.get)
        self.assertEqual(b.ots, 'Groom')
        self.assertAlmostEqual(b.camera.target[1], b.poses['Bride'].y * 15)

    def test_a_prop_at_the_secondary_targets_body_frames_them(self):
        """WWIMF S1P7: the ECU on the knife at Evelin's shoulder was computed on the Man who held it."""
        bride = next(a for a in self.p['state']['actors'] if a['name'] == 'Bride')
        bride['in_frame'] = True
        self.p['state']['props'][0]['position'] = "in the Bride's left fist against the Groom's lapel"
        self.assertEqual(_subject(self.p, panel_blocking(self.p, None, HALL_REFS.get).poses), 'Groom')

    def test_a_held_prop_is_no_landmark(self):
        """Run 2 S2 P6: the held bouquet matched the floor anchor 'wedding-bouquet'; the CU showed her back."""
        anchors = {**HALL, 'objects': [*HALL['objects'], {'id': 'wedding-bouquet', 'label': 'Wedding Bouquet',
                                                          'x': 0.5, 'y': 0.2, 'width_x': 0.02, 'depth_y': 0.02}]}
        refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': anchors}}
        p = panel(actor('Bride', 'hall-centre', gaze='the bare marble at [wedding-bouquet]'), scale='CU',
                  ref='Hall-View-Center-To-Entrance', drama_requirements={'focus_priority': {
                      'primary_target': 'Wedding-Bouquet', 'secondary_target': "Bride's hand"}})
        p['state']['props'] = [{'name': 'Wedding-Bouquet', 'position': "raised in the Bride's right hand"}]
        b = panel_blocking(p, None, refs.get)
        self.assertLess(b.camera.position[1], b.camera.target[1])  # looking up the hall at her face

    def test_a_prop_on_the_floor_has_no_holder(self):
        from lib.studio.positions import prop_holder
        state = {'actors': [{'name': 'Bride'}], 'props': [{'name': 'Wedding-Bouquet', 'position': 'on the marble'}]}
        self.assertIsNone(prop_holder(state, 'Wedding-Bouquet'))
        state['props'][0]['position'] = 'held by the Bride, ribbon trailing'
        self.assertEqual(prop_holder(state, 'Wedding-Bouquet'), 'Bride')


class DoorStateTests(unittest.TestCase):
    """Run 2 S2 P6-P7: views show the doors open; the sealed-doors panels copied the daylight doorway."""

    def setUp(self):
        doors = {'id': 'inner-double-doors', 'label': 'Inner Double Doors', 'x': 0.5, 'y': 0.0, 'z': 0.2,
                 'width_x': 0.167, 'depth_y': 0.067, 'height_m': 3, 'facing_degrees_y': 0, 'opens': 'double-inward',
                 'leaf_state': 'open'}
        self.refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': {
            **HALL, 'objects': [*HALL['objects'], doors]}}}

    def bride(self, door_position):
        p = panel(actor('Bride', 'hall-centre'), ref='Hall-View-Center-To-Entrance')
        p['state']['props'] = [{'name': 'Double-Doors', 'position': door_position}]
        return p

    def test_sealed_doors_override_the_open_establishing_look(self):
        from lib.studio.room_blocking import place_block, sketch_spec
        p = self.bride('sealed flush across the [inner-double-doors] opening')
        b = panel_blocking(p, None, self.refs.get)
        self.assertEqual(b.doors, (('inner-double-doors', 'closed'),))
        self.assertIn('Door [inner-double-doors] is closed in this shot', blocking_block(b))
        door = next(o for o in sketch_spec(b)['objects'] if o.get('id') == 'inner-double-doors')
        self.assertEqual(door['leaf_state'], 'closed')
        self.assertIn('is closed', place_block(p, None, self.refs.get))

    def test_a_door_as_the_views_show_it_or_unclear_changes_nothing(self):
        for text in ('both leaves swung open into the hall', 'was open, now slammed shut', 'the bare doorway'):
            with self.subTest(text=text):
                self.assertEqual(panel_blocking(self.bride(text), None, self.refs.get).doors, ())

    def test_a_door_key_is_no_door(self):
        p = self.bride('')
        p['state']['props'] = [{'name': 'Inner-Double-Doors-Key', 'position': 'locked in the drawer'}]
        self.assertEqual(panel_blocking(p, None, self.refs.get).doors, ())


class FacadeTests(unittest.TestCase):
    """Run 2 S1 P8: 'behind the doors' put the Groom inside the facade; the sketch was a grey frame."""

    def test_nobody_stands_inside_a_facade(self):
        from lib.studio.room_blocking import _seen
        anchors = {**PORTICO, 'objects': [
            *PORTICO['objects'],
            {'id': 'mansion-main-facade', 'label': 'Mansion Main Facade', 'x': 0.5, 'y': 0.99, 'z': 0.5,
             'width_x': 0.56, 'depth_y': 0.02, 'height_m': 14},
            {'id': 'mansion-entrance-double-doors', 'label': 'Mansion Entrance Double Doors', 'x': 0.5, 'y': 0.985,
             'z': 0.19, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2, 'facing_degrees_y': 0,
             'opens': 'double-inward', 'leaf_state': 'folded'}]}
        p = panel(actor('Groom', 'mansion-entrance-double-doors', 'behind', distance=0.5), ref='Portico-View-Primary',
                  scale='CU', drama_requirements={'focus_priority': {'primary_target': 'Groom'}})
        b = panel_blocking(p, None, portico_refs(anchors).get)
        self.assertLess(b.poses['Groom'].y * 35, 0.98 * 35)  # the facade's front face
        self.assertEqual(_seen(b.camera, b.poses, ['Groom'], b.room_m), 1)

    def test_whole_room_cladding_is_no_wall(self):
        from lib.studio.positions import solids
        cladding = {'objects': [{'id': 'wall-wood-panels', 'label': 'Wall Wood Panels', 'x': 0.5, 'y': 0.5,
                                 'width_x': 1.0, 'depth_y': 1.0}]}
        self.assertEqual(solids(cladding, (12, 15)), [])


class OverheadTests(unittest.TestCase):
    """Run 2 S2 P5: a chandelier 5.5 m up, above the frame, rendered just over the actors' heads like a crown."""

    def blocking(self, scale):
        chandelier = {'id': 'chandelier', 'label': 'Chandelier', 'x': 0.5, 'y': 0.5, 'z': 0.844,
                      'width_x': 0.1, 'depth_y': 0.067, 'height_m': 2.5}
        cladding = {'id': 'wall-wood-panels', 'label': 'Wall Wood Panels', 'x': 0.5, 'y': 0.5, 'z': 0.5,
                    'width_x': 1.0, 'depth_y': 1.0}
        refs = {**HALL_REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'anchor_points': {
            **HALL, 'objects': [*HALL['objects'], chandelier, cladding]}}}
        p = panel(actor('Bride', 'hall-centre'), scale=scale, ref='Hall-View-From-Right-Wall')
        return panel_blocking(p, None, refs.get)

    def test_a_chandelier_above_the_frame_is_not_drawn(self):
        from lib.studio.room_blocking import overhead_line
        line = overhead_line(self.blocking('CU'))
        self.assertIn('ceiling 8 m high', line)
        self.assertIn('outside this frame, do not draw: [chandelier]', line)
        self.assertNotIn('wall-wood-panels', line)

    def test_the_background_wall_has_its_distance(self):
        self.assertRegex(background_line(self.blocking('CU')), r'the image-left wall, \d+ m behind the subject')


# The Shekley sidewalk cafe, cut down: one table, no chair anchors.
CAFE = {'room_m': [20, 40], 'objects': [
    {'id': 'janets-table', 'label': 'Janets Table', 'x': 0.84, 'y': 0.38, 'width_x': 0.04, 'depth_y': 0.02,
     'height_m': 0.75}], 'zones': [{'id': 'cafe-passage-opening', 'x': 0.97, 'y': 0.44}]}


class UngroundedPlacementTests(unittest.TestCase):
    """A placement that reaches no anchor (an id from before a re-plan, a ring of people placed on each other) falls
    back to the anchor the position text sets the actor at (Shekley S1P3, S8P4-P13 had no blocking sketch)."""

    def test_a_ring_is_ungrounded_until_one_stands_on_an_anchor(self):
        ring = {'Stenton': {'relation': 'in-front-of', 'target': 'Zhanet'},
                'Zhanet': {'relation': 'in-front-of', 'target': 'Stenton'}}
        self.assertEqual(sorted(ungrounded(ring, CAFE)), ['Stenton', 'Zhanet'])
        self.assertEqual(ungrounded({**ring, 'Zhanet': {'anchor': 'janets-table'}}, CAFE), [])
        self.assertEqual(ungrounded({'Stenton': {'relation': 'at', 'target': 'Nobody'}}, CAFE), ['Stenton'])

    def test_the_ring_is_grounded_by_whoever_the_text_seats_at_the_table(self):
        poses = resolve(panel(
            actor('Stenton', relation='in-front-of', target='Zhanet', distance=0.58, posture='seated',
                  position='seated on a [bentwood-chairs] chair opposite Zhanet at [janets-table]'),
            actor('Zhanet', relation='in-front-of', target='Stenton', distance=0.48, posture='seated',
                  position='seated at [janets-table] nearest the roadway, opposite Stenton')), CAFE)
        self.assertEqual((poses['Zhanet'].anchor, poses['Zhanet'].source), ('janets-table', 'text'))
        self.assertEqual(poses['Stenton'].source, 'placement')  # still across the table from her
        s, z = (poses['Stenton'].x * 20, poses['Stenton'].y * 40), (poses['Zhanet'].x * 20, poses['Zhanet'].y * 40)
        self.assertLess(math.dist(s, z), 1.8)  # across a 0.8 m table, each seated past its edge
        table = next(o for o in CAFE['objects'] if o['id'] == 'janets-table')
        t = (table['x'] * 20, table['y'] * 40)
        self.assertLess((s[0] - t[0]) * (z[0] - t[0]) + (s[1] - t[1]) * (z[1] - t[1]), 0)  # the table between them

    def test_two_actors_of_one_name_never_loop_the_fallback(self):
        """Sevens.07 S5: two 'Arena-Attendant's with stale anchors spun the screenplay at 100% CPU for an hour."""
        import threading
        twin = actor('Arena-Attendant', 'gone-anchor', position='standing at [janets-table]')
        done = threading.Event()
        threading.Thread(target=lambda: (resolve(panel(twin, dict(twin)), CAFE), done.set()), daemon=True).start()
        self.assertTrue(done.wait(5))

    def test_an_anchor_the_place_lacks_falls_back_to_the_text(self):
        poses = resolve(panel(actor('Zhanet', 'bentwood-chairs', relation='on', posture='seated',
                                    position='seated at [janets-table] under the canopy')), CAFE)
        self.assertEqual((poses['Zhanet'].anchor, poses['Zhanet'].posture), ('janets-table', 'seated'))

    def test_an_anchor_the_text_only_aims_at_places_nobody(self):
        """S1P5: 'at [far-street-corner], toward [cafe-passage-opening]': the corner is gone, the opening is a heading."""
        self.assertEqual(resolve(panel(actor('Stenton', 'far-street-corner', position=(
            'stopped against the facade at [far-street-corner], toward [cafe-passage-opening]'))), CAFE), {})
