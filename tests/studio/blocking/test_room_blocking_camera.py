"""Room blocking: camera selection and shot/reverse lines."""
import copy
import math
import unittest
from lib.studio.geometry.blocking.blocking import equivalent_focal_mm, project
from lib.studio.geometry.positions.positions import Pose
from tests.support import CAFE_ANCHORS as ANCHORS, CAFE_REFS as REFS, CAFE_ROOM as ROOM, blocking_actor as actor, blocking_panel as panel
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.lens_clearance import _inside_body
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.view_choice import facing_view
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.camera_rig import panel_camera


def metres(pose):
    return pose.metres(ANCHORS['room_m'])


def metres_in(pose, room_m):
    return pose.metres(room_m)


class CameraTests(unittest.TestCase):
    def test_scene_place_name_gives_its_truth_view(self):
        # Doppelganger S1: Pass 1B writes no location_references; the scene's location 'Cafe' had no view suffix,
        # so nobody was placed and every placement "matched no ROOM ANCHOR id"
        seat = {'anchor': 'long-sofa', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        p = panel(actor('Max', '', placement=seat), location_references=[])
        b = panel_blocking(p, {'location': 'Cafe'}, REFS.get)
        self.assertIn('Max', b.poses)
        stats = annotate([{'location': 'Cafe', 'panels': [p]}], REFS.get)
        self.assertEqual(stats['placed'], 1)
        self.assertEqual(p['location_references'][0].rsplit('-View-', 1)[0], 'Cafe')

    def test_close_shot_on_a_resting_prop_keeps_the_authored_framing(self):
        # Doppelganger S1P2: CU on the tablet lying on the table, must_show []: the camera had nobody to frame, so
        # nobody was placed and every placement "matched no ROOM ANCHOR id"
        seat = {'anchor': 'long-sofa', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        p = panel(actor('Max', 'on [long-sofa]', placement=seat), scale='CU',
                  drama_requirements={'focus_priority': {'primary_target': 'Tablet screen reflection'}})
        p['state'].update(must_show=[], props=[{'name': 'Tablet', 'position': 'flat on [key-table]'}])
        self.assertIn('Max', panel_blocking(p, None, REFS.get).poses)
        p['state']['must_hide'] = ['Max']
        self.assertIsNone(panel_blocking(p, None, REFS.get))

    def test_camera_position_naming_a_bystander_keeps_them_drawn(self):
        """Pari S6P1: camera_position listed who the WS holds; every name in it was taken for a POV and left out."""
        sofa = {'anchor': 'long-sofa', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        beside = {'anchor': '', 'relation': 'beside', 'target': 'Max', 'distance_m': 0.6, 'posture': 'standing'}
        p = panel(actor('Max', '', placement=sofa), actor('Lena', '', in_frame=False, placement=beside),
                  camera_position='near entrance-door, the long-sofa with Max seated and Lena beside him')
        p['state']['must_show'] = ['Max']
        self.assertIn('Lena', panel_blocking(copy.deepcopy(p), None, REFS.get).framed)
        p['camera_position'] = "near entrance-door, Lena's POV onto Max on the long-sofa"
        self.assertNotIn('Lena', panel_blocking(p, None, REFS.get).framed)

    def test_wide_shot_steps_past_someone_at_the_lens(self):
        door = {'anchor': 'entrance-door', 'relation': 'in-front-of', 'target': '', 'distance_m': 0.6, 'posture': 'standing'}
        p = panel(actor('Max', '', placement=door), camera_x=0.5, camera_y=0.075)  # camera 0.3 m into the room
        b = panel_blocking(p, None, REFS.get)
        (cx, cy, cz), (mx, my) = b.camera.position, metres(b.poses['Max'])
        ahead, side = my - cy, mx - cx  # entrance view looks along +y
        self.assertFalse(0 < ahead < 0.5 and abs(side) < 0.35, (cx, cy, mx, my))
        self.assertFalse(_inside_body((cx, cy, cz), b.poses['Max'], ANCHORS['room_m']))

    def test_named_camera_is_the_story_camera(self):
        # Sevens P1: 'inside taxi at street-curb', MS of Janet at her table
        p = panel(actor('Janet', 'Seated in the [chair on street side of key table]'), scale='MS',
                  camera_position='inside taxi at entrance-door')
        b = panel_blocking(p, None, REFS.get)
        cx, cy, cz = b.camera.position
        self.assertLess(math.hypot(cx - 5.0, cy - 0.0), 0.6)  # at the door, stepped toward her
        self.assertEqual(cz, 1.2)  # seated in the taxi
        self.assertGreater(equivalent_focal_mm(b.camera), 70)  # a long lens instead of a dolly

    def test_named_camera_too_far_for_the_shot_falls_back(self):
        # Billionaire P6: 'near display-shelving-wall' is just the nearest landmark; a CU from there needs ~170 mm
        p = panel(actor('Janet', 'Seated in the [chair on street side of key table]'), scale='CU',
                  camera_position='near entrance-door')  # in the view's direction, but ~3 m away
        b = panel_blocking(p, None, REFS.get)
        self.assertLessEqual(equivalent_focal_mm(b.camera), 100)
        self.assertLess(math.dist(b.camera.position[:2], metres(b.poses['Janet'])), 1.5)

    def test_named_camera_too_near_for_the_shot_falls_back(self):
        # Lincor S1P6: 'near operator-chairs' put the lens 0.35 m from Yason's face and a CU on 14 mm
        anchors = copy.deepcopy(ANCHORS)
        anchors['objects'].append({'id': 'floor-lamp', 'label': 'Floor lamp', 'x': 0.65, 'y': 0.6, 'z': 0.4,
                                   'width_x': 0.03, 'depth_y': 0.06})  # 0.6 m in front of Janet, toward the lens
        refs = {ROOM: {**REFS[ROOM], 'anchor_points': anchors}}
        for aspect in ('9:16', '16:9'):
            p = panel(actor('Janet', 'Seated in the [chair on street side of key table]'), scale='CU',
                      camera_position='near floor-lamp')
            b = panel_blocking(p, None, refs.get, aspect)
            self.assertLessEqual(min(b.camera.hfov, b.camera.vfov), 27.0 + 1e-6, aspect)  # the CU's own lens at most
            self.assertGreater(math.dist(b.camera.position[:2], metres(b.poses['Janet'])), 0.6, aspect)

    def _ots(self, ann_x):
        """Max at the room centre, Ann 0.4 m toward the entrance camera and slightly to one side (Billionaire P6)."""
        poses = {'Ann': Pose(ann_x, 0.4, 180, 'standing', None, 'placement'),
                 'Max': Pose(0.5, 0.5, 0, 'standing', None, 'placement')}
        p = panel(actor('Ann', ''), actor('Max', ''), scale='CU', drama_requirements={'focus_priority': {'primary_target': 'Max'}})
        camera, _, cut, ots = panel_camera(p, 'View-From-Entrance', poses, (10, 4), 3.0, (9, 16), ANCHORS)
        b = RoomBlocking('Cafe', 'View-From-Entrance', camera, poses, (10, 4), 3.0, ANCHORS, None, (9, 16), cut, ots)
        return b, {line.split(' ')[1]: line for line in blocking_block(b).splitlines() if line.startswith('- ')}

    def test_partner_beside_the_subject_frames_an_over_the_shoulder(self):
        b, lines = self._ots(0.48)
        self.assertEqual(b.ots, 'Ann')
        self.assertIn('over-the-shoulder', lines['Ann'])
        self.assertIn('frame-center', lines['Max'])
        self.assertFalse(any(_inside_body(b.camera.position, pose, (10, 4)) for pose in b.poses.values()))

    def test_over_the_shoulder_keeps_the_partners_side(self):
        for ann_x, side in ((0.48, 'frame-left'), (0.52, 'frame-right')):  # entrance view: image-left is x < 0.5
            b, lines = self._ots(ann_x)
            self.assertEqual(b.ots, 'Ann')
            self.assertIn(side, lines['Ann'], ann_x)

    def test_shot_and_reverse_stay_on_one_side_of_the_line(self):
        """Shot/reverse ("восьмёрка"): both cameras on one side of the Ann–Max line, so each keeps its screen side."""
        poses = {'Ann': Pose(0.5, 0.4, 180, 'standing', None, 'placement'),
                 'Max': Pose(0.5, 0.6, 0, 'standing', None, 'placement')}
        (ax, ay), (mx, my) = metres(poses['Ann']), metres(poses['Max'])
        sides, screen = [], []
        for subject, view in (('Max', 'View-From-Entrance'), ('Ann', 'View-To-Entrance')):
            p = panel(actor('Ann', ''), actor('Max', ''), scale='MCU',
                      drama_requirements={'focus_priority': {'primary_target': subject}})
            camera, _, _, ots = panel_camera(p, view, poses, (10, 4), 3.0, (9, 16), ANCHORS)
            self.assertEqual(ots, ({'Ann', 'Max'} - {subject}).pop())
            cx, cy, _ = camera.position
            sides.append((mx - ax) * (cy - ay) - (my - ay) * (cx - ax) > 0)
            screen.append(project(camera, (ax, ay, 1.6))[0] < project(camera, (mx, my, 1.6))[0])
        self.assertEqual(sides[0], sides[1])
        self.assertEqual(screen[0], screen[1])  # Ann left of Max in both shots, or right in both

    def test_close_shot_turns_to_the_view_nearest_its_camera_qa_png_or_stale_or_not(self):
        poses = {'Max': Pose(0.5, 0.95, 0, 'standing', None, 'placement')}  # by the far wall, facing the entrance
        p = panel(actor('Max', ''), scale='CU', drama_requirements={'focus_priority': {'primary_target': 'Max'}})
        views = {f'Cafe-{s}': {'qa': {'status': 'passed'}} for s in (
            'View-From-Entrance', 'View-To-Entrance', 'View-Center-To-Far', 'View-By-Far-Wall')}
        turn = lambda refs: facing_view(p, 'View-To-Entrance', poses, 'Cafe', refs.get, ANCHORS)
        self.assertEqual(turn(views), 'View-By-Far-Wall')
        views['Cafe-View-By-Far-Wall']['qa']['status'] = 'failed'
        self.assertEqual(turn(views), 'View-By-Far-Wall')  # the camera is geometry; the PNG is re-rendered
        views['Cafe-View-By-Far-Wall']['needs_regenerate'] = True
        self.assertEqual(turn(views), 'View-By-Far-Wall')  # rooms re-detailed while the screenplay runs
        self.assertEqual(turn({k: v for k, v in views.items() if 'By-Far' not in k}), 'View-Center-To-Far')
        self.assertEqual(turn({k: {'name': k} for k in views}), 'View-By-Far-Wall')

    def test_dialogue_close_shot_turns_from_a_profile_to_the_face(self):
        poses = {'Ann': Pose(0.45, 0.5, 90, 'standing', None, 'placement'),  # face to face across the entrance view
                 'Max': Pose(0.55, 0.5, 270, 'standing', None, 'placement')}
        views = {f'Cafe-{s}': {'name': s} for s in ('View-From-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall')}
        p = panel(actor('Ann', ''), actor('Max', ''), scale='MCU',
                  drama_requirements={'focus_priority': {'primary_target': 'Ann'}})
        self.assertEqual(facing_view(p, 'View-From-Entrance', poses, 'Cafe', views.get, ANCHORS), 'View-From-Right-Wall')
        p['camera_position'] = 'profile two-shot from the entrance'
        self.assertEqual(facing_view(p, 'View-From-Entrance', poses, 'Cafe', views.get, ANCHORS), 'View-From-Entrance')
        alone = {'Ann': poses['Ann']}
        p = panel(actor('Ann', ''), scale='MCU', drama_requirements={'focus_priority': {'primary_target': 'Ann'}})
        self.assertEqual(facing_view(p, 'View-From-Entrance', alone, 'Cafe', views.get, ANCHORS), 'View-From-Entrance')

    def test_over_the_shoulder_reaches_farther_for_the_person_looked_at(self):
        for max_facing, ots in ((0, 'Ann'), (90, None)):  # Max looks at Ann 1.8 m away, or past her
            poses = {'Ann': Pose(0.5, 0.2, 180, 'standing', None, 'placement'),
                     'Max': Pose(0.5, 0.65, max_facing, 'standing', None, 'placement')}
            p = panel(actor('Ann', ''), actor('Max', ''), scale='MCU',
                      drama_requirements={'focus_priority': {'primary_target': 'Max'}})
            self.assertEqual(panel_camera(p, 'View-From-Entrance', poses, (10, 4), 3.0, (9, 16), ANCHORS)[3], ots)

    def test_wide_shot_with_everyone_behind_its_camera_turns_to_a_view_that_frames_them(self):
        anchors = {**ANCHORS, 'zones': [*ANCHORS['zones'], {'id': 'mid-aisle', 'label': 'Aisle', 'x': 0.5, 'y': 0.3}]}
        refs = {ROOM: {**REFS[ROOM], 'anchor_points': anchors},
                **{f'Cafe-{s}': {'name': s} for s in ('View-Center-To-Far', 'View-To-Entrance')}}
        p = panel(actor('Ann', 'at [mid-aisle]'), ref='Cafe-View-Center-To-Far')
        b = panel_blocking(p, None, refs.get)
        self.assertEqual(b.suffix, 'View-From-Entrance')  # same heading as Center-To-Far, camera behind Ann
        self.assertIn('nobody in frame', b.turned)
        p['composite'] = {'kind': 'optical', 'mode': 'outside_in', 'inner_ref': p['location_references'][0]}
        stats = annotate([{'scene_id': 1, 'panels': [p]}], refs.get)
        self.assertEqual(p['location_references'], ['Cafe-View-From-Entrance'])
        self.assertEqual(p['composite']['inner_ref'], 'Cafe-View-From-Entrance')  # optics on its own view turn with it
        self.assertIn('nobody in frame', stats['camera_fixed'][0][2])

    def test_pass2_gets_the_view_the_blocking_turned_to(self):
        from lib.studio.screenwriter import passes
        refs = {**REFS, 'Cafe-View-To-Entrance': {'name': 'View-To-Entrance'}}
        p1 = {'panels': [{'panel_index': 1, 'scale': 'CU',
                          'drama_requirements': {'focus_priority': {'primary_target': 'Max'}}}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [
            actor('Max', 'at [entrance-door]')]}}]}
        p1b = {'panels': [{'panel_index': 1, 'location_references': ['Cafe-View-To-Entrance']}]}
        b = panel_blocking({**p1['panels'][0], **p1a['panels'][0], **p1b['panels'][0]}, None, refs.get)
        passes._turn_views({}, p1, p1a, p1b, refs, {})
        self.assertEqual((b.suffix, bool(b.turned)), ('View-From-Entrance', True))  # VTE sees his back
        self.assertEqual(p1b['panels'][0]['location_references'], [f'Cafe-{b.suffix}'])
        self.assertNotIn('camera_y', p1b['panels'][0])  # coordinates are annotate's output, not Pass 2's input

    def test_pass2_gets_the_computed_disposition_not_pass_1bs(self):
        from lib.studio.screenwriter import passes
        p1 = {'panels': [{'panel_index': 1, 'scale': 'MS'}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [actor('Max', 'at [entrance-door]')]}}]}
        p1b = {'panels': [{'panel_index': 1, 'location_references': ['Cafe-View-From-Entrance'],
                           'visual_disposition': 'Max sits by the window.'}]}
        passes._turn_views({}, p1, p1a, p1b, REFS, {})
        self.assertIn('[entrance-door]', p1b['panels'][0]['visual_disposition'])

    def test_group_medium_shot_frames_the_people_not_the_room(self):
        # Billionaire P8: the couple 10 m away from the far-end view; now framed
        p = panel(actor('Ann', 'standing at the [entrance-door]'), actor('Max', 'standing at the [entrance-door]'),
                  ref='Cafe-View-To-Entrance', scale='MS')
        b = panel_blocking(p, None, REFS.get)
        for name in ('Ann', 'Max'):
            self.assertLess(math.dist(b.camera.position[:2], metres(b.poses[name])), 4.0)
            self.assertNotIn('do not draw', next(line for line in blocking_block(b).splitlines() if line.startswith(f'- {name}')))

    def test_close_shot_never_looks_through_a_person(self):
        """Pack v1, panel 03: a standing partner on the axis between the entrance camera and a seated subject. The
        over-the-shoulder camera sat at chest height behind her back, so the sketch was a wall of her torso."""
        from lib.studio.geometry.blocking.lens_clearance import _blocked_by
        office = 'Office-View-From-Entrance'
        anchors = {'room_m': [6, 5], 'objects': [
            {'id': 'desk', 'label': 'Desk', 'x': 0.5, 'y': 0.62, 'z': 0.25, 'width_x': 0.3, 'depth_y': 0.18},
            {'id': 'desk-chair', 'label': 'Chair', 'x': 0.5, 'y': 0.76, 'z': 0.2, 'width_x': 0.1, 'depth_y': 0.12}],
            'zones': [{'id': 'front-of-desk', 'label': 'Front of desk', 'x': 0.5, 'y': 0.52}]}  # she stands on it
        refs = {office: {'name': office, 'type': 'Room', 'anchor_points': anchors}}
        for scale in ('CU', 'MCU', 'MS'):
            with self.subTest(scale=scale):
                p = panel(actor('Alisa', 'standing in the [front-of-desk] zone', in_frame=False, gaze_target='Viktor'),
                          actor('Viktor', 'seated in the [desk-chair]', gaze_target='Alisa'), ref=office, scale=scale,
                          drama_requirements={'focus_priority': {'primary_target': 'Viktor'}})
                b = panel_blocking(p, None, refs.get)
                self.assertEqual(_blocked_by(b.camera.position, b.camera.target, b.poses, b.room_m, 'Viktor'), [])
                vx, vy = metres_in(b.poses['Viktor'], b.room_m)
                self.assertLess(b.camera.position[1], vy)  # still the entrance side of him
                self.assertIsNone(b.ots)
                alisa = next(x for x in blocking_block(b).splitlines() if x.startswith('- Alisa'))
                self.assertEqual('do not draw' in alisa, 'Alisa' not in b.framed)  # drawn exactly when the camera shows her

    def test_clear_over_the_shoulder_keeps_its_camera(self):
        from lib.studio.geometry.blocking.lens_clearance import _blocked_by
        b, lines = self._ots(0.48)
        self.assertEqual(_blocked_by(b.camera.position, b.camera.target, b.poses, b.room_m, 'Max'), [])
        self.assertIn('over-the-shoulder', lines['Ann'])

    def test_eyeline_says_where_the_look_goes(self):
        from lib.studio.geometry.blocking.blocking import Camera, eyeline
        cam = Camera((0.0, 0.0, 1.6), (0.0, 2.0, 1.6), 30.0, 50.0)  # looks along +y: image right is +x
        head = (0.0, 2.0, 1.6)
        self.assertEqual(eyeline(cam, head, (0.1, 0.2, 1.2), -15, 'Max'),
                         'eyeline down, just frame-right of the lens, not into it, at Max')
        self.assertEqual(eyeline(cam, head, (0.5, 3.0, 1.6), 0, 'Max'), 'eyeline level, toward frame-right, at Max')
        self.assertEqual(eyeline(cam, head, (-2.0, 1.0, 1.6), 12, 'Max'), 'eyeline up, off frame-left, out of frame, at Max')

    def test_close_up_states_the_eyeline_to_an_off_frame_partner(self):
        p = panel(actor('Ann', 'standing at the [key-table]', gaze_target='Max'),
                  actor('Max', 'seated in the [chair on street side of key table]', in_frame=False, gaze_target='Ann'),
                  scale='CU', drama_requirements={'focus_priority': {'primary_target': 'Ann'}})
        b = panel_blocking(p, None, REFS.get)
        ann = next(x for x in blocking_block(b).splitlines() if x.startswith('- Ann'))
        self.assertIn('eyeline down', ann)  # standing, looking at a seated man
        self.assertIn('at Max', ann)
