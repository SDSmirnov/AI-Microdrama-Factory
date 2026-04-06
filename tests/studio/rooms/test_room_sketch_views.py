"""Room sketch: camera stations, view cuts and sketch indices."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from lib.studio.geometry.views.anchor_prompt import _anchor_visibility_block
from lib.studio.geometry.views.view_geometry import ROOM_LENS_HFOV, _view_aspect_ratio
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.rooms.room_geometry import room_eye_m
from tests.support import FIXTURES
from lib.studio.geometry.render3d.shapes import room_scenes


# Trimmed copies of two real room refs (VFE with anchors + derived view JSONs).
FIXTURE = FIXTURES / 'room_sketch'


def _anchors(objects=None, room_m=(5.0, 8.0), **extra):
    return {
        'room_m': list(room_m),
        'objects': objects if objects is not None else [
            {'id': 'near-table', 'x': 0.2, 'y': 0.3, 'z': 0.4,
             'width_x': 0.3, 'depth_y': 0.2, 'facing_degrees_y': 180},
            {'id': 'wall-panel', 'x': 0.8, 'y': 0.7, 'z': 0.7,
             'width_x': 0.02, 'depth_y': 0.02, 'facing_degrees_y': -1},
        ],
        **extra,
    }


class SpecTests(unittest.TestCase):
    def test_camera_spec_and_aspect(self):
        spec = build_sketch_spec(
            _anchors(), ['Room-View-From-Entrance', 'Room-View-To-Entrance'], {}
        )
        first, second = spec['views']
        # Both stand behind their removed wall, the 5 m wall's half span filling a 75° frame at the cut: 3.26 m back.
        back = 2.5 / math.tan(math.radians(ROOM_LENS_HFOV / 2))
        self.assertAlmostEqual(first['position_m'][1], 0.02 * 8 + 0.5 - back, places=2)
        self.assertAlmostEqual(second['position_m'][1], 0.98 * 8 - 0.5 + back, places=2)
        self.assertEqual(second['forward'], [0.0, -1.0])
        self.assertEqual(first['hfov_degrees'], ROOM_LENS_HFOV)
        self.assertEqual(first['position_m'][2], room_eye_m(3.0))
        # 5 m wide x 8 m deep x 3 m fallback ceiling: the view faces the
        # 5 x 3 wall, so it is landscape (16:9), not the old plan-ratio 3:4.
        self.assertEqual((first['width_px'], first['height_px']), (1024, 576))

    def test_narrow_room_side_view_stands_behind_the_removed_wall(self):
        # heping-7-server-hold: 3.8 x 6.5 x 2.8 m, racks along the right wall.
        objects = [
            {'id': 'desk-left-wall', 'x': 0.1, 'y': 0.3, 'z': 0.3,
             'width_x': 0.2, 'depth_y': 0.2},
            {'id': 'server-racks-right', 'x': 0.88, 'y': 0.5, 'z': 0.4,
             'width_x': 0.22, 'depth_y': 0.72},
        ]
        side, = build_sketch_spec(
            _anchors(objects=objects, room_m=(3.8, 6.5), room_height_m=2.8),
            ['Room-View-From-Left-Wall'], {})['views']
        # Capped 3 m behind the left wall; the lens widens past 55° to compensate.
        self.assertAlmostEqual(side['position_m'][0], 0.02 * 3.8 - 3.0)
        self.assertGreater(side['hfov_degrees'], 55.0)
        self.assertLessEqual(side['hfov_degrees'], 90.0)
        # The desk centred before the cut is hidden; the clip removes the wall
        # but stops at the racks' front face.
        self.assertEqual(side['culled_ids'], ['desk-left-wall'])
        wall_gap = 0.02 * 3.8 - side['position_m'][0]
        self.assertGreater(side['clip_start_m'], wall_gap)
        self.assertLessEqual(side['clip_start_m'], 3.5)

    def test_panel_cameras_stand_at_the_station(self):
        # The reference stands behind the station's cut; a panel camera stays at the spot with the in-room lens, so the
        # cut never strikes a person standing behind the station.
        from lib.studio.geometry.blocking.view_choice import _panel_rig, panel_lens_m
        anchors = _anchors(room_m=(4.5, 6.5))
        self.assertEqual(panel_lens_m('View-Center-To-Far', anchors, 3.0), (2.25, 3.25))
        self.assertAlmostEqual(_panel_rig('View-Center-To-Far', (4.5, 6.5), 3.0)[0], 77.0, delta=0.1)
        self.assertEqual(_panel_rig('View-By-Far-Wall', (4.5, 6.5), 3.0)[1], 0.0)

    def test_the_frame_fills_the_room_at_the_cut_and_never_past_it(self):
        from lib.studio.geometry.views.view_geometry import _view_rig
        for room_m, height in (((3.8, 6.5), 2.8), ((5.0, 4.0), 2.7), ((2.5, 2.5), 2.4), ((5.5, 4.0), 2.7)):
            for suffix in ('View-From-Entrance', 'View-From-Left-Wall', 'View-Center-To-Far', 'View-By-Entrance'):
                hfov, back = _view_rig(suffix, room_m, height)
                aw, ah = (int(p) for p in _view_aspect_ratio(suffix, room_m, {}, height).split(':'))
                half_w = back * math.tan(math.radians(hfov) / 2)
                half_h = half_w * ah / aw
                eye, span = room_eye_m(height), room_m[1] if suffix == 'View-From-Left-Wall' else room_m[0]
                section = (span / 2, eye, height - eye)
                self.assertTrue(all(f <= s + 1e-2 for f, s in zip((half_w, half_h, half_h), section)), f'{room_m} {suffix}')
                self.assertTrue(any(abs(f - s) < 2e-2 for f, s in zip((half_w, half_h, half_h), section)),
                                f'{room_m} {suffix}: the frame falls short of the room at the cut')

    def test_prompt_lens_matches_the_sketch(self):
        names = [f'Room-View-{s}' for s in ('From-Entrance', 'To-Entrance',
                                             'From-Left-Wall', 'From-Right-Wall')]
        anchors = _anchors(room_m=(3.8, 6.5), room_height_m=2.8)
        for view in build_sketch_spec(anchors, names, {})['views']:
            block = _anchor_visibility_block(
                anchors, view['suffix'], camera_inset_m=0.5)
            self.assertIn(f"H-FOV:    ~{view['hfov_degrees']:.0f}°", block, view['suffix'])

    def test_center_and_by_views_cut_at_their_station(self):
        # Martin-Daphne living room, 5.5 x 4 x 2.7 m: a lens at the centre station framed 4 m of the 5.5 m entrance
        # wall and cut its floor line off; By-Entrance 0.88 m out framed a 1 m slab of the door. Each now cuts the
        # room at its station and stands back behind the cut until the cut's cross-section fills the frame.
        import math
        anchors = _anchors(room_m=(5.5, 4.0), room_height_m=2.7)
        names = ['Room-View-Center-To-Entrance', 'Room-View-Center-To-Far', 'Room-View-By-Entrance', 'Room-View-By-Far-Wall']
        stations = {'Room-View-Center-To-Entrance': 2.0, 'Room-View-Center-To-Far': 2.0,
                    'Room-View-By-Entrance': 1.2, 'Room-View-By-Far-Wall': 2.8}
        from lib.studio.geometry.views.view_geometry import _view_rig
        for view in build_sketch_spec(anchors, names, {})['views']:
            (_, y, eye), forward = view['position_m'], view['forward'][1]
            back = _view_rig(view['suffix'], (5.5, 4.0), 2.7)[1]
            self.assertAlmostEqual(y + forward * back, stations[view['name']], delta=0.01, msg=view['name'])
            self.assertNotIn('target_m', view)  # level: the cut's floor enters at the frame's foot
            half_w = back * math.tan(math.radians(view['hfov_degrees']) / 2)
            half_h = half_w * view['height_px'] / view['width_px']
            self.assertLessEqual(half_h, eye + 0.05, view['name'])  # no void under the floor at the cut
            wall = abs(y - (0.0 if forward < 0 else 4.0))
            self.assertGreaterEqual(wall * math.tan(math.radians(view['hfov_degrees']) / 2), 2.75 - 0.05, view['name'])

    def test_by_view_culls_mid_room_furniture(self):
        objects = [{'id': 'coffee-table', 'x': 0.5, 'y': 0.5, 'z': 0.2, 'width_x': 0.2, 'depth_y': 0.1},
                   {'id': 'far-shelf', 'x': 0.5, 'y': 0.93, 'z': 0.3, 'width_x': 0.3, 'depth_y': 0.08}]
        spec = build_sketch_spec(_anchors(objects, room_m=(5.5, 4.0), room_height_m=2.7), ['Room-View-By-Far-Wall'], {})
        self.assertEqual(spec['views'][0]['culled_ids'], ['coffee-table'])

    def test_an_object_across_a_station_cut_is_sliced_and_listed_partial(self):
        # Martin-Daphne Center-To-Far: the sofa along the left wall, centred 5 cm short of the mid-room cut and
        # reaching 1.1 m past it, vanished whole from sketch and prompt alike.
        objects = [{'id': 'left-wall-sofa', 'x': 0.09, 'y': 0.488, 'z': 0.15, 'width_x': 0.173, 'depth_y': 0.575},
                   {'id': 'near-lamp', 'x': 0.2, 'y': 0.3, 'z': 0.3, 'width_x': 0.05, 'depth_y': 0.05}]
        anchors = _anchors(objects, room_m=(5.5, 4.0), room_height_m=2.7)
        view, = build_sketch_spec(anchors, ['Room-View-Center-To-Far'], {})['views']
        self.assertEqual((view['culled_ids'], view['sliced_ids']), (['near-lamp'], ['left-wall-sofa']))
        block = _anchor_visibility_block(anchors, 'View-Center-To-Far', camera_inset_m=0.5)
        hidden, partial = block.split('OBJECTS BEHIND THE CAMERA')[1].split('OBJECTS PARTIALLY VISIBLE')
        self.assertIn('near-lamp', hidden)
        self.assertIn('left-wall-sofa', partial)
        # A wall view's cut still hides what stands against its wall whole.
        view, = build_sketch_spec(anchors, ['Room-View-To-Entrance'], {})['views']
        self.assertNotIn('sliced_ids', view)

    def test_a_station_cut_never_slices_a_kept_object(self):
        # By-Entrance, cut 1.2 m from the entrance: an armchair centred before the wall but reaching past the cut was
        # drawn sliced; the clip stops at its face, past the far wall behind the lens.
        chair = {'id': 'armchair-near', 'x': 0.3, 'y': 0.25, 'z': 0.2, 'width_x': 0.15, 'depth_y': 0.3}
        view, = build_sketch_spec(_anchors([chair], room_m=(5.5, 4.0), room_height_m=2.7),
                                  ['Room-View-By-Entrance'], {})['views']
        lens_y, chair_back = view['position_m'][1], (0.25 + 0.15) * 4.0
        self.assertEqual(view['culled_ids'], [])
        self.assertLessEqual(view['clip_start_m'], lens_y - chair_back + 1e-6)
        self.assertGreater(view['clip_start_m'], lens_y - 4.0)  # the far wall behind the lens is clipped

    def test_view_aspect_uses_room_cross_section_not_plan_ratio(self):
        from lib.studio.geometry.views.view_geometry import _view_aspect_ratio
        # 5 m wide x 8 m deep x 2.6 m high. The entrance view faces the
        # 5 x 2.6 wall, so it is landscape even though the plan is portrait.
        self.assertEqual(
            _view_aspect_ratio('View-From-Entrance', (5.0, 8.0), {}, 2.6), '16:9'
        )
        # The left-wall view faces the 8 x 2.6 wall, so it is wider.
        self.assertEqual(
            _view_aspect_ratio('View-From-Left-Wall', (5.0, 8.0), {}, 2.6), '21:9'
        )
        # A tall narrow room still gets a portrait view when its wall is
        # taller than it is wide.
        self.assertEqual(
            _view_aspect_ratio('View-From-Entrance', (2.0, 8.0), {}, 4.0), '9:16'
        )

    def test_view_aspect_falls_back_without_dimensions(self):
        from lib.studio.geometry.views.view_geometry import _view_aspect_ratio
        config = {'reference_characters': {'ref_aspect_ratio': '4:5'}}
        self.assertEqual(
            _view_aspect_ratio('View-From-Entrance', None, config, 2.6), '4:5'
        )

    def test_side_views_stand_mirrored_behind_their_walls_with_the_room_lens(self):
        # Learning living room, 5.5 x 4 x 2.7 m: at 1.55 m and 55° from 0.36 m in, the floor entered 4.5 m out.
        left, right = build_sketch_spec(_anchors(room_m=(5.5, 4.0), room_height_m=2.7),
                                        ['Room-View-From-Left-Wall', 'Room-View-From-Right-Wall'], {})['views']
        self.assertLess(left['position_m'][0], 0)
        self.assertAlmostEqual(left['position_m'][0] + right['position_m'][0], 5.5)
        self.assertEqual(left['hfov_degrees'], ROOM_LENS_HFOV)
        self.assertEqual(left['position_m'][2], 1.35)

    def test_the_doorway_is_cut_at_the_entrance_door(self):
        def shell(**door):
            door = {'id': 'entrance-door', 'label': 'Door', 'category': 'door', 'x': 0.8, 'y': 0.0, 'z': 0.39,
                    'width_x': 0.16, 'depth_y': 0.03, 'height_m': 2.1, **door}
            spec = build_sketch_spec(_anchors(objects=[door], room_m=(5.5, 4.0), room_height_m=2.7),
                                     ['Room-View-To-Entrance'], {})
            scene, = room_scenes(spec)
            return {m.name: m for m in scene.meshes if (m.name or '').startswith('entrance-wall')}
        self.assertEqual(set(shell(opens='inward', leaf_state='closed')), {'entrance-wall'})  # no hole beside it
        arch = shell(opens='none', leaf_state='open')
        self.assertEqual(set(arch), {'entrance-wall-left', 'entrance-wall-right', 'entrance-wall-lintel'})
        xs = [v[0] for v in arch['entrance-wall-left'].verts]
        self.assertAlmostEqual(max(xs), 0.8 * 5.5 - 0.16 * 5.5 / 2, places=2)

    def test_a_piece_whose_stated_foot_is_on_another_rests_on_it(self):
        console = {'id': 'tv-console', 'x': 0.95, 'y': 0.5, 'z': 0.1, 'width_x': 0.08, 'depth_y': 0.45, 'height_m': 0.55,
                   'placement': 'floor'}
        tv = {'id': 'television', 'label': 'Flat television on the console', 'x': 0.95, 'y': 0.5, 'z': 0.319,
              'width_x': 0.01, 'depth_y': 0.23, 'height_m': 0.62, 'placement': 'floor'}
        lamp = {'id': 'floor-lamp', 'label': 'Floor lamp', 'x': 0.1, 'y': 0.1, 'z': 0.3, 'width_x': 0.05, 'depth_y': 0.05,
                'height_m': 1.6, 'placement': 'floor'}
        spec = build_sketch_spec(_anchors(objects=[console, tv, lamp], room_m=(5.5, 4.0), room_height_m=2.7),
                                 ['Room-View-From-Entrance'], {})
        z = {o['id']: o['center_m'][2] - o['size_m'][2] / 2 for o in spec['objects']}
        self.assertAlmostEqual(z['television'], 0.55)
        self.assertEqual(z['floor-lamp'], 0.0)

    def test_yaw_follows_facing_convention(self):
        objects = [{'id': 'desk', 'x': 0.5, 'y': 0.5, 'z': 0.5,
                    'width_x': 0.04, 'depth_y': 0.025, 'facing_degrees_y': 45}]
        spec = build_sketch_spec(
            _anchors(objects=objects), ['Room-View-From-Entrance'], {}
        )
        self.assertEqual(spec['objects'][0]['yaw_degrees'], 45.0)

    def test_elongated_rows_keep_axis_aligned_footprints(self):
        objects = [{'id': 'server-racks-left', 'x': 0.12, 'y': 0.48, 'z': 0.4,
                    'width_x': 0.22, 'depth_y': 0.72, 'facing_degrees_y': 90}]
        spec = build_sketch_spec(
            _anchors(objects=objects), ['Room-View-From-Entrance'], {}
        )
        # Rotating this row by 90 degrees would turn it across the room.
        self.assertEqual(spec['objects'][0]['yaw_degrees'], 0.0)

    def test_fallback_boxes_stay_inside_room(self):
        for stem in ('heping-7-hold-view-from-entrance',
                     'warehouse-breach-view-from-entrance'):
            data = json.loads((FIXTURE / f'{stem}.json').read_text())
            spec = build_sketch_spec(
                data['anchor_points'], ['Room-View-From-Entrance'], {},
                data.get('visual_desc', ''),
            )
            room_h = spec['room_m'][2]
            for obj in spec['objects']:
                low = obj['center_m'][2] - obj['size_m'][2] / 2
                high = obj['center_m'][2] + obj['size_m'][2] / 2
                self.assertGreaterEqual(low, -1e-6, f'{stem}/{obj["id"]} below floor')
                self.assertLessEqual(high, room_h + 1e-6, f'{stem}/{obj["id"]} above ceiling')

    def test_high_surface_features_are_thin(self):
        objects = [{'id': 'partial-roof-span', 'x': 0.5, 'y': 0.5, 'z': 0.98,
                    'width_x': 0.85, 'depth_y': 0.7}]
        spec = build_sketch_spec(
            _anchors(objects=objects, room_height_m=4.0), ['Room-View-From-Entrance'], {}
        )
        roof = spec['objects'][0]
        self.assertEqual(roof['category'], 'panel')
        self.assertLessEqual(roof['size_m'][2], 0.25)
        self.assertGreater(roof['size_m'][2], 0.15)
        self.assertLessEqual(roof['center_m'][2] + roof['size_m'][2] / 2, 4.0)

    def test_invalid_room_dimensions_are_rejected(self):
        for bad in ({'room_m': None}, _anchors(room_m=(0, 8)), _anchors(room_m=(5,))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                build_sketch_spec(bad, ['Room-View-From-Entrance'], {})


class SketchIndexTests(unittest.TestCase):
    def test_one_scene_run_keeps_the_other_scenes(self):
        """blocking-sketches 1 rewrote the index with scene 1 only: S2P2 lost its sketch entry."""
        import json
        from lib.studio.geometry.blocking.blocking_sketch import write_index
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / 'blocking_sketches.json'
            index.write_text(json.dumps({'S001_P01': 'old1.png', 'S001_P02': 'gone.png', 'S002_P02': 's2.png'}))
            write_index(index, [(1, 1, 'b')], {'b': root / 'new1.png'}, root)
            self.assertEqual(json.loads(index.read_text()), {'S001_P01': 'new1.png', 'S002_P02': 's2.png'})


class OutdoorFrontTests(unittest.TestCase):
    STEPS = {'id': 'stone-steps', 'category': 'platform', 'x': 0.5, 'y': 0.8, 'width_x': 0.3, 'depth_y': 0.1,
             'height_m': 0.72, 'facing_degrees_y': -1}
    WALL = {'id': 'clapboard-wall', 'category': 'panel', 'x': 0.5, 'y': 0.9, 'width_x': 0.6, 'depth_y': 0.03,
            'height_m': 5.0, 'facing_degrees_y': 0}
    DOOR = {'id': 'plank-door', 'x': 0.5, 'y': 0.92, 'z': 1.82 / 8, 'width_x': 0.12, 'depth_y': 0.02, 'height_m': 2.2,
            'facing_degrees_y': 0}

    def spec(self, objects, views=(), room_m=(10, 10)):
        spec = build_sketch_spec(_anchors(objects, room_m, room_height_m=8.0), list(views), {}, outdoor=True)
        return {o['id']: o for o in spec['objects']}, spec['views']

    def test_a_door_over_steps_stands_on_them_in_front_of_its_wall(self):
        spec, _ = self.spec([self.STEPS, self.WALL, self.DOOR])
        x, y, z = spec['plank-door']['center_m']
        self.assertAlmostEqual(z - 1.1, 0.72)
        wall = spec['clapboard-wall']
        self.assertLess(y, wall['center_m'][1] - wall['size_m'][1] / 2)
        spec, _ = self.spec([self.WALL, {**self.DOOR, 'z': 1.1 / 8}])
        self.assertAlmostEqual(spec['plank-door']['center_m'][2], 1.1)  # no steps: on the ground

    def test_ground_dug_out_is_flat_and_a_mound_is_not(self):
        hole, mound = ({'id': i, 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 0.4, 'depth_y': 0.2,
                        'height_m': 1.4, 'placement': 'floor'} for i in ('washed-out-ravine', 'brick-rubble-mound'))
        spec, _ = self.spec([hole, mound])
        self.assertTrue(spec['washed-out-ravine']['sunken'])
        self.assertLess(spec['washed-out-ravine']['size_m'][2], 0.1)
        self.assertAlmostEqual(spec['brick-rubble-mound']['size_m'][2], 1.4)

    def test_an_edge_camera_is_cut_past_a_house_across_its_lens_not_one_closing_the_far_end(self):
        house = {'id': 'house-facade', 'x': 0.87, 'y': 0.5, 'width_x': 0.18, 'depth_y': 0.2, 'height_m': 6}
        end = {'id': 'far-end-facade', 'x': 0.5, 'y': 0.96, 'width_x': 0.95, 'depth_y': 0.08, 'height_m': 6}
        tree = {'id': 'left-oak-tree', 'x': 0.2, 'y': 0.5, 'width_x': 0.05, 'depth_y': 0.05, 'height_m': 6}
        _, views = self.spec([house, end, tree], ['Street-View-Ortho-Opposite'], (60, 60))
        self.assertIn('house-facade', views[0]['culled_ids'])
        self.assertNotIn('left-oak-tree', views[0]['culled_ids'])
        _, views = self.spec([end, tree], ['Street-View-Ortho-Opposite'], (60, 60))
        self.assertEqual([], views[0]['culled_ids'])
