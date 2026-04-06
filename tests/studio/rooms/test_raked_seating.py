"""Raked seating, from Eagan's lecture theatre (Learning E02 S3): two seating blocks drawn as flat 0.95 m boxes, the
named seat planned 0.4 m out in the aisle, the settle pushing Martin out of the block, no students around him; a
4.2 m high hall over eight rows, its entrance view at the floor behind the rake's back wall."""
import unittest


from lib.studio.geometry.positions import seating
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.positions.room_solids import solids
from lib.studio.geometry.render3d.furniture import _chair
from lib.studio.geometry.render3d.shapes import _builder
from lib.studio.geometry.rooms.flights import entrance_floor_m, underfoot_m
from lib.studio.geometry.rooms.raked_floor import raked_floor_m, stepped_by_rake, tier_of
from lib.studio.geometry.rooms.room_geometry import rebased
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_models import tiers
from lib.studio.geometry.rooms.plan_issues import _aisle_seats, validate_plan
from lib.studio.geometry.rooms.plan_wording import rows_described
from lib.studio.geometry.rooms.stand_issues import _fewer_rows, row_fit_issues
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

ROOM = (13.0, 16.0)
THEATRE = {'room_m': list(ROOM), 'room_height_m': 5.0, 'zones': [
    {'id': 'central-aisle-middle', 'x': 0.5, 'y': 0.51}], 'objects': [
    {'id': 'stage-platform', 'label': 'Stage Platform', 'x': 0.5, 'y': 0.906, 'width_x': 0.85, 'depth_y': 0.187,
     'height_m': 0.35, 'facing_degrees_y': 0},
    {'id': 'seating-block-left-wall-side', 'label': 'Seating Block', 'x': 0.245, 'y': 0.51, 'width_x': 0.31,
     'depth_y': 0.48, 'height_m': 0.95, 'facing_degrees_y': 180, 'category': 'chair',
     'notes': 'Image-left side of central aisle across eight raked tiers rising toward entrance side.'},
    {'id': 'seating-block-right-wall-side', 'label': 'Seating Block', 'x': 0.73, 'y': 0.51, 'width_x': 0.36,
     'depth_y': 0.48, 'height_m': 0.95, 'facing_degrees_y': 180, 'category': 'chair',
     'notes': 'Image-right side of central aisle across eight raked tiers rising toward entrance side.'},
    {'id': 'martin-seat', 'label': 'Seat', 'x': 0.43, 'y': 0.54, 'width_x': 0.04, 'depth_y': 0.03,
     'height_m': 0.9, 'facing_degrees_y': 180, 'category': 'chair',
     'notes': 'Tier 4 counting from stage side, image-left side aisle-adjacent closest to central aisle.'}]}
LEFT = THEATRE['objects'][1]


def _actor(name, position, anchor, posture='seated'):
    return {'name': name, 'position': position, 'in_frame': True,
            'placement': {'anchor': anchor, 'relation': 'on', 'target': '', 'distance_m': 0, 'posture': posture}}


class TestRakedSeating(unittest.TestCase):
    def test_the_notes_count_the_tiers_and_say_raked(self):
        self.assertEqual(tiers(LEFT), (8, 0.5))
        self.assertEqual(tiers({**LEFT, 'notes': 'eight rows of pews'}), (8, 0.0))  # rows, not raked: flat
        self.assertEqual(tiers({**LEFT, 'tiers': 12, 'tier_rise_m': 0.2}), (12, 0.2))
        self.assertEqual(tiers(THEATRE['objects'][0]), (0, 0.0))

    def test_rows_stating_no_rise_rise_as_their_kind(self):
        block = {'id': 'seat-block', 'label': 'seat-block', 'category': 'sofa', 'tiers': 6}
        rise = {notes: tiers({**block, 'notes': notes})[1] for notes in (
            'cinema auditorium rows', 'movie theater rows', 'lecture theatre rows', 'theatre stalls', 'opera house',
            'amphitheatre rows', 'church pews', '')}
        self.assertEqual(rise, {'cinema auditorium rows': 0.2, 'movie theater rows': 0.2, 'lecture theatre rows': 0.5,
                                'theatre stalls': 0.35, 'opera house': 0.35, 'amphitheatre rows': 0.5,
                                'church pews': 0.0, '': 0.0})
        self.assertEqual(tiers({**block, 'notes': 'cinema', 'tier_rise_m': 0}), (6, 0.0))  # a stated rise wins

    def test_the_plan_takes_the_rows_its_vocabulary_counts(self):  # Shekley's Kino: four rows planned flat
        door = {'id': 'entrance-door', 'label': 'entrance-door', 'category': 'door', 'tier_rise_m': 0.26}
        block = {'id': 'cinema-seat-block', 'label': 'cinema-seat-block', 'category': 'sofa', 'x': 0.5, 'y': 0.45,
                 'width_x': 0.44, 'depth_y': 0.5, 'height_m': 0.9, 'facing_degrees_y': 180}
        shelf = {'id': 'shelf', 'label': 'shelf', 'category': 'shelf'}
        vocabulary = [{'id': 'cinema-seat-block', 'description': 'Four rows of upholstered cinema seats facing the screen.'},
                      {'id': 'shelf', 'description': 'Two rows of tins.'}]
        planned = rows_described({'objects': [door, block, shelf]}, vocabulary)['objects']
        self.assertEqual(planned[1], {**block, 'tiers': 4, 'tier_rise_m': 0.2})
        self.assertEqual((planned[0], planned[2]), (door, shelf))  # not seats: as planned
        self.assertEqual(rows_described({'objects': [block]}, [])['objects'], [block])  # nothing counts its rows

    def test_a_low_rake_is_floor_walked_in_from_the_entrance(self):  # Kino's 0.8 m rake blocked its own doors
        kino = {'room_m': [10, 7], 'room_height_m': 3.6, 'zones': [{'id': 'center-aisle-center', 'x': 0.5, 'y': 0.5}],
                'objects': [{'id': 'entrance-doors', 'label': 'entrance-doors', 'category': 'door', 'x': 0.5, 'y': 0.0,
                             'z': 0.28, 'height_m': 2.0, 'width_x': 0.18, 'depth_y': 0.04, 'facing_degrees_y': -1},
                            {'id': 'cinema-seat-block', 'label': 'cinema-seat-block', 'category': 'sofa', 'x': 0.5,
                             'y': 0.45, 'z': 0.12, 'width_x': 0.44, 'depth_y': 0.5, 'height_m': 0.9,
                             'facing_degrees_y': 180, 'tiers': 4}]}
        spec = build_sketch_spec(kino, ['Kino-View-From-Entrance'], {}, '')
        self.assertIn('cinema-seat-block-rake', [o['id'] for o in spec['objects']])
        self.assertEqual(validate_plan(kino, spec), [])

    def test_a_column_in_a_seating_block_is_named(self):
        kino = {'room_m': [10, 7], 'room_height_m': 3.6, 'zones': [{'id': 'center-aisle-center', 'x': 0.5, 'y': 0.5}],
                'objects': [{'id': 'entrance-doors', 'label': 'entrance-doors', 'category': 'door', 'x': 0.5, 'y': 0.0,
                             'z': 0.28, 'height_m': 2.0, 'width_x': 0.18, 'depth_y': 0.04, 'facing_degrees_y': -1},
                            {'id': 'cinema-seat-block', 'label': 'cinema-seat-block', 'category': 'sofa', 'x': 0.5,
                             'y': 0.45, 'z': 0.12, 'width_x': 0.44, 'depth_y': 0.5, 'height_m': 0.9,
                             'facing_degrees_y': 180, 'tiers': 4},
                            {'id': 'pillar', 'label': 'pillar', 'category': 'column', 'x': 0.5, 'y': 0.45,
                             'width_x': 0.04, 'depth_y': 0.05, 'height_m': 3.6, 'placement': 'floor'}]}
        issues = validate_plan(kino, build_sketch_spec(kino, ['Kino-View-From-Entrance'], {}, ''))
        self.assertTrue(any(i.startswith('pillar stands inside the rows of cinema-seat-block') for i in issues), issues)

    def test_rows_deeper_than_wide_face_as_stated_and_are_drawn_as_rows(self):
        """Church pews: a 2.7 x 11.5 m bench block snapped across its short side was one 11.5 m bench facing the aisle."""
        for category in ('bench', 'sofa', 'chair'):
            pews = {'room_m': [8, 16], 'room_height_m': 7, 'objects': [
                {'id': 'wooden-pews', 'label': 'Wooden Pews', 'category': category, 'x': 0.23, 'y': 0.484,
                 'width_x': 0.3375, 'depth_y': 0.72, 'height_m': 0.9, 'facing_degrees_y': 180, 'tiers': 4,
                 'tier_rise_m': 0}]}
            block = build_sketch_spec(pews, ['Church-View-From-Entrance'], {}, '')['objects'][0]
            self.assertEqual(block['yaw_degrees'], 180)
            self.assertAlmostEqual(block['size_m'][0], 2.7)
            self.assertAlmostEqual(block['size_m'][1], 11.52)
            self.assertIs(_builder(block), _chair)

    def test_each_row_stands_a_step_above_the_one_in_front(self):
        front, back = (2.5, 11.8), (2.5, 4.5)  # the front faces the stage (far wall)
        self.assertEqual((tier_of(LEFT, *front, ROOM), tier_of(LEFT, *back, ROOM)), (0, 7))
        self.assertAlmostEqual(underfoot_m(*back, THEATRE, ROOM), 7 * 0.5)
        self.assertAlmostEqual(underfoot_m(6.5, 8.64, THEATRE, ROOM), 3 * 0.5)  # the aisle steps with the rows
        self.assertAlmostEqual(underfoot_m(6.5, 1.0, THEATRE, ROOM), 7 * 0.5)  # the landing behind the top row
        self.assertAlmostEqual(underfoot_m(6.5, 14.5, THEATRE, ROOM), 0.35)  # the stage, in front of the rows

    def test_a_seat_planned_in_the_aisle_is_flagged_and_moved_in(self):
        self.assertEqual(_aisle_seats(THEATRE), ['martin-seat stands in the aisle beside seating-block-left-wall-side: '
                                                 'move it inside the block, onto its row'])
        seat = next(o for o in rebased(THEATRE)['objects'] if o['id'] == 'martin-seat')
        self.assertAlmostEqual(seat['x'] * ROOM[0], 5.2 - 0.3)  # half a seat inside the block's aisle edge
        self.assertEqual(seat['y'], 0.54)

    def test_a_raked_block_is_sat_in_not_walked_round(self):
        self.assertNotIn('seating-block-left-wall-side', [s[0] for s in solids(THEATRE, ROOM)])
        panel = {'state': {'actors': [_actor('Martin', 'at [martin-seat], tier 4', 'martin-seat')]}}
        pose = resolve(panel, rebased(THEATRE))['Martin']
        x, y = pose.metres(ROOM)
        self.assertEqual(tier_of(LEFT, x, y, ROOM), 3)  # in the block, on row 4 (the stage side's fourth)
        self.assertAlmostEqual(pose.floor_m, 3 * 0.5)

    def test_a_row_and_the_aisle_end_place_someone_on_the_block(self):
        panel = {'state': {'actors': [_actor('Daphne', 'at [seating-block-left-wall-side], back row, aisle seat',
                                             'seating-block-left-wall-side')]}}
        pose = resolve(panel, rebased(THEATRE))['Daphne']
        x, y = pose.metres(ROOM)
        self.assertEqual(tier_of(LEFT, x, y, ROOM), 7)
        self.assertGreater(x, LEFT['x'] * ROOM[0])  # the end toward the central aisle
        self.assertEqual([seating.row_named(t, 8) for t in ('row 3', 'the third row from the back', 'front row',
                                                             'Tier 4 counting from stage side', 'in the middle')],
                         [2, 5, 0, 3, None])

    def test_the_same_extras_sit_in_the_same_seats(self):
        crowd = seating.audience(THEATRE, ROOM, 'moderate')
        self.assertEqual(crowd, seating.audience(THEATRE, ROOM, 'moderate', ()))
        self.assertTrue(0.4 < len(crowd) / (8 * (int(0.31 * 13 / 0.55) + int(0.36 * 13 / 0.55))) < 0.7)
        self.assertEqual(seating.audience(THEATRE, ROOM, 'none'), [])
        self.assertGreater(len(seating.audience(THEATRE, ROOM, 'packed')), len(crowd))
        x, y, floor, deg = crowd[0]
        self.assertEqual((tier_of(LEFT, x, y, ROOM) or 0) * 0.5, floor)
        self.assertNotIn((x, y), [c[:2] for c in seating.audience(THEATRE, ROOM, 'moderate', [(x, y)])])

    def test_the_neighbours_are_an_extra_a_gap_or_the_aisle(self):
        block = rebased(THEATRE)['objects'][1]

        def inside(x, y):
            return tier_of(block, x, y, ROOM) is not None

        at, face = (4.9, 8.64), (0.0, 1.0)  # facing the stage: the right hand is image-right, the aisle
        self.assertEqual(seating.neighbours(at, face, [(4.35, 8.64, 1.05, 180.0)], inside), {-1: 'taken', 1: 'aisle'})
        self.assertEqual(seating.neighbours(at, face, [], inside)[-1], 'empty')

    def test_the_hall_is_as_high_as_its_top_row_and_the_entrance_is_up_there(self):
        self.assertEqual(resolve_room_height_m(THEATRE), (7 * 0.5 + 3.0, 'raked rows: top row + 3 m'))
        self.assertEqual(resolve_room_height_m({**THEATRE, 'room_height_m': 12.0})[0], 12.0)
        self.assertAlmostEqual(entrance_floor_m(THEATRE), 7 * 0.5)

    def test_a_hall_the_rake_raised_keeps_its_planned_heights(self):
        hall = {**THEATRE, 'room_height_m': 4.2, 'objects': [*THEATRE['objects'],
            {'id': 'far-wall-board', 'label': 'Board', 'x': 0.5, 'y': 0.99, 'z': 0.54, 'height_m': 1.8, 'width_x': 0.3,
             'depth_y': 0.01, 'facing_degrees_y': 0, 'placement': 'wall'},
            {'id': 'entrance-doorway', 'label': 'Doorway', 'x': 0.5, 'y': 0.0, 'z': 0.25, 'height_m': 2.1,
             'width_x': 0.1, 'depth_y': 0.01, 'facing_degrees_y': 180, 'placement': 'wall'},
            {'id': 'ceiling-panels', 'label': 'LED Panels', 'x': 0.5, 'y': 0.5, 'z': 1.0, 'height_m': 0.05,
             'width_x': 0.6, 'depth_y': 0.6, 'facing_degrees_y': -1, 'placement': 'ceiling'}]}
        up = {o['id']: o['z'] * 6.5 for o in rebased(hall)['objects']}
        self.assertEqual(rebased(hall)['room_height_m'], 6.5)
        self.assertAlmostEqual(up['far-wall-board'], 0.54 * 4.2)  # where it was planned, in metres
        self.assertAlmostEqual(up['entrance-doorway'], 3.5 + 1.05)  # on the landing it opens onto
        self.assertAlmostEqual(up['ceiling-panels'], 6.5)

    def test_the_entrance_view_looks_down_from_the_rail_and_the_stage_up_at_the_last_row(self):
        views = {v['suffix']: v for v in build_sketch_spec(
            rebased(THEATRE), ['H-View-From-Entrance', 'H-View-To-Entrance'], {})['views']}
        vfe, vte = views['View-From-Entrance'], views['View-To-Entrance']
        self.assertAlmostEqual(vfe['position_m'][1], 0.51 * 16 - 0.48 * 16 / 2 - 0.6)  # at the landing's rail
        self.assertAlmostEqual(vfe['position_m'][2], 3.5 + 1.55)
        self.assertAlmostEqual(vfe['target_m'][2], 0.35 + 1.5)  # the lecturer's head on the stage
        self.assertNotIn('seating-block-left-wall-side-rake', vfe.get('culled_ids', []))
        self.assertAlmostEqual(vte['target_m'][2], 3.5 + 1.5)  # the last row's heads

    def test_the_sketch_draws_rows_rising_from_the_floor(self):
        spec = build_sketch_spec(THEATRE, [], {})
        block = next(o for o in spec['objects'] if o['id'] == 'seating-block-left-wall-side')
        self.assertEqual(block['tiers'], [8, 0.5])
        self.assertAlmostEqual(block['size_m'][2], 0.95 + 7 * 0.5)
        self.assertAlmostEqual(block['center_m'][2], block['size_m'][2] / 2)
        self.assertEqual(block['yaw_degrees'], 180.0)
        rake = [o for o in spec['objects'] if o['category'] == 'rake']  # one stepped floor for both blocks
        self.assertEqual([(o['size_m'], o['tiers']) for o in rake], [([13.0, 0.51 * 16 + 0.48 * 16 / 2, 3.5], [8, 0.5])])

    def test_the_rows_are_drawn_from_tiers_not_the_models_shape(self):  # eight 2 cm steps stretched into slabs
        shape = {'operations': [{'type': 'box', 'h': 0.38, 'w': 4.6, 'd': 0.85, 'dy': 0.96, 'dz': 0.02, 'count': 8}]}
        anchors = {**THEATRE, 'objects': [{**o, 'custom_shape': shape} for o in THEATRE['objects']]}
        spec = {o['id']: o for o in build_sketch_spec(anchors, [], {})['objects']}
        self.assertNotIn('custom_shape', spec['seating-block-right-wall-side'])
        self.assertIn('custom_shape', spec['martin-seat'])  # a single seat keeps its own shape


    def test_a_block_with_tiers_is_seats_whatever_the_plan_called_it(self):  # University-Lecture-Hall: 4.5 m platforms
        stepped = {'operations': [{'type': 'box', 'h': 0.56, 'w': 6.41, 'd': 1.26}]}
        block = {**LEFT, 'category': 'platform', 'tiers': 10, 'tier_rise_m': 0.5, 'height_m': 4.5,
                 'custom_shape': stepped}
        aisle = {'id': 'central-stepped-aisle', 'x': 0.5, 'y': 0.45, 'width_x': 0.07, 'depth_y': 0.6, 'height_m': 4.5,
                 'facing_degrees_y': -1, 'category': 'staircase', 'custom_shape': stepped}
        pedestal = {'id': 'martin-seat-row6-platform', 'x': 0.4, 'y': 0.5, 'width_x': 0.05, 'depth_y': 0.06,
                    'height_m': 2.5, 'facing_degrees_y': -1, 'category': 'platform'}
        anchors = {**THEATRE, 'room_height_m': 8.0,
                   'objects': [THEATRE['objects'][0], block, aisle, pedestal, THEATRE['objects'][3]]}
        spec = {o['id']: o for o in build_sketch_spec(anchors, [], {})['objects']}
        seats = spec['seating-block-left-wall-side']
        self.assertEqual((seats['category'], seats['tiers']), ('chair', [10, 0.5]))
        self.assertAlmostEqual(seats['size_m'][2], 0.9 + 9 * 0.5)  # one seat over the top row, not 4.5 m more
        self.assertNotIn('central-stepped-aisle', spec)  # the rake steps the aisle
        self.assertNotIn('martin-seat-row6-platform', spec)
        self.assertIn('stage-platform', spec)  # in front of the rows: its own floor
        rebased_ = rebased(anchors)
        self.assertTrue(stepped_by_rake(pedestal, rebased_, ROOM))
        y = 0.5 * 16  # the pedestal stood 2.5 m; the row there is the rake's
        self.assertAlmostEqual(underfoot_m(0.4 * 13, y, rebased_, ROOM), raked_floor_m(rebased_, 0.4 * 13, y))


class BesideTheRowsTests(unittest.TestCase):
    """A TV studio of eight rows: its cameras stood sunk in the aisle's steps, its door hung for twelve."""
    ROWS = {'id': 'audience-rows', 'label': 'Audience rows', 'category': 'chair', 'x': 0.5, 'y': 0.3, 'width_x': 0.6,
            'depth_y': 0.35, 'height_m': 0.9, 'facing_degrees_y': 180, 'tiers': 8, 'tier_rise_m': 0.35}
    CAMERA = {'id': 'pedestal-camera', 'x': 0.08, 'y': 0.2, 'width_x': 0.05, 'depth_y': 0.05, 'height_m': 1.5, 'z': 0,
              'category': 'generic', 'placement': 'floor'}
    DOOR = {'id': 'entrance-door', 'x': 0.5, 'y': 0.0, 'z': 4.9 / 7, 'width_x': 0.15, 'depth_y': 0.01, 'height_m': 2.2,
            'placement': 'wall'}

    def spec(self, *objects):
        anchors = {'room_m': [12, 18], 'room_height_m': 7.0, 'objects': [self.ROWS, *objects]}
        return {o['id']: o for o in build_sketch_spec(anchors, [], {})['objects']}, rebased(anchors)

    def test_what_stands_beside_the_rows_stands_on_their_steps(self):
        spec, anchors = self.spec(self.CAMERA)
        floor = raked_floor_m(anchors, 0.08 * 12, 0.2 * 18)
        self.assertGreater(floor, 0.5)
        self.assertAlmostEqual(spec['pedestal-camera']['center_m'][2], floor + 0.75)

    def test_a_raised_door_stands_on_the_landing_and_a_gate_on_the_ground_stays(self):
        spec, _ = self.spec(self.DOOR)
        self.assertAlmostEqual(spec['entrance-door']['center_m'][2], 7 * 0.35 + 1.1, places=2)
        spec, _ = self.spec({**self.DOOR, 'z': 1.1 / 7})  # a gate under the stands
        self.assertAlmostEqual(spec['entrance-door']['center_m'][2], 1.1, places=2)

    def test_a_plan_keeps_the_rows_its_description_counts(self):
        said = [{'id': 'audience-rows', 'kind': 'object', 'description': 'Twelve rows of seats rising to the back.'}]
        self.assertIn('8 rows, its description 12', _fewer_rows({'objects': [self.ROWS]}, said)[0])
        self.assertEqual([], _fewer_rows({'objects': [{**self.ROWS, 'tiers': 12}]}, said))
        self.assertEqual([], _fewer_rows({'objects': [self.ROWS]}, None))

    def test_rows_landing_and_stage_fit_the_room(self):
        vocabulary = [{'id': 'audience-rows', 'kind': 'object', 'description': 'Twelve rows of seats rising to the back.'},
                      {'id': 'stage-platform', 'kind': 'object', 'description': 'A stage 8 m deep, 1 m high.'}]
        self.assertIn('8 m deep stage', row_fit_issues(vocabulary, (12, 18))[0])
        self.assertEqual([], row_fit_issues(vocabulary, (12, 22)))
        self.assertEqual([], row_fit_issues(vocabulary[1:], (12, 9)))
