"""Room blocking camera turns behavior."""
import dataclasses
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.view_choice import _group
from lib.studio.geometry.blocking.in_frame import _hidden
from lib.studio.geometry.blocking.background_lines import background_line
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.sketch_specs import sketch_spec
from tests.support import PORTICO, ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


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
