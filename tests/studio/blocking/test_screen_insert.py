"""Screen inserts: over the reader's shoulder onto a phone, laptop, monitor or car display."""
import math
import unittest


from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_body, car_prompt
from lib.studio.geometry.blocking.blocking import screen_device
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking

OFFICE = {'room_m': [6, 5], 'room_height_m': 3, 'objects': [
    {'id': 'desk', 'label': 'Desk', 'x': 0.5, 'y': 0.7, 'z': 0.25, 'width_x': 0.3, 'depth_y': 0.15},
    {'id': 'desk-monitor', 'label': 'Desk Monitor', 'x': 0.5, 'y': 0.76, 'z': 0.38, 'width_x': 0.1, 'depth_y': 0.02}],
    'zones': [{'id': 'front-of-desk', 'x': 0.5, 'y': 0.55}, {'id': 'window-corner', 'x': 0.15, 'y': 0.3}]}
VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
         'View-Center-To-Far', 'View-Center-To-Entrance', 'View-By-Far-Wall', 'View-By-Entrance')
REFS = {f'Office-{v}': {'type': 'Room', **({'anchor_points': OFFICE} if v == 'View-From-Entrance' else {})}
        for v in VIEWS}


def actor(name, anchor, gaze='', in_frame=True, posture='standing', **extra):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'placement': {'anchor': anchor, 'relation': 'at', 'target': '', 'distance_m': 0, 'posture': posture},
            **extra}


def panel(*actors, scale='CU', primary='', secondary='', composition='Centered', props=(), ref='Office-View-From-Entrance'):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref],
            'drama_requirements': {'shot_scale': scale, 'composition_style': composition, 'focus_priority': {
                'primary_target': primary, 'secondary_target': secondary}},
            'state': {'actors': list(actors), 'props': list(props)}}


def looks_at(camera, point) -> float:
    """Cosine between the camera axis and the direction to `point` (1 = dead centre)."""
    f = [t - p for t, p in zip(camera.target, camera.position)]
    v = [q - p for q, p in zip(point, camera.position)]
    return sum(a * b for a, b in zip(f, v)) / (math.hypot(*f) * math.hypot(*v))


class DetectionTests(unittest.TestCase):
    def test_the_primary_target_names_a_screen(self):
        self.assertEqual(screen_device(panel(primary="the text message on Max's phone")),
                         "the text message on Max's phone")

    def test_a_reaction_shot_is_the_face(self):
        self.assertIsNone(screen_device(panel(primary='Max', secondary="Max's phone")))

    def test_an_over_the_shoulder_reads_its_secondary_screen(self):
        self.assertEqual(screen_device(panel(primary='Max', secondary='Laptop-Screen', composition='Over-the-shoulder')),
                         'Laptop-Screen')

    def test_a_word_inside_another_is_no_held_prop(self):
        from lib.studio.geometry.positions.prop_holders import holder_of
        state = {'actors': [{'name': 'Max'}], 'props': [{'name': 'pen', 'position': "in Max's right hand"}]}
        self.assertIsNone(holder_of(state, 'the open laptop', ['Max']))
        self.assertEqual(holder_of(state, "Max's pen", ['Max']), 'Max')

    def test_compounds_and_wide_shots_are_not_screens(self):
        for target in ('TV-Camera', 'the display-shelving-wall', 'Bride at screen-left',
                       "Chen-Dajie's profile in front of swarm-map-monitors",  # CRAB S2: a face against the screens
                       "Chen-Dajie's impassive eyes bathed in green monitor light"):
            with self.subTest(target=target):
                self.assertIsNone(screen_device(panel(primary=target)))
        self.assertIsNone(screen_device(panel(primary='Phone', scale='WS')))


class RoomScreenTests(unittest.TestCase):
    def test_a_held_phone_is_read_over_the_shoulder(self):
        p = panel(actor('Max', 'front-of-desk', gaze='the phone screen'), primary="the message on Max's phone",
                  props=[{'name': 'Phone', 'position': "in Max's right hand at chest height"}])
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(b.screen, ("the message on Max's phone", 'Max'))
        self.assertEqual(b.ots, 'Max')
        pose = b.poses['Max']
        hx, hy = pose.x * 6, pose.y * 5
        rad = math.radians(pose.facing_deg)
        face = (math.sin(rad), -math.cos(rad))
        cam = b.camera.position
        self.assertLess((cam[0] - hx) * face[0] + (cam[1] - hy) * face[1], 0)  # behind him
        self.assertGreater(cam[2], pose.head_z)
        self.assertLess(b.camera.target[2], pose.head_z - 0.2)
        self.assertIn('Shot size: screen insert over', blocking_block(b))

    def test_a_monitor_on_the_desk_is_the_screen(self):
        p = panel(actor('Max', 'front-of-desk', gaze='[desk-monitor]', posture='seated'),
                  primary='the desk-monitor', scale='MCU')
        b = panel_blocking(p, None, REFS.get)
        monitor = (0.5 * 6, 0.76 * 5, 0.38 * 3)
        self.assertGreater(looks_at(b.camera, monitor), 0.999)
        self.assertLess(b.camera.position[1], 0.55 * 5)  # behind his back
        self.assertEqual(b.suffix, 'View-Center-To-Far')  # the depth station nearest the camera (2.5 m to its 2.4 m)


class CarScreenTests(unittest.TestCase):
    def car(self, primary, props=()):
        return {'panel_index': 1, 'scale': 'CU', 'camera_position': '', 'location_references': ['Black-SUV-Interior-To-Entrance'],
                'references': ['Driver', 'Girl'],
                'drama_requirements': {'shot_scale': 'CU', 'focus_priority': {'primary_target': primary}},
                'state': {'actors': [
                    {'name': 'Driver', 'visual_ref': 'Driver', 'position': "in the driver's seat", 'in_frame': True,
                     'gaze_target': 'road', 'vehicle_position': 'driver'},
                    {'name': 'Girl', 'visual_ref': 'Girl', 'position': 'in the rear right seat', 'in_frame': True,
                     'gaze_target': 'her phone', 'vehicle_position': 'rear-right'}], 'props': list(props)}}

    def test_a_phone_in_the_back_seat(self):
        p = self.car("the Girl's phone screen", [{'name': 'Phone', 'position': "in the Girl's hands"}])
        b = vg.panel_blocking(p, None, {'Black-SUV-Exterior': {'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}}.get)
        self.assertEqual(b.shot, 'screen-rear-right')
        hx, hy, hz = car_body.head_point('rear-right', b.body, b.side)
        self.assertLess(b.camera.position[1], hy)
        self.assertLess(b.camera.target[2], hz)
        self.assertIn('Shot size: screen insert over', car_prompt.blocking_block(b))

    def test_a_held_prop_over_the_riders_shoulder(self):
        """Sevens S1P2: 'over Frelaine's shoulder onto his hands and revolver' became a mirror two-shot, the revolver
        under the front seatback; the screen insert's lens then sat in his shoulder."""
        p = self.car('Girl', [{'name': 'Revolver', 'position': 'in Girl right hand, cylinder open'}])
        p['scale'] = p['drama_requirements']['shot_scale'] = 'MS'
        p['drama_requirements'].update(composition_style='Over-the-shoulder',
                                       focus_priority={'primary_target': 'Girl', 'secondary_target': 'Revolver'})
        lookup = {'Black-SUV-Exterior': {'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}}.get
        b = vg.panel_blocking(p, None, lookup)
        self.assertEqual(b.shot, 'held-rear-right')
        hx, hy, hz = car_body.head_point('rear-right', b.body, b.side)
        x, _, z = b.camera.position
        self.assertGreater(hx - x, 0.25)  # inward of the near shoulder (~0.17 m off the head), not inside it
        self.assertGreater(z, hz)
        self.assertIn("over Girl's shoulder onto Revolver in their hands", car_prompt.blocking_block(b))
        p['drama_requirements']['composition_style'] = 'Centered'
        self.assertNotEqual(vg.panel_blocking(p, None, lookup).shot, 'held-rear-right')
        # the shot is on someone outside, the Waiter crossing the line of fire (Sevens.07 S2P5)
        p['drama_requirements'].update(composition_style='Over-the-shoulder',
                                       focus_priority={'primary_target': 'Waiter', 'secondary_target': 'Revolver'})
        p['state']['actors'].append({'name': 'Waiter', 'in_frame': True, 'vehicle_position': 'outside'})
        self.assertNotEqual(vg.panel_blocking(p, None, lookup).shot, 'held-rear-right')

    def test_the_dashboard_display(self):
        p = self.car('the navigator on the dashboard display')
        p['state']['actors'][0]['gaze_target'] = 'the navigator'
        b = vg.panel_blocking(p, None, {'Black-SUV-Exterior': {'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}}.get)
        self.assertEqual(b.shot, 'screen-dash-driver')
        self.assertAlmostEqual(b.camera.target[0], 0.0)  # the centre display
        self.assertIn('Shot size: screen insert over', car_prompt.blocking_block(b))


