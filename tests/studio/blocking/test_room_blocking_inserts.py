"""Room blocking inserts behavior."""
import unittest
from lib.studio.geometry.blocking.blocking import insert_prop, screen_device
from lib.studio.geometry.positions.prop_holders import prop_holder, worn_by
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from tests.support import ROOM_VIEWS, placement_actor as actor, placement_panel as panel


# The cargo hold of Hepin-7, cut down: Chen's chair at the far-wall desk, Guo's case to his right.
HOLD = {'room_m': [6, 8], 'room_height_m': 3, 'objects': [
    {'id': 'far-wall-workstation-desk', 'label': 'Workstation desk', 'x': 0.5, 'y': 0.94, 'width_x': 0.3,
     'depth_y': 0.08, 'height_m': 0.75, 'facing_degrees_y': 0},
    {'id': 'operator-chair', 'label': 'Operator chair', 'x': 0.5, 'y': 0.81, 'width_x': 0.08, 'depth_y': 0.06,
     'height_m': 0.82, 'facing_degrees_y': 180},
    {'id': 'seat-case', 'label': 'Improvised seat case', 'x': 0.63, 'y': 0.81, 'width_x': 0.08, 'depth_y': 0.05,
     'height_m': 0.45, 'facing_degrees_y': 180}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.06}, {'id': 'workstation-floor-zone', 'x': 0.5, 'y': 0.72}]}


HOLD_REFS = {f'Hold-{v}': {'type': 'Room', **({'anchor_points': HOLD} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


CHAIR = {'anchor': 'operator-chair', 'relation': 'on', 'posture': 'seated'}


def chen(gaze='', **extra):
    a = actor('Chen', gaze=gaze, posture='seated', position='seated on [operator-chair] facing the desk', **extra)
    a['placement'] = {**a['placement'], **CHAIR}
    return a


def shot(*actors, scale='ECU', primary='Checklist', props=(), **extra):
    p = panel(*actors, ref='Hold-View-From-Entrance', scale=scale, drama_requirements={
        'shot_scale': scale, 'focus_priority': {'primary_target': primary, 'secondary_target': None}}, **extra)
    p['state']['props'] = list(props)
    return p


CHECKLIST = {'name': 'Checklist', 'position': "resting flat on [far-wall-workstation-desk] under Chen's right hand"}


class InsertTests(unittest.TestCase):
    def test_a_prop_on_the_desk_is_an_insert_over_the_shoulder(self):
        """S2P2/P8: the checklist became a frontal portrait of Chen from the desk."""
        p = shot(chen('Checklist'), props=[CHECKLIST])
        self.assertEqual(insert_prop(p), 'Checklist')
        b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
        self.assertEqual((b.screen, b.insert), (('Checklist', 'Chen'), 'prop'))
        self.assertLess(b.camera.position[1], b.camera.target[1])  # looking the way he reads, toward the desk
        self.assertAlmostEqual(b.camera.target[2], 0.75)  # on the desktop
        self.assertIn('insert over Chen', blocking_block(b))

    def test_a_prop_on_its_stand_is_filmed_at_the_top_of_the_stand(self):
        """Prize-v2 S7P5: a close-up of the microphone beside Terry on his stage was filled by his back."""
        stage = {'id': 'stage', 'label': 'Stage platform', 'category': 'platform', 'x': 0.5, 'y': 0.7, 'width_x': 0.9,
                 'depth_y': 0.4, 'height_m': 0.9}
        stand = {'id': 'mic-stand', 'label': 'Microphone on stand', 'x': 0.58, 'y': 0.72, 'z': 0.55, 'width_x': 0.03,
                 'depth_y': 0.03, 'height_m': 1.5, 'placement': 'floor'}
        refs = {k: {**v, 'anchor_points': {**HOLD, 'objects': [stage, stand]}} if 'anchor_points' in v else v
                for k, v in HOLD_REFS.items()}
        p = shot(actor('Terry', 'workstation-floor-zone', gaze='Microphone'), scale='CU', primary='Microphone',
                 props=[{'name': 'Microphone', 'position': 'at [mic-stand], upright', 'state': 'resting'}])
        x, y, z = panel_blocking(p, None, refs.get, '16:9').camera.target
        self.assertAlmostEqual(x, 0.58 * 6, places=2)
        self.assertAlmostEqual(y, 0.72 * 8, places=2)
        self.assertGreater(z, 0.9 + 1.2)  # its head over the stage, not its foot
        p['state']['props'][0]['position'] = 'at [workstation-floor-zone], upright'
        self.assertTrue(panel_blocking(p, None, refs.get, '16:9').screen)  # a spot on the floor has no top

    def test_a_transliterated_monitor_is_a_screen(self):
        """S2P7: 'Ekran-Chenya' named no device word; the shot turned to Chen's face."""
        monitor = {'name': 'Ekran-Chenya', 'position': 'mounted on [far-wall-workstation-desk]',
                   'prop_change': 'displaying the terminal log'}
        p = shot(chen('Ekran-Chenya'), scale='CU', primary='Ekran-Chenya', props=[monitor])
        self.assertEqual(screen_device(p), 'Ekran-Chenya')
        b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
        self.assertLess(b.camera.position[1], b.camera.target[1])
        self.assertGreater(b.camera.target[2], 0.75)  # above the desktop, not on it

    def test_a_face_or_person_target_is_no_insert(self):
        self.assertIsNone(insert_prop(shot(chen(), primary="Chen's face", props=[CHECKLIST])))
        self.assertIsNone(insert_prop(shot(chen(), primary='Chen', props=[CHECKLIST])))
        self.assertIsNone(insert_prop(shot(chen(), scale='MS', props=[CHECKLIST])))

    def test_a_radio_in_a_pocket_is_filmed_from_the_front_at_the_chest(self):
        """S1P4: the radio in Lin's breast pocket; the camera framed his profile."""
        radio = {'name': 'Radio', 'position': "in L-N-Vey-M-N's right breast pocket",
                 'prop_change': 'screen showing 03-12'}
        lin = actor('L-N-Vey-M-N', 'workstation-floor-zone', gaze='Radio')
        self.assertEqual(worn_by({'actors': [lin], 'props': [radio]}, 'Radio'), 'L-N-Vey-M-N')
        b = panel_blocking(shot(lin, scale='CU', primary='Radio', props=[radio]), None, HOLD_REFS.get, '16:9')
        self.assertEqual(b.insert, 'worn')
        self.assertIsNone(b.ots)
        head = b.poses['L-N-Vey-M-N'].head_z
        self.assertLess(b.camera.target[2], head - 0.3)  # the chest, not the face
        self.assertIn("carried on L-N-Vey-M-N's body", blocking_block(b))

    def test_hyphenated_names_hold_props(self):
        state = {'actors': [{'name': 'L-N-Vey-M-N'}], 'props': [
            {'name': 'R', 'position': "in tactical chest pouch on L-N-Vey-M-N's vest"}]}
        self.assertEqual(prop_holder(state, 'R'), 'L-N-Vey-M-N')


class PointOfViewTests(unittest.TestCase):
    def test_over_their_own_shoulder_toward_an_anchor_looks_past_them(self):
        """S3P8: 'over Lin's shoulder toward the surf' was a frontal portrait."""
        lin = actor('Lin', 'workstation-floor-zone', gaze='[far-wall-workstation-desk]')
        p = shot(lin, scale='MS', primary='Lin', camera_position="over Lin's shoulder toward far-wall-workstation-desk")
        b = panel_blocking(p, None, HOLD_REFS.get, '16:9')
        pose = b.poses['Lin']
        self.assertLess(b.camera.position[1], pose.y * 8)  # behind him
        self.assertGreater(b.camera.target[1], pose.y * 8)  # looking past him at the desk
        self.assertIn('Point of view: past Lin', blocking_block(b))

    def test_watching_an_unplaced_target_looks_past_the_watcher(self):
        """S4P6: the crab beyond the breach was nobody in the panel; the camera looked at Lin."""
        lin = actor('Lin', 'workstation-floor-zone', gaze='[far-wall-workstation-desk]', posture='crouching')
        b = panel_blocking(shot(lin, scale='MS', primary='Krab-04471'), None, HOLD_REFS.get, '16:9')
        self.assertGreater(b.camera.target[1], b.poses['Lin'].y * 8)
        self.assertIn('toward Krab-04471', blocking_block(b))
