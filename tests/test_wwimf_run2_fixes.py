"""Defects from the second WWIMF.S01E01 run: a gaze at the dress a woman wears faced away from her (S1P8); Pass 2
described the Bride's face in a close-up the blocking framed on the Man and the render followed the text (S1P3);
the image model read `SIDE→gaze:Man,chest->Man,head->Man` as no direction and turned the Bride away from him."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.prompts import spell_orientation, visual_facings
from lib.studio.panel_lint import visual_issues
from lib.studio.positions import prop_holder, resolve
from lib.studio.room_blocking import annotate

# The run's loft: three people in a line across the carpet, side-on to the entrance camera.
LOFT = {'room_m': [8, 9.5], 'room_height_m': 3, 'objects': [
    {'id': 'exit-doorway', 'label': 'Exit Doorway', 'x': 0.5, 'y': 0.0, 'width_x': 0.12, 'depth_y': 0.05,
     'height_m': 2.1, 'facing_degrees_y': 180}],
    'zones': [{'id': 'carpet-center', 'x': 0.5, 'y': 0.284}, {'id': 'carpet-side-edge', 'x': 0.288, 'y': 0.284}]}
REFS = {'Loft-View-From-Entrance': {'type': 'Room', 'anchor_points': LOFT}}


def actor(name, anchor='', gaze='', chest='', relation='at', target='', distance=0, in_frame=True):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'chest_direction': chest,
            'vehicle_position': 'none', 'position': f'at [{anchor}]' if anchor else f'near {target}',
            'placement': {'anchor': anchor, 'relation': relation, 'target': target, 'distance_m': distance,
                          'posture': 'standing'}}


def panel(*actors, scale='MS', focus=None, props=()):
    return {'panel_index': 1, 'scale': scale, 'location_references': ['Loft-View-From-Entrance'],
            'drama_requirements': {'shot_scale': scale, 'focus_priority': focus or {}},
            'state': {'actors': list(actors), 'props': list(props)}}


class GazeAtWornPropTests(unittest.TestCase):
    def test_a_worn_dress_is_held_by_its_wearer(self):
        state = {'actors': [{'name': 'Evelin'}], 'props': [{'name': 'Green-Dress', 'position': "worn on Evelin's frame"}]}
        self.assertEqual(prop_holder(state, 'Green-Dress'), 'Evelin')

    def test_looking_at_the_dress_she_wears_faces_her(self):
        """S1P8: the Man cut Evelin's straps facing frame-right, away from her."""
        p = panel(actor('Man', 'carpet-center', gaze='Green-Dress'),
                  actor('Evelin', relation='left-of', target='Man', distance=0.6, gaze='Man'),
                  props=[{'name': 'Green-Dress', 'position': "worn on Evelin's frame at [carpet-center]"}])
        poses = resolve(p, LOFT)
        self.assertLess(poses['Evelin'].x, poses['Man'].x)
        self.assertEqual(poses['Man'].facing_deg, 270)  # toward -x: toward her
        self.assertEqual(poses['Man'].looks_at, 'Evelin')

    def test_a_gaze_at_nothing_placed_turns_the_body_to_whom_the_chest_faces(self):
        p = panel(actor('Man', 'carpet-center', gaze='the ceiling fan', chest='toward Evelin'),
                  actor('Evelin', 'carpet-side-edge', gaze='Man'))
        poses = resolve(p, LOFT)
        self.assertEqual(poses['Man'].facing_deg, 270)
        self.assertFalse(poses['Man'].looks_at)  # the eyeline still names nobody


class Pass2FrameLintTests(unittest.TestCase):
    P2 = {'panels': [{'panel_index': 3, 'visual_start': 'CU 50mm\nBride: frame-center FG, SIDE→gaze:Man,chest->Man,'
                                                        'head->Man, standing\nBG: far wall'}]}

    def test_an_actor_line_for_someone_the_blocking_does_not_draw_fails(self):
        issues = visual_issues(self.P2, None, 1, {3: ('Man', {'Bride', 'Evelin'})})
        texts = [i.message for i in issues]
        self.assertTrue(any('Bride' == i.character and 'does not frame them' in i.message for i in issues), texts)
        self.assertTrue(any('no ACTOR line for Man' in t for t in texts), texts)

    def test_a_variation_name_counts_as_the_subject_line(self):
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Evelin-Exposed-Corset: standing, gaze:mirror-zone'}]}
        self.assertEqual(visual_issues(p2, None, 1, {1: ('Evelin', set())}), [])

    def test_without_frames_only_pass_1a_flags_count(self):
        self.assertEqual(visual_issues(self.P2, None, 1), [])


class SpelledOrientationTests(unittest.TestCase):
    def test_the_computed_facing_names_the_frame_side(self):
        text = spell_orientation('Bride: frame-center FG, SIDE→gaze:Man,chest->Man,head->Man, standing',
                                 {'Bride': 'in profile, facing frame-right'})
        self.assertEqual(text, 'Bride: frame-center FG, in profile, facing frame-right, body and head turned toward '
                               'Man, eyes on Man, standing')

    def test_without_blocking_the_side_comes_from_the_targets_third(self):
        text = spell_orientation('Man: frame-right FG, SIDE→gaze:Bride,chest->Bride,head->Bride, standing\n'
                                 'Bride: frame-left MG, 3Q-REAR→gaze:Man,chest->exit-door,head->Man, standing')
        self.assertIn('Man: frame-right FG, in profile, facing frame-left, body and head turned toward Bride', text)
        self.assertIn('three-quarter from behind, body turned toward exit-door, head toward Man, eyes on Man', text)
        self.assertNotIn('→', text)

    def test_context_drops_what_is_out_of_frame(self):
        text = spell_orientation("Evelin: frame-center FG\nCONTEXT: Frame cuts at the collarbones with Cane below "
                                 "bottom edge; Man stands out of frame off frame-left.\nPROP: Cane")
        self.assertEqual(text, 'Evelin: frame-center FG\nPROP: Cane')
        self.assertEqual(spell_orientation('CONTEXT: Dutch tilt 10 degrees clockwise. Man is behind the camera.'),
                         'CONTEXT: Dutch tilt 10 degrees clockwise.')
        self.assertEqual(spell_orientation('CONTEXT: Cane leans below the edge of the table; rain outside.'),
                         'CONTEXT: Cane leans below the edge of the table; rain outside.')

    def test_annotate_stores_the_facing_of_drawn_faces_only(self):
        p = panel(actor('Man', 'carpet-center', gaze='Evelin'), actor('Evelin', 'carpet-side-edge', gaze='Man'),
                  scale='CU', focus={'primary_target': 'Man'})
        annotate([{'scene_id': 1, 'location': 'Loft', 'panels': [p]}], REFS.get)
        facings = visual_facings(p)
        self.assertEqual(facings, {'Man': 'in profile, facing frame-left'})
        self.assertNotIn('frame_facing', p['state']['actors'][1])  # off this close-up: not drawn


if __name__ == '__main__':
    unittest.main()
