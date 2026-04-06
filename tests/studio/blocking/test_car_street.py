"""A car in an area scene with an outdoor place: its windows show that street, a street camera stands outside the
car, and a panel that frames no rider is the street's (Shekley S2: riding past the café)."""
import copy
import dataclasses
import json
import math
import unittest


from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_body, seats
from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.camera_rig import _line_side
from lib.studio.geometry.blocking.in_frame import _shown, _visible
from lib.studio.geometry.blocking.car_track import LANE_M, car_spot
from lib.studio.geometry.blocking.street_cars import (
    RIDER_FLOOR_M, _exit_flank, _off_body, cabin_of, faces_clear, panel_view, round_company, through_car, with_street,
)
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.blocking.panel_checks import conflicts

STREET = {'room_m': [18, 36], 'objects': [
    {'id': 'cafe-tables', 'label': 'Cafe tables', 'category': 'table', 'x': 0.8, 'y': 0.34, 'width_x': 0.06,
     'depth_y': 0.24, 'height_m': 0.75, 'placement': 'floor'},
    {'id': 'cafe-facade', 'label': 'Cafe facade', 'category': 'wall', 'x': 0.94, 'y': 0.5, 'width_x': 0.12,
     'depth_y': 1.0, 'height_m': 13, 'placement': 'floor'},
    {'id': 'far-facade', 'label': 'Far facade', 'category': 'wall', 'x': 0.06, 'y': 0.5, 'width_x': 0.12,
     'depth_y': 1.0, 'height_m': 13, 'placement': 'floor'},
]}
VIEWS = ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite',
         'View-Primary-Ortho-Wide', 'View-Primary-Opposite-Ortho-Wide')
REFS = {**{f'Cafe-{s}': {'name': f'Cafe-{s}', 'type': 'Outdoor'} for s in VIEWS},
        'Taksi-Exterior': {'name': 'Taksi-Exterior', 'type': 'Vehicle', 'visual_desc': 'A yellow sedan taxi.'},
        **{f'Taksi{s}': {'name': f'Taksi{s}', 'type': 'Vehicle'} for s in car_body.INTERIOR_SUFFIXES}}
REFS['Cafe-View-Primary'] = {**REFS['Cafe-View-Primary'], 'anchor_points': STREET}
SCENE = {'location': 'Taksi', 'environment': {'kind': 'area', 'places': ['Taksi', 'Cafe']}}
AT_TABLES = {'anchor': 'cafe-tables', 'relation': 'beside'}


def panel(camera_position, rider_framed=True, janet_framed=False):
    actors = [
        {'name': 'Driver', 'visual_ref': 'Driver', 'vehicle_position': 'driver', 'in_frame': False,
         'position': "in the driver's seat", 'placement': AT_TABLES},
        {'name': 'Stenton', 'visual_ref': 'Stenton', 'vehicle_position': 'rear-right', 'in_frame': rider_framed,
         'position': 'in the rear right seat', 'placement': AT_TABLES},
        {'name': 'Janet', 'visual_ref': 'Janet', 'vehicle_position': 'none', 'in_frame': janet_framed,
         'position': 'at [cafe-tables], in front of [cafe-facade]',
         'chest_direction': 'away from [cafe-facade], toward [far-facade] across the roadway',
         'placement': {'anchor': 'cafe-tables', 'relation': 'at', 'posture': 'seated'}},
    ]
    focus = 'Stenton' if rider_framed else 'Janet'
    return {'panel_index': 1, 'scale': 'CU', 'camera_position': camera_position,
            'location_references': ['Taksi-Interior-From-Entrance'], 'references': [focus],
            'drama_requirements': {'shot_scale': 'CU', 'focus_priority': {'primary_target': focus}},
            'state': {'place': 'Taksi', 'actors': actors, 'must_show': [focus]}}


def blocking(p):
    return panel_blocking(p, SCENE, REFS.get, '16:9')


class CarSpotTests(unittest.TestCase):
    def test_the_car_drives_in_the_lane_by_its_anchor_with_the_traffic(self):
        p = panel('')
        x, y, yaw = car_spot(p, STREET, 'lhd', 'Taksi')
        self.assertAlmostEqual(x, 9 + LANE_M)  # the café side of the middle
        self.assertAlmostEqual(y, 0.34 * 36)
        self.assertEqual(yaw, 180)  # keeping right, so heading down the street
        self.assertEqual(car_spot(p, STREET, 'rhd', 'Taksi')[2], 0)

    def test_no_rider_placed_at_an_anchor_gives_no_spot(self):
        p = panel('')
        for a in p['state']['actors']:
            a.pop('placement')
        self.assertIsNone(car_spot(p, STREET, 'lhd', 'Taksi'))

    def test_seated_riders_without_placement_stand_the_car_by_its_props_anchor_or_their_text(self):
        """enforce drops a seated rider's placement: a panel of riders alone had no car, no blocking, no sketch."""
        p = panel('')
        for a in p['state']['actors']:
            a.pop('placement')
        p['state']['actors'][0]['position'] = "in the driver's seat of the Taksi by [cafe-tables]"
        by_text = car_spot(p, STREET, 'lhd', 'Taksi')
        self.assertAlmostEqual(by_text[1], 0.34 * 36)
        p['state']['props'] = [{'name': 'Taksi-Exterior', 'position': 'stopped by [far-facade]'}]
        self.assertAlmostEqual(car_spot(p, STREET, 'lhd', 'Taksi')[1], 0.5 * 36)  # the car's own line first


class WindowTests(unittest.TestCase):
    def test_the_glass_behind_a_rider_shows_the_street_on_his_side(self):
        b = blocking(panel('between the front seats, looking back at Stenton'))
        self.assertEqual(b.shot, 'front-center-back')
        self.assertEqual(b.street.place, 'Cafe')
        self.assertIn('cafe-facade', b.street.seen)
        self.assertNotIn('far-facade', b.street.seen)
        self.assertIn('Beyond the glass behind them: the street of Cafe', block_text(b))

    def test_a_street_camera_stands_outside_his_window(self):
        b = blocking(panel('Cafe-View-Ortho-Primary, from the roadway onto Stenton at his window'))
        self.assertEqual(b.shot, 'side-rear-right')
        self.assertIn('far-facade', b.street.seen)  # looking in, across the car, at the other side

    def test_a_scene_without_an_outdoor_place_has_no_street(self):
        b = vg.panel_blocking(panel('between the front seats, looking back at Stenton'), {'location': 'Taksi'},
                              REFS.get, '16:9')
        self.assertIsNone(b.street)

    def test_the_street_view_is_stored_beside_the_interior(self):
        scene = {**SCENE, 'panels': [panel('between the front seats, looking back at Stenton')]}
        annotate([scene], REFS.get, '16:9')
        refs = scene['panels'][0]['location_references']
        self.assertEqual(refs[0], 'Taksi-Interior-From-Entrance')
        self.assertTrue(refs[1].startswith('Cafe-View-'), refs)
        self.assertEqual(len(refs), 2)


class LookOutTests(unittest.TestCase):
    def test_a_panel_framing_no_rider_is_the_streets(self):
        p = panel('over the shoulder, out of the window at Janet', rider_framed=False, janet_framed=True)
        b = blocking(p)
        self.assertIsInstance(b, RoomBlocking)
        self.assertEqual(b.location, 'Cafe')

    def test_a_framed_rider_keeps_the_car(self):
        p = copy.deepcopy(panel('between the front seats, looking back at Stenton', janet_framed=False))
        self.assertIsInstance(blocking(p), vg.Blocking)


class RidersSeenFromTheStreetTests(unittest.TestCase):
    """The user's P3/P5: a wide street camera on the taxi, its riders inside, the woman at her table beyond."""
    CAMERA = 'Cafe-View-Ortho-Primary, from the roadway alongside the rolling Taksi'

    def street_panel(self, scale='WS'):
        p = panel(self.CAMERA, janet_framed=True)
        p['scale'] = p['drama_requirements']['shot_scale'] = scale
        p['state']['must_show'] = ['Stenton', 'Janet']
        return p

    def test_a_wide_street_camera_is_the_streets_blocking(self):
        b = blocking(self.street_panel())
        self.assertIsInstance(b, RoomBlocking)
        self.assertEqual(b.location, 'Cafe')

    def test_riders_sit_in_the_car_in_its_lane(self):
        b = blocking(self.street_panel())
        rider, driver = b.poses['Stenton'], b.poses['Driver']
        self.assertEqual(rider.posture, 'seated')
        self.assertEqual(rider.floor_m, RIDER_FLOOR_M)
        self.assertEqual(rider.facing_deg, 180)  # heading down the street
        x, _ = rider.metres(b.room_m)
        self.assertAlmostEqual(x, 9 + LANE_M + car_body.seat_xy('rear-right', car_body.BODIES['sedan'])[0])
        self.assertGreater(driver.y, rider.y)  # the front seat is ahead of the rear one
        self.assertIn("seated in Taksi's rear right seat", block_text(b))

    def test_whoever_holds_its_door_stands_at_it(self):
        """Sevens.07 S3P1: 'outside the open rear-right door' stood at a railing 4.7 m off, and read as offstage."""
        p = self.street_panel()
        p['state']['actors'][2] |= {'vehicle_position': 'outside', 'position': 'outside the open rear-right door of Taksi'}
        b = blocking(p)
        janet, rider = b.poses['Janet'], b.poses['Stenton']
        self.assertLess(math.dist(janet.metres(b.room_m), rider.metres(b.room_m)), 1.5)
        self.assertGreater(janet.x, rider.x)  # on the kerb side of the right-hand door
        self.assertEqual(janet.posture, 'standing')
        self.assertAlmostEqual(janet.facing_deg, 270, delta=20)  # into the car
        self.assertIn("standing at Taksi's open rear right door", block_text(b))
        self.assertFalse([m for who, m in conflicts(p, b) if 'offstage' in m])

    def test_a_car_across_the_road_takes_its_riders_and_its_door_with_it(self):
        p = self.street_panel()
        p['state']['props'] = [{'name': 'Taksi-Exterior', 'position': 'stopped across the roadway'}]
        p['state']['actors'][2] |= {'vehicle_position': 'outside', 'position': 'outside the open rear-right door of Taksi'}
        b = blocking(p)
        janet, rider, driver = (b.poses[n].metres(b.room_m) for n in ('Janet', 'Stenton', 'Driver'))
        self.assertEqual(b.poses['Driver'].facing_deg, 270)  # front to the far side
        self.assertGreater(rider[0], driver[0])
        self.assertGreater(janet[1], rider[1])  # its right side is up the street
        self.assertLess(math.dist(janet, rider), 1.5)
        car = next(c for c in b.carried if c[0] == 'Taksi-Exterior')
        self.assertEqual(car[3]['yaw'], 270)

    def test_a_near_car_is_named_when_the_ground_under_it_is_below_the_frame(self):
        """The sketch drew it, the block and the refs left it out (Shekley.07 S5P6)."""
        for said, front in (('stopped across the roadway', 'frame-left'),
                            ('at [cafe-tables], its nose toward [cafe-facade]', 'frame-right')):
            p = self.street_panel()
            p['camera_position'] = 'Cafe-View-Primary, down the street at the Taksi'
            p['state']['props'] = [{'name': 'Taksi-Exterior', 'position': said}]
            self.assertIn(f'Taksi-Exterior: the car in the roadway, frame-left, its front toward {front}',
                          block_text(blocking(p)))

    def test_the_glass_of_a_car_across_the_road_shows_along_the_street(self):
        p = panel('between the front seats, looking back at Stenton')
        p['state']['props'] = [{'name': 'Taksi-Exterior', 'position': 'stopped across the roadway'}]
        self.assertIn('cafe-facade', blocking(p).street.seen[-1:])  # straight behind it, not the lane's length

    def test_the_cafes_door_is_not_the_cars(self):
        for said, moved in (('on the sidewalk beside the cafe door', False), ('outside the cafe door', False),
                            ('holding the rear-left door', True), ('at the open door of the taxi', True)):
            p = self.street_panel()
            p['state']['actors'][2] |= {'vehicle_position': 'outside', 'position': said}
            p['state']['actors'].append({'position': 'at the kerb', 'in_frame': False})  # nameless
            self.assertEqual(bool(blocking(p).poses['Janet'].rides), moved, said)

    def test_the_car_is_drawn_and_named(self):
        b = blocking(self.street_panel())
        car = next(c for c in b.carried if c[0] == 'Taksi-Exterior')
        self.assertEqual(car[1], '')  # no zone: placed by its spot
        self.assertEqual(car[3]['yaw'], 180)
        self.assertIn('- Taksi-Exterior: the car in the roadway', block_text(b))

    def test_a_wide_street_lens_keeps_off_the_car_and_its_subject_clear(self):
        """Sevens S1P3/P5: 0.9 m off the cab's flank the driver filled the frame; backed straight off, he covered
        Janet, the subject."""
        from lib.studio.geometry.blocking.street_cars import _CAR_CLEAR_M
        from lib.studio.geometry.blocking.lens_clearance import _blocked_by
        from lib.studio.geometry.blocking.mannequins import _head
        from lib.studio.geometry.blocking.room_blocking import project
        for focus in ('Stenton', 'Janet'):
            p = self.street_panel()
            p['camera_position'] = 'Cafe-View-Primary, the Taksi crawling past the tables'  # 1.8 m off the car
            p['drama_requirements']['focus_priority']['primary_target'] = focus
            b = blocking(p)
            car = next(c[3] for c in b.carried if c[0] == 'Taksi-Exterior')
            x, y, _ = b.camera.position
            self.assertTrue(abs(x - car['x'] * b.room_m[0]) > 0.9 + _CAR_CLEAR_M
                            or abs(y - car['y'] * b.room_m[1]) > 2.25 + _CAR_CLEAR_M, focus)
            head = _head(b.poses[focus], b.room_m)
            self.assertFalse(_blocked_by(b.camera.position, head, b.poses, b.room_m, focus), focus)
            self.assertTrue(0.1 <= project(b.camera, head)[0] <= 0.9, focus)

    def test_a_close_street_camera_on_a_rider_alone_keeps_the_side_window(self):
        p = panel(self.CAMERA)
        self.assertIsInstance(blocking(p), vg.Blocking)

    def test_positions_store_the_cars_exterior_ref(self):
        scene = {**SCENE, 'panels': [self.street_panel()]}
        annotate([scene], REFS.get, '16:9')
        self.assertIn('Taksi-Exterior', scene['panels'][0]['references'])
        self.assertEqual(scene['panels'][0]['location_references'][0], 'Cafe-View-Ortho-Primary')


class StoppedCarTests(unittest.TestCase):
    """Billionaire S4: a car stopped in a single outdoor scene, its riders seated, then a pair standing at its door."""
    SCENE = {'location': 'Cafe', 'environment': {'kind': 'single', 'places': ['Cafe']}}
    CAR = {'name': 'Taksi-Exterior', 'position': 'stopped on [cafe-tables]', 'state': 'resting'}

    def stopped(self, actors, scale='MS', camera='near [cafe-tables]'):
        return {'panel_index': 1, 'scale': scale, 'camera_position': camera,
                'location_references': ['Cafe-View-Ortho-Primary'], 'references': [],
                'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'Janet'}},
                'state': {'place': 'Cafe', 'actors': actors, 'props': [self.CAR],
                          'must_show': [a['name'] for a in actors if a['in_frame']]}}

    def rider(self, name, seat):
        return {'name': name, 'visual_ref': name, 'vehicle_position': seat, 'in_frame': True,
                'position': f'seated in the {seat} seat of the Taksi', 'pose': 'seated upright'}

    def pair(self, **kw):
        stand = {'vehicle_position': 'outside', 'in_frame': True, 'pose': 'standing upright'}
        return self.stopped([
            {**self.rider('Driver', 'driver'), 'in_frame': False},
            {**stand, 'name': 'Stenton', 'visual_ref': 'Stenton', 'gaze_target': 'Janet',
             'position': 'standing beside the open rear-right door of the Taksi',
             'placement': {'anchor': 'cafe-tables', 'relation': 'at', 'posture': 'standing'}},
            {**stand, 'name': 'Janet', 'visual_ref': 'Janet', 'gaze_target': 'Stenton',
             'position': 'standing at the rear corner of the Taksi',
             'placement': {'anchor': '', 'target': 'Stenton', 'relation': 'in-front-of', 'distance_m': 0.8,
                           'posture': 'standing'}}], **kw)

    def block(self, p):
        return panel_blocking(p, self.SCENE, REFS.get, '9:16')

    def test_a_panel_of_seated_riders_alone_has_a_blocking(self):
        b = self.block(self.stopped([self.rider('Driver', 'driver'), self.rider('Janet', 'rear-left')]))
        self.assertIsInstance(b, RoomBlocking)
        self.assertEqual({p.posture for p in b.poses.values()}, {'seated'})

    def test_a_complex_whose_riders_get_out_at_its_gates_has_the_car_in_its_street(self):
        scene = {'location': 'Taksi', 'environment': {'kind': 'complex', 'places': ['Taksi', 'Cafe']}}
        b = panel_blocking(self.stopped([self.rider('Driver', 'driver'), self.rider('Janet', 'rear-left')]), scene,
                           REFS.get, '9:16')
        self.assertIsInstance(b, RoomBlocking)
        self.assertEqual({p.posture for p in b.poses.values()}, {'seated'})

    def test_a_wide_street_camera_in_a_complex_is_the_streets(self):
        p = {**panel('Cafe-View-Ortho-Primary, from the roadway alongside the rolling Taksi', janet_framed=True),
             'scale': 'WS'}
        self.assertIsInstance(panel_blocking(p, {**SCENE, 'environment': {**SCENE['environment'], 'kind': 'complex'}},
                                             REFS.get, '16:9'), RoomBlocking)

    def test_the_car_has_one_line(self):
        b = self.block(self.stopped([self.rider('Driver', 'driver'), self.rider('Janet', 'rear-left')]))
        self.assertLessEqual(block_text(b).count('- Taksi-Exterior'), 1)
        self.assertNotIn('Taksi-Exterior: lies', block_text(b))

    def test_a_driver_a_rider_covers_stays_at_the_wheel(self):
        """Billionaire S3P5: the driver behind the rear passenger's head left the frame, and the render an empty wheel."""
        for camera in ('near [cafe-tables]', 'Cafe-View-Primary', 'Cafe-View-Opposite'):
            p = self.stopped([{**self.rider('Driver', 'driver'), 'in_frame': False}, self.rider('Janet', 'rear-left'),
                              self.rider('Stenton', 'rear-right')], camera=camera)
            b = self.block(p)
            shot = (b.camera, None, 0.0, b.ots)
            self.assertEqual('Driver' in b.framed, bool(_shown(shot, b.poses, ['Driver'], b.room_m)), camera)

    def test_a_pair_at_the_door_is_filmed_from_the_side_away_from_the_car(self):
        """Billionaire S3P6→P7: the over-the-shoulder kept the entrance's side, through the car; the two-shot after it
        cleared the car, and the pair swapped across the cut."""
        b = self.block(self.pair())
        nx, ny = _line_side('Stenton', 'Janet', b.poses, b.room_m)
        (hx, hy), car = b.poses['Stenton'].metres(b.room_m), b.poses['Stenton'].car_at
        self.assertGreater(nx * (hx - car[0] * b.room_m[0]) + ny * (hy - car[1] * b.room_m[1]), 0)
        self.assertEqual(car, b.poses['Janet'].car_at)

    def test_two_placed_together_do_not_stand_at_doors_across_the_car(self):
        """Billionaire S3P6: he at the rear-right door, she 1.2 m from him 'beside the rear-left door', talked over
        the roof."""
        p = self.pair()
        p['state']['actors'][2]['position'] = 'standing beside the open rear-left door of the Taksi'
        b = self.block(p)
        he, she = (b.poses[n].metres(b.room_m) for n in ('Stenton', 'Janet'))
        self.assertAlmostEqual(math.dist(he, she), 0.8)

    def test_two_at_one_door_do_not_stand_in_one_spot(self):
        """Billionaire S3P6-8: both 'beside the open rear-left door', one mannequin drawn inside the other."""
        for gap, apart, target in ((1.0, 1.0, 'Stenton'), (0.5, 0.7, 'Stenton'), (None, 0.8, 'Stenton'), (None, 0.8, None)):
            p = self.pair()
            he, she = p['state']['actors'][1:]
            she['position'] = he['position'] = 'standing beside the open rear-left door of the Taksi'
            she['placement'] = {**she['placement'], 'target': target, 'distance_m': gap}
            b = self.block(p)
            one, other = (b.poses[n].metres(b.room_m) for n in ('Stenton', 'Janet'))
            self.assertAlmostEqual(math.dist(one, other), apart, msg=(gap, target))

    def test_the_lens_swings_round_a_driver_who_covers_a_rider(self):
        """Billionaire S3P5: the rear passenger, must_show, sat behind the driver's head."""
        box = ('Taksi-Exterior', '', 'Taksi vehicle', {'x': 0.5, 'y': 0.5, 'yaw': 180.0})
        room = (20.0, 40.0)
        poses = {n: Pose(x / 20, y / 40, 180.0, 'seated', None, 'vehicle', floor_m=0.2)
                 for n, x, y in (('Driver', 9.6, 20.3), ('Janet', 9.6, 19.4), ('Stenton', 10.4, 19.4))}
        lens = Camera((7.6, 24.8, 1.55), (9.6 + 0.4, 19.4, 1.2), 25.0, 42.0)
        shot = next(s for x in range(40, 160) for s in [(dataclasses.replace(lens, position=(x / 10, 24.8, 1.55)), None, 0.0, None)]
                    if _visible(s, poses, ['Janet', 'Stenton'], room) == 1)
        swung = round_company(shot, box, poses, ['Janet', 'Stenton'], 'Janet', room)
        self.assertTrue(faces_clear(swung, poses, ['Janet', 'Stenton'], room))
        self.assertAlmostEqual(math.dist(swung[0].position[:2], (9.6, 19.4)), math.dist(shot[0].position[:2], (9.6, 19.4)))

    def on_foot(self, **kw):
        """The two walk on: placed at the anchor the car stands on, no door named."""
        p = {**self.pair(**kw), 'panel_index': 2}
        for a, said in zip(p['state']['actors'][1:], ('standing on [cafe-tables]', 'standing on [cafe-tables] by him')):
            a['position'] = said
        return p

    def test_nobody_on_foot_stands_in_the_car(self):
        """Billionaire S3P8: the pair at the driveway's middle, the car on it: she stood in its flank."""
        from lib.studio.geometry.blocking.street_cars import _in_car
        from lib.studio.geometry.blocking.car_track import Spot
        scene = {**self.SCENE, 'panels': [{**self.pair(), 'panel_index': 1}]}
        p = self.on_foot()
        x, y, _ = car_spot(p, STREET, 'lhd', 'Taksi', scene)
        spot = Spot(x, y, 180.0)
        standing = {'Stenton': Pose(x / 18, y / 36, 90.0, 'standing', 'cafe-tables', 'placement'),
                    'Janet': Pose((x - 0.9) / 18, y / 36, 270.0, 'standing', None, 'placement')}
        for flank in (1, -1, 0):
            moved = _off_body(standing, flank, 'Taksi', 'Taksi vehicle', spot, (18, 36))
            rights = [spot.local(*q.metres((18, 36)))[0] for q in moved.values()]
            self.assertEqual(len(moved), 2)
            self.assertFalse(any(_in_car(spot, 'Taksi vehicle', *q.metres((18, 36)), 0.25) for q in moved.values()))
            self.assertTrue(all(r * (flank or rights[0]) > 0 for r in rights), flank)
            self.assertAlmostEqual(abs(rights[0] - rights[1]), 0.9)

    def test_they_stay_on_the_side_they_got_out_at(self):
        scene = {**self.SCENE, 'panels': [{**self.pair(), 'panel_index': 1}]}
        body = car_body.BODIES[car_body.cabin('Taksi', REFS.get)[0]]
        self.assertEqual(_exit_flank(self.on_foot(), scene, body, 'lhd'), 1)  # the rear-right door
        self.assertEqual(_exit_flank(self.on_foot(), self.SCENE, body, 'lhd'), 0)
        left = json.loads(json.dumps(self.pair()).replace('rear-right', 'rear-left'))
        for panels, side in (([self.pair(), left], -1), ([left, self.pair()], 1)):  # the last door used
            scene = {**self.SCENE, 'panels': [p | {'panel_index': i} for i, p in enumerate(panels, 1)]}
            self.assertEqual(_exit_flank({**self.on_foot(), 'panel_index': 3}, scene, body, 'lhd'), side)

    def test_who_stands_with_someone_at_the_door_goes_there_with_them(self):
        b = self.block(self.pair())
        host, janet = b.poses['Stenton'], b.poses['Janet']
        self.assertAlmostEqual(math.dist(host.metres(b.room_m), janet.metres(b.room_m)), 0.8)
        self.assertLess(janet.y, host.y)  # toward the rear: the car heads up y
        self.assertAlmostEqual((host.facing_deg - janet.facing_deg) % 360, 180)

    def test_the_door_the_other_one_stands_at_is_not_hers(self):
        p = self.pair()
        p['state']['actors'][2]['position'] = ('standing at the rear of the Taksi, facing Stenton, who stands on '
                                               "Janet's right side of the vehicle at the open rear-right door")
        b = self.block(p)
        host, janet = b.poses['Stenton'], b.poses['Janet']
        self.assertAlmostEqual(math.dist(host.metres(b.room_m), janet.metres(b.room_m)), 0.8)

    def test_a_pair_beside_the_car_is_not_filmed_through_it(self):
        b = self.block(self.pair())
        for name in ('Stenton', 'Janet'):
            self.assertFalse(through_car(b.camera, b.poses[name], b.carried[-1], b.room_m), name)

    def test_a_view_named_outright_stays(self):
        b = self.block(self.pair(camera='Cafe-View-Ortho-Primary, across the car, the tables behind them'))
        self.assertEqual(b.suffix, 'View-Ortho-Primary')


class OverTheRidersShoulderTests(unittest.TestCase):
    """The user's P2: from the taxi, over the rider's shoulder, out of the window at the woman at the café."""

    def ots_panel(self, scale='MS'):
        p = panel("over Stenton's shoulder through the right rear window at Janet", janet_framed=True)
        p['scale'] = p['drama_requirements']['shot_scale'] = scale
        p['drama_requirements']['focus_priority'] = {'primary_target': 'Janet'}
        p['state']['must_show'] = ['Janet', 'Stenton']
        next(a for a in p['state']['actors'] if a['name'] == 'Stenton')['gaze_target'] = 'Janet'
        return p

    def test_a_rear_rider_turns_to_whom_he_watches(self):
        b = blocking(self.ots_panel())
        self.assertTrue(45 < b.poses['Stenton'].facing_deg < 135)  # toward the café side (+x), not down the street
        self.assertLessEqual(abs(b.poses['Stenton'].axis_deg - 180), 30)  # the head turns; the body keeps the seat's way
        self.assertEqual(b.poses['Driver'].facing_deg, 180)  # belted: the body stays square

    def test_the_lens_looks_over_his_shoulder_out_of_the_window(self):
        b = blocking(self.ots_panel())
        self.assertEqual(b.ots, 'Stenton')
        self.assertIn(b.suffix, ('View-Ortho-Primary', 'View-Primary-Ortho-Wide'))  # across the street, along his look
        self.assertIn('- Camera inside Taksi, looking out through its right-side window', block_text(b))


class SeatSaidTests(unittest.TestCase):
    def test_a_rear_seat_without_a_side_is_the_kerb_one(self):
        """Sevens.07 S5P6: 'inside the cab on the rear bench' sat Janet on the sidewalk beside Frelaine."""
        self.assertEqual(seats.infer_seat('inside the cab on the rear bench', 'lhd'), 'rear-right')
        self.assertEqual(seats.infer_seat('in the back seat', 'rhd'), 'rear-left')
        self.assertEqual(seats.infer_seat('in the rear seat behind the driver', 'lhd'), 'rear-left')


class ReviewTests(unittest.TestCase):
    """Where the street must not reach: apart places, a vehicle with no car cabin, a close shot on a rider."""

    def test_a_crosscut_keeps_the_street_out_of_the_windows(self):
        crosscut = {**SCENE, 'environment': {'kind': 'crosscut', 'places': ['Taksi', 'Cafe']}}
        b = vg.panel_blocking(panel('between the front seats, looking back at Stenton'), crosscut, REFS.get, '16:9')
        self.assertIsNone(with_street(b, panel(''), crosscut, REFS.get).street)

    def test_a_vehicle_with_no_car_cabin_keeps_its_place(self):
        boat = {**REFS, 'Taksi-Exterior': {'name': 'Taksi-Exterior', 'type': 'Vehicle', 'body': 'none'}}
        p = panel('over the shoulder, out of the window at Janet', rider_framed=False, janet_framed=True)
        self.assertEqual(panel_view(p, SCENE, boat.get), 'Taksi-Interior-From-Entrance')

    def test_a_close_shot_on_a_rider_with_her_through_the_glass_keeps_the_cabin(self):
        p = panel('between the front seats, looking back at Stenton', janet_framed=True)
        self.assertIsInstance(blocking(p), vg.Blocking)

    def test_the_car_is_a_car_with_no_exterior_ref(self):
        refs = {k: v for k, v in REFS.items() if k != 'Taksi-Exterior'}
        refs['Taksi-Interior-From-Entrance'] = {**refs['Taksi-Interior-From-Entrance'], 'visual_desc': 'a sedan taxi'}
        p = RidersSeenFromTheStreetTests().street_panel()
        b = panel_blocking(p, SCENE, refs.get, '16:9')
        self.assertEqual(next(c for c in b.carried if not c[1])[2], 'Taksi vehicle')

    def test_a_car_behind_the_camera_adds_no_exterior_ref(self):
        p = panel("over Stenton's shoulder at Janet", rider_framed=False, janet_framed=True)
        p['camera_position'] = 'from [cafe-facade], looking at Janet'  # the taxi is behind her lens
        scene = {**SCENE, 'panels': [p]}
        annotate([scene], REFS.get, '16:9')
        self.assertNotIn('Taksi-Exterior', scene['panels'][0]['references'])


class CabinTests(unittest.TestCase):
    """The headrests and B-pillars the render draws stand before a street lens (Billionaire S3P5)."""
    ROOM = (18.0, 36.0)
    BOX = ('Taksi-Exterior', '', 'Taksi vehicle', {'x': 0.5, 'y': 0.5, 'yaw': 180.0})

    def rider(self, right, ahead):
        x, y = self.cabin.spot.at(right, ahead)
        return Pose(x / 18, y / 36, 180.0, 'seated', None, 'vehicle', floor_m=RIDER_FLOOR_M, rides='in the Taksi')

    def setUp(self):
        self.cabin = cabin_of(self.BOX, REFS.get, self.ROOM)
        self.rest = next(s for s in self.cabin.solids if s[4])  # the left front headrest
        self.pillar = next(s for s in self.cabin.solids if not s[4])

    def lens(self, right, ahead):
        return (*self.cabin.spot.at(right, ahead), 1.5)

    def test_a_rider_behind_a_headrest_is_covered_from_the_front_and_not_from_the_side(self):
        rider = self.rider(self.rest[0], self.rest[1] - 0.7)
        self.assertTrue(self.cabin.covers(self.lens(self.rest[0], 6), rider, self.ROOM))
        self.assertFalse(self.cabin.covers(self.lens(-6, self.rest[1] - 0.7), rider, self.ROOM))

    def test_the_pillar_covers_whoever_sits_beyond_it(self):
        rider = self.rider(self.rest[0], self.rest[1] - 0.7)
        (px, py, *_), (rx, ry) = self.pillar, (self.rest[0], self.rest[1] - 0.7)
        self.assertTrue(self.cabin.covers(self.lens(rx + (px - rx) * 12, ry + (py - ry) * 12), rider, self.ROOM))

    def test_someone_on_foot_is_behind_no_headrest(self):
        walker = dataclasses.replace(self.rider(self.rest[0], self.rest[1] - 0.7), posture='standing')
        self.assertFalse(self.cabin.covers(self.lens(self.rest[0], 6), walker, self.ROOM))

    def test_a_shot_of_two_rear_riders_sees_both_past_the_headrests(self):
        seats = [('Driver', 'driver', False), ('Janet', 'rear-left', True), ('Stenton', 'rear-right', True)]
        actors = [{'name': n, 'visual_ref': n, 'vehicle_position': seat, 'in_frame': framed, 'pose': 'seated upright',
                   'position': f'seated in the {seat} seat of the Taksi'} for n, seat, framed in seats]
        for view in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary'):
            p = {'panel_index': 1, 'scale': 'MS', 'camera_position': 'near [cafe-tables]', 'references': [],
                 'location_references': [f'Cafe-{view}'],
                 'drama_requirements': {'shot_scale': 'MS', 'focus_priority': {'primary_target': 'Janet'}},
                 'state': {'place': 'Cafe', 'actors': copy.deepcopy(actors), 'must_show': ['Janet', 'Stenton'],
                           'props': [StoppedCarTests.CAR]}}
            b = panel_blocking(p, StoppedCarTests.SCENE, REFS.get, '9:16')
            box = next(c for c in b.carried if c[0] == 'Taksi-Exterior')
            cabin = cabin_of(box, REFS.get, b.room_m)
            self.assertEqual([n for n in ('Janet', 'Stenton') if cabin.covers(b.camera.position, b.poses[n], b.room_m)], [], view)
