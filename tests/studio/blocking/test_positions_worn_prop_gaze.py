"""Positions worn prop gaze behavior."""
import unittest
from lib.studio.geometry.positions.prop_holders import prop_holder
from lib.studio.geometry.positions.positions import resolve


# The run's loft: three people in a line across the carpet, side-on to the entrance camera.
LOFT = {'room_m': [8, 9.5], 'room_height_m': 3, 'objects': [
    {'id': 'exit-doorway', 'label': 'Exit Doorway', 'x': 0.5, 'y': 0.0, 'width_x': 0.12, 'depth_y': 0.05,
     'height_m': 2.1, 'facing_degrees_y': 180}],
    'zones': [{'id': 'carpet-center', 'x': 0.5, 'y': 0.284}, {'id': 'carpet-side-edge', 'x': 0.288, 'y': 0.284}]}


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
