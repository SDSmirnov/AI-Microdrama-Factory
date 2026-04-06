"""Room blocking: placement resolution, walls and sketch proportions."""
import math
import unittest
from pathlib import Path
from lib.studio.continuity import ledger
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.positions import resolve
from tests.support import CAFE_ANCHORS as ANCHORS, CAFE_REFS as REFS, CAFE_ROOM as ROOM, blocking_actor as actor, blocking_panel as panel
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.background_lines import background_line, inventory_line
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking


def metres(pose):
    return pose.metres(ANCHORS['room_m'])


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
        from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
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


class MannequinColourTests(unittest.TestCase):
    """WWIMF fresh run: Evelin was yellow in scene 1 and blue in scene 2, listed second instead of third."""

    def test_a_name_keeps_its_colour_and_a_panel_never_repeats_one(self):
        from lib.studio.geometry.vehicles.mannequin_colors import palette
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


class TallRoomTests(unittest.TestCase):
    HALL = 'Hall-View-From-Entrance'
    REFS = {HALL: {'name': HALL, 'type': 'Room', 'anchor_points': {**ANCHORS, 'room_m': [30, 40], 'room_height_m': 18}}}

    def test_camera_height_is_human_scale_in_a_tall_room(self):
        """Eye level is eye level and a close high angle is a person's, not 80% of an 18 m ceiling; a wide shot from
        above rises with the hall, a crane looking down at the people."""
        seated = actor('Janet', 'Seated in the [chair on street side of key table]')
        high = {'camera_angle': 'High-angle'}
        b = panel_blocking(panel(seated, ref=self.HALL, drama_requirements=high), None, self.REFS.get)
        self.assertEqual(b.room_h, 18.0)
        self.assertAlmostEqual(b.camera.position[2], 12.0)
        self.assertLess(b.camera.target[2], 2.0)
        close = panel_blocking(panel(seated, ref=self.HALL, scale='MS', drama_requirements=high), None, self.REFS.get)
        self.assertLess(close.camera.position[2], 3.0)
        level = panel(seated, ref=self.HALL)
        self.assertAlmostEqual(panel_blocking(level, None, self.REFS.get).camera.position[2], 1.55)


class RaisedEntranceTests(unittest.TestCase):
    def test_a_wide_shot_from_the_head_of_a_stair_shaft_looks_down_at_the_people(self):
        from tests.support import catacomb_shaft as shaft
        vfe = 'Shaft-View-From-Entrance'
        refs = {vfe: {'name': vfe, 'type': 'Room', 'anchor_points': shaft()}}
        b = panel_blocking(panel(actor('Fortunato', 'standing at the [foot-landing]'), ref=vfe), None, refs.get)
        self.assertGreater(b.camera.position[2], 9.0)  # in the archway 8 m up, not on the shaft's floor
        self.assertLess(b.camera.target[2], 2.0)


class OutdoorSketchTests(unittest.TestCase):
    def test_every_outdoor_heading_renders_without_walls(self):
        from types import SimpleNamespace
        from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
        cam = SimpleNamespace(position=(4.0, 1.0, 1.6), target=(4.0, 6.0, 1.6), hfov=60)
        for suffix in [*_OUTDOOR_VIEW_SUFFIXES, 'View-From-Entrance']:
            b = SimpleNamespace(anchors={'room_m': [8, 8]}, camera=cam, aspect=(9, 16), poses={}, room_m=[8, 8],
                                location='Street', suffix=suffix, cut_back=False, roll=0.0, cast=(), view_aspect=0.0, carried=(), traffic=(), gate=False,
                                audience=(), arms=())
            self.assertEqual(sketch_spec(b)['outdoor'], suffix in _OUTDOOR_VIEW_SUFFIXES, suffix)


class WideSketchTests(unittest.TestCase):
    """A panel sketch widens to its location view's proportions; the frame stays its central band."""

    def blocking(self, view_size, scale='CU'):
        import tempfile
        from PIL import Image
        from lib.studio.geometry.blocking.blocking_sketch import panel_blocking as sketch_blocking
        with tempfile.TemporaryDirectory() as tmp:
            Image.new('RGB', view_size).save(png := Path(tmp) / 'cafe.png')
            return sketch_blocking(panel(actor('Max', 'standing at the [long-sofa]'), scale=scale), None, REFS.get,
                                   '9:16', {ROOM: str(png)})

    def test_close_up_keeps_frame_height_and_lens_and_widens_to_the_view(self):
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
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
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
        for b in (panel_blocking(panel(actor('Max', 'standing at the [long-sofa]'), scale='CU'), None, REFS.get),
                  self.blocking((900, 1600))):
            view = sketch_spec(b)['views'][0]
            self.assertNotIn('frame_width_px', view)
            self.assertEqual((view['width_px'], view['height_px'], view['hfov_degrees']), (576, 1024, b.camera.hfov))
            self.assertNotIn('central band', blocking_block(b, with_sketch=True))

    def test_wide_lens_widens_no_further_than_the_cap(self):
        from lib.studio.geometry.blocking.blocking import SKETCH_HFOV_MAX
        from lib.studio.geometry.blocking.sketch_specs import sketch_spec
        view = sketch_spec(self.blocking((3000, 900), scale='WS'))['views'][0]
        self.assertLessEqual(view['hfov_degrees'], SKETCH_HFOV_MAX + 1e-6)

    def test_mark_frame_dims_only_outside_the_band(self):
        import tempfile
        from PIL import Image
        from lib.studio.geometry.blocking.blocking_sketch import _mark_frame
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / 's.png'
            Image.new('RGB', (160, 90), (0, 0, 200)).save(png)
            _mark_frame(png, 50)
            img = Image.open(png)
            self.assertEqual(img.getpixel((80, 45)), (0, 0, 200))
            self.assertGreater(img.getpixel((10, 45))[0], 100)
            self.assertEqual(img.getpixel((55, 45)), (0, 0, 0))
