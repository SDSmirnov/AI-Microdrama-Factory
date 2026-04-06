"""Room sketch: object classification, heights and furniture footprints."""
import json
import math
import unittest
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec, resolve_room_height_m
from tests.support import FIXTURES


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
        from lib.studio.geometry.rooms.room_models import classify_object, is_swivel
        for name in ('ceo-office-armchair', 'executive-armchair', 'swivel-chair', 'operator-chair'):
            self.assertEqual(classify_object({'id': name}), 'chair', name)
            self.assertTrue(is_swivel({'id': name}), name)
        self.assertEqual(classify_object({'id': 'leather-armchair'}), 'sofa')
        self.assertFalse(is_swivel({'id': 'dining-chair'}))

    def test_quadruped_keywords_scale_the_model(self):
        from lib.studio.geometry.rooms.room_models import classify_object, keyword_dims_m
        self.assertEqual(classify_object({'id': 'guard-dog'}), 'quadruped')
        self.assertEqual(keyword_dims_m({'id': 'guard-dog'}), (0.6, 0.35, 0.9))
        self.assertEqual(classify_object({'id': 'horse'}), 'quadruped')
        self.assertEqual(keyword_dims_m({'id': 'horse'}), (1.6, 0.7, 2.4))

    def test_every_category_has_a_distinct_colour(self):
        from lib.studio.geometry.rooms.room_models import CATEGORY_HEX
        self.assertEqual(len(set(CATEGORY_HEX.values())), len(CATEGORY_HEX))
        spec = build_sketch_spec(_anchors(), ['Room-View-From-Entrance'], {})
        for obj in spec['objects']:
            self.assertEqual(len(obj['color']), 3)
            self.assertTrue(all(0.0 <= channel <= 1.0 for channel in obj['color']))

    def test_notes_do_not_override_id_and_label(self):
        from lib.studio.geometry.rooms.room_models import classify_object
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
        from lib.studio.geometry.rooms.room_models import classify_object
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
        from lib.studio.geometry.rooms.room_models import classify_object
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
        from lib.studio.geometry.rooms.room_models import classify_object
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


class BedFacingTests(unittest.TestCase):
    """Learning: a bed with its headboard on the left wall (facing 90, 1.75 m along x) was built with yaw 0, the
    headboard on the far side: a double bed 1.75 m wide."""

    @staticmethod
    def bed(facing, width_x, depth_y, x=0.23):
        from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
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
