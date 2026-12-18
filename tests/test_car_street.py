"""A car in an area scene with an outdoor place: its windows show that street, a street camera stands outside the
car, and a panel that frames no rider is the street's (Shekley S2: riding past the café)."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import vehicle_geometry as vg
from lib.studio.blocking_sketch import block_text, panel_blocking
from lib.studio.room_blocking import (
    LANE_M,
    RIDER_FLOOR_M,
    RoomBlocking,
    annotate,
    car_spot,
    panel_view,
    with_street,
)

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
        **{f'Taksi{s}': {'name': f'Taksi{s}', 'type': 'Vehicle'} for s in vg.INTERIOR_SUFFIXES}}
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
        x, y, heading = car_spot(p, STREET, 'lhd')
        self.assertAlmostEqual(x, 9 + LANE_M)  # the café side of the middle
        self.assertAlmostEqual(y, 0.34 * 36)
        self.assertEqual(heading, 1)  # keeping right, so heading down the street
        self.assertEqual(car_spot(p, STREET, 'rhd')[2], -1)

    def test_no_rider_placed_at_an_anchor_gives_no_spot(self):
        p = panel('')
        for a in p['state']['actors']:
            a.pop('placement')
        self.assertIsNone(car_spot(p, STREET, 'lhd'))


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
        self.assertAlmostEqual(x, 9 + LANE_M + vg.seat_xy('rear-right', vg.BODIES['sedan'])[0])
        self.assertGreater(driver.y, rider.y)  # the front seat is ahead of the rear one
        self.assertIn("seated in Taksi's rear right seat", block_text(b))

    def test_the_car_is_drawn_and_named(self):
        b = blocking(self.street_panel())
        car = next(c for c in b.carried if c[0] == 'Taksi-Exterior')
        self.assertEqual(car[1], '')  # no zone: placed by its spot
        self.assertEqual(car[3]['yaw'], 180)
        self.assertIn('- Taksi-Exterior: the car in the roadway', block_text(b))

    def test_a_wide_street_lens_keeps_off_the_car_and_its_subject_clear(self):
        """Sevens S1P3/P5: 0.9 m off the cab's flank the driver filled the frame; backed straight off, he covered
        Janet, the subject."""
        from lib.studio.room_blocking import _CAR_CLEAR_M, _blocked_by, _head, project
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
        self.assertEqual(b.poses['Driver'].facing_deg, 180)  # belted: the body stays square

    def test_the_lens_looks_over_his_shoulder_out_of_the_window(self):
        b = blocking(self.ots_panel())
        self.assertEqual(b.ots, 'Stenton')
        self.assertIn(b.suffix, ('View-Ortho-Primary', 'View-Primary-Ortho-Wide'))  # across the street, along his look
        self.assertIn('- Camera inside Taksi, looking out through its right-side window', block_text(b))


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


if __name__ == '__main__':
    unittest.main()
