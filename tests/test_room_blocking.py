"""Actor positions from anchors, the panel camera derived from its view, room blocking and the ledger in metres."""
import copy
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import ledger
from lib.studio.positions import match_anchor, resolve
from lib.studio.blocking import equivalent_focal_mm, is_aerial, project
from lib.studio.positions import Pose
from lib.studio.room_blocking import (
    RoomBlocking, _faces, _inside_body, _off_side, annotate, facing_view, background_line, blocking_block, inventory_line, panel_blocking, panel_camera,
)

ROOM = 'Cafe-View-From-Entrance'
ANCHORS = {'room_m': [10, 4], 'objects': [
    {'id': 'key-table', 'label': 'Key table', 'x': 0.65, 'y': 0.9, 'z': 0.2, 'width_x': 0.08, 'depth_y': 0.15},
    {'id': 'key-table-chair-street-side', 'label': 'Chair', 'x': 0.65, 'y': 0.75, 'z': 0.1, 'width_x': 0.04, 'depth_y': 0.1},
    {'id': 'key-table-chair-aisle-side', 'label': 'Chair', 'x': 0.55, 'y': 0.9, 'z': 0.1, 'width_x': 0.04, 'depth_y': 0.1},
    {'id': 'long-sofa', 'label': 'Sofa', 'x': 0.2, 'y': 0.5, 'z': 0.1, 'width_x': 0.2, 'depth_y': 0.2},
    {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.1, 'depth_y': 0.0},
    # facing the far wall: a body lying on it extends toward an entrance-side camera
    {'id': 'guest-bed', 'label': 'Bed', 'x': 0.85, 'y': 0.45, 'z': 0.1, 'width_x': 0.15, 'depth_y': 0.4, 'facing_degrees_y': 180},
], 'zones': [{'id': 'window-zone', 'label': 'Window zone', 'x': 0.9, 'y': 0.5}]}
REFS = {ROOM: {'name': ROOM, 'type': 'Room', 'anchor_points': ANCHORS}}


def actor(name, position, in_frame=True, **extra):
    return {'name': name, 'position': position, 'in_frame': in_frame, 'visual_ref': name, **extra}


def panel(*actors, ref=ROOM, scale='WS', **extra):
    return {'panel_index': 1, 'scale': scale, 'location_references': [ref], 'state': {'actors': list(actors)}, **extra}


def metres(pose):
    return pose.metres(ANCHORS['room_m'])


def metres_in(pose, room_m):
    return pose.metres(room_m)


class ResolverTests(unittest.TestCase):
    def test_label_like_brackets_match_ids(self):
        self.assertEqual(match_anchor('chair on street side of key table', ANCHORS)['id'], 'key-table-chair-street-side')
        self.assertEqual(match_anchor('key-table', ANCHORS)['id'], 'key-table')
        self.assertIsNone(match_anchor('grand piano', ANCHORS))

    def test_seated_prefers_the_chair_over_the_table_it_faces(self):
        poses = resolve(panel(actor('Janet', 'Seated at the [key-table], in the [chair on street side of key table].')), ANCHORS)
        self.assertEqual(poses['Janet'].anchor, 'key-table-chair-street-side')
        self.assertEqual(poses['Janet'].posture, 'seated')
        self.assertAlmostEqual(poses['Janet'].x, 0.65, places=2)

    def test_standing_at_furniture_is_outside_its_footprint(self):
        x, y = metres(resolve(panel(actor('Max', 'standing at the [long-sofa]')), ANCHORS)['Max'])
        self.assertFalse(abs(x - 2.0) < 1.0 and abs(y - 2.0) < 0.4)

    def test_people_keep_apart_and_face_who_they_are_opposite(self):
        poses = resolve(panel(actor('Stanton Frelaine', 'Seated in the [chair on aisle side of key table], opposite Janet.'),
                              actor('Janet Patzig', 'Seated in the [chair on street side of key table], opposite Frelaine.')),
                        ANCHORS)
        (sx, sy), (jx, jy) = metres(poses['Stanton Frelaine']), metres(poses['Janet Patzig'])
        self.assertGreaterEqual(math.hypot(sx - jx, sy - jy), 0.45)
        rad = math.radians(poses['Janet Patzig'].facing_deg)
        self.assertGreater(math.sin(rad) * (sx - jx) - math.cos(rad) * (sy - jy), 0)  # Janet faces Stanton

    def test_left_and_right_halves_of_a_sofa(self):
        poses = resolve(panel(actor('A', 'lying on the image-left side of the [long-sofa]'),
                              actor('B', 'lying on the image-right side of the [long-sofa]')), ANCHORS)
        self.assertLess(poses['A'].x, poses['B'].x)

    def test_row_of_chairs_seats_each_at_its_stated_end(self):
        # Lincor S1: 'the left-wall seat of [operator-chairs]', a 3.2 m row, put Meta at its centre with everyone else
        row = {'id': 'operator-chairs', 'label': 'Operator chairs', 'x': 0.5, 'y': 0.5, 'z': 0.2, 'width_x': 0.32,
               'depth_y': 0.15, 'facing_degrees_y': 180}
        anchors = {**ANCHORS, 'objects': [*ANCHORS['objects'], row]}
        on = {'anchor': 'operator-chairs', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        poses = resolve(panel(actor('Meta', 'seated in the left-wall seat of [operator-chairs]', placement=on),
                              actor('Kerk', 'seated in the middle seat of [operator-chairs]', placement=on),
                              actor('Yason', 'seated in the [operator-chairs]', placement={**on, 'relation': 'right-of'})),
                        anchors)
        xs = {n: metres(p)[0] for n, p in poses.items()}
        self.assertAlmostEqual(xs['Kerk'], 5.0, places=1)
        self.assertAlmostEqual(xs['Meta'], 5.0 - 1.6 + 0.3, places=1)  # the end seat's centre, 0.6 m seats
        self.assertAlmostEqual(xs['Yason'], 5.0 + 1.6 - 0.3, places=1)
        for pose in poses.values():
            self.assertAlmostEqual(pose.y, 0.5)

    def test_counted_row_seats_on_the_sketch_chairs(self):
        # notes 'Three ... chairs': the sketch draws three chairs (room_sketch._row_seats); people sit on them
        from lib.studio.room_sketch import build_sketch_spec
        row = {'id': 'operator-chairs', 'label': 'Operator chairs', 'x': 0.5, 'y': 0.5, 'z': 0.2, 'width_x': 0.32,
               'depth_y': 0.15, 'facing_degrees_y': 180, 'notes': 'Three olive-drab swivel chairs on floor tracks.'}
        anchors = {**ANCHORS, 'objects': [*ANCHORS['objects'], row]}
        on = {'anchor': 'operator-chairs', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        poses = resolve(panel(actor('Meta', 'seated in the left-wall seat of [operator-chairs]', placement=on),
                              actor('Kerk', 'seated in the middle seat of [operator-chairs]', placement=on),
                              actor('Yason', 'seated in the [operator-chairs]', placement={**on, 'relation': 'right-of'})),
                        anchors)
        chairs = [o['center_m'][0] for o in build_sketch_spec(anchors, [], {})['objects'] if o['id'] == 'operator-chairs']
        self.assertEqual(len(chairs), 3)
        for got, chair in zip((metres(poses[n])[0] for n in ('Meta', 'Kerk', 'Yason')), chairs):
            self.assertAlmostEqual(got, chair, places=1)

    def test_row_along_the_depth_ignores_left_and_right(self):
        # a sofa against the left wall facing image-right: its seats run toward the far wall
        sofa = {'id': 'wall-sofa', 'label': 'Sofa', 'x': 0.1, 'y': 0.5, 'z': 0.1, 'width_x': 0.08, 'depth_y': 0.5,
                'facing_degrees_y': 90}
        anchors = {**ANCHORS, 'objects': [*ANCHORS['objects'], sofa]}
        on = {'anchor': 'wall-sofa', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        pose = resolve(panel(actor('Ann', 'seated on the left end of [wall-sofa]', placement=on)), anchors)['Ann']
        self.assertEqual((pose.x, pose.y), (0.1, 0.5))

    def test_one_chair_has_no_end_seat(self):
        on = {'anchor': 'key-table-chair-street-side', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        pose = resolve(panel(actor('Janet', 'seated in the left seat of [key-table-chair-street-side]', placement=on)),
                       ANCHORS)['Janet']
        self.assertAlmostEqual(pose.x, 0.65, places=3)

    def test_unknown_place_is_left_out_not_guessed(self):
        self.assertEqual(resolve(panel(actor('Stanton', 'inside a phone booth across town')), ANCHORS), {})

    def test_placement_wins_over_text(self):
        a = actor('Max', 'standing at the [long-sofa]',
                  placement={'anchor': 'window-zone', 'relation': 'at', 'target': '', 'distance_m': 0, 'posture': 'standing'})
        pose = resolve(panel(a), ANCHORS)['Max']
        self.assertEqual((pose.anchor, pose.source), ('window-zone', 'placement'))


class VehicleOccupantTests(unittest.TestCase):
    """Sevens S1: 'In a stationary taxi on the street, adjacent to the [street-curb]' put Stanton on the curb."""

    def test_someone_inside_a_vehicle_gets_no_room_position(self):
        poses = resolve(panel(actor('Stanton', 'In a stationary taxi on the street, adjacent to the [entrance-door].'),
                              actor('Kid', 'at the [long-sofa]', vehicle_position='rear-left'),
                              actor('Max', 'standing by the taxi at the [entrance-door]')), ANCHORS)
        self.assertEqual(sorted(poses), ['Max'])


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
        stats = annotate([{'scene_id': 1, 'panels': [p]}], refs.get)
        self.assertEqual(p['location_references'], ['Cafe-View-From-Entrance'])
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
        from lib.studio.room_blocking import _blocked_by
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
        from lib.studio.room_blocking import _blocked_by
        b, lines = self._ots(0.48)
        self.assertEqual(_blocked_by(b.camera.position, b.camera.target, b.poses, b.room_m, 'Max'), [])
        self.assertIn('over-the-shoulder', lines['Ann'])

    def test_eyeline_says_where_the_look_goes(self):
        from lib.studio.blocking import Camera, eyeline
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

    def test_segment_box_slab_test(self):
        from lib.studio.room_blocking import _segment_hits
        box = ((-0.1, -0.1, 0.0), (0.1, 0.1, 1.0))
        self.assertTrue(_segment_hits((-1, 0, 0.5), (1, 0, 0.5), *box, 0.0))
        self.assertFalse(_segment_hits((-1, 0.3, 0.5), (1, 0.3, 0.5), *box, 0.0))
        self.assertTrue(_segment_hits((-1, 0.12, 0.5), (1, 0.12, 0.5), *box, 0.03))   # inside the margin
        self.assertFalse(_segment_hits((-1, 0, 1.5), (-0.5, 0, 0.5), *box, 0.0))     # ends before the box

    def test_heads_pitch_toward_the_person_they_look_at(self):
        from lib.studio.room_blocking import _NECK_PITCH, head_pitch, sketch_spec
        b = panel_blocking(panel(actor('Ann', 'standing at the [key-table]', gaze_target='Max'),
                                 actor('Max', 'seated in the [chair on street side of key table]', gaze_target='Ann'),
                                 actor('Zoe', 'standing in the [window-zone], looking out of the window')), None, REFS.get)
        self.assertEqual((b.poses['Ann'].posture, b.poses['Max'].posture), ('standing', 'seated'))
        self.assertLess(head_pitch('Ann', b.poses, b.room_m), -10)    # standing, looks down at a seated man
        self.assertGreater(head_pitch('Max', b.poses, b.room_m), 10)  # and he looks up at her
        self.assertEqual(head_pitch('Zoe', b.poses, b.room_m), 0.0)
        pitches = {m['id']: m['yaw_pitch'][1] for m in sketch_spec(b)['views'][0]['mannequins']}
        self.assertEqual(pitches['ann'], max(-_NECK_PITCH, head_pitch('Ann', b.poses, b.room_m)))  # the neck's limit

    def test_sketch_legend_says_the_mannequin_face_is_only_a_direction_marker(self):
        from lib.core.prompts import MANNEQUIN_LEGEND
        b = panel_blocking(panel(actor('Ann', 'standing at the [long-sofa]')), None, REFS.get)
        self.assertIn(MANNEQUIN_LEGEND, blocking_block(b, with_sketch=True, colors={'Ann': 'red'}))
        self.assertNotIn(MANNEQUIN_LEGEND, blocking_block(b))

    def test_qa_judge_reads_postures_as_base_classes(self):
        """The judge sees no sketch legend, yet a runner listed as 'standing' must not be a wrong-posture defect."""
        from lib.core.prompts import MANNEQUIN_LEGEND, POSTURE_CLASSES
        from lib.studio.critic import _blocking_qa_block
        p = panel(actor('Ann', 'standing at the [long-sofa], running to the door'))
        block, _, _, rows = _blocking_qa_block(p, {}, {ROOM: {'json': REFS[ROOM]}}, (9, 16))
        self.assertIn('a wrong posture', block)
        self.assertEqual(rows, {})  # rooms have no seat rows
        self.assertNotIn('SEATS SEEN', block)
        self.assertIn(POSTURE_CLASSES, block)
        self.assertIn(POSTURE_CLASSES, MANNEQUIN_LEGEND)

    def test_extreme_close_up_gets_a_sketch_too(self):
        """ECU used to go text-only; with a real mannequin face the sketch fixes head turn and gaze (test 05)."""
        import tempfile
        from types import SimpleNamespace
        from unittest import mock

        from PIL import Image

        from lib.studio.artist.panels import _panel_blocking_context
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / 's.png'
            Image.new('RGB', (9, 16)).save(png)
            project = SimpleNamespace(character_info=REFS, character_images={}, ref_dir=Path(tmp))
            with mock.patch('lib.studio.blocking_sketch.panel_sketch', return_value=png) as sketch_of:
                text, sketch, _ = _panel_blocking_context({}, panel(actor('Max', 'at the [long-sofa]'), scale='ECU'),
                                                       project, '9:16')
        sketch_of.assert_called_once()
        self.assertIsNotNone(sketch)
        self.assertIn('IMAGE 1', text)
        self.assertIn('Shot size: extreme close-up', text)

    def test_block_states_shot_size_and_overrides_the_style_lens(self):
        from lib.studio.blocking import BLOCKING_OVERRIDES, SHOT_SIZES
        for scale in ('WS', 'MS', 'CU', 'ECU'):
            text = blocking_block(panel_blocking(panel(actor('Max', 'at the [long-sofa]'), scale=scale), None, REFS.get))
            self.assertIn(f'Shot size: {SHOT_SIZES[scale]}.', text)
            self.assertIn(BLOCKING_OVERRIDES, text.splitlines()[0])

    def test_screenplay_camera_coordinates_are_never_read(self):
        p = panel(actor('Max', 'at the [long-sofa]'))
        written = {**p, 'camera_x': 0.95, 'camera_y': 0.95, 'camera_z': 0.9}
        self.assertEqual(panel_blocking(written, None, REFS.get).camera, panel_blocking(p, None, REFS.get).camera)
        self.assertIsNone(panel_blocking(written, None, REFS.get).note)

    def test_close_up_dollies_in_along_the_view_axis(self):
        b = panel_blocking(panel(actor('Max', 'standing at the [long-sofa]'), scale='CU'), None, REFS.get)
        (px, py, _), (tx, ty, _) = b.camera.position, b.camera.target
        self.assertAlmostEqual(px, tx, places=6)  # entrance view looks along +y
        self.assertTrue(0.5 < ty - py < 1.0)
        self.assertIn('frame-center, foreground', blocking_block(b))

    def test_close_up_camera_never_inside_a_lying_body(self):
        b = panel_blocking(panel(actor('Alisa', 'lying on the [guest-bed]'), scale='CU'), None, REFS.get)
        pose, (x, y, z) = b.poses['Alisa'], b.camera.position
        self.assertEqual(round(pose.body_deg) % 360, 0)  # head by the headboard: the bed faces (its foot) 180
        self.assertFalse(_inside_body((x, y, z), pose, ANCHORS['room_m']))

    def test_refs_follow_the_framing(self):
        """WWIMF S2P9: an ECU on Evelin kept refs ['Man'] for the Man it framed out, and the Man was drawn."""
        refs = {**REFS, 'Ann': {'name': 'Ann'}, 'Max': {'name': 'Max'}}
        p = panel(actor('Ann', 'at [window-zone]'), actor('Max', 'at [long-sofa]'), scale='ECU', references=['Max'],
                  drama_requirements={'focus_priority': {'primary_target': 'Ann'}})
        annotate([{'scene_id': 1, 'panels': [p]}], refs.get)
        self.assertEqual([a['in_frame'] for a in p['state']['actors']], [True, False])
        self.assertEqual(p['references'], ['Ann'])
        annotate([{'scene_id': 1, 'panels': [p]}], refs.get)  # restores Max, then frames him out again
        self.assertEqual(p['references'], ['Ann'])

    def test_people_the_camera_shows_are_drawn_without_reframing(self):
        """Lincor S1P3: an MS on Kerk from behind showed Meta's shoulder at the frame edge; told 'do not draw', the
        image model left her chair empty. The camera stays on Kerk; Meta is drawn, Yason stays out."""
        bridge = 'Bridge-View-From-Entrance'
        row = {'id': 'operator-chairs', 'label': 'Operator chairs', 'x': 0.5, 'y': 0.58, 'z': 0.2, 'width_x': 0.72,
               'depth_y': 0.13, 'facing_degrees_y': 180, 'height_m': 1.05, 'notes': 'Three swivel chairs on tracks.'}
        anchors = {'room_m': [4.5, 5.0], 'room_height_m': 2.6, 'zones': [], 'objects': [
            row, {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.2, 'depth_y': 0.0}]}
        refs = {bridge: {'name': bridge, 'type': 'Room', 'anchor_points': anchors},
                **{n: {'name': n} for n in ('Meta', 'Kerk', 'Yason')}}
        on = {'anchor': 'operator-chairs', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        p = panel(actor('Meta', 'the center station of [operator-chairs]', in_frame=False, placement=on),
                  actor('Kerk', 'the left-wall station of [operator-chairs]', placement={**on, 'relation': 'left-of'}),
                  actor('Yason', 'the right-wall station of [operator-chairs]', in_frame=False,
                        placement={**on, 'relation': 'right-of'}),
                  ref=bridge, scale='MS', references=['Kerk'],
                  drama_requirements={'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Kerk'}})
        before = panel_blocking(p, None, refs.get, '16:9')
        self.assertEqual(before.hidden, {'Yason'})  # derived from the camera, before any annotate
        annotate([{'scene_id': 1, 'panels': [p]}], refs.get, '16:9')
        self.assertEqual([a['in_frame'] for a in p['state']['actors']], [True, True, False])
        self.assertEqual(p['references'], ['Kerk', 'Meta'])
        after = panel_blocking(p, None, refs.get, '16:9')
        self.assertEqual(after.camera, before.camera)
        block = blocking_block(after)
        # beside Kerk, as far from the lens: his size, not an out-of-focus foreground (the render drew her huge)
        self.assertIn('- Meta (seated, at [operator-chairs]): cut by the frame-right edge, 1.6 m from the lens, as far '
                      "as Kerk: drawn at Kerk's size", block)
        self.assertNotIn('out of focus', block)
        self.assertIn('Shot size: medium shot: head to the waist.', block)  # Kerk and a shoulder: no two-shot
        self.assertNotIn(' m, empty', block)  # Yason sits in his, out of frame
        annotate([{'scene_id': 1, 'panels': [p]}], refs.get, '16:9')  # from the story's flags again: same result
        self.assertEqual([a['in_frame'] for a in p['state']['actors']], [True, True, False])

    def test_a_cut_neighbour_behind_the_table_edge_is_no_foreground(self):
        """Doppelganger S1P6: the Director at the table's head, cut by the frame edge at 0.69 of the Manager's depth,
        read 'foreground edge, back or shoulder, out of focus'; the render sat him at the near long side, facing the
        Manager across the table, not at right angles across its corner."""
        room = 'Meeting-Room'
        chair = lambda i, x, y, f: {'id': i, 'label': i, 'x': x, 'y': y, 'z': 0.18, 'width_x': 0.16, 'depth_y': 0.12,
                                    'height_m': 1.15, 'facing_degrees_y': f, 'notes': 'Office armchair.'}
        anchors = {'room_m': [4.5, 6.0], 'room_height_m': 3.2, 'objects': [
            {'id': 'conference-table', 'label': 'Conference table', 'x': 0.5, 'y': 0.5, 'z': 0.12, 'width_x': 0.27,
             'depth_y': 0.5, 'height_m': 0.75, 'facing_degrees_y': -1},
            chair('ceo-armchair', 0.5, 0.81, 0), chair('manager-armchair', 0.28, 0.5, 90),
            chair('accountant-armchair', 0.72, 0.5, 270),
            {'id': 'corridor-door', 'label': 'Door', 'x': 0.68, 'y': 0.0, 'z': 0.33, 'width_x': 0.2, 'depth_y': 0.04,
             'height_m': 2.1, 'facing_degrees_y': 180}],
            'zones': [{'id': 'table-right-zone', 'label': 'Table right zone', 'x': 0.86, 'y': 0.5}]}
        refs = {f'{room}-View-{v}': {'name': f'{room}-View-{v}', 'type': 'Room', 'anchor_points': anchors}
                for v in ('From-Entrance', 'From-Right-Wall')}
        on = {'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        seated = lambda name, at, gaze, **kw: actor(name, f'at [{at}]', gaze_target=gaze,
                                                     placement={**on, 'anchor': at}, **kw)
        p = panel(seated('Director', 'ceo-armchair', 'Manager'), seated('Manager', 'manager-armchair', 'Accountant'),
                  seated('Accountant', 'accountant-armchair', 'Manager', in_frame=False),
                  ref=f'{room}-View-From-Right-Wall', scale='MS', camera_position='at table-right-zone',
                  drama_requirements={'shot_scale': 'MS', 'focus_priority': {
                      'primary_target': 'Manager', 'secondary_target': 'Director', 'focus_depth': 'Deep'}})
        p['state']['must_show'] = ['Director']
        block = blocking_block(panel_blocking(p, None, refs.get, '9:16'))
        self.assertIn('Director at its frame-right end, Manager at its far long side — at right angles', block)
        self.assertIn('- Director (seated, at [ceo-armchair]): cut by the frame-right edge, 2.1 m from the lens, '
                      '1.0 m nearer than Manager: a little larger than Manager, no nearer', block)
        self.assertNotIn('out of focus', block)

    def test_an_empty_chair_in_frame_is_named(self):
        """Lincor S1P6: Yason stood up; the render dropped his empty chair at the frame edge, P7 drew it again."""
        bridge = 'Bridge-View-To-Entrance'
        row = {'id': 'operator-chairs', 'label': 'Operator chairs', 'x': 0.5, 'y': 0.58, 'z': 0.2, 'width_x': 0.72,
               'depth_y': 0.13, 'facing_degrees_y': 180, 'height_m': 1.05, 'notes': 'Three swivel chairs on tracks.'}
        anchors = {'room_m': [4.5, 5.0], 'room_height_m': 2.6, 'zones': [], 'objects': [
            row, {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.2, 'depth_y': 0.0}]}
        refs = {'Bridge-View-From-Entrance': {'name': 'Bridge-View-From-Entrance', 'type': 'Room',
                                              'anchor_points': anchors},
                bridge: {'name': bridge, 'type': 'Room'}}
        on = {'anchor': 'operator-chairs', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        seated = [actor('Meta', 'the center station', placement=on),
                  actor('Kerk', 'the left-wall station', placement={**on, 'relation': 'left-of'})]
        b = panel_blocking(panel(*seated, ref=bridge), None, refs.get, '16:9')
        self.assertIn('Frame inventory: 2 people (the lines below) besides the background extras a BGD line asks for, '
                      'and these standing objects, left to right, one entry each (a row of seats seat by seat): [operator-chairs] frame-left, 4.4 m, empty; [operator-chairs] '
                      'frame-center, 4.4 m; [entrance-door] frame-center, 7.3 m; [operator-chairs] frame-right, 4.4 m.',
                      blocking_block(b))  # the right-wall chair, frame-left from the far wall
        full = panel(*seated, actor('Yason', 'the right-wall station', placement={**on, 'relation': 'right-of'}),
                     ref=bridge)
        self.assertNotIn(' m, empty', blocking_block(panel_blocking(full, None, refs.get, '16:9')))

    def test_who_stands_right_behind_someone_takes_their_frame_side(self):
        """Lincor S1P9: Yason 1.6 m behind seated Meta read 'frame-center' to her 'frame-left'; the render moved Meta
        to the next chair and put Yason behind her empty one."""
        bridge = 'Bridge-View-To-Entrance'
        row = {'id': 'operator-chairs', 'label': 'Operator chairs', 'x': 0.5, 'y': 0.58, 'z': 0.2, 'width_x': 0.72,
               'depth_y': 0.13, 'facing_degrees_y': 180, 'height_m': 1.05, 'notes': 'Three swivel chairs on tracks.'}
        anchors = {'room_m': [4.5, 5.0], 'room_height_m': 2.6, 'objects': [
            row, {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.2, 'depth_y': 0.0}],
            'zones': [{'id': 'aft-floor', 'label': 'Aft floor', 'x': 0.5, 'y': 0.26}]}
        refs = {'Bridge-View-From-Entrance': {'name': 'Bridge-View-From-Entrance', 'type': 'Room',
                                              'anchor_points': anchors},
                bridge: {'name': bridge, 'type': 'Room'}}
        on = {'anchor': 'operator-chairs', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}
        p = panel(actor('Meta', 'the center station', placement=on),
                  actor('Kerk', 'the left-wall station', placement={**on, 'relation': 'left-of'}),
                  actor('Yason', 'behind Meta on [aft-floor]',
                        placement={'anchor': 'aft-floor', 'relation': 'at', 'target': '', 'distance_m': 0,
                                   'posture': 'standing'}),
                  ref=bridge, scale='MS', drama_requirements={'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Meta'}})
        lines = {ln.split(' (')[0][2:]: ln for ln in blocking_block(panel_blocking(p, None, refs.get, '16:9')).splitlines()
                 if ln.startswith('- ')}
        meta_side = lines['Meta'].split('): ')[1].split(',')[0]
        self.assertIn(f'): {meta_side}, ', lines['Yason'])
        self.assertIn('directly behind Meta, deeper in the frame', lines['Yason'])
        self.assertNotIn('directly behind', lines['Kerk'])  # beside Meta, as deep

    def test_a_standing_walker_into_a_tilted_down_frame_gets_an_entrance(self):
        """Lincor S1P6: the camera tilted down to the seated pair cut Yason's head off the top along his whole walk in,
        so the video prompt never said he enters."""
        bridge = 'Bridge-View-To-Entrance'
        row = {'id': 'operator-chairs', 'label': 'Operator chairs', 'x': 0.5, 'y': 0.58, 'z': 0.2, 'width_x': 0.72,
               'depth_y': 0.13, 'facing_degrees_y': 180, 'height_m': 1.05, 'notes': 'Three swivel chairs on tracks.'}
        anchors = {'room_m': [4.5, 5.0], 'room_height_m': 2.6, 'objects': [
            row, {'id': 'entrance-door', 'label': 'Door', 'x': 0.5, 'y': 0.0, 'z': 0.4, 'width_x': 0.2, 'depth_y': 0.0}],
            'zones': [{'id': 'console-walkway-right', 'label': 'Walkway', 'x': 0.81, 'y': 0.74},
                      {'id': 'aft-floor', 'label': 'Aft floor', 'x': 0.5, 'y': 0.26}]}
        refs = {'Bridge-View-From-Entrance': {'name': 'Bridge-View-From-Entrance', 'type': 'Room',
                                              'anchor_points': anchors},
                bridge: {'name': bridge, 'type': 'Room'}}
        on = {'anchor': 'operator-chairs', 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': 'seated'}

        def shot(index, zone, in_frame):
            p = panel(actor('Meta', 'the center station', placement=on),
                      actor('Kerk', 'the left-wall station', placement={**on, 'relation': 'left-of'}),
                      actor('Yason', f'at [{zone}]', in_frame=in_frame,
                            placement={'anchor': zone, 'relation': 'at', 'target': '', 'distance_m': 0,
                                       'posture': 'standing'}),
                      ref=bridge, scale='MS', drama_requirements={'shot_scale': 'MS',
                                                                  'focus_priority': {'primary_target': 'Meta'}})
            return {**p, 'panel_index': index}

        p6, p7 = shot(6, 'console-walkway-right', False), shot(7, 'aft-floor', True)
        annotate([{'scene_id': 1, 'panels': [p6, p7]}], refs.get, '16:9')
        self.assertTrue(any(line.startswith('Yason enters from off-screen left') for line in p6['screen_directions']),
                        p6.get('screen_directions'))

    def test_the_pass_1b_check_leaves_pass_1a_framing_alone(self):
        """Its annotate framed Max out on Pass 1A's own actors: Pass 2 and the refs saw that, the final annotate not."""
        from lib.studio.screenwriter.enforce import _position_issues
        refs = {**REFS, 'Ann': {'name': 'Ann'}, 'Max': {'name': 'Max'}}
        p1a = {'panels': [panel(actor('Ann', 'at [window-zone]'), actor('Max', 'at [long-sofa]'), scale='ECU',
                                drama_requirements={'focus_priority': {'primary_target': 'Ann'}})]}
        before = copy.deepcopy(p1a)
        _position_issues(p1a, {'panels': []}, {'scene_local_id': 1}, refs, '9:16')
        self.assertEqual(p1a, before)

    def test_annotate_is_idempotent(self):
        scenes = [{'scene_id': 1, 'panels': [panel(actor('Max', 'at the [long-sofa]'), camera_x=0.95, camera_y=0.95)]}]
        first = annotate(scenes, REFS.get)
        before = copy.deepcopy(scenes)
        again = annotate(scenes, REFS.get)
        self.assertEqual((first['placed'], len(first['camera_fixed'])), (1, 0))
        self.assertEqual(len(again['camera_fixed']), 0)
        self.assertEqual(scenes, before)
        self.assertIn('x_m', scenes[0]['panels'][0]['state']['actors'][0]['pos'])

    def test_no_anchors_no_blocking(self):
        self.assertIsNone(panel_blocking(panel(actor('Max', 'at [x]'), ref='Street-View-Primary'), None, REFS.get))


class MannequinColourTests(unittest.TestCase):
    """WWIMF fresh run: Evelin was yellow in scene 1 and blue in scene 2, listed second instead of third."""

    def test_a_name_keeps_its_colour_and_a_panel_never_repeats_one(self):
        from lib.studio.room_blocking import palette
        s1, s2 = palette(['The-Man', 'The-Bride', 'Evelin']), palette(['The-Man', 'Evelin', 'The-Bride'])
        self.assertEqual(s1, s2)
        self.assertEqual(len(set(s1.values())), 3)
        self.assertLessEqual({c for c, _ in s1.values()}, {'red', 'blue', 'yellow', 'magenta'})
        crowd = palette([f'Guest-{i}' for i in range(8)])
        self.assertEqual(len(set(crowd.values())), 8)


class LedgerMetricTests(unittest.TestCase):
    def test_moves_are_measured_in_metres_once_positions_exist(self):
        scene = {'scene_id': 1, 'panels': [
            {**panel(actor('Max', 'at the [long-sofa]')), 'panel_index': 1},
            {**panel(actor('Max', 'at the [window-zone]')), 'panel_index': 2},
        ]}
        annotate([scene], REFS.get)
        issues = ledger.check([scene])
        self.assertEqual(len(issues), 1)
        self.assertRegex(issues[0].message, r'moves \d+\.\d m')
        scene['panels'][1]['state']['actors'][0]['motion_action'] = 'walks to the window'
        self.assertEqual(ledger.check([scene]), [])


class BackgroundWallTests(unittest.TestCase):
    def _line(self, view, position, scale='CU', **extra):
        p = panel(actor('Janet', position, **extra), ref=f'Cafe-{view}', scale=scale)
        b = panel_blocking(p, None, REFS.get)
        return background_line(b), inventory_line(b) or ''

    def test_entrance_camera_sees_the_far_wall_behind_a_far_table(self):
        line, inventory = self._line('View-From-Entrance', 'Seated in the [chair on street side of key table].')
        self.assertIn('far wall', line)
        # the table stands in frame: the inventory places it, the background line does not repeat it
        self.assertIn('[key-table] frame-', inventory)
        self.assertNotIn('[key-table]', line)

    def test_reverse_camera_sees_the_entrance_wall_and_door(self):
        # she looks into the room, at the reverse camera: facing the door, a close shot would turn to her face
        line, inventory = self._line('View-To-Entrance', 'Standing by the [entrance-door].', scale='MS',
                                     gaze_target='[key-table]')
        self.assertIn('entrance wall', line)
        self.assertIn('[entrance-door] frame-', inventory)
        self.assertNotIn('[entrance-door]', line)

    def test_line_goes_into_the_blocking_block(self):
        b = panel_blocking(panel(actor('Janet', 'Seated in the [chair on street side of key table].'), scale='CU'),
                           None, REFS.get)
        self.assertIn(background_line(b), blocking_block(b))


class AerialShotTests(unittest.TestCase):
    """A wide shot from above keeps its world disposition but gets no eye-level blocking block or sketch."""
    SEATED = 'Seated in the [chair on street side of key table]'

    def _blocked(self, **extra):
        from lib.studio.blocking_sketch import panel_blocking as render_blocking
        return render_blocking(panel(actor('Janet', self.SEATED), **extra), None, REFS.get)

    def test_shots_from_above_skip_the_blocking(self):
        for extra in ({'drama_requirements': {'camera_angle': "Bird's-eye"}},
                      {'camera_position': 'drone high above the cafe roof'},
                      {'camera_position': "bird's-eye crane over the tables"}):
            with self.subTest(extra):
                self.assertTrue(is_aerial(panel(actor('Janet', self.SEATED), **extra)))
                self.assertIsNone(self._blocked(**extra))

    def test_camera_z_alone_is_no_aerial_shot(self):
        """camera_z is annotate's output: read back, a high-angle outdoor WS turned aerial on the next run."""
        self.assertFalse(is_aerial(panel(actor('Janet', self.SEATED), camera_z=0.85,
                                         location_references=['Square-View-Primary'])))

    def test_eye_level_wide_and_tight_overhead_keep_it(self):
        self.assertIsNotNone(self._blocked(camera_z=0.55, camera_position='near entrance-door'))
        self.assertIsNotNone(self._blocked(scale='MS', drama_requirements={'camera_angle': "Bird's-eye"}))

    def test_a_high_camera_indoors_keeps_it(self):
        """Lincor S1P7: a 'High-angle' WS from the screen of a 2.6 m control room, camera_z 0.8, lost its blocking;
        the panel camera takes the height, scaled under the ceiling."""
        b = self._blocked(camera_z=0.85, drama_requirements={'camera_angle': 'High-angle'})
        self.assertIsNotNone(b)
        self.assertLessEqual(b.camera.position[2], 3.0)

    def test_a_crane_with_a_stated_high_angle_keeps_it(self):
        """Eagan S2P1: a 'High-angle' WS 'crane near entrance-door' lost its sketch; the angle sets the height."""
        high = {'camera_position': 'crane near entrance-door', 'drama_requirements': {'camera_angle': 'High-angle'}}
        self.assertFalse(is_aerial(panel(actor('Janet', self.SEATED), **high)))
        self.assertIsNotNone(self._blocked(**high))
        self.assertTrue(is_aerial(panel(actor('Janet', self.SEATED), camera_position='crane over the tables')))

    def test_annotate_places_people_and_keeps_the_text_camera(self):
        p = panel(actor('Janet', self.SEATED), camera_x=0.5, camera_y=0.1, camera_z=0.9,
                  camera_position='drone over the tables')
        annotate([{'panels': [p]}], REFS.get)
        self.assertIn('pos', p['state']['actors'][0])
        self.assertIn('key-table', p['visual_disposition'])
        self.assertEqual(p['camera_z'], 0.9)
        self.assertNotIn('camera_look_x', p)


class TallRoomTests(unittest.TestCase):
    HALL = 'Hall-View-From-Entrance'
    REFS = {HALL: {'name': HALL, 'type': 'Room', 'anchor_points': {**ANCHORS, 'room_m': [30, 40], 'room_height_m': 18}}}

    def test_camera_height_is_human_scale_in_a_tall_room(self):
        """A high angle is crane height on a 3 m ladder (camera_z 0.8), not 80% of an 18 m ceiling; eye level is
        eye level."""
        p = panel(actor('Janet', 'Seated in the [chair on street side of key table]'), ref=self.HALL,
                  drama_requirements={'camera_angle': 'High-angle'})
        b = panel_blocking(p, None, self.REFS.get)
        self.assertEqual(b.room_h, 18.0)
        self.assertAlmostEqual(b.camera.position[2], 2.4)
        annotate([{'panels': [p]}], self.REFS.get)
        self.assertEqual(p['camera_z'], 0.8)
        level = panel(actor('Janet', 'Seated in the [chair on street side of key table]'), ref=self.HALL)
        self.assertAlmostEqual(panel_blocking(level, None, self.REFS.get).camera.position[2], 1.55)


class RaisedEntranceTests(unittest.TestCase):
    def test_a_wide_shot_from_the_head_of_a_stair_shaft_looks_down_at_the_people(self):
        from test_room_plan import shaft
        vfe = 'Shaft-View-From-Entrance'
        refs = {vfe: {'name': vfe, 'type': 'Room', 'anchor_points': shaft()}}
        b = panel_blocking(panel(actor('Fortunato', 'standing at the [foot-landing]'), ref=vfe), None, refs.get)
        self.assertGreater(b.camera.position[2], 9.0)  # in the archway 8 m up, not on the shaft's floor
        self.assertLess(b.camera.target[2], 2.0)


class OutdoorSketchTests(unittest.TestCase):
    def test_every_outdoor_heading_renders_without_walls(self):
        from types import SimpleNamespace
        from lib.studio.artist.view_catalog import _OUTDOOR_VIEW_SUFFIXES
        from lib.studio.room_blocking import sketch_spec
        cam = SimpleNamespace(position=(4.0, 1.0, 1.6), target=(4.0, 6.0, 1.6), hfov=60)
        for suffix in [*_OUTDOOR_VIEW_SUFFIXES, 'View-From-Entrance']:
            b = SimpleNamespace(anchors={'room_m': [8, 8]}, camera=cam, aspect=(9, 16), poses={}, room_m=[8, 8],
                                location='Street', suffix=suffix, cut_back=False, roll=0.0, cast=(), view_aspect=0.0, carried=(), gate=False,
                                audience=())
            self.assertEqual(sketch_spec(b)['outdoor'], suffix in _OUTDOOR_VIEW_SUFFIXES, suffix)


class OverShoulderHeightTests(unittest.TestCase):
    """WWIMF S2P3: a deep-focus MS on a seated man over a standing woman's shoulder."""
    ROOM_M = (8.0, 9.5)
    PANEL = {'scale': 'MS', 'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {
        'primary_target': 'Man', 'focus_depth': 'Deep'}},
             'state': {'actors': [{'name': n, 'in_frame': n != 'Bride'} for n in ('Man', 'Bride', 'Evelin')]}}

    def poses(self):
        return {'Man': Pose(0.5, 0.755, 339.2, 'seated', 'sofa', 'placement', looks_at='Bride'),
                'Bride': Pose(0.288, 0.284, 32.2, 'standing', 'side-zone', 'placement', looks_at=''),
                'Evelin': Pose(0.5, 0.389, 180.0, 'standing', 'center-zone', 'placement', looks_at='Man')}

    def shot(self):
        from lib.studio.room_blocking import _edge_of_frame
        poses = self.poses()
        camera, _, _, ots = panel_camera(self.PANEL, 'View-From-Entrance', poses, self.ROOM_M, 4.0, (9, 16),
                                         {'room_m': list(self.ROOM_M)})
        return camera, ots, _edge_of_frame(camera, poses['Evelin'], self.ROOM_M)

    def test_standing_partner_keeps_her_shoulder_in_frame(self):
        camera, ots, edge = self.shot()
        self.assertEqual(ots, 'Evelin')
        self.assertIsNotNone(edge)
        self.assertGreater(camera.position[2], 1.3)  # her shoulder, not the seated man's eye level

    def test_a_partner_against_the_wall_is_no_over_the_shoulder(self):
        poses = {'Ann': Pose(0.5, 0.05, 180, 'standing', None, 'placement'),
                 'Max': Pose(0.5, 0.5, 0, 'standing', None, 'placement')}
        p = panel(actor('Ann', ''), actor('Max', ''), scale='MCU',
                  drama_requirements={'focus_priority': {'primary_target': 'Max'}})
        self.assertIsNone(panel_camera(p, 'View-From-Entrance', poses, (10, 4), 3.0, (9, 16), ANCHORS)[3])


class SingleLineTests(unittest.TestCase):
    """Amontillado: shot/reverse singles of Montresor and Fortunato, the partner off-frame, crossed the 180° line."""
    VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
             'View-Center-To-Far', 'View-Center-To-Entrance', 'View-By-Far-Wall', 'View-By-Entrance')
    PAIR = ('Montresor', 'Fortunato')

    def single(self, who, view, spots, views=VIEWS):
        room = {'room_m': [8, 8], 'room_height_m': 3, 'objects': [], 'zones': [
            {'id': 'entrance-threshold', 'x': 0.5, 'y': 0.04},
            *({'id': f'{n.lower()}-spot', 'x': x, 'y': y} for n, (x, y) in zip(self.PAIR, spots))]}
        refs = {f'Den-{v}': {'type': 'Room', **({'anchor_points': room} if v == 'View-From-Entrance' else {})}
                for v in views}
        other = ({*self.PAIR} - {who}).pop()
        p = panel(*(actor(n, '', in_frame=n == who, gaze_target=o, placement={
            'anchor': f'{n.lower()}-spot', 'relation': 'at', 'posture': 'standing'}) for n, o in zip(self.PAIR, self.PAIR[::-1])),
                  ref=f'Den-{view}', scale='CU', drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': who}})
        b = panel_blocking(p, None, refs.get, '9:16')
        return b, _off_side(b.camera, who, other, b.poses, b.room_m)

    def looks_right(self, b, who):
        """The subject's eyeline points to frame-right."""
        x, y = b.poses[who].metres(b.room_m)
        rad = math.radians(b.poses[who].facing_deg)
        return project(b.camera, (x + math.sin(rad), y - math.cos(rad), 1.6))[0] > project(b.camera, (x, y, 1.6))[0]

    def test_a_single_from_across_the_line_turns_to_the_master_side(self):
        b, off = self.single('Montresor', 'View-To-Entrance', ((0.35, 0.6), (0.6, 0.4)))
        self.assertFalse(off)
        self.assertEqual(b.suffix, 'View-Center-To-Far')  # the depth station nearest the camera, 4 m in
        self.assertIn('crosses the line between Montresor and Fortunato', b.turned)
        self.assertTrue(_faces(b.camera, b.poses, ['Montresor'], b.room_m))

    def test_shot_and_reverse_singles_look_to_opposite_frame_sides(self):
        shots = [self.single(who, 'View-To-Entrance', ((0.35, 0.6), (0.6, 0.4))) for who in self.PAIR]
        self.assertEqual([off for _, off in shots], [False, False])
        self.assertNotEqual(*(self.looks_right(b, who) for (b, _), who in zip(shots, self.PAIR)))

    def test_the_face_wins_over_the_line(self):
        """Only the far-wall camera sees Montresor's face, across the line: the single keeps it."""
        for view in ('View-From-Entrance', 'View-To-Entrance'):
            b, off = self.single('Montresor', view, ((0.3, 0.3), (0.7, 0.7)), ('View-From-Entrance', 'View-To-Entrance'))
            self.assertEqual((b.suffix, off), ('View-To-Entrance', True), view)
            self.assertTrue(_faces(b.camera, b.poses, ['Montresor'], b.room_m))


class ScreenDirectionTests(unittest.TestCase):
    """Entries, exits and off-frame looks in screen terms, from the actor's spot in the next panel."""

    def scene(self, scale='CU'):
        first = panel(actor('Max', 'standing at the [long-sofa]', gaze_target='Ann'),
                      actor('Ann', 'standing at the [window-zone]', in_frame=False), scale=scale)
        second = panel(actor('Max', 'standing at the [window-zone]'), actor('Ann', 'standing at the [long-sofa]'))
        scene = {'scene_id': 1, 'panels': [{**first, 'panel_index': 1}, {**second, 'panel_index': 2}]}
        annotate([scene], REFS.get)
        return scene['panels']

    def test_exit_entry_and_off_frame_look(self):
        from lib.animation.prompt_builder import _location_map
        first, second = self.scene()
        self.assertEqual(first['screen_directions'], [
            'Max walks out of frame off-screen right; the camera holds and does not follow.',
            'Max looks off-screen to the right.',
            'Ann enters from off-screen right and moves toward the center of the frame.'])
        self.assertNotIn('screen_directions', second)  # the last panel has no next spot
        self.assertIn('On screen: Max walks out of frame', _location_map(first))


class WideSketchTests(unittest.TestCase):
    """A panel sketch widens to its location view's proportions; the frame stays its central band."""

    def blocking(self, view_size, scale='CU'):
        import tempfile
        from PIL import Image
        from lib.studio.blocking_sketch import panel_blocking as sketch_blocking
        with tempfile.TemporaryDirectory() as tmp:
            Image.new('RGB', view_size).save(png := Path(tmp) / 'cafe.png')
            return sketch_blocking(panel(actor('Max', 'standing at the [long-sofa]'), scale=scale), None, REFS.get,
                                   '9:16', {ROOM: str(png)})

    def test_close_up_keeps_frame_height_and_lens_and_widens_to_the_view(self):
        from lib.studio.room_blocking import sketch_spec
        b = self.blocking((1600, 900))
        view = sketch_spec(b)['views'][0]
        self.assertAlmostEqual(b.view_aspect, 16 / 9)
        self.assertEqual((view['height_px'], view['frame_width_px']), (1024, 576))
        self.assertAlmostEqual(view['width_px'] / view['height_px'], 16 / 9, places=2)
        vfov = lambda h, w_over_h: math.tan(math.radians(h) / 2) / w_over_h  # tan(vfov/2): the frame's height
        self.assertAlmostEqual(vfov(view['hfov_degrees'], 16 / 9), vfov(b.camera.hfov, 9 / 16), places=6)
        self.assertIn('undimmed central band', blocking_block(b, with_sketch=True))
        self.assertNotIn('central band', blocking_block(b))

    def test_without_the_view_png_or_a_frame_shaped_view_the_sketch_is_the_frame(self):
        from lib.studio.room_blocking import sketch_spec
        for b in (panel_blocking(panel(actor('Max', 'standing at the [long-sofa]'), scale='CU'), None, REFS.get),
                  self.blocking((900, 1600))):
            view = sketch_spec(b)['views'][0]
            self.assertNotIn('frame_width_px', view)
            self.assertEqual((view['width_px'], view['height_px'], view['hfov_degrees']), (576, 1024, b.camera.hfov))
            self.assertNotIn('central band', blocking_block(b, with_sketch=True))

    def test_wide_lens_widens_no_further_than_the_cap(self):
        from lib.studio.blocking import SKETCH_HFOV_MAX
        from lib.studio.room_blocking import sketch_spec
        view = sketch_spec(self.blocking((3000, 900), scale='WS'))['views'][0]
        self.assertLessEqual(view['hfov_degrees'], SKETCH_HFOV_MAX + 1e-6)

    def test_mark_frame_dims_only_outside_the_band(self):
        import tempfile
        from PIL import Image
        from lib.studio.blocking_sketch import _mark_frame
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / 's.png'
            Image.new('RGB', (160, 90), (0, 0, 200)).save(png)
            _mark_frame(png, 50)
            img = Image.open(png)
            self.assertEqual(img.getpixel((80, 45)), (0, 0, 200))
            self.assertGreater(img.getpixel((10, 45))[0], 100)
            self.assertEqual(img.getpixel((55, 45)), (0, 0, 0))


if __name__ == '__main__':
    unittest.main()
