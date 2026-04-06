"""Prompts orientation behavior."""
import unittest
from lib.core.prompts import spell_orientation, visual_facings
from lib.studio.geometry.blocking.annotation import annotate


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
