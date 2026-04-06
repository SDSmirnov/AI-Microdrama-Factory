"""Street spots, from the Shekley Seventh S1P1 sketch: 'on [right-sidewalk]' stood Stenton beside the sidewalk, on the
roadway; Janet 'seated at [janets-table] on [cafe-platform], facing [roadway]' sat 0.5 m beside the table on its
roadway side, off the platform; a lens lifted to 4.7 m over a lamppost between it and the head."""
import math
import unittest


from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.room_blocking import Camera
from lib.studio.geometry.blocking.camera_rig import _over_solids
from lib.studio.geometry.blocking.view_choice import requested_view

# A street 20 × 40 m: the roadway x 5–15 m, the right sidewalk x 15–16.2 m, the cafe platform beyond it.
STREET = {'room_m': [20, 40], 'objects': [
    {'id': 'roadway', 'label': 'Roadway', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 0.5, 'depth_y': 1.0,
     'height_m': 0.05, 'placement': 'floor'},
    {'id': 'right-sidewalk', 'label': 'Right Sidewalk', 'category': 'sidewalk', 'x': 0.78, 'y': 0.5,
     'width_x': 0.06, 'depth_y': 1.0, 'height_m': 0.1, 'placement': 'floor'},
    {'id': 'cafe-platform', 'label': 'Cafe Platform', 'category': 'platform', 'x': 0.9, 'y': 0.4,
     'width_x': 0.2, 'depth_y': 0.3, 'height_m': 0.2, 'placement': 'floor'},
    {'id': 'janets-table', 'label': 'Cafe Table', 'category': 'table', 'x': 0.84, 'y': 0.38,
     'width_x': 0.04, 'depth_y': 0.02, 'height_m': 0.75, 'placement': 'floor'},
    {'id': 'right-lamppost', 'label': 'Lamppost', 'category': 'lamppost', 'x': 0.8, 'y': 0.32,
     'width_x': 0.02, 'depth_y': 0.02, 'height_m': 4.5, 'placement': 'floor'}], 'zones': []}


def actor(name, anchor, position, relation='at', posture='standing', distance=0):
    return {'name': name, 'visual_ref': name, 'in_frame': True, 'vehicle_position': 'none', 'position': position,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': distance,
                          'posture': posture}}


def spot(a):
    return resolve({'state': {'actors': [a]}}, STREET)[a['name']].metres(STREET['room_m'])


class StreetSpotTests(unittest.TestCase):
    def test_at_a_sidewalk_stands_on_it(self):
        x, _ = spot(actor('Stenton', 'right-sidewalk', 'on [right-sidewalk]'))
        self.assertTrue(15.0 <= x <= 16.2, x)

    def test_at_a_curb_and_on_a_roadway_stand_on_them(self):
        street = {**STREET, 'objects': [*STREET['objects'],
                                        {'id': 'right-curb', 'label': 'Right Curb', 'x': 0.75, 'y': 0.5,
                                         'width_x': 0.02, 'depth_y': 1.0, 'height_m': 0.15,
                                         'placement': 'floor'}]}
        curb = {'state': {'actors': [actor('Stenton', 'right-curb', 'at [right-curb]')]}}
        x, _ = resolve(curb, street)['Stenton'].metres(street['room_m'])
        self.assertTrue(14.8 <= x <= 15.2, x)  # on the curb strip, not beside it
        road = {'state': {'actors': [actor('Stenton', 'roadway', 'on [roadway]')]}}
        rx, _ = resolve(road, street)['Stenton'].metres(street['room_m'])
        self.assertTrue(5.0 <= rx <= 15.0, rx)

    def test_metres_toward_an_anchor_from_another_walk_along_the_surface(self):
        x, y = spot(actor('Stenton', 'right-sidewalk',
                          'on [right-sidewalk], 1m toward [janets-table] from [right-lamppost]'))
        self.assertTrue(15.0 <= x <= 16.2, x)
        self.assertAlmostEqual(math.dist((x, y), (16.0, 12.8)), 1.0, delta=0.35)  # the lamppost's point
        self.assertGreater(y, 12.8)  # toward the table

    def test_seated_at_a_table_facing_an_anchor_has_the_table_before_them(self):
        a = actor('Janet', 'janets-table', 'seated at [janets-table] on [cafe-platform], facing [roadway]',
                  relation='beside', posture='seated', distance=0.5)
        x, _ = spot(a)
        self.assertGreater(x, 17.2)  # the far side from the roadway, on the platform

    def test_beside_a_table_unsaid_facing_keeps_the_open_side(self):
        x, _ = spot(actor('Janet', 'janets-table', 'seated at [janets-table]', relation='beside', posture='seated',
                          distance=0.5))
        self.assertLess(x, 16.4)  # toward the street's middle, as before


    def test_seated_turned_toward_an_anchor_has_the_table_before_them(self):
        a = actor('Janet', 'janets-table', 'seated at [janets-table]', posture='seated', distance=0.5)
        a['chest_direction'] = 'away from [cafe-platform], toward [roadway] across the street'
        x, _ = spot(a)
        self.assertGreater(x, 17.2)  # Shekley S2P2: chest_direction alone, no 'facing [..]' in the position

    def test_a_walled_far_side_seats_them_on_the_near_side_and_an_awning_is_sat_under(self):
        # Shekley S2P2: the terrace tables ran 0.4 m into the cafe facade; the far-side seat lay inside the wall
        terrace = {**STREET, 'objects': [
            {'id': 'facade', 'label': 'Cafe facade', 'x': 0.94, 'y': 0.5, 'width_x': 0.12, 'depth_y': 1.0,
             'height_m': 12, 'placement': 'floor'},
            {'id': 'awning', 'label': 'Striped awning', 'category': 'parasol', 'x': 0.83, 'y': 0.34, 'width_x': 0.16,
             'depth_y': 0.28, 'height_m': 3.2, 'placement': 'floor'},
            {'id': 'tables', 'label': 'Cafe tables', 'category': 'table', 'x': 0.84, 'y': 0.34, 'width_x': 0.12,
             'depth_y': 0.24, 'height_m': 1.1, 'placement': 'floor'},
            {'id': 'far-lamp', 'label': 'Lamppost', 'category': 'lamppost', 'x': 0.2, 'y': 0.34, 'width_x': 0.01,
             'depth_y': 0.01, 'height_m': 6, 'placement': 'floor'}]}
        a = {**actor('Janet', 'tables', 'seated at [tables]', posture='seated'),
             'chest_direction': 'away from [facade], toward [far-lamp]'}
        x, _ = resolve({'state': {'actors': [a]}}, terrace)['Janet'].metres(terrace['room_m'])
        self.assertTrue(14.6 < x < 15.6, x)  # beside the tables' roadway edge (15.6 m), under the awning's canopy

    def test_at_a_long_table_off_axis_sits_at_its_edge_not_off_its_corner(self):
        long_table = {**STREET, 'objects': [{'id': 'tables', 'label': 'Cafe Tables', 'category': 'table', 'x': 0.8,
                                             'y': 0.3, 'width_x': 0.1, 'depth_y': 0.25, 'height_m': 0.75,
                                             'placement': 'floor'}]}
        a = actor('Janet', 'tables', 'at [tables]', posture='seated')
        x, y = resolve({'state': {'actors': [a]}}, long_table)['Janet'].metres(long_table['room_m'])
        # the table spans x 15–17, y 7–17: a seat 2 m out in the roadway was off its corner (Shekley S2P2)
        self.assertGreater(x, 14.0)
        self.assertLess(y, 17.0)

class OverTallSolidTests(unittest.TestCase):
    LAMPPOST = ('right-lamppost', 1.5, 0.0, 0.2, 0.2, 4.5)  # (id, x, y, half x, half y, top)

    def test_a_lamppost_is_cut_not_climbed(self):
        shot = (Camera((0.0, 0.0, 1.55), (4.0, 0.0, 1.7), 40, 60), None, 0.0, None)
        camera, _, cut, _ = _over_solids(shot, (4.0, 0.0, 1.7), [self.LAMPPOST])
        self.assertEqual(camera.position[2], 1.55)
        self.assertGreater(cut, 1.7)



class RequestedViewTests(unittest.TestCase):
    """Shekley S2P2: 'View-Ortho-Primary, held at the roadway station looking toward the near-cafe-facade' filmed
    from the facade, at her back, and fell back to View-Primary."""
    LOOKUP = {f'Street-{s}': {'type': 'Outdoor'}
              for s in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}.get
    FACADE = {'id': 'near-facade', 'label': 'Facade', 'category': 'wall', 'x': 0.97, 'y': 0.5, 'width_x': 0.06,
              'depth_y': 1.0, 'height_m': 12, 'placement': 'floor'}

    def view(self, camera_position):
        anchors = {**STREET, 'objects': [*STREET['objects'], self.FACADE]}
        a = actor('Janet', 'janets-table', 'seated at [janets-table]', posture='seated', distance=0.5)
        p = {'panel_index': 2, 'camera_position': camera_position, 'state': {'actors': [a]},
             'drama_requirements': {'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Janet'}}}
        return requested_view(p, 'View-Primary', resolve(p, anchors), 'Street', self.LOOKUP, anchors)

    def test_another_view_named_outright_is_taken(self):
        self.assertEqual(self.view('Street-View-Ortho-Primary, looking toward near-facade at Janet'),
                         'View-Ortho-Primary')

    def test_an_anchor_looked_toward_is_no_camera_spot(self):
        self.assertIsNone(self.view('from the roadway, looking toward near-facade at Janet'))
        self.assertIsNotNone(self.view('from near-facade, looking at Janet'))  # a spot it stands at still counts

