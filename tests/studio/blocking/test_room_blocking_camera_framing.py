"""Room blocking: framing, poses, anchoring and annotation."""
import copy
import unittest
from pathlib import Path
from tests.support import CAFE_ANCHORS as ANCHORS, CAFE_REFS as REFS, CAFE_ROOM as ROOM, blocking_actor as actor, blocking_panel as panel
from lib.studio.geometry.blocking.lens_clearance import _inside_body
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking


class CameraTests(unittest.TestCase):
    def test_segment_box_slab_test(self):
        from lib.studio.geometry.blocking.lens_clearance import _segment_hits
        box = ((-0.1, -0.1, 0.0), (0.1, 0.1, 1.0))
        self.assertTrue(_segment_hits((-1, 0, 0.5), (1, 0, 0.5), *box, 0.0))
        self.assertFalse(_segment_hits((-1, 0.3, 0.5), (1, 0.3, 0.5), *box, 0.0))
        self.assertTrue(_segment_hits((-1, 0.12, 0.5), (1, 0.12, 0.5), *box, 0.03))   # inside the margin
        self.assertFalse(_segment_hits((-1, 0, 1.5), (-0.5, 0, 0.5), *box, 0.0))     # ends before the box

    def test_heads_pitch_toward_the_person_they_look_at(self):
        from lib.studio.geometry.blocking.mannequins import _NECK_PITCH, head_pitch
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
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
        from lib.studio.qa.critic import _blocking_qa_block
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
            with mock.patch('lib.studio.artist.panels.panel_sketch', return_value=png) as sketch_of:
                text, sketch, _ = _panel_blocking_context({}, panel(actor('Max', 'at the [long-sofa]'), scale='ECU'),
                                                       project, '9:16')
        sketch_of.assert_called_once()
        self.assertIsNotNone(sketch)
        self.assertIn('IMAGE 1', text)
        self.assertIn('Shot size: extreme close-up', text)

    def test_block_states_shot_size_and_overrides_the_style_lens(self):
        from lib.studio.geometry.blocking.blocking import BLOCKING_OVERRIDES, SHOT_SIZES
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
