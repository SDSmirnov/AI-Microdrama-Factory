"""Sketch-backed room references: geometry spec, Blender render, ref injection.

No test in this module calls a paid image API. The Blender-dependent checks are
skipped when Blender is not installed.
"""
import argparse
import base64
import io
import itertools
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lib.commands.setup as setup
from lib.core.project import Project
from lib.llm.openrouter import OpenRouterLLM
from lib.studio import artist, room_sketch
from lib.studio.artist import _VIEW_CAMERA, _project_image_x
from lib.studio.room_sketch import build_sketch_spec, render_sketches, resolve_room_height_m
from lib.studio.room_geometry import room_eye_m
from lib.studio.render3d.shapes import room_scenes

# Trimmed copies of two real room refs (VFE with anchors + derived view JSONs).
FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'room_sketch'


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
    def test_door_handedness_reaches_the_sketch_spec(self):
        doors = [
            {'id': 'entrance-hatch', 'label': 'hatch', 'x': 0.5, 'y': 0.0, 'z': 0.35,
             'width_x': 0.2, 'depth_y': 0.0, 'facing_degrees_y': 180, 'hinge_side': 'x0'},
            {'id': 'side-door', 'label': 'door', 'x': 1.0, 'y': 0.4, 'z': 0.35,
             'width_x': 0.0, 'depth_y': 0.12, 'facing_degrees_y': 270, 'hinge_side': 'y1'},
            {'id': 'odd-door', 'label': 'door', 'x': 0.5, 'y': 1.0, 'z': 0.35,
             'width_x': 0.2, 'depth_y': 0.0, 'facing_degrees_y': 0, 'hinge_side': 'y0'},
        ]
        spec = build_sketch_spec(_anchors(doors), ['Room-View-To-Entrance'], {}, 'Room.')
        signs = {o['id']: o['hinge_sign'] for o in spec['objects']}
        # x0 on a wall running along x → low end; y1 on a side wall → high end;
        # a hinge side across the wall's run is ignored.
        self.assertEqual(signs, {'entrance-hatch': -1, 'side-door': 1, 'odd-door': 0})

    def test_room_height_sources(self):
        explicit = resolve_room_height_m(_anchors(room_height_m=2.6), 'nothing')
        self.assertEqual(explicit, (2.6, 'anchor_points.room_height_m'))
        described = resolve_room_height_m(_anchors(), 'steel deck, 2.6 m ceiling, rust')
        self.assertEqual(described[0], 2.6)
        self.assertEqual(described[1], 'visual_desc ceiling phrase')
        # Paraphrased double-height ceilings must not fall back to 3 m: the
        # mansion fixture says "a double-height 6m ceiling" and, in the
        # To-Entrance view, "The ceiling is a double-height 6m".
        self.assertEqual(
            resolve_room_height_m(_anchors(), '10x8m room with a double-height 6m ceiling')[0],
            6.0,
        )
        self.assertEqual(
            resolve_room_height_m(_anchors(), 'The ceiling is a double-height 6m, and the floor is concrete.')[0],
            6.0,
        )
        self.assertEqual(resolve_room_height_m(_anchors(), 'no height here')[0], 3.0)
        # a concert hall's ceiling is a ceiling, not a typo for the 3 m fallback
        self.assertEqual(resolve_room_height_m(_anchors(room_height_m=18), '')[0], 18.0)
        self.assertEqual(resolve_room_height_m(_anchors(), 'hall with a 22 m ceiling')[0], 22.0)

    def test_category_heights_and_floor_placement(self):
        spec = build_sketch_spec(_anchors(), ['Room-View-From-Entrance'], {})
        table = spec['objects'][0]
        self.assertEqual(table['category'], 'table')
        self.assertAlmostEqual(table['size_m'][2], 0.75)
        # Furniture is based on the floor; the anchor z=0.4 is not its centre.
        self.assertAlmostEqual(table['center_m'][2], 0.375)

        # A wall panel keeps its anchor z but is clamped to the room.
        panel = spec['objects'][1]
        self.assertEqual(panel['category'], 'panel')
        self.assertAlmostEqual(panel['center_m'][2], 1.95)
        self.assertAlmostEqual(panel['size_m'][2], 2.1)

    def test_explicit_height_wins_over_category_default(self):
        with_height = _anchors(objects=[{
            'id': 'desk', 'x': 0.5, 'y': 0.5, 'z': 0.4,
            'width_x': 0.2, 'depth_y': 0.2, 'height_m': 0.9,
        }])
        spec = build_sketch_spec(with_height, ['Room-View-From-Entrance'], {})
        self.assertEqual(spec['objects'][0]['category'], 'table')
        self.assertEqual(spec['objects'][0]['size_m'][2], 0.9)
        self.assertAlmostEqual(spec['objects'][0]['center_m'][2], 0.45)

    def test_a_sideways_flight_keeps_its_world_footprint(self):
        """width_x/depth_y are world extents whichever way the model runs."""
        stairs = {'id': 'side-stairs', 'label': 'Side Stairs', 'x': 0.5, 'y': 0.5, 'width_x': 0.8, 'depth_y': 0.25,
                  'height_m': 1.0, 'facing_degrees_y': 270}
        obj = build_sketch_spec(_anchors(objects=[stairs]), ['Room-View-From-Entrance'], {})['objects'][0]
        self.assertEqual(obj['category'], 'staircase')
        a = math.radians(obj['yaw_degrees'])
        sx, sy = obj['size_m'][:2]
        self.assertAlmostEqual(abs(sx * math.cos(a)) + abs(sy * math.sin(a)), 4.0)
        self.assertAlmostEqual(abs(sx * math.sin(a)) + abs(sy * math.cos(a)), 2.0)

    def test_a_balcony_stays_up_where_its_anchor_puts_it(self):
        balcony = {'id': 'upper-portico-balcony', 'label': 'Second-Storey Projecting Stone Balcony', 'x': 0.5,
                   'y': 0.5, 'z': 0.66, 'width_x': 0.5, 'depth_y': 0.2, 'height_m': 1.6}
        anchors = _anchors(objects=[balcony], room_m=(36.0, 35.0), room_height_m=14)
        obj = build_sketch_spec(anchors, ['Room-View-From-Entrance'], {})['objects'][0]
        self.assertEqual(obj['category'], 'balcony')
        self.assertAlmostEqual(obj['center_m'][2], 0.66 * 14)  # not dropped onto the floor

    def test_walkable_structures_are_grounded_on_the_floor(self):
        objects = [
            {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.6, 'z': 0.4,
             'width_x': 0.25, 'depth_y': 0.5, 'height_m': 2.7},
            {'id': 'stage', 'label': 'Raised Stage', 'x': 0.2, 'y': 0.2, 'z': 0.5,
             'width_x': 0.2, 'depth_y': 0.2, 'height_m': 0.9},
        ]
        spec = build_sketch_spec(_anchors(objects=objects), ['Room-View-From-Entrance'], {})
        by_id = {o['id']: o for o in spec['objects']}

        stairs = by_id['grand-staircase']
        self.assertEqual(stairs['category'], 'staircase')
        self.assertAlmostEqual(stairs['center_m'][2], 2.7 / 2)  # base at z=0, not anchor z
        platform = by_id['stage']
        self.assertEqual(platform['category'], 'platform')
        self.assertAlmostEqual(platform['center_m'][2], 0.9 / 2)

    def test_unmatched_objects_fall_back_to_generic(self):
        objects = [{'id': 'mystery-thing', 'label': 'Unidentified fixture',
                    'x': 0.5, 'y': 0.5, 'z': 0.5,
                    'width_x': 0.2, 'depth_y': 0.2}]
        spec = build_sketch_spec(_anchors(objects=objects), ['Room-View-From-Entrance'], {})
        obj = spec['objects'][0]
        self.assertEqual(obj['category'], 'generic')
        self.assertAlmostEqual(obj['size_m'][2], 0.6)

    def test_office_armchair_is_a_swivel_chair_not_a_sofa(self):  # Doppelganger meeting room
        from lib.studio.room_models import classify_object, is_swivel
        for name in ('ceo-office-armchair', 'executive-armchair', 'swivel-chair', 'operator-chair'):
            self.assertEqual(classify_object({'id': name}), 'chair', name)
            self.assertTrue(is_swivel({'id': name}), name)
        self.assertEqual(classify_object({'id': 'leather-armchair'}), 'sofa')
        self.assertFalse(is_swivel({'id': 'dining-chair'}))

    def test_quadruped_keywords_scale_the_model(self):
        from lib.studio.room_models import classify_object, keyword_dims_m
        self.assertEqual(classify_object({'id': 'guard-dog'}), 'quadruped')
        self.assertEqual(keyword_dims_m({'id': 'guard-dog'}), (0.6, 0.35, 0.9))
        self.assertEqual(classify_object({'id': 'horse'}), 'quadruped')
        self.assertEqual(keyword_dims_m({'id': 'horse'}), (1.6, 0.7, 2.4))

    def test_every_category_has_a_distinct_colour(self):
        from lib.studio.room_models import CATEGORY_HEX
        self.assertEqual(len(set(CATEGORY_HEX.values())), len(CATEGORY_HEX))
        spec = build_sketch_spec(_anchors(), ['Room-View-From-Entrance'], {})
        for obj in spec['objects']:
            self.assertEqual(len(obj['color']), 3)
            self.assertTrue(all(0.0 <= channel <= 1.0 for channel in obj['color']))

    def test_notes_do_not_override_id_and_label(self):
        from lib.studio.room_models import classify_object
        # Real fixtures describe a locker by the hatch above it and a deep
        # shelf by the monitors on it; notes must not change the category.
        self.assertEqual(classify_object({
            'id': 'life-vest-locker', 'label': 'Life-vest locker',
            'notes': 'Bolted under the watertight hatch.',
        }), 'cabinet')
        self.assertEqual(classify_object({
            'id': 'server-racks-left', 'label': 'Server racks image-left wall',
            'notes': 'Monitors and UPS units are stacked here.',
        }), 'cabinet')

    def test_legacy_anchor_ids_classify(self):
        """Ids and labels taken from 88 legacy room JSONs (anchors-from-tests)."""
        from lib.studio.room_models import classify_object
        cases = {
            # Small props and object parts are not drawn.
            ('laptop-on-table', 'laptop'): 'skip',
            ('blanket-on-sofa', 'knitted blanket'): 'skip',
            ('wall-text', "Wall Text 'Центра контроло'"): 'skip',
            ('headboard', 'Upholstered Headboard'): 'skip',
            # The id wins over prose modifiers in the label.
            ('work-counter', 'Light wood work counter'): 'counter',
            ('speaker-left', 'Black Floor-Standing Speaker North'): 'cabinet',
            ('photo-cluster-entrance-left', 'Photo Cluster (entrance wall, left of door)'): 'artwork',
            # Plural folding: shelves -> shelf, boxes -> box.
            ('far-wall-shelves', 'Shelves on dark far wall'): 'shelf',
            ('gift-boxes', 'Gift Boxes'): 'crate',
            # Ceiling fixtures are flat, not floor lamps.
            ('ceiling-light', 'Recessed Ceiling Light'): 'batten',
            ('floor-lamp', 'Floor Lamp'): 'lamp',
            ('kitchen-island', 'Kitchen Island'): 'table',
            ('stove', 'Stove'): 'cabinet',
            ('full-length-mirror', '2m tall thin-framed black mirror'): 'artwork',
            ('archway-to-living-room', 'Archway to Living Room'): 'door',
            ('panoramic-windows', 'Floor-to-Ceiling Windows'): 'window',
            ('spacesuit-1', 'Spacesuit 1'): 'column',
            ('flower-wall', 'Flower Wall Backdrop'): 'panel',
            ('dining-booth', 'dining booth'): 'sofa',
            # The head noun names it: 'light' is the sofa's colour, not a lamp (WWIMF sketched a floor lamp).
            ('light-leather-sofa', 'Light Leather Sofa'): 'sofa',
            ('light-post', 'Light post'): 'lamppost',
        }
        for (obj_id, label), category in cases.items():
            self.assertEqual(classify_object({'id': obj_id, 'label': label}), category, obj_id)

    def test_the_head_noun_decides_not_its_place_or_group(self):
        """The Chiomonte wine shop a weak model planned: a wall-hung crucifix drew as a 2.4 m wall panel, the card
        table as a chair, glassware on the counter as a table on the floor."""
        from lib.studio.room_models import classify_object
        cases = {'wall-crucifix': 'artwork', 'table-and-chairs': 'table', 'counter-glassware': 'skip',
                 'bar-counter': 'counter', 'back-wall': 'panel', 'wall-shelf': 'shelf', 'bar-stool': 'chair'}
        self.assertEqual({i: classify_object({'id': i}) for i in cases}, cases)

    def test_a_counter_is_floor_standing(self):
        objects = [{'id': 'bar-counter', 'x': 0.2, 'y': 0.5, 'z': 0.4, 'width_x': 0.1, 'depth_y': 0.6,
                    'height_m': 1.1, 'facing_degrees_y': 90}]
        [counter] = build_sketch_spec(_anchors(objects=objects), ['Room-View-From-Entrance'], {})['objects']
        self.assertEqual((counter['category'], counter['center_m'][2], counter['size_m'][2]), ('counter', 0.55, 1.1))

    def test_low_small_things_are_props_low_wide_ones_are_not(self):
        objects = [{'id': 'brass-tap', 'x': 0.01, 'y': 0.8, 'z': 0.4, 'width_x': 0.02, 'depth_y': 0.02,
                    'height_m': 0.25},
                   {'id': 'stage-platform', 'x': 0.5, 'y': 0.8, 'z': 0.0, 'width_x': 0.6, 'depth_y': 0.3,
                    'height_m': 0.2}]
        spec = build_sketch_spec(_anchors(objects=objects), ['Room-View-From-Entrance'], {})
        self.assertEqual([o['id'] for o in spec['objects']], ['stage-platform'])

    def test_small_props_are_not_drawn(self):
        objects = [{'id': 'mug-on-table', 'label': 'mug', 'x': 0.5, 'y': 0.5, 'z': 0.3,
                    'width_x': 0, 'depth_y': 0, 'facing_degrees_y': -1}]
        spec = build_sketch_spec(_anchors(objects=objects), ['Room-View-From-Entrance'], {})
        self.assertEqual(spec['objects'], [])

    def test_zero_footprint_gets_a_plausible_size(self):
        objects = [
            {'id': 'cream-leather-sofa', 'x': 0.5, 'y': 0.5, 'z': 0.0,
             'width_x': 0, 'depth_y': 0, 'facing_degrees_y': 90},
            {'id': 'entrance-double-doors', 'label': 'Entrance Double Doors',
             'x': 0.5, 'y': 0.0, 'z': 0.0, 'width_x': 0, 'depth_y': 0,
             'facing_degrees_y': 180},
            {'id': 'coffee-table-center', 'x': 0.98, 'y': 0.5, 'z': 0.0,
             'width_x': 0, 'depth_y': 0, 'facing_degrees_y': -1},
        ]
        sofa, door, table = build_sketch_spec(
            _anchors(objects=objects), ['Room-View-From-Entrance'], {})['objects']
        # Free-standing: local size, turned to its facing.
        self.assertEqual(sofa['size_m'][:2], [2.0, 0.9])
        self.assertEqual(sofa['yaw_degrees'], 90.0)
        # Wall-mounted: on the nearest wall, double-door span.
        self.assertAlmostEqual(door['center_m'][1], 0.05)
        self.assertEqual(door['size_m'][:2], [1.6, 0.1])
        # Keyword height and footprint; pulled inside the room.
        self.assertAlmostEqual(table['size_m'][2], 0.45)
        self.assertLessEqual(table['center_m'][0] + 0.55, 5.0 + 1e-9)

    def test_legacy_mansion_ids_classify(self):
        from lib.studio.room_models import classify_object
        self.assertEqual(classify_object({
            'id': 'entrance-doorway', 'label': 'Entrance Doorway',
        }), 'door')
        # "Display" must not beat "shelving".
        self.assertEqual(classify_object({
            'id': 'display-shelving-wall', 'label': 'Display Shelving Wall',
        }), 'shelf')
        self.assertEqual(classify_object({
            'id': 'monitor-rack-bolted', 'label': 'Bolted monitor rack frame',
        }), 'shelf')  # the head noun: shelving whatever it holds
        self.assertEqual(classify_object({
            'id': 'bar-section', 'label': 'Bar Section',
        }), 'counter')
        self.assertEqual(classify_object({
            'id': 'artwork-on-entrance-wall', 'label': 'Artwork on entrance wall',
        }), 'artwork')

    def test_wall_spanning_features_reach_the_ceiling(self):
        anchors = {
            'room_m': [10.0, 8.0],
            'objects': [
                {'id': 'fireplace-feature-wall', 'label': 'Fireplace feature wall',
                 'x': 0.15, 'y': 0.4, 'z': 0.5,
                 'width_x': 0.3, 'depth_y': 0.125},
                {'id': 'far-window-wall', 'label': 'Far window wall',
                 'x': 0.5, 'y': 1.0, 'z': 0.5,
                 'width_x': 1.0, 'depth_y': 0.01},
                {'id': 'display-shelving-wall', 'label': 'Display shelving wall',
                 'x': 0.98, 'y': 0.5, 'z': 0.5,
                 'width_x': 0.04, 'depth_y': 1.0},
                {'id': 'artwork-on-entrance-wall', 'label': 'Artwork on entrance wall',
                 'x': 0.65, 'y': 0.01, 'z': 0.6,
                 'width_x': 0, 'depth_y': 0},
            ],
        }
        spec = build_sketch_spec(anchors, ['Room-View-From-Entrance'], {}, '6 m ceiling')
        by_id = {obj['id']: obj for obj in spec['objects']}
        for obj in spec['objects']:
            if obj['id'] == 'artwork-on-entrance-wall':
                continue  # wall art hangs at human height, not floor-to-ceiling
            self.assertAlmostEqual(obj['size_m'][2], 6.0, msg=obj['id'])
            self.assertAlmostEqual(obj['center_m'][2], 3.0, msg=obj['id'])

        # The fireplace is declared 3 m across the room; snap it flat to the
        # nearest (left) wall with its 3 m span running along the wall.
        fireplace = by_id['fireplace-feature-wall']
        self.assertAlmostEqual(fireplace['center_m'][0], 0.25)
        self.assertAlmostEqual(fireplace['center_m'][1], 3.2)
        self.assertAlmostEqual(fireplace['size_m'][0], 0.5)
        self.assertAlmostEqual(fireplace['size_m'][1], 3.0)

        # Already wall-aligned features keep their declared footprint.
        window = by_id['far-window-wall']
        self.assertAlmostEqual(window['center_m'][1], 8.0 - 0.04)
        self.assertAlmostEqual(window['size_m'][0], 10.0)
        self.assertAlmostEqual(window['size_m'][1], 0.08)

        shelving = by_id['display-shelving-wall']
        self.assertAlmostEqual(shelving['center_m'][0], 10.0 - 0.2)
        self.assertAlmostEqual(shelving['size_m'][0], 0.4)
        self.assertAlmostEqual(shelving['size_m'][1], 8.0)

        # Art anchors often have zero width/depth: give them a framed panel
        # on the nearest wall instead of a 5 cm post.
        artwork = by_id['artwork-on-entrance-wall']
        self.assertAlmostEqual(artwork['center_m'][1], 0.03)
        self.assertAlmostEqual(artwork['size_m'][0], 1.2)
        self.assertAlmostEqual(artwork['size_m'][1], 0.06)
        self.assertAlmostEqual(artwork['size_m'][2], 0.8)

    def test_fixture_objects_are_mostly_recognisable(self):
        categories = set()
        generic = 0
        for stem in ('heping-7-hold-view-from-entrance',
                     'warehouse-breach-view-from-entrance'):
            data = json.loads((FIXTURE / f'{stem}.json').read_text())
            spec = build_sketch_spec(
                data['anchor_points'], ['Room-View-From-Entrance'], {},
                data.get('visual_desc', ''),
            )
            for obj in spec['objects']:
                categories.add(obj['category'])
                generic += obj['category'] == 'generic'
        self.assertLessEqual(generic, 3, f'too many generic objects: {sorted(categories)}')
        self.assertTrue(
            {'table', 'shelf', 'monitor', 'door', 'extinguisher', 'spool'} <= categories,
            f'missing recognisable categories: {sorted(categories)}',
        )

    def test_camera_spec_and_aspect(self):
        spec = build_sketch_spec(
            _anchors(), ['Room-View-From-Entrance', 'Room-View-To-Entrance'], {}
        )
        first, second = spec['views']
        # Both stand behind their removed wall, the 5 m wall's half span filling a 75° frame at the cut: 3.26 m back.
        back = 2.5 / math.tan(math.radians(artist.ROOM_LENS_HFOV / 2))
        self.assertAlmostEqual(first['position_m'][1], 0.02 * 8 + 0.5 - back, places=2)
        self.assertAlmostEqual(second['position_m'][1], 0.98 * 8 - 0.5 + back, places=2)
        self.assertEqual(second['forward'], [0.0, -1.0])
        self.assertEqual(first['hfov_degrees'], artist.ROOM_LENS_HFOV)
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
        from lib.studio.room_blocking import _panel_rig, panel_lens_m
        anchors = _anchors(room_m=(4.5, 6.5))
        self.assertEqual(panel_lens_m('View-Center-To-Far', anchors, 3.0), (2.25, 3.25))
        self.assertAlmostEqual(_panel_rig('View-Center-To-Far', (4.5, 6.5), 3.0)[0], 77.0, delta=0.1)
        self.assertEqual(_panel_rig('View-By-Far-Wall', (4.5, 6.5), 3.0)[1], 0.0)

    def test_the_frame_fills_the_room_at_the_cut_and_never_past_it(self):
        from lib.studio.artist import _view_rig
        for room_m, height in (((3.8, 6.5), 2.8), ((5.0, 4.0), 2.7), ((2.5, 2.5), 2.4), ((5.5, 4.0), 2.7)):
            for suffix in ('View-From-Entrance', 'View-From-Left-Wall', 'View-Center-To-Far', 'View-By-Entrance'):
                hfov, back = _view_rig(suffix, room_m, height)
                aw, ah = (int(p) for p in artist._view_aspect_ratio(suffix, room_m, {}, height).split(':'))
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
            block = artist._anchor_visibility_block(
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
        from lib.studio.artist import _view_rig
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
        block = artist._anchor_visibility_block(anchors, 'View-Center-To-Far', camera_inset_m=0.5)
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
        from lib.studio.artist import _view_aspect_ratio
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
        from lib.studio.artist import _view_aspect_ratio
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
        self.assertEqual(left['hfov_degrees'], artist.ROOM_LENS_HFOV)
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


class CreateOnlyTests(unittest.TestCase):
    def test_derived_jsons_get_material_reference_without_pngs(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            name = 'Test-Room'
            (ref_dir / 'test-room.json').write_text(json.dumps({
                'name': name, 'type': 'Room',
                'visual_desc': 'Steel room, 5m wide by 8m deep.',
                'logline_subject_info': 'A test room',
                'video_visual_desc': '', 'style_reference': '',
            }))
            project = Project()
            project.ref_dir = ref_dir
            artist.remake_room_refs(object(), project)
            created = sorted(ref_dir.glob('test-room-view-*.json'))
            self.assertGreaterEqual(len(created), 6)
            self.assertEqual(list(ref_dir.glob('*.png')), [])
            for path in created:
                data = json.loads(path.read_text())
                expected = '' if data['name'].endswith('View-From-Entrance') else (
                    f'{name}-View-From-Entrance'
                )
                self.assertEqual(data['style_reference'], expected, path.name)


class InjectionTests(unittest.TestCase):
    class CapturingLLM:
        def __init__(self):
            self.prompt = ''
            self.refs = []
            self.image_bytes = []
            self.kwargs = {}

        def make_image(self, prompt, refs=None, **kwargs):
            self.prompt = prompt
            self.refs = refs or []
            self.kwargs = kwargs
            # _render_single_ref closes PIL images in finally; snapshot their
            # bytes now so later API-payload checks do not touch closed files.
            for ref in self.refs:
                if hasattr(ref, 'save'):
                    buf = io.BytesIO()
                    ref.save(buf, format='PNG')
                    self.image_bytes.append(buf.getvalue())
            return b'image-bytes'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        self.project = Project()
        self.project.ref_dir = self.ref_dir
        self.base = 'Test-Room'
        self.entrance = f'{self.base}-View-From-Entrance'
        self.to_entrance = f'{self.base}-View-To-Entrance'
        self.derived = f'{self.base}-View-From-Left-Wall'
        grays = {
            self.entrance: 30,
            self.to_entrance: 60,
            self.derived: 90,
        }
        for name, gray in grays.items():
            # remake-room-refs --json-only leaves style_reference empty for
            # most derived views; injection must supply the truth PNGs itself.
            data = {'name': name, 'type': 'Room', 'visual_desc': 'Steel room.',
                    'style_reference': ''}
            (self.ref_dir / f'{name.lower()}.json').write_text(json.dumps(data))
            Image.new('RGB', (4, 4), (gray, gray, gray)).save(
                self.ref_dir / f'{name.lower()}.png'
            )
        Image.new('RGB', (4, 4), (200, 200, 200)).save(
            room_sketch.sketch_path(self.ref_dir, self.derived)
        )

    def _render(self, name, llm):
        info = json.loads((self.ref_dir / f'{name.lower()}.json').read_text())
        artist._render_single_ref(info, {}, self.project, llm, force=True)

    def test_sketch_leads_refs_and_prompt_names_all_truths(self):
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        # 3 images + 3 labels: sketch, VFE, VTE.
        self.assertEqual(len(llm.refs), 6)
        self.assertEqual(llm.refs[0].filename, str(room_sketch.sketch_path(self.ref_dir, self.derived)))
        self.assertIn('IMAGE 1 — GEOMETRY & FRAMING LOCK', llm.refs[1])
        self.assertEqual(llm.refs[2].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertIn('IMAGE 2 — BASE TRUTH', llm.refs[3])
        self.assertEqual(llm.refs[4].filename, str(self.ref_dir / f'{self.to_entrance.lower()}.png'))
        self.assertIn('IMAGE 3 — SECOND TRUTH', llm.refs[5])
        self.assertIn('TRUTH & FRAMING CONTRACT', llm.prompt)

    def test_vte_uses_vfe_alone_even_when_sketch_exists(self):
        llm = self.CapturingLLM()
        self._render(self.to_entrance, llm)
        self.assertEqual(len(llm.refs), 2)
        self.assertEqual(llm.refs[0].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertIn('IMAGE 1 — BASE TRUTH', llm.refs[1])
        self.assertNotIn('LAYOUT SKETCH', llm.prompt)
        self.assertIn('180-degree turn', llm.prompt)

    def test_render_prompt_hides_what_is_behind_the_camera(self):
        llm = self.CapturingLLM()
        self._render(self.to_entrance, llm)
        self.assertIn('BEHIND THE CAMERA, NOT VISIBLE: the far wall with its windows', llm.prompt)
        self.assertIn('never print them', llm.prompt)

    def test_room_view_aspect_uses_physical_dimensions(self):
        json_path = self.ref_dir / f'{self.to_entrance.lower()}.json'
        data = json.loads(json_path.read_text())
        data['room_dims'] = [5.0, 8.0]
        data['visual_desc'] = 'Steel room, 2.6 m ceiling.'
        json_path.write_text(json.dumps(data))
        llm = self.CapturingLLM()
        self._render(self.to_entrance, llm)
        # Facing the 5 m entrance wall in a 2.6 m room -> 5:2.6 -> nearest supported 16:9.
        self.assertEqual(llm.kwargs.get('aspect_ratio'), '16:9')
        self.assertIn('FRAMING: this view faces a 5.0 m wide, 2.6 m high wall', llm.prompt)
        self.assertIn('16:9 frame', llm.prompt)

    def test_existing_style_reference_is_not_duplicated(self):
        json_path = self.ref_dir / f'{self.derived.lower()}.json'
        data = json.loads(json_path.read_text())
        data['style_reference'] = self.entrance
        json_path.write_text(json.dumps(data))
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        self.assertEqual(len(llm.refs), 6)
        self.assertEqual(len(llm.image_bytes), 3)
        self.assertEqual(llm.refs[0].filename, str(room_sketch.sketch_path(self.ref_dir, self.derived)))
        self.assertEqual(llm.refs[2].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertEqual(llm.refs[4].filename, str(self.ref_dir / f'{self.to_entrance.lower()}.png'))

    def test_no_sketch_still_uses_both_truth_views(self):
        room_sketch.sketch_path(self.ref_dir, self.derived).unlink()
        json_path = self.ref_dir / f'{self.derived.lower()}.json'
        data = json.loads(json_path.read_text())
        data['style_reference'] = self.entrance
        json_path.write_text(json.dumps(data))
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        self.assertEqual(len(llm.refs), 4)
        self.assertEqual(llm.refs[0].filename, str(self.ref_dir / f'{self.entrance.lower()}.png'))
        self.assertEqual(llm.refs[2].filename, str(self.ref_dir / f'{self.to_entrance.lower()}.png'))
        self.assertNotIn('IMAGE 1 — LAYOUT SKETCH', llm.prompt)

    def test_canonical_entrance_never_gets_sketch_injection(self):
        Image.new('RGB', (4, 4), (200, 200, 200)).save(
            room_sketch.sketch_path(self.ref_dir, self.entrance)
        )
        llm = self.CapturingLLM()
        self._render(self.entrance, llm)
        self.assertEqual(llm.refs, [])
        self.assertNotIn('IMAGE 1', llm.prompt)

    def test_image_api_keeps_sketch_first(self):
        llm = self.CapturingLLM()
        self._render(self.derived, llm)
        # Use the snapshotted image bytes (sketch, VFE, VTE) because the PIL
        # objects in llm.refs are closed after _render_single_ref returns.
        self.assertEqual(len(llm.image_bytes), 3)
        backend = OpenRouterLLM(api_key='k', text_model='text', image_model='image')
        with mock.patch.object(backend, '_post_image_api', return_value={
                'data': [{'b64_json': 'aGk='}]}):
            backend._make_image_via_api('PROMPT', refs=llm.image_bytes)
        parts = backend._refs_to_image_api(llm.image_bytes)[0]
        self.assertEqual(len(parts), 3)
        images = []
        for part in parts:
            encoded = part['image_url']['url'].split(',', 1)[1]
            with Image.open(io.BytesIO(base64.b64decode(encoded))) as img:
                images.append(sum(img.convert('L').getdata()) / (img.width * img.height))
        # Sketch (200 gray) precedes entrance reference (30 gray).
        self.assertGreater(images[0], images[1])


class CommitTests(unittest.TestCase):
    """Commit and stale-marking behavior, exercised without Blender."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir = Path(self.tmp.name)
        (self.ref_dir / 'commit-room-view-from-entrance.json').write_text(json.dumps({
            'name': 'Commit-Room-View-From-Entrance', 'type': 'Room',
            'visual_desc': 'Room.', 'anchor_points': _anchors(),
        }))
        self.view_json = self.ref_dir / 'commit-room-view-to-entrance.json'
        self.view_json.write_text(json.dumps({
            'name': 'Commit-Room-View-To-Entrance', 'type': 'Room',
            'visual_desc': 'Room.', 'style_reference': '',
        }))
        self.project = Project()
        self.project.ref_dir = self.ref_dir

    @staticmethod
    def _fake_blender(spec_path, meta_path, blender_cmd):
        spec = json.loads(spec_path.read_text())
        for output in spec['outputs']:
            Path(output).write_bytes(b'sketch-bytes')

    def test_unchanged_sketches_do_not_remark_views_stale(self):
        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_blender):
            self.assertGreater(len(render_sketches(self.project, {})), 0)
            data = json.loads(self.view_json.read_text())
            data.pop('needs_regenerate', None)
            self.view_json.write_text(json.dumps(data))
            render_sketches(self.project, {})
        self.assertNotIn('needs_regenerate', json.loads(self.view_json.read_text()))

    def test_sketch_change_does_not_mark_vte_stale(self):
        derived = self.ref_dir / 'commit-room-view-from-left-wall.json'
        derived.write_text(json.dumps({
            'name': 'Commit-Room-View-From-Left-Wall', 'type': 'Room',
            'visual_desc': 'Room.', 'style_reference': '',
        }))
        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_blender):
            render_sketches(self.project, {})
        self.assertTrue(json.loads(derived.read_text())['needs_regenerate'])
        self.assertNotIn('needs_regenerate', json.loads(self.view_json.read_text()))

    def test_commit_failure_rolls_back_previous_sketches(self):
        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_blender):
            render_sketches(self.project, {})
        before = {p.name: p.read_bytes() for p in self.ref_dir.glob('*.sketch.png')}
        original_write = Path.write_bytes
        state = {'failed': False}

        def flaky(self, data):
            if self.name.endswith('.sketch.png.tmp') and not state['failed']:
                state['failed'] = True
                raise OSError('simulated disk failure')
            return original_write(self, data)

        with mock.patch.object(room_sketch, '_render_views', side_effect=self._fake_blender), \
                mock.patch.object(Path, 'write_bytes', flaky):
            with self.assertRaises(RuntimeError):
                render_sketches(self.project, {})
        after = {p.name: p.read_bytes() for p in self.ref_dir.glob('*.sketch.png')}
        self.assertEqual(after, before)
        self.assertEqual(list(self.ref_dir.glob('*.sketch.png.tmp')), [])


    def test_outdoor_view_with_nothing_in_frame_gets_no_sketch(self):
        (self.ref_dir / 'yard-view-primary.json').write_text(json.dumps({
            'name': 'Yard-View-Primary', 'type': 'Outdoor', 'visual_desc': 'Yard.',
            'anchor_points': {'room_m': [30, 40], 'station': [0.5, 0.45], 'objects': [
                {'id': 'main-facade', 'label': 'Facade', 'x': 0.5, 'y': 0.95, 'width_x': 0.9, 'depth_y': 0.1},
                {'id': 'iron-gate', 'label': 'Gate', 'x': 0.5, 'y': 0.05, 'width_x': 0.15, 'depth_y': 0.02}]}}))
        side = self.ref_dir / 'yard-view-ortho-primary.json'
        side.write_text(json.dumps({'name': 'Yard-View-Ortho-Primary', 'type': 'Outdoor', 'visual_desc': 'Side.'}))
        stale = room_sketch.sketch_path(self.ref_dir, 'Yard-View-Ortho-Primary')
        stale.write_bytes(b'old blank sketch')

        def fake(spec_path, meta_path, blender_cmd):
            self._fake_blender(spec_path, meta_path, blender_cmd)
            meta_path.write_text(json.dumps(room_sketch._view_meta(json.loads(spec_path.read_text()))))

        with mock.patch.object(room_sketch, '_render_views', side_effect=fake):
            rendered = render_sketches(self.project, {}, room_filter={'Yard'})
        self.assertEqual(sorted(rendered), ['Yard-View-Opposite'])  # the gate is in frame
        self.assertFalse(stale.exists())
        self.assertTrue(json.loads(side.read_text())['needs_regenerate'])


@unittest.skipUnless(shutil.which('blender'), 'Blender is not installed')
@pytest.mark.blender
class BlenderSketchTests(unittest.TestCase):
    def _project(self, fixture_copy, base):
        project = Project()
        project.ref_dir = fixture_copy
        meta_dir = fixture_copy.parent / 'meta'
        rendered = render_sketches(project, {}, meta_dir=meta_dir)
        self.assertGreater(len(rendered), 0)
        for path in rendered.values():
            with Image.open(path) as img:
                self.assertGreater(len(set(img.convert('RGB').getdata())), 1)
        source = json.loads((fixture_copy / f'{base}.json').read_text())
        entrance_name = source['name']
        base_name = entrance_name[: -(len('View-From-Entrance') + 1)]
        # Production names the meta sidecar from the JSON `name`, not the filename.
        meta = json.loads(
            (meta_dir / f'{room_sketch.safe_name(base_name)}.meta.json').read_text()
        )
        return meta, source['anchor_points'], base_name

    def _assert_ordering(self, meta, anchors, base_name, suffix):
        camera = _VIEW_CAMERA[suffix]
        view_meta = meta[f'{base_name}-{suffix}']
        objects = {o['id']: o for o in anchors['objects']}
        checked = 0
        for id_a, id_b in itertools.combinations(objects, 2):
            a, b = objects[id_a], objects[id_b]
            expected_a = _project_image_x(float(a['x']), float(a['y']), suffix)
            expected_b = _project_image_x(float(b['x']), float(b['y']), suffix)
            if abs(expected_a - expected_b) < 0.2:
                continue
            depth_a = float(a['y']) if camera[3] > 0 else 1 - float(a['y'])
            depth_b = float(b['y']) if camera[3] > 0 else 1 - float(b['y'])
            if camera[2] != 0:
                depth_a = float(a['x']) if camera[2] > 0 else 1 - float(a['x'])
                depth_b = float(b['x']) if camera[2] > 0 else 1 - float(b['x'])
            if abs(depth_a - depth_b) > 0.12:
                continue
            pair_a = view_meta.get(id_a)
            pair_b = view_meta.get(id_b)
            # Any lens: order must hold for objects ahead of the camera, in or
            # near the frame. Centres at the lens plane project to huge |img_x|.
            if not all(p and p['in_front'] and -1.0 <= p['img_x'] <= 2.0
                       for p in (pair_a, pair_b)):
                continue
            checked += 1
            self.assertGreater(
                (expected_a - expected_b) * (pair_a['img_x'] - pair_b['img_x']), 0,
                f'{suffix}: {id_a} vs {id_b} reversed',
            )
        return checked

    def test_real_room_fixtures_render_with_correct_lateral_ordering(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'refs'
            target.mkdir()
            for name in ('heping-7-hold', 'warehouse-breach'):
                for source in FIXTURE.glob(f'{name}-*.json'):
                    shutil.copyfile(source, target / source.name)
            for base in ('heping-7-hold-view-from-entrance',
                         'warehouse-breach-view-from-entrance'):
                meta, anchors, base_name = self._project(target, base)
                checked_total = 0
                for suffix in ('View-To-Entrance', 'View-From-Left-Wall',
                               'View-From-Right-Wall', 'View-Center-To-Entrance'):
                    checked_total += self._assert_ordering(meta, anchors, base_name, suffix)
                self.assertGreater(checked_total, 10,
                                   f'{base_name}: not enough comparable object pairs')

    def test_blender_failure_leaves_no_sketches(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref_dir = Path(tmp)
            name = 'Failure-Room-View-From-Entrance'
            (ref_dir / f'{name.lower()}.json').write_text(json.dumps({
                'name': name, 'type': 'Room', 'visual_desc': 'Room.',
                'anchor_points': _anchors(),
            }))
            project = Project()
            project.ref_dir = ref_dir
            with self.assertRaises(RuntimeError):
                render_sketches(project, {}, blender_cmd='no-such-blender-binary')
            self.assertEqual(list(ref_dir.glob('*.sketch.png')), [])


class WiringTests(unittest.TestCase):
    def test_cli_registers_new_flags_and_command(self):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers()
        setup.register(sub)
        refs = parser.parse_args(['refs', '--no-rooms'])
        self.assertTrue(refs.no_rooms)
        self.assertEqual(refs.func, setup.cmd_refs)
        for gone in ('remake-room-refs', 'room-anchors', 'room-sketches', 'extra-room-refs-qa'):
            with self.assertRaises(SystemExit), mock.patch('sys.stderr'):
                parser.parse_args([gone])
        views = parser.parse_args(['room-views', '--rooms', 'A,B', '--no-sketches'])
        self.assertEqual(views.func, setup.cmd_room_views)
        self.assertEqual(views.rooms, 'A,B')
        self.assertTrue(views.no_sketches)

    def test_makefile_has_geometry_first_chain(self):
        makefile = (Path(__file__).resolve().parents[1] / 'Makefile').read_text()
        self.assertIn('draft-with-sketches:', makefile)
        self.assertIn('$(MAKE) room-views VIEWS=truth\n', makefile)
        self.assertIn('$(MAKE) room-views VIEWS=used\n', makefile)
        self.assertIn('room-views:', makefile)
        for gone in ('remake-room-refs:', 'refs-entrance:', 'room-anchors:', 'room-sketches:',
                     'extra-room-refs-qa:', '\ndraft:'):
            self.assertNotIn(gone, makefile)


if __name__ == '__main__':
    unittest.main()


class ChairRowTests(unittest.TestCase):
    """Lincor control room: one 'operator-chairs' anchor, 3.2 m wide, was drawn as one stretched chair: a bench."""

    def spec(self, **row):
        anchors = {'room_m': [4.5, 5.0], 'objects': [{'id': 'operator-chairs', 'x': 0.5, 'y': 0.58, 'width_x': 0.72,
                                                       'depth_y': 0.13, 'facing_degrees_y': 180, 'height_m': 1.05,
                                                       **row}]}
        return build_sketch_spec(anchors, [], {})['objects']

    def test_counted_row_draws_one_chair_per_seat(self):
        chairs = self.spec(notes='Three olive-drab padded vinyl swivel chairs bolted to floor tracks.')
        self.assertEqual([round(o['center_m'][0], 2) for o in chairs], [1.17, 2.25, 3.33])
        self.assertTrue(all(o['size_m'][0] == 0.7 and o['yaw_degrees'] == 180 for o in chairs))

    def test_uncounted_or_sized_row_stays_one_object(self):
        self.assertEqual(len(self.spec(notes='A row of 0.6 m wide chairs.')), 1)
        self.assertEqual(len(self.spec(id='operator-chair', notes='Three chairs in all.')), 1)


class SketchIndexTests(unittest.TestCase):
    def test_one_scene_run_keeps_the_other_scenes(self):
        """blocking-sketches 1 rewrote the index with scene 1 only: S2P2 lost its sketch entry."""
        import json
        from lib.studio.blocking_sketch import write_index
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / 'blocking_sketches.json'
            index.write_text(json.dumps({'S001_P01': 'old1.png', 'S001_P02': 'gone.png', 'S002_P02': 's2.png'}))
            write_index(index, [(1, 1, 'b')], {'b': root / 'new1.png'}, root)
            self.assertEqual(json.loads(index.read_text()), {'S001_P01': 'new1.png', 'S002_P02': 's2.png'})


class BedFacingTests(unittest.TestCase):
    """Learning: a bed with its headboard on the left wall (facing 90, 1.75 m along x) was built with yaw 0, the
    headboard on the far side: a double bed 1.75 m wide."""

    @staticmethod
    def bed(facing, width_x, depth_y, x=0.23):
        from lib.studio.room_sketch import build_sketch_spec
        anchors = {'room_m': [3.8, 3.4], 'objects': [{'id': 'martin-bed', 'label': "Single child's bed", 'x': x,
                                                       'y': 0.79, 'z': 0.17, 'width_x': width_x, 'depth_y': depth_y,
                                                       'height_m': 0.85, 'facing_degrees_y': facing}]}
        return next(o for o in build_sketch_spec(anchors, [], {})['objects'] if o['id'] == 'martin-bed')

    def test_a_bed_turns_its_foot_the_way_it_faces(self):
        o = self.bed(90, 0.461, 0.265)
        self.assertEqual(o['yaw_degrees'], 90.0)
        self.assertLess(o['size_m'][0], o['size_m'][1])  # local: narrow across, long from head to foot

    def test_a_facing_across_the_bed_keeps_its_length_and_heads_to_the_nearer_wall(self):
        o = self.bed(0, 0.461, 0.265)
        self.assertEqual(o['yaw_degrees'], 90.0)
        self.assertAlmostEqual(o['size_m'][1], 0.461 * 3.8, places=2)
