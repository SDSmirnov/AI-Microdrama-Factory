"""Positions flights behavior."""
import unittest
from lib.studio.geometry.positions.positions import resolve
from lib.studio.geometry.blocking.background_lines import background_line
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.rooms.room_models import classify_object
from tests.support import PORTICO, ROOM_VIEWS, placement_actor as actor, placement_panel as panel, portico_refs


# The hall: everything on its axis, the staircase rising toward the far wall.
HALL = {'room_m': [12, 15], 'room_height_m': 8, 'objects': [
    {'id': 'grand-staircase', 'label': 'Grand Staircase', 'x': 0.5, 'y': 0.65, 'width_x': 0.25, 'depth_y': 0.5,
     'height_m': 2.7, 'facing_degrees_y': 0}],
    'zones': [{'id': 'entrance-threshold', 'x': 0.5, 'y': 0.1}, {'id': 'hall-centre', 'x': 0.5, 'y': 0.367},
              {'id': 'ceremonial-path', 'x': 0.5, 'y': 0.25}]}


HALL_REFS = {f'Hall-{v}': {'type': 'Room', **({'anchor_points': HALL} if v == 'View-From-Entrance' else {})}
             for v in ROOM_VIEWS}


class FlightTests(unittest.TestCase):
    """Match.In.Hell S2 P5-9: a Bride climbing the stairs was placed between the Groom and the entrance."""

    def test_on_a_flight_distance_is_climbed_from_its_foot(self):
        low = resolve(panel(actor('Bride', 'grand-staircase', 'on', distance=0.75)), HALL)['Bride']
        self.assertAlmostEqual(low.y * 15, 6.75)  # the foot is at 6.0 m, the flight rises toward the far wall
        self.assertAlmostEqual(low.floor_m, 0.27)
        top = resolve(panel(actor('Bride', 'grand-staircase', 'on', distance=30)), HALL)['Bride']
        self.assertAlmostEqual(top.y * 15, 13.5)  # past the run: the top step, no farther
        self.assertAlmostEqual(top.floor_m, 2.7)

    def test_a_flight_turned_around_has_its_foot_at_the_far_end(self):
        hall = {**HALL, 'objects': [{**HALL['objects'][0], 'facing_degrees_y': 180}]}
        pose = resolve(panel(actor('Bride', 'grand-staircase', 'on', distance=0.75)), hall)['Bride']
        self.assertAlmostEqual(pose.y * 15, 12.75)

    def test_text_on_the_treads_overrides_at(self):
        bride = actor('Bride', 'grand-staircase', 'at', distance=1.6, position='on the lower treads of [grand-staircase]')
        pose = resolve(panel(bride), HALL)['Bride']
        self.assertGreater(pose.y * 15, 6.0)
        self.assertGreater(pose.floor_m, 0.0)

    def test_beside_the_treads_stays_on_the_floor(self):
        bride = actor('Bride', 'grand-staircase', 'at', distance=1,
                      position='at the ascent position beside the lower treads of [grand-staircase]')
        pose = resolve(panel(bride), HALL)['Bride']
        self.assertLess(pose.y * 15, 6.0)
        self.assertEqual(pose.floor_m, 0.0)

    def test_a_mic_angled_up_toward_the_landing_stays_at_the_foot(self):
        reporter = actor('Reporter', 'grand-staircase', 'at', position='on the forecourt at the foot of [grand-staircase]',
                         pose='standing, right arm raised with the mic head angled up toward the landing')
        pose = resolve(panel(reporter), HALL)['Reporter']
        self.assertLess(pose.y * 15, 6.0)
        self.assertEqual(pose.floor_m, 0.0)

    def test_at_a_door_on_the_landing_stands_on_the_landing(self):
        """S1 P6-9: pushed off the landing behind the door leaves, nobody was in the sketch."""
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'mansion-entrance-double-doors', 'label': 'Double Entrance Doors',
                                           'x': 0.5, 'y': 0.985, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2,
                                           'facing_degrees_y': 0}]}
        groom = resolve(panel(actor('Groom', 'mansion-entrance-double-doors')), portico)['Groom']
        self.assertLess(groom.y * 35, 34.3)  # in front of the doors, not behind them
        self.assertAlmostEqual(groom.floor_m, 0.6)  # on the landing

    def test_toward_an_anchor_from_him_is_from_the_target(self):
        """S1 P6: the Bride ended up between the Groom and the doors."""
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'mansion-entrance-double-doors', 'label': 'Double Entrance Doors',
                                           'x': 0.5, 'y': 0.985, 'width_x': 0.05, 'depth_y': 0.01, 'height_m': 4.2}]}
        groom = actor('Groom', 'mansion-entrance-double-doors')  # facing the doors he stands at
        bride = actor('Bride', target='Groom', relation='in-front-of', distance=0.3,
                      position='on [portico-landing] directly in front of the Groom, 30cm toward [grand-staircase] from him')
        poses = resolve(panel(groom, bride), portico)
        self.assertLess(poses['Bride'].y, poses['Groom'].y)  # the stairs side

    def test_a_camera_never_stands_inside_a_column(self):
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'portico-right-column-pair', 'label': 'Right Pair of Fluted Columns',
                                           'x': 0.585, 'y': 0.925, 'width_x': 0.055, 'depth_y': 0.03, 'height_m': 7.8}]}
        refs = portico_refs(portico)
        p = panel(actor('Groom', 'portico-landing', 'on', gaze='Bride'),
                  actor('Bride', target='Groom', relation='in-front-of', distance=0.15, gaze='Groom'),
                  ref='Portico-View-Ortho-Opposite', drama_requirements={'shot_scale': 'MS'})
        x, y, _ = panel_blocking(p, None, refs.get).camera.position
        self.assertFalse(abs(x - 21.06) < 1.09 and abs(y - 32.375) < 0.625, (x, y))

    def test_a_balcony_overhead_is_no_obstacle(self):
        portico = {**PORTICO, 'objects': [*PORTICO['objects'],
                                          {'id': 'upper-portico-balcony', 'label': 'Second-Storey Balcony',
                                           'x': 0.5, 'y': 0.935, 'z': 0.66, 'width_x': 0.25, 'depth_y': 0.08,
                                           'height_m': 1.6}]}
        groom = resolve(panel(actor('Groom', 'portico-landing', 'on')), portico)['Groom']
        self.assertAlmostEqual(groom.y, 0.945)

    def test_someone_else_on_the_treads_does_not_raise_the_speaker(self):
        groom = actor('Groom', 'grand-staircase', 'at', position='at [grand-staircase], Bride on the lower treads')
        bride = actor('Bride', 'grand-staircase', 'on', in_frame=False)
        self.assertEqual(resolve(panel(groom, bride), HALL)['Groom'].floor_m, 0.0)

    def test_paving_is_no_flight(self):
        yard = {**HALL, 'objects': [{'id': 'paved-forecourt', 'label': 'Honed Granite Forecourt Terrace', 'x': 0.5, 'y': 0.2,
                                     'width_x': 1.0, 'depth_y': 0.4, 'height_m': 0.05}]}
        walker = actor('Groom', 'paved-forecourt', 'at', distance=1, position='at [paved-forecourt], up the steps')
        self.assertEqual(classify_object(yard['objects'][0]), 'platform')
        at = resolve(panel(actor('Groom', 'paved-forecourt', 'at', distance=1)), yard)['Groom']
        self.assertAlmostEqual(resolve(panel(walker), yard)['Groom'].y, at.y)

    def test_a_climber_faces_up_the_flight_and_a_stander_down_it(self):
        up = resolve(panel(actor('Bride', 'grand-staircase', 'on', pose='climbing, skirt gathered')), HALL)['Bride']
        self.assertAlmostEqual(up.facing_deg, 180)  # toward the far wall
        down = resolve(panel(actor('Bride', 'grand-staircase', 'on', pose='standing')), HALL)['Bride']
        self.assertAlmostEqual(down.facing_deg, 0)

    def test_back_to_someone_faces_away_from_them(self):
        groom = actor('Groom', 'hall-centre', gaze='Bride')
        away = actor('Bride', 'ceremonial-path', position='on [ceremonial-path], back to Groom')
        self.assertAlmostEqual(resolve(panel(groom, away), HALL)['Bride'].facing_deg, 0)  # Groom is up-hall
        toward = actor('Bride', 'ceremonial-path', position='on [ceremonial-path], walks back to Groom')
        self.assertAlmostEqual(resolve(panel(groom, toward), HALL)['Bride'].facing_deg, 180)

    def test_his_close_up_watching_her_climb_shows_the_entrance_behind_him(self):
        p = panel(actor('Groom', 'hall-centre', gaze='Bride'),
                  actor('Bride', 'grand-staircase', 'at', distance=1.6, in_frame=False,
                        position='on the lower treads of [grand-staircase], back to Groom', pose='climbing'),
                  ref='Hall-View-Center-To-Far', scale='CU',
                  drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': 'Groom'}})
        b = panel_blocking(p, None, HALL_REFS.get)
        self.assertEqual(b.poses['Groom'].facing_deg, 180)
        self.assertGreater(b.camera.position[1], b.camera.target[1])  # looking back toward the entrance
        self.assertNotIn('[grand-staircase]', background_line(b) or '')
