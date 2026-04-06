"""Unit B: camera_side/camera_anchor schema fields + named camera-text cue fallbacks."""
import unittest
from pathlib import Path

from lib.core import schemas, utils
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.view_choice import _look_past, _wants_landmark, facing_view, requested_view
from lib.studio.geometry.blocking.camera_rig import _named_camera
from lib.studio.geometry.blocking.camera_cues import (
    is_looked_at_anchor_mention, is_off_frame_mention, is_profile_request, is_rear_request,
)


def token_span(text, token):
    return next(span for tok, span in utils.anchor_token_spans(text) if tok == token)


class SchemaAndPromptTests(unittest.TestCase):
    def test_pass1b_has_camera_side_and_camera_anchor(self):
        props = schemas.PASS1B_SCHEMA['properties']['panels']['items']['properties']
        self.assertEqual(props['camera_side']['enum'], ['front', 'profile', 'rear', 'any'])
        self.assertEqual(props['camera_anchor']['type'], 'string')
        required = schemas.PASS1B_SCHEMA['properties']['panels']['items']['required']
        self.assertIn('camera_side', required)
        self.assertIn('camera_anchor', required)

    def test_pass1b_prompt_explains_both_fields_and_every_side_value(self):
        text = Path('lib/prompting/vertical_9_16_generic/pass1b_disposition.md').read_text(encoding='utf-8')
        for word in ('camera_side', 'camera_anchor', 'front', 'profile', 'rear', 'any'):
            self.assertIn(word, text)


class CameraCueHelperTests(unittest.TestCase):
    def test_rear_request_phrases(self):
        for text in ('from behind him, toward [far-zone]', 'behind her at [door]', 'his back to the lens',
                     'back to the camera', 'rear shot from [door]'):
            with self.subTest(text=text):
                self.assertTrue(is_rear_request(text))
        for text in ('from the front', 'near entrance-door, looking toward [far-zone]', 'behind the table'):
            with self.subTest(text=text):
                self.assertFalse(is_rear_request(text))

    def test_profile_request_phrases(self):
        self.assertTrue(is_profile_request('profile two-shot from the entrance'))
        self.assertTrue(is_profile_request('Anna in profile'))
        self.assertFalse(is_profile_request('profiles of the crowd'))
        self.assertFalse(is_profile_request('near entrance-door'))

    def test_off_frame_mention_is_per_name_scoped(self):
        text = ("at zone-coffee-table-front, Janet-Marie-Patzig's face in the armchair, "
                'Stanton-Frelaine out of frame beyond')
        self.assertTrue(is_off_frame_mention(text, 'Stanton-Frelaine'))
        self.assertFalse(is_off_frame_mention(text, 'Janet-Marie-Patzig'))
        for phrase in ('off-screen behind the desk', 'not visible in the dark', 'unseen past the door',
                       'out of shot'):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_off_frame_mention(f'Stanton-Frelaine {phrase}', 'Stanton-Frelaine'))
        self.assertFalse(is_off_frame_mention('Stanton-Frelaine behind the desk', 'Stanton-Frelaine'))

    def test_looked_at_anchor_phrases_use_the_token_span(self):
        cases = [
            ('from the roadway, looking toward near-facade at Janet', 'near-facade', True),
            ('from the roadway, looking toward [near-facade] at Janet', 'near-facade', True),
            ('from near-facade, looking at Janet', 'near-facade', False),
            ('at [near-wall], looking toward [far-wall]', 'near-wall', False),
            ('at [near-wall], looking toward [far-wall]', 'far-wall', True),
            ('looking across at [cafe-facade] from [right-wall]', 'cafe-facade', True),
            ('looking across at [cafe-facade] from [right-wall]', 'right-wall', False),
            ('looking at the [far-wall]', 'far-wall', True),
            ('facing past [far-wall]', 'far-wall', True),
            ('beyond [far-wall]', 'far-wall', True),
            ('standing near [near-wall]', 'near-wall', False),
            # a clause longer than 30 characters still recognizes the cue right before the anchor
            ('from the roadway beside the old stone wall and the black lamppost, looking toward near-facade at Janet',
             'near-facade', True),
            # the last comma/semicolon starts a fresh clause
            ('looking toward [near-wall]; standing by [far-wall]', 'far-wall', False),
        ]
        for text, token, expected in cases:
            with self.subTest(text=text, token=token):
                self.assertEqual(is_looked_at_anchor_mention(text, token_span(text, token)), expected)
        spaced = 'Looking Toward [Near-Facade]'
        start = spaced.index('[Near-Facade]')
        self.assertTrue(is_looked_at_anchor_mention(spaced, (start, start + len('[Near-Facade]'))))

    def test_looked_at_anchor_accepts_a_match_object(self):
        text = 'looking toward near-facade at Janet'
        token_span_ = (text.index('near-facade'), text.index('near-facade') + len('near-facade'))
        self.assertTrue(is_looked_at_anchor_mention(text, token_span_))


STREET = {
    'room_m': [20, 40],
    'objects': [
        {'id': 'roadway', 'x': 0.5, 'y': 0.5, 'width_x': 0.5, 'depth_y': 1.0, 'placement': 'floor'},
        {'id': 'cafe-sidewalk', 'x': 0.78, 'y': 0.5, 'width_x': 0.06, 'depth_y': 1.0, 'placement': 'floor'},
        {'id': 'near-facade', 'x': 0.97, 'y': 0.5, 'width_x': 0.06, 'depth_y': 1.0, 'height_m': 12},
    ],
    'zones': [],
}
LOOKUP = {f'Street-{s}': {'type': 'Outdoor'} for s in (
    'View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}.get


class CameraFieldTests(unittest.TestCase):
    def _requested(self, camera_position, camera_anchor=None):
        panel = {'panel_index': 2, 'camera_position': camera_position,
                 'drama_requirements': {'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Janet'}},
                 'state': {'actors': [{'name': 'Janet', 'in_frame': True}]}}
        if camera_anchor is not None:
            panel['camera_anchor'] = camera_anchor
        poses = {'Janet': Pose(0.84, 0.38, 0, 'seated', None, 'placement')}
        return requested_view(panel, 'View-Primary', poses, 'Street', LOOKUP, STREET)

    def test_camera_anchor_field_supplies_the_camera_spot_over_text(self):
        # the text names only an anchor it looks toward; the field names where the camera stands
        self.assertIsNone(self._requested('looking toward [near-facade] at Janet', camera_anchor=''))
        self.assertIsNotNone(self._requested('looking toward [near-facade] at Janet', camera_anchor='cafe-sidewalk'))
        # a nonempty field wins even when the text names another spot
        self.assertEqual(self._requested('from the roadway, looking toward near-facade at Janet',
                                        camera_anchor='cafe-sidewalk'),
                         self._requested('from [cafe-sidewalk]', camera_anchor='cafe-sidewalk'))

    def test_named_camera_reads_camera_anchor_field_first(self):
        anchors = {'room_m': [10, 10], 'objects': [
            {'id': 'near-wall', 'x': 0.5, 'y': 0.0},
            {'id': 'bar-counter', 'x': 0.5, 'y': 0.3}], 'zones': []}
        panel = {'camera_position': 'at [near-wall]', 'camera_anchor': 'bar-counter'}
        x, y, _ = _named_camera(panel, anchors, (10, 10), (5.0, 8.0, 1.2), (0, 1), 4.7)
        self.assertAlmostEqual(x, 5.0)
        self.assertAlmostEqual(y, 3.5)
        # empty field falls back to the text
        panel = {'camera_position': 'at [near-wall]', 'camera_anchor': ''}
        _, y, _ = _named_camera(panel, anchors, (10, 10), (5.0, 8.0, 1.2), (0, 1), 4.7)
        self.assertLess(y, 1.0)

    def test_wants_landmark_rear_field_wins_over_text(self):
        anchors = {'room_m': [10, 10], 'objects': [], 'zones': [
            {'id': 'far-zone', 'x': 0.5, 'y': 0.9}, {'id': 'near-zone', 'x': 0.5, 'y': 0.1}]}
        pose = Pose(0.5, 0.5, 180, 'standing', None, 'placement', landmark=(0.5, 0.9))

        def wants(text, **fields):
            return _wants_landmark({'camera_position': text, **fields}, pose, anchors)

        self.assertTrue(wants('from behind him, toward [near-zone]'))
        self.assertTrue(wants('from behind him, toward [near-zone]', camera_side='any'))
        self.assertFalse(wants('from behind him, toward [near-zone]', camera_side='front'))
        self.assertFalse(wants('from behind him, toward [near-zone]', camera_side='profile'))
        self.assertTrue(wants('at [near-zone]', camera_side='rear'))
        self.assertTrue(wants('from behind him', camera_anchor='near-zone'))
        self.assertFalse(wants('from behind him, toward [near-zone]', camera_anchor='far-zone'))

    def test_look_past_rear_field_wins_over_text(self):
        anchors = {'room_m': [10, 10], 'objects': [], 'zones': [
            {'id': 'far-zone', 'x': 0.5, 'y': 0.9}]}
        poses = {'Ann': Pose(0.5, 0.5, 180, 'standing', None, 'placement', landmark=(0.5, 0.9))}

        def look(text, **fields):
            return _look_past({'camera_position': text, **fields}, 'Ann', poses, anchors)

        self.assertIsNotNone(look('toward [far-zone]', camera_side='rear'))
        self.assertIsNone(look('toward [far-zone]', camera_side='front'))
        self.assertIsNotNone(look('from behind him, toward [far-zone]'))
        self.assertIsNone(look('from behind him, toward [far-zone]', camera_side='front'))
        # no rear phrase and no rear field: no look past
        self.assertIsNone(look('at [far-zone]'))

    def test_dialogue_profile_field_wins_over_text(self):
        poses = {'Ann': Pose(0.45, 0.5, 90, 'standing', None, 'placement'),
                 'Max': Pose(0.55, 0.5, 270, 'standing', None, 'placement')}
        views = {f'Cafe-{s}': {'name': s} for s in ('View-From-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall')}
        anchors = {'room_m': [10, 4], 'objects': [], 'zones': []}

        def view(text, **fields):
            p = {'panel_index': 1, 'camera_position': text, 'scale': 'MCU', **fields,
                 'drama_requirements': {'shot_scale': 'MCU', 'focus_priority': {'primary_target': 'Ann'}},
                 'state': {'actors': [{'name': 'Ann', 'in_frame': True}, {'name': 'Max', 'in_frame': True}]}}
            return facing_view(p, 'View-From-Entrance', poses, 'Cafe', views.get, anchors)

        self.assertEqual(view('', camera_side='profile'), 'View-From-Entrance')
        self.assertEqual(view('profile two-shot from the entrance', camera_side='front'), 'View-From-Right-Wall')


