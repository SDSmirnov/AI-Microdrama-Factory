"""Room blocking held prop behavior."""
import unittest
from lib.studio.geometry.blocking.room_model import _subject
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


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
        from lib.studio.geometry.positions.prop_holders import prop_holder
        state = {'actors': [{'name': 'Bride'}], 'props': [{'name': 'Wedding-Bouquet', 'position': 'on the marble'}]}
        self.assertIsNone(prop_holder(state, 'Wedding-Bouquet'))
        state['props'][0]['position'] = 'held by the Bride, ribbon trailing'
        self.assertEqual(prop_holder(state, 'Wedding-Bouquet'), 'Bride')
