"""Beds, sofas and sides, from the Eagan (Learning E02) sketches: a body laid with its head at the bed's foot, a gurney
whose facing said its head, a sofa along the left wall that sat two people at its centre, ends swapped across a cut,
an arm around her back from the side she was not on, and rooms requested with no type."""
import unittest


from lib.studio.continuity import ledger
from lib.studio.geometry.positions import seating
from lib.studio.geometry.positions.positions import Pose, resolve
from lib.studio.geometry.blocking.people_lines import _side
from lib.studio.geometry.rooms.plan_issues import validate_plan
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.screenwriter.cast import requested_casting

# Martin-Home: the double bed's headboard against the image-right wall, its foot (facing 270) toward the room.
BEDROOM = {'room_m': [5.0, 6.0], 'room_height_m': 2.7, 'zones': [], 'objects': [
    {'id': 'double-bed', 'label': 'Double Bed', 'x': 0.78, 'y': 0.35, 'width_x': 0.4, 'depth_y': 0.27,
     'height_m': 0.55, 'facing_degrees_y': 270, 'category': 'bed'},
    {'id': 'wardrobe', 'label': 'Wardrobe', 'x': 0.07, 'y': 0.4, 'width_x': 0.13, 'depth_y': 0.2, 'height_m': 2.0,
     'facing_degrees_y': 90}]}
# Hospital: the gurney's notes put its head toward the far wall, its facing (the foot) says so too — the plan's error.
WARD = {'room_m': [5.0, 5.0], 'room_height_m': 2.8, 'zones': [], 'objects': [
    {'id': 'medical-gurney', 'label': 'Medical Gurney', 'x': 0.5, 'y': 0.5, 'width_x': 0.2, 'depth_y': 0.5,
     'height_m': 0.8, 'facing_degrees_y': 180, 'category': 'bed',
     'notes': 'Centered in room. Head end toward far wall (facing 180°). Wheels locked.'},
    {'id': 'wall-terminal', 'label': 'Wall-Mounted Medical Terminal', 'x': 0.5, 'y': 1.0, 'width_x': 0.14,
     'depth_y': 0.01, 'height_m': 0.3, 'facing_degrees_y': 0, 'placement': 'wall'},
    {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'width_x': 0.18, 'depth_y': 0.01, 'height_m': 2.1,
     'facing_degrees_y': 180}]}
# The apartment: a three-seat sofa along the image-left wall, facing image-right; a lamp and windows far, a door near.
FLAT = {'room_m': [5.0, 7.0], 'room_height_m': 2.7, 'zones': [], 'objects': [
    {'id': 'three-seat-sofa', 'label': 'Three-Seat Sofa', 'x': 0.1, 'y': 0.5, 'width_x': 0.18, 'depth_y': 0.3,
     'height_m': 0.85, 'facing_degrees_y': 90, 'category': 'sofa'},
    {'id': 'far-wall-floor-lamp', 'label': 'Floor Lamp', 'x': 0.12, 'y': 0.93, 'width_x': 0.06, 'depth_y': 0.04,
     'height_m': 1.6},
    {'id': 'far-wall-windows', 'label': 'Windows', 'x': 0.5, 'y': 1.0, 'width_x': 0.5, 'depth_y': 0.01,
     'height_m': 1.5, 'placement': 'wall'},
    {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'width_x': 0.18, 'depth_y': 0.01, 'height_m': 2.1,
     'facing_degrees_y': 180}]}


def actor(name, position, pose='', **placement):
    return {'name': name, 'position': position, 'pose': pose, 'in_frame': True, 'vehicle_position': 'none',
            **({'placement': {'anchor': '', 'relation': 'on', 'target': '', 'distance_m': 0, **placement}}
               if placement else {})}


def poses(anchors, *actors):
    return resolve({'state': {'actors': list(actors)}}, anchors)


class LyingTests(unittest.TestCase):
    def test_the_head_lies_by_the_headboard(self):
        pose = poses(BEDROOM, actor('Martin', 'lying on [double-bed], head at headboard end'))['Martin']
        self.assertEqual(round(pose.body_deg), 90)  # toward image-right, the headboard; the bed faces 270
        self.assertGreater(pose.x, 0.78)  # the head's spot is the headboard half

    def test_a_head_the_text_points_wins_and_flags_the_bed(self):
        with self.assertLogs('lib.studio.geometry.positions.spots', level='WARNING') as logs:
            pose = poses(WARD, actor('Daphne', 'lying on [medical-gurney], head toward [wall-terminal]'))['Daphne']
        self.assertEqual(round(pose.body_deg), 180)
        self.assertIn('medical-gurney', logs.output[0])

    def test_lying_on_a_sofa_runs_along_it(self):
        pose = poses(FLAT, actor('Martin', 'lying on [three-seat-sofa], feet toward [entrance-door]'))['Martin']
        self.assertEqual(round(pose.body_deg) % 360, 180)  # head away from the door, toward the far wall

    def test_a_ceiling_gaze_keeps_the_head_on_the_pillow(self):
        pose = poses(BEDROOM, {**actor('Martin', 'lying on [double-bed]'), 'gaze_target': 'ceiling above [double-bed]'})
        self.assertEqual((round(pose['Martin'].facing_deg), round(pose['Martin'].body_deg)), (90, 90))

    def test_the_face_turns_the_body_stays(self):
        got = poses(BEDROOM, {**actor('Martin', 'lying on [double-bed]', anchor='double-bed', posture='lying'),
                              'gaze_target': 'Daphne'},
                    actor('Daphne', 'standing at [wardrobe]', anchor='wardrobe', relation='at', posture='standing'))
        self.assertEqual(round(got['Martin'].body_deg), 90)
        self.assertGreater(abs(got['Martin'].facing_deg - 90), 90)  # he turns his head to her, across the room


class SeatEndTests(unittest.TestCase):
    def test_ends_hold_on_a_sofa_along_the_depth(self):
        got = poses(FLAT, actor('Martin', 'seated on [three-seat-sofa] at the end toward [entrance-door]',
                                anchor='three-seat-sofa', posture='seated'),
                    actor('Daphne', 'seated on [three-seat-sofa] at the end toward [far-wall-windows]',
                          anchor='three-seat-sofa', posture='seated'))
        (mx, my), (dx, dy) = got['Martin'].metres(FLAT['room_m']), got['Daphne'].metres(FLAT['room_m'])
        self.assertLess(my + 1.0, dy)  # both on the sofa, a seat or more apart along it
        self.assertLess(max(mx, dx), 1.0)

    def test_a_stated_side_of_a_person(self):
        martin = actor('Martin', 'seated on [three-seat-sofa] at the end toward [entrance-door]',
                       anchor='three-seat-sofa', posture='seated')
        # Martin faces image-right: his left is toward the far wall; his right, past the sofa's end, has no cushion,
        # so Dad sits on the one beyond him (Sevens S7P6: Janet sat off the couch's end)
        for side in ('left', 'right'):
            dad = actor('Dad', f"seated on [three-seat-sofa] on Martin's {side}", relation='beside', target='Martin',
                        posture='seated')
            got = poses(FLAT, martin, dad)
            self.assertGreater(got['Dad'].y, got['Martin'].y, side)
        tucked = actor('Martin', 'seated on [three-seat-sofa]', anchor='three-seat-sofa', posture='seated')
        dad = actor('Dad', "seated on [three-seat-sofa] on Martin's right", relation='beside', target='Martin',
                    posture='seated')
        got = poses(FLAT, tucked, dad)
        self.assertLess(got['Dad'].y, got['Martin'].y)  # room on his right: there

    def test_standing_on_someones_right(self):
        martin = actor('Martin', 'standing at [wardrobe]', anchor='wardrobe', relation='in-front-of', posture='standing',
                       distance_m=1.0)
        dad = actor('Dad', "standing on Martin's right", relation='beside', target='Martin', posture='standing')
        got = poses(BEDROOM, martin, dad)
        self.assertGreater(got['Dad'].y, got['Martin'].y)  # Martin faces the wardrobe: his right is toward the far wall


class SwappedEndsTests(unittest.TestCase):
    def panel(self, i, martin_end):
        return {'panel_index': i, 'motion_action': '', 'state': {'actors': [
            {'name': 'Martin', 'position': f'seated on [three-seat-sofa] at the end toward [{martin_end}]',
             'visual_ref': 'Martin'}]}}

    def test_a_swap_of_ends_is_a_move(self):
        scene = {'scene_id': 6, 'location': 'Flat'}
        lookup = {'Flat-View-From-Entrance': {'type': 'Room', 'anchor_points': FLAT}}.get
        found = ledger.panel_issues([self.panel(1, 'entrance-door'), self.panel(2, 'far-wall-floor-lamp')], scene,
                                    lookup)
        self.assertIn('end of [three-seat-sofa]', str(found))
        same_end = [self.panel(1, 'far-wall-windows'), self.panel(2, 'far-wall-floor-lamp')]  # both far: one end
        self.assertEqual(ledger.panel_issues(same_end, scene, lookup), [])


class HandTests(unittest.TestCase):
    def test_the_far_arm_around_her_back(self):
        daphne = actor('Daphne', "seated on [three-seat-sofa] on Martin's left")
        wrong = actor('Martin', 'seated on [three-seat-sofa]', "right arm extended across Daphne's back")
        right = actor('Martin', 'seated on [three-seat-sofa]', "left arm around Daphne's back")
        self.assertIn('far arm', str(seating.hand_issues([wrong, daphne])))
        self.assertEqual(seating.hand_issues([right, daphne]), [])

    def test_touching_with_no_side_asks_for_one(self):
        found = seating.hand_issues([actor('Dad', 'seated on [three-seat-sofa] beside Martin',
                                           "right hand on Martin's left shoulder"),
                                     actor('Martin', 'seated on [three-seat-sofa]')])
        self.assertIn("on Martin's left", str(found))

    def test_the_blocking_names_each_side(self):
        martin, dad = Pose(0.1, 0.5, 90, 'seated', None, 'placement'), Pose(0.1, 0.58, 90, 'seated', None, 'placement')
        self.assertEqual((_side(martin, dad, FLAT['room_m']), _side(dad, martin, FLAT['room_m'])), (-1, 1))



class CompanySideTests(unittest.TestCase):
    """'with Alisa on his left side' puts Alisa on his left, not him on hers."""
    YARD = {'room_m': [20, 20], 'objects': [], 'zones': [{'id': 'gate', 'x': 0.5, 'y': 0.3}]}
    NAMES = ['Alisa', 'Ruslan-Vikontov']

    def ruslan(self, relation, position):
        alisa = {'name': 'Alisa', 'in_frame': True, 'position': 'standing at [gate]', 'gaze_target': 'Ruslan-Vikontov',
                 'placement': {'anchor': 'gate', 'relation': 'at', 'posture': 'standing'}}
        him = {'name': 'Ruslan-Vikontov', 'in_frame': True, 'position': position, 'gaze_target': 'Alisa',
               'placement': {'target': 'Alisa', 'relation': relation, 'distance_m': 0.7, 'posture': 'standing'}}
        return resolve({'state': {'actors': [alisa, him]}}, self.YARD)

    def test_company_does_not_overturn_the_stated_relation(self):
        for position in ('standing 0.7m from Alisa', 'standing 0.7m from Alisa, with Alisa on his left side'):
            got = self.ruslan('right-of', position)
            self.assertGreater(got['Ruslan-Vikontov'].x, got['Alisa'].x, position)

    def test_company_is_the_reverse_side(self):
        text = 'shoulder-to-shoulder with Alisa on his left side'
        self.assertEqual(seating.person_side(text, 'Alisa', self.NAMES), 0)
        self.assertEqual(seating.company_side(text, 'Alisa', self.NAMES), 1)
        self.assertEqual(seating.company_side('with Ruslan Vikontov on her own right', 'Ruslan-Vikontov', self.NAMES), -1)
        self.assertEqual(seating.sides([actor('Alisa', 'at [gate]'), actor('Ruslan-Vikontov', text)]),
                         {('Alisa', 'Ruslan-Vikontov'): -1, ('Ruslan-Vikontov', 'Alisa'): 1})

    def test_a_side_of_the_other_still_counts(self):
        for text in ('beside Alisa on her left', "on Alisa's left", 'waiting with a bag on her left'):
            self.assertEqual(seating.person_side(text, 'Alisa', self.NAMES), -1, text)


class BedFacingTests(unittest.TestCase):
    def test_a_head_end_note_contradicting_the_facing(self):
        issues = validate_plan(WARD, build_sketch_spec(WARD, ['Ward-View-From-Entrance'], {}), [])
        self.assertTrue(any('medical-gurney' in i and 'head end' in i for i in issues), issues)
        fixed = {**WARD, 'objects': [{**WARD['objects'][0], 'facing_degrees_y': 0}, *WARD['objects'][1:]]}
        self.assertFalse(any('medical-gurney' in i and 'head end' in i
                             for i in validate_plan(fixed, build_sketch_spec(fixed, ['Ward-View-From-Entrance'], {}), [])))


class RequestedPlaceTypeTests(unittest.TestCase):
    def plan(self, **scene):
        return {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 1, **scene}]}]}

    def test_places_get_a_type_casting_accepts(self):
        cards = requested_casting(self.plan(location='Cafe', environment={'kind': 'single', 'places': ['Cafe']}),
                                  None, {})
        self.assertEqual(cards['Cafe']['type'], 'Room')
        cards = requested_casting(self.plan(location='Okinawa-Coast', environment={
            'kind': 'area', 'places': ['Okinawa-Coast', 'Boat-Exterior']}), None, {})
        self.assertEqual({n: c['type'] for n, c in cards.items()}, {'Okinawa-Coast': 'Outdoor', 'Boat': 'Vehicle'})


