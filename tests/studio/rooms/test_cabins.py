"""A cabin people stand in (furnishing_rules.CABIN): named, planned deep enough, its doors in its own walls, and a close
shot never sees its occupant through an opaque wall (view_choice.open_view)."""
import copy
import unittest

from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.render3d.lens_lines import walls_in
from lib.studio.geometry.blocking.view_choice import open_view
from lib.studio.geometry.blocking.camera_rig import panel_camera
from lib.studio.geometry.rooms.furnishing_rules import glazed
from lib.studio.geometry.rooms.room_models import classify_object, is_cabin
from lib.studio.geometry.rooms.plan_issues import _cabin_issues, validate_plan
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

ROOM = [6.0, 6.0]


def booth(**extra):
    """1 x 1 m at the middle of the far side: solid back (far wall side) and sides, a glass door toward the entrance."""
    return {'id': 'phone-booth', 'label': 'Telephone booth', 'placement': 'floor', 'x': 0.5, 'y': 0.75, 'z': 0.0, 'width_x': 1 / 6,
            'depth_y': 1 / 6, 'height_m': 2.3, 'facing_degrees_y': 0,
            'custom_shape': {'dims_m': [1.0, 1.0, 2.3], 'operations': [
                {'type': 'box', 'x': 0.0, 'y': 0.47, 'z': 0.0, 'w': 1.0, 'd': 0.06, 'h': 2.3},
                {'type': 'box', 'x': -0.47, 'y': 0.0, 'z': 0.0, 'w': 0.06, 'd': 1.0, 'h': 2.3},
                {'type': 'box', 'x': 0.47, 'y': 0.0, 'z': 0.0, 'w': 0.06, 'd': 1.0, 'h': 2.3},
                {'type': 'box', 'x': 0.0, 'y': -0.47, 'z': 0.0, 'w': 1.0, 'd': 0.06, 'h': 2.3, 'tone': 'glass'},
                {'type': 'box', 'x': 0.0, 'y': 0.0, 'z': 2.25, 'w': 1.0, 'd': 1.0, 'h': 0.05}]}} | extra


DOOR = {'id': 'phone-booth-door', 'label': 'Booth door', 'x': 0.5, 'y': 0.75 - 0.5 / 6, 'z': 0.0, 'width_x': 0.13,
        'depth_y': 0.0, 'height_m': 2.1, 'opens': 'hinged', 'hinge_side': 'left', 'leaf_state': 'closed'}
ANCHORS = {'room_m': ROOM, 'room_height_m': 3.0, 'objects': [
    {'id': 'entrance-door', 'label': 'Entrance door', 'x': 0.5, 'y': 0.0, 'z': 0.0, 'width_x': 0.15, 'depth_y': 0.0,
     'height_m': 2.1, 'opens': 'hinged', 'hinge_side': 'left', 'leaf_state': 'closed'},
    booth(), DOOR], 'zones': [{'id': 'phone-booth-inside', 'label': 'Inside the booth', 'x': 0.5, 'y': 0.75}]}


class NamingTests(unittest.TestCase):
    def test_a_cabin_is_its_own_shape_not_a_seat_or_a_phone(self):
        for label in ('Telephone booth', 'Phone booths row', 'Ticket booth', 'Shower cabin', 'Lift car', 'Kiosk'):
            item = {'id': label.lower().replace(' ', '-'), 'label': label}
            self.assertTrue(is_cabin(item), label)
            self.assertEqual(classify_object(item), 'generic', label)

    def test_a_restaurant_booth_stays_a_seat(self):
        for label in ('Corner booth', 'Booth seating', 'Log cabin'):
            self.assertFalse(is_cabin({'id': label.lower().replace(' ', '-'), 'label': label}), label)
        self.assertEqual(classify_object({'id': 'corner-booth', 'label': 'Corner booth'}), 'sofa')

    def test_a_cabins_door_is_a_door_not_a_phone(self):
        for oid in ('phone-booth-door', 'shower-cabin-door'):
            self.assertFalse(is_cabin({'id': oid}), oid)
            self.assertEqual(classify_object({'id': oid}), 'door', oid)


class PlanTests(unittest.TestCase):
    def test_a_cabin_door_is_in_its_own_wall_not_a_partition_across_the_room(self):
        spec = build_sketch_spec(ANCHORS, [], {})
        self.assertFalse([o['id'] for o in spec['objects'] if 'partition' in o['id']])
        self.assertEqual(validate_plan(ANCHORS, spec), [])  # its zone stands in it, its door is reached

    def test_a_shallow_shapeless_cabin_with_its_door_off_it_is_named(self):
        a = copy.deepcopy(ANCHORS)
        a['objects'][1] = booth(depth_y=0.09, custom_shape=None)
        a['objects'][2]['y'] = 0.5
        issues = _cabin_issues(a, build_sketch_spec(a, [], {}), *ROOM)
        self.assertEqual(len(issues), 3, issues)
        self.assertIn('custom_shape', issues[0])
        self.assertIn('0.54 m deep', issues[1])
        self.assertIn('phone-booth-door stands at x=3.00 m, y=3.00 m', issues[2])


VIEWS = {f'Room-{s}': {'name': s} for s in ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall',
                                             'View-From-Right-Wall')}


def close(name='Max'):
    return {'panel_index': 1, 'scale': 'CU', 'state': {'actors': [{'name': name, 'in_frame': True}]},
            'drama_requirements': {'focus_priority': {'primary_target': name}}}


class OpenViewTests(unittest.TestCase):
    max_on_phone = {'Max': Pose(0.5, 0.75, 180, 'standing', 'phone-booth-inside', 'placement')}  # faces the phone

    def test_the_face_through_the_back_panel_stays_for_the_cut(self):
        """Shekley S2: turned to the glass door behind him, the CU on the man at the phone filmed his nape."""
        self.assertEqual(open_view(close(), 'View-To-Entrance', self.max_on_phone, 'Room', VIEWS.get, ANCHORS),
                         'View-To-Entrance')

    def test_the_face_through_a_side_wall_turns_to_the_glass(self):
        max_at_side = {'Max': Pose(0.5, 0.75, 90, 'standing', 'phone-booth-inside', 'placement')}  # faces the right side
        self.assertEqual(open_view(close(), 'View-From-Right-Wall', max_at_side, 'Room', VIEWS.get, ANCHORS),
                         'View-From-Entrance')

    def test_a_view_through_glass_stays(self):
        self.assertEqual(open_view(close(), 'View-From-Entrance', self.max_on_phone, 'Room', VIEWS.get, ANCHORS),
                         'View-From-Entrance')

    def test_a_wide_shot_is_not_turned(self):
        self.assertEqual(open_view(close() | {'scale': 'WS'}, 'View-To-Entrance', self.max_on_phone, 'Room',
                                   VIEWS.get, ANCHORS), 'View-To-Entrance')

    def test_walled_on_every_side_keeps_the_view_and_says_so(self):
        a = copy.deepcopy(ANCHORS)
        a['objects'][1]['custom_shape']['operations'][3].pop('tone')
        max_at_side = {'Max': Pose(0.5, 0.75, 90, 'standing', 'phone-booth-inside', 'placement')}
        with self.assertLogs('lib.studio.geometry.blocking.view_choice', 'INFO'):
            self.assertEqual(open_view(close(), 'View-From-Right-Wall', max_at_side, 'Room', VIEWS.get, a),
                             'View-From-Right-Wall')



class GlazedDoorTests(unittest.TestCase):
    """Shekley S2: the booth doors drew as solid leaves over the man inside; the cabin's shape glazes its door."""

    def doors(self, anchors):
        return {o['id']: o.get('glazed', False) for o in build_sketch_spec(anchors, [], {})['objects']
                if o['category'] == 'door'}

    def test_a_cabins_door_takes_its_glass_and_a_glass_door_its_name(self):
        self.assertEqual(self.doors(ANCHORS), {'entrance-door': False, 'phone-booth-door': True})
        glass = {**ANCHORS['objects'][0], 'id': 'glass-entrance-door'}
        self.assertTrue(glazed(glass, ANCHORS, ROOM))

    def test_an_opaque_cabin_keeps_a_solid_door(self):
        solid = copy.deepcopy(ANCHORS)
        for op in solid['objects'][1]['custom_shape']['operations']:
            op.pop('tone', None)
        self.assertFalse(self.doors(solid)['phone-booth-door'])

    def test_a_lens_looks_through_the_glass_front_not_over_the_roof(self):
        """Shekley S2P3: a close shot of the man in the booth rose over its glass front to the roof."""
        poses = {'Ann': Pose(0.5, 0.75, 180, 'standing', 'phone-booth-inside', 'test')}
        for scale in ('CU', 'MS'):
            panel = {'panel_index': 1, 'scale': scale, 'camera_position': '',
                     'location_references': ['Room-View-From-Entrance'],
                     'state': {'actors': [{'name': 'Ann', 'visual_ref': 'Ann', 'in_frame': True,
                                           'placement': {'anchor': 'phone-booth-inside'}}]},
                     'drama_requirements': {'focus_priority': {'primary_target': 'Ann'}}}
            camera = panel_camera(panel, 'View-From-Entrance', poses, ROOM, 3.0, (16, 9), ANCHORS)[0]
            self.assertLess(camera.position[2], 1.7, scale)

    def test_the_back_wall_is_struck_for_the_face(self):
        """Shekley S2P1/P3: the CU at the phone moved round to his nape, the MS rose over the booth to its roof."""
        poses = {'Ann': Pose(0.5, 0.75, 0, 'standing', 'phone-booth-inside', 'test')}  # faces the back panel
        spec = build_sketch_spec(ANCHORS, [], {})
        booth_obj = next(o for o in spec['objects'] if o['id'] == 'phone-booth')
        for scale in ('CU', 'MS'):
            panel = {'panel_index': 1, 'scale': scale, 'camera_position': '',
                     'state': {'actors': [{'name': 'Ann', 'in_frame': True,
                                           'placement': {'anchor': 'phone-booth-inside'}}]},
                     'drama_requirements': {'focus_priority': {'primary_target': 'Ann'}}}
            camera = panel_camera(panel, 'View-To-Entrance', poses, ROOM, 3.0, (9, 16), ANCHORS)[0]
            self.assertGreater(camera.position[1], 4.5, scale)  # before her face, past the back panel
            self.assertLess(camera.position[2], 1.7, scale)
            self.assertTrue(walls_in(booth_obj, camera.position, camera.target), scale)

    def test_a_lens_through_the_glass_strikes_nothing(self):
        booth_obj = next(o for o in build_sketch_spec(ANCHORS, [], {})['objects'] if o['id'] == 'phone-booth')
        self.assertFalse(walls_in(booth_obj, (3.0, 1.0, 1.6), (3.0, 4.5, 1.6)))

