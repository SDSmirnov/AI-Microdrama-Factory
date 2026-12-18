"""Car-interior blocking: seats, shot choice, projection, aspect handling, prompt/QA wiring."""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core.schemas import PANEL_STATE_SCHEMA, VEHICLE_POSITIONS
from lib.studio import vehicle_geometry as vg
from lib.studio.artist.render_utils import _ref_label
from lib.studio.blocking_sketch import render_blockings, sketch_path
from lib.studio.render3d.factory import get_engine

SUV = {'name': 'Black-SUV-Exterior', 'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}


def shot_ids(body_key):
    seats = [s for s in vg.SEATS if vg.has_seat(vg.BODIES[body_key], s)]
    pairs = [f'{m}:{a}>{b}' for m in ('pov', 'ots') for a in seats for b in seats if a != b]
    return [*vg.SHOT_DESCRIPTIONS, *(f'side-{s}' for s in seats if s in vg.SIDE_SEATS),
            'dash-driver', 'dash-front-passenger', *(f'lap-{s}' for s in seats), *pairs,
            *(f'screen-{s}' for s in seats), *(f'held-{s}' for s in seats), 'screen-dash-driver', 'screen-dash-front-passenger']


def actor(name, position, in_frame=True, gaze=None, seat=None):
    return {'name': name, 'visual_ref': name, 'position': position, 'in_frame': in_frame,
            'gaze_target': gaze, 'vehicle_position': seat}


def panel(actors, scale='MS', camera_position='', **extra):
    return {'panel_index': 1, 'scale': scale, 'camera_position': camera_position,
            'location_references': ['Black-SUV-Interior-To-Entrance'],
            'references': [a['name'] for a in actors], 'state': {'actors': actors}, **extra}


# The mafia-scenes scene 2 blocking: kidnapper behind the driver, girl behind the passenger.
REAR_PAIR = [
    actor('Driver', "in the driver's seat", in_frame=False),
    actor('Kidnapper', 'in the rear driver-side seat', gaze='Girl'),
    actor('Girl', 'in the rear passenger-side seat', gaze='Kidnapper'),
]


def blocking(p, aspect='9:16', refs=None):
    refs = refs if refs is not None else {'Black-SUV-Exterior': SUV}
    return vg.panel_blocking(p, None, refs.get, aspect)


def place(b, name):
    occ = next(o for o in b.occupants if o.name == name)
    return vg._placement(b.camera, occ, b.body, b.side)


class SeatTests(unittest.TestCase):
    def test_legacy_free_text_maps_to_seats(self):
        cases = {
            "in the driver's seat of the Black-SUV": 'driver',
            'in the rear driver-side seat, 40cm from The-Girl': 'rear-left',
            'in the rear passenger-side seat of the moving SUV': 'rear-right',
            'in the middle of the back seat': 'rear-center',
            'front passenger seat': 'front-passenger',
            'on the sidewalk, 2m from the car': None,
            'rear-right': 'rear-right',
        }
        for text, seat in cases.items():
            self.assertEqual(vg.infer_seat(text), seat, text)

    def test_driver_side_follows_drive_side(self):
        self.assertEqual(vg.infer_seat('rear driver-side seat', 'rhd'), 'rear-right')
        self.assertGreater(vg.seat_xy('driver', vg.BODIES['sedan'], 'rhd')[0], 0)

    def test_schema_enum_covers_every_seat(self):
        self.assertTrue(set(vg.SEATS) <= set(VEHICLE_POSITIONS))
        self.assertIn('vehicle_position', PANEL_STATE_SCHEMA['properties']['actors']['items']['required'])

    def test_gaze_takes_the_first_named_occupant_and_doors(self):
        occ = vg.occupants(panel([actor('Driver', 'driver'), actor('Kidnapper', 'rear-left'),
                                  actor('Girl', 'rear-right', gaze="The-Kidnapper, then The-Driver's head")]),
                           'lhd', vg.BODIES['suv'])
        self.assertEqual(occ[-1].gaze_seat, 'rear-left')
        occ = vg.occupants(panel([actor('Girl', 'rear-right', gaze='door handle')]), 'lhd', vg.BODIES['suv'])
        self.assertEqual(occ[0].gaze, 'window')

    def test_a_person_keeps_one_colour_all_scene(self):
        """Shekley S9: Zhanet drew red alone in the back, then blue once Stenton took the red beside her."""
        alone = panel([actor('Stenton', 'by the rear right door', seat='outside'), actor('Zhanet', 'rear-right')])
        both = panel([actor('Stenton', 'rear-left'), actor('Zhanet', 'rear-right')])
        cast = vg.scene_cast(alone, {'panels': [alone, both]})
        colours = [{o.name: o.color for o in vg.occupants(p, 'lhd', vg.BODIES['sedan'], cast)} for p in (alone, both)]
        self.assertEqual(colours[0]['Zhanet'], colours[1]['Zhanet'])
        self.assertNotEqual(colours[1]['Stenton'], colours[1]['Zhanet'])

    def test_explicit_non_seat_does_not_fall_back_to_position_text(self):
        standing = actor('Father', 'by the rear left door', seat='outside')
        legacy = actor('Kidnapper', 'in the rear left seat')
        names = [o.name for o in vg.occupants(panel([standing, legacy]), 'lhd', vg.BODIES['suv'])]
        self.assertEqual(names, ['Kidnapper'])

    def test_ambiguous_words_do_not_seat_anyone(self):
        self.assertIsNone(vg.infer_seat('in the back of the driving car, standing'))
        self.assertEqual(vg.resolve_body([{'visual_desc': 'a grey sedan parked on a suburban street'}]), 'sedan')

    def test_third_row_seat_dropped_in_two_row_body(self):
        self.assertEqual(vg.occupants(panel([actor('A', 'x', seat='third-left')]), 'lhd', vg.BODIES['suv']), [])
        self.assertFalse(vg.valid_shot('lap-third-left', vg.BODIES['suv']))
        self.assertTrue(vg.valid_shot('lap-third-left', vg.BODIES['suv3']))

    def test_one_person_per_seat(self):
        occ = vg.occupants(panel([actor('A', 'rear-left'), actor('B', 'rear left seat')]), 'lhd', vg.BODIES['suv'])
        self.assertEqual([o.name for o in occ], ['A'])


class MirroringTests(unittest.TestCase):
    """The failure that started this: rear-left rendered on frame-left in a rear-facing shot."""

    def test_rear_facing_two_shot_puts_vehicle_left_on_frame_right(self):
        b = blocking(panel(REAR_PAIR, camera_position='between-front-seats'))
        self.assertEqual(b.shot, 'front-center-back')
        self.assertTrue(place(b, 'Kidnapper')[0].startswith('frame-right'))
        self.assertTrue(place(b, 'Girl')[0].startswith('frame-left'))
        self.assertFalse(place(b, 'Driver')[1])
        self.assertIn("vehicle's left side appears on frame-right", vg.blocking_block(b))

    def test_forward_facing_shots_keep_vehicle_left_on_frame_left(self):
        front = [actor('Driver', 'driver'), actor('Passenger', 'front passenger seat')]
        b = blocking(panel(front, scale='WS', vehicle_shot='rear-center-forward'))
        self.assertTrue(place(b, 'Driver')[0].startswith('frame-left'))
        b = blocking(panel(front, scale='WS', vehicle_shot='windshield-front'))
        self.assertTrue(place(b, 'Driver')[0].startswith('frame-right'))  # facing the car from the hood

    def test_sketch_legend_says_the_mannequin_face_is_only_a_direction_marker(self):
        from lib.core.prompts import MANNEQUIN_LEGEND
        b = blocking(panel(REAR_PAIR, vehicle_shot='front-center-back'))
        self.assertIn(MANNEQUIN_LEGEND, vg.blocking_block(b, with_sketch=True))
        self.assertNotIn(MANNEQUIN_LEGEND, vg.blocking_block(b))

    def test_block_states_shot_size_and_overrides_the_style_lens(self):
        from lib.studio.blocking import BLOCKING_OVERRIDES, SHOT_SIZES
        text = vg.blocking_block(blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='front-center-back')))
        self.assertIn(f"Shot size: {SHOT_SIZES['CU']}.", text)
        self.assertIn(BLOCKING_OVERRIDES, text.splitlines()[0])

    def test_over_the_shoulder_owner_beside_the_lens_is_out_of_frame_as_the_sketch_shows(self):
        """Billionaire-fresh S1P2: the cabin puts the over-the-shoulder lens 0.2 m from the owner's head, so no part
        of them is on the frame and the sketch draws none; the block's 'foreground shoulder at frame-right' made the
        render seat Ruslan on the driver's side to fit Alisa in, and QA scored it 10."""
        from lib.studio.panel_lint import visual_issues
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'))
        lines = {line.split(' ')[1]: line for line in vg.blocking_block(b).splitlines() if line.startswith('- ')}
        self.assertIn('beside the lens, out of frame', lines['Kidnapper'])
        self.assertNotIn('foreground', lines['Kidnapper'])
        self.assertIn('frame-center', lines['Girl'])
        self.assertEqual({n for n, line in lines.items() if 'do not draw' in line}, set(b.hidden))
        self.assertIn('Kidnapper', b.hidden)
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Kidnapper', 'in_frame': False}]}}]}
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Kidnapper: frame-right FG, back of the head\nGirl: frame-center'}]}
        self.assertTrue(visual_issues(p2, p1a, 1, cars={1: set(b.hidden)}))  # an ACTOR line for whom the block hides
        self.assertNotIn('Kidnapper', vg.seat_truth(b))  # Billionaire-fresh S2P4: his reversed seat was a 2nd artifact
        self.assertIn('Girl', vg.seat_truth(b))

    def test_sketch_seats_have_no_headrests(self):
        """Film crews take headrests off for in-car shots: they hid the mannequins. The sketch is the camera and
        seating blueprint only, so the block says nothing of them and the render keeps the car's."""
        import inspect
        from lib.studio.render3d import shapes
        self.assertNotIn('-headrest', inspect.getsource(shapes))
        self.assertNotIn('headrest', vg.blocking_block(blocking(panel(REAR_PAIR, scale='MS', vehicle_shot='mirror-back'))).lower())

    def test_a_shoulder_on_the_frame_is_named_with_its_side(self):
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'))
        owner = next(o for o in b.occupants if o.name == 'Kidnapper')
        hx, hy, hz = vg.head_point(owner.seat, b.body, b.side)
        tx, ty, tz = vg.head_point('rear-right', b.body, b.side)
        # 0.9 m behind the owner along the look (+x) and 0.25 m toward the rear: the owner, toward the hood of the
        # camera, is on its left
        back = vg.Camera((hx - 0.9, hy - 0.25, hz), (tx, ty, tz), 40.0, 65.0, None)
        self.assertEqual(vg._shoulder_side(back, owner, b.body, b.side), 'frame-left')

    def test_eyelines_follow_the_seats(self):
        b = blocking(panel(REAR_PAIR, scale='WS', vehicle_shot='front-center-back'))  # MS crops her head: see the WS
        lines = {x.split(' ')[1]: x for x in vg.blocking_block(b).splitlines()
                 if x.startswith('- ')}
        self.assertIn('eyeline level, toward frame-left, at Girl', lines['Kidnapper'])  # he is frame-right, she frame-left
        self.assertIn('eyeline level, toward frame-right, at Kidnapper', lines['Girl'])
        down = [*REAR_PAIR[:2], actor('Girl', 'in the rear passenger-side seat', gaze='her phone')]
        girl = next(x for x in vg.blocking_block(blocking(panel(down, vehicle_shot='front-center-back'))).splitlines()
                    if x.startswith('- Girl'))
        self.assertIn('eyes lowered', girl)

    def test_pov_owner_stays_invisible(self):
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='pov:rear-left>rear-right'))
        line = next(x for x in vg.blocking_block(b).splitlines() if x.startswith('- Kidnapper'))
        self.assertIn('the camera IS this person', line)

    def test_background_names_the_glass_the_camera_faces(self):
        rear = vg.blocking_block(blocking(panel(REAR_PAIR, vehicle_shot='front-center-back')))
        self.assertIn('rear window', rear)
        self.assertIn('windshield and dashboard are behind the camera', rear)
        fwd = vg.blocking_block(blocking(panel(REAR_PAIR, scale='WS', vehicle_shot='rear-center-forward')))
        self.assertIn('Background: the dashboard and the windshield', fwd)
        self.assertIn('Camera outside, in front', vg.blocking_block(blocking(panel(REAR_PAIR, vehicle_shot='windshield-front'))))

    def test_door_side_follows_the_seat(self):
        b = blocking(panel(REAR_PAIR, camera_position='between-front-seats'))
        doors = {o.name: vg._door(b.camera, o, b.body, b.side) for o in b.occupants}
        self.assertIn('frame-right', doors['Kidnapper'])
        self.assertIn('frame-left', doors['Girl'])
        side = blocking(panel(REAR_PAIR, scale='MS', vehicle_shot='side-rear-right'))
        girl = next(o for o in side.occupants if o.name == 'Girl')
        self.assertIn('foreground', vg._door(side.camera, girl, side.body, side.side))

    def test_pov_owner_is_not_drawn(self):
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='pov:rear-left>rear-right'))
        self.assertIn('camera IS this person', place(b, 'Kidnapper')[0])
        self.assertTrue(place(b, 'Girl')[1])


class ShotChoiceTests(unittest.TestCase):
    def test_explicit_shot_wins_and_invalid_falls_back(self):
        self.assertEqual(blocking(panel(REAR_PAIR, vehicle_shot='mirror-back')).reason, 'vehicle_shot')
        for bad in ('side-rear-center', 'pov:rear-left>rear-left', 'lap-third-left', 'nonsense'):
            self.assertNotEqual(blocking(panel(REAR_PAIR, vehicle_shot=bad)).shot, bad, bad)

    def test_a_twisted_front_passenger_keeps_a_forward_seat(self):
        """Billionaire-fresh S1P4/P8: from the mirror, 'three-quarter from behind' alone drew Ruslan sitting reversed
        in a front seat turned to the rear; the block names his body and every seat's direction."""
        crew = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-left', gaze='Ruslan')]
        text = vg.blocking_block(blocking(panel(crew, scale='MS', vehicle_shot='mirror-back')))
        ruslan = next(line for line in text.splitlines() if line.startswith('- Ruslan'))
        self.assertIn('seated with the body toward the camera, glancing back over the shoulder, the body square in the seat; head: in profile', ruslan)
        self.assertIn('so here every seat faces the camera', text)
        alisa = next(line for line in text.splitlines() if line.startswith('- Alisa'))
        self.assertNotIn('twisted', alisa)  # looking forward, at him: no twist

    def test_written_vehicle_shot_is_never_turned(self):
        """Billionaire S2P1/P4 re-renders: Pass 2 wrote 'cam@rear-view-mirror … 3Q-REAR' for mirror-back, the turned
        over-the-shoulder sketch contradicted it, and the still seated Ruslan in the rear (QA passed it)."""
        crew = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-left', gaze='Ruslan')]
        with self.assertLogs('lib.studio.vehicle_geometry', 'WARNING'):
            b = blocking(panel(crew, scale='CU', vehicle_shot='mirror-back',
                               drama_requirements={'focus_priority': {'primary_target': 'Ruslan'}}))
        self.assertEqual((b.shot, b.reason), ('mirror-back', 'vehicle_shot'))

    def test_camera_position_keywords(self):
        cases = {
            "from The Girl's POV, looking at The Kidnapper": 'pov:rear-right>rear-left',
            'directly over the smartphone': 'lap-rear-left',
            'rear-view mirror': 'mirror-back',
            "zone-curb-table, over The Girl's shoulder onto the kidnapper": 'ots:rear-right>rear-left',  # Sevens S1P6
        }
        for cam, shot in cases.items():
            p = panel([REAR_PAIR[0], {**REAR_PAIR[1], 'in_frame': True}, {**REAR_PAIR[2], 'in_frame': False}],
                      scale='MS', camera_position=cam)  # a CU in dialogue turns from a profile to the face
            self.assertEqual(blocking(p).shot, shot, cam)

    def test_single_looking_at_occupant_gets_reverse_over_the_shoulder(self):
        p = panel([REAR_PAIR[0], REAR_PAIR[1], {**REAR_PAIR[2], 'in_frame': False}], scale='CU')
        self.assertEqual(blocking(p).shot, 'ots:rear-right>rear-left')

    def test_unseated_actor_in_frame_cancels_blocking(self):
        # mafia S001_P09: the subject leans out of the open door, only the unframed driver is seated
        p = panel([actor('Girl', 'leaning out of the open rear door'), actor('Driver', "in the driver's seat", in_frame=False)],
                  scale='CU', camera_position='in back seat, next to The Girl')
        self.assertIsNone(blocking(p))
        self.assertIsNone(blocking(panel([{**a, 'in_frame': False} for a in REAR_PAIR], scale='ECU')))

    def test_actor_outside_the_car_does_not_cancel_blocking(self):
        p = panel([*REAR_PAIR, actor('Father', 'on the road far behind the SUV, visible through the rear window')])
        b = blocking(p)
        self.assertIsNotNone(b)
        self.assertNotIn('Father', [o.name for o in b.occupants])

    def test_exterior_panel_keeps_no_blocking(self):
        p = panel(REAR_PAIR, location_references=['Forest-Road-View-Primary'])
        self.assertIsNone(vg.panel_blocking(p, {'location': 'Black-SUV-Interior-To-Entrance'}, {}.get))

    def test_body_from_ref_text_and_explicit_field(self):
        self.assertEqual(vg.resolve_body([SUV]), 'suv')
        self.assertEqual(vg.resolve_body([{'visual_desc': 'a minivan'}]), 'minivan')
        self.assertEqual(vg.resolve_body([{'body': 'suv3', 'visual_desc': 'sedan'}]), 'suv3')
        self.assertIsNone(vg.resolve_body([]))

    def test_body_is_the_first_vehicle_the_description_names(self):
        cases = {
            'a grey sedan parked by the bus stop': 'sedan',
            'a battered yellow taxi': 'sedan',
            'A large black SUV with third-row seating.': 'suv3',
            'a rusty red pickup truck, crew cab': 'pickup',
            'a white single-cab pickup': 'pickup1',
            'a white Kamaz truck with a tarpaulin trailer': 'truck',
            'a cargo van': 'minivan',
            # Doppelganger, Lincor, Heping: their own rooms or one operator's seat, never a sedan cabin
            'near-future Russian suburban commuter electric train passenger carriage section': None,
            'Standard construction bulldozer, yellow faded paint': None,
            'Mid-size container freighter, weathered blue-gray hull': None,
            'the medium-sized Pyrran spaceship Pirrus-Odin': None,
            'a jet-black limousine': 'sedan',
            'Full vehicle exterior reference, studio lighting': None,
        }
        for text, key in cases.items():
            self.assertEqual(vg.resolve_body([{'visual_desc': text}]), key, text)
        self.assertIsNone(vg.resolve_body([{'body': 'none', 'visual_desc': 'a sedan'}]))

    def test_walk_in_vehicles(self):
        for text in ('a suburban electric train', 'the dining car of the night express', 'a city bus', 'a tram',
                     'a passenger airliner', 'a subway car', 'a white Gazelle minibus', 'marshrutka',
                     'route taxi minibus', 'a fixed-route taxi', 'streetcar', 'trolley car', 'a trolleybus',
                     'double-decker', 'a London omnibus', 'a yellow school bus', 'shuttle bus to the airport'):
            self.assertEqual(vg.vehicle_kind(text), 'walk-in', text)
        for text, kind in (('a fishing boat', 'none'), ('a sports car', 'sedan'), ('the platform', None),
                           ('yellow taxi', 'sedan'), ('a black sedan by a bus stop', 'sedan'),
                           ('shuttle van', 'minivan'), ('the space shuttle', 'none'), ('in cab at curb', 'sedan'),
                           ('a taxicab', 'sedan'), ('single-cab pickup', 'pickup1'), ('cab of the truck', 'truck'),
                           ('a cab-over truck', 'truck'), ('the ship cabin', 'none')):
            self.assertEqual(vg.vehicle_kind(text), kind, text)

    def test_no_car_cabin_no_car_blocking(self):
        train = {'Suburban-Train-Exterior': {'visual_desc': 'a suburban electric train carriage'}}
        self.assertIsNone(vg.panel_blocking(panel(REAR_PAIR), None, train.get))

    def test_every_catalog_shot_builds_for_every_aspect(self):
        for key, body in vg.BODIES.items():
            for shot in shot_ids(key):
                for aspect in ((9, 16), (16, 9)):
                    cam = vg.build_camera(shot, body, 'lhd', 'WS', aspect, 'rear-left' if body.rear_y else 'driver')
                    self.assertTrue(0 < cam.hfov < 120 and 0 < cam.vfov < 120, (key, shot, aspect))

    def test_turned_around_over_the_shoulder_clears_the_own_headrest(self):
        """Billionaire S1P3/P6/P9, S2P2: 'ots:front-passenger>rear-left' stood 5 cm before the passenger's own headrest
        and looked through it: an opaque grey sketch."""
        for key, body in vg.BODIES.items():
            for side in ('lhd', 'rhd'):
                for a in vg.SIDE_SEATS:
                    for b in vg.SIDE_SEATS:
                        if not (vg.has_seat(body, a) and vg.has_seat(body, b)):
                            continue
                        (ax, ay, _), (_, by, _) = vg.head_point(a, body, side), vg.head_point(b, body, side)
                        if by >= ay - 0.3:
                            continue
                        for scale in ('CU', 'MS', 'WS'):
                            cam = vg.build_camera(f'ots:{a}>{b}', body, side, scale, (9, 16))
                            self.assertGreater(abs(cam.position[0] - ax), 0.14 + 0.03, (key, side, a, b, scale))

    def test_close_shot_turns_from_the_back_of_the_head_to_the_face(self):
        """Billionaire S2P1: a mirror CU on a front passenger turned to the rear seat showed the back of his head; it
        turns over the shoulder of whom he looks at. S2P4: a rear passenger looking out of her window turns to the
        outside camera at that window."""
        crew = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-left', gaze='Ruslan')]
        b = blocking(panel(crew, scale='CU', camera_position='rear-view mirror',
                           drama_requirements={'focus_priority': {'primary_target': 'Ruslan'}}))
        self.assertEqual(b.shot, 'ots:rear-left>front-passenger')
        self.assertIn('turned to see the face', b.reason)
        crew[1]['gaze_target'] = '[left-rear-window]'
        b = blocking(panel(crew, scale='ECU', camera_position='center console',
                           drama_requirements={'focus_priority': {'primary_target': 'Alisa'}}))
        self.assertEqual(b.shot, 'side-rear-left')
        o = next(o for o in b.occupants if o.name == 'Alisa')
        self.assertGreater(vg._face_cos(b.camera, o, b.body, b.side), vg._FACE_SEEN)
        # a medium shot keeps its mount
        b = blocking(panel(crew, scale='MS', vehicle_shot='front-center-back',
                           drama_requirements={'focus_priority': {'primary_target': 'Alisa'}}))
        self.assertEqual(b.shot, 'front-center-back')

    def test_side_shot_of_a_rear_seat_looks_past_the_sedan_c_pillar(self):
        """The raked C-pillar stands beside a sedan's rear head: straight in from the window, the sketch was the
        pillar. The camera moves forward until its sight line to the top of the head passes ahead of it."""
        from lib.studio.render3d.shapes import C_PILLAR_DEPTH_M, C_PILLAR_INSET_M, C_PILLAR_RAKE_M
        body = vg.BODIES['sedan']
        for side in ('lhd', 'rhd'):
            for seat in ('rear-left', 'rear-right'):
                hx, hy, hz = vg.head_point(seat, body, side)
                cam = vg.build_camera(f'side-{seat}', body, side, 'CU', (9, 16), seat)
                px = body.half_width + 0.06 - C_PILLAR_INSET_M
                t = (px - abs(hx)) / (abs(cam.position[0]) - abs(hx))
                sight_y = hy + (cam.position[1] - hy) * t
                rake = C_PILLAR_RAKE_M / (body.roof_z - body.belt_z)
                pillar_front = body.rear_wall_y + rake * (hz + 0.1 - body.belt_z) + C_PILLAR_DEPTH_M / 2 * math.hypot(1, rake)
                self.assertGreaterEqual(sight_y, pillar_front + 0.1 - 1e-6, (side, seat))
        # a front seat and a body without a raked pillar stay abeam
        hy = vg.head_point('driver', body, 'lhd')[1]
        self.assertAlmostEqual(vg.build_camera('side-driver', body, 'lhd', 'CU', (9, 16), 'driver').position[1], hy + 0.05)
        suv = vg.BODIES['suv']
        hy = vg.head_point('rear-left', suv, 'lhd')[1]
        self.assertAlmostEqual(vg.build_camera('side-rear-left', suv, 'lhd', 'CU', (9, 16), 'rear-left').position[1], hy + 0.05)

    def test_one_row_cab_seats_only_the_front(self):
        truck = {'Kamaz-Exterior': {'visual_desc': 'a Kamaz truck'}}
        crew = [actor('Driver', 'driver', seat='driver', gaze='Mate'), actor('Mate', 'x', seat='front-passenger'),
                actor('Stowaway', 'x', in_frame=False, seat='rear-left')]
        for cam in ('', 'pov from the rear left seat', 'through the windshield', 'mirror'):
            p = {**panel(crew, camera_position=cam), 'location_references': ['Kamaz-Interior-From-Entrance']}
            b = vg.panel_blocking(p, None, truck.get)
            self.assertEqual([o.seat for o in b.occupants], ['driver', 'front-passenger'], cam)
            self.assertIn('1 seat row,', vg.blocking_block(b))
            self.assertNotIn('rear-left', vg.sketch_spec(b)['seats'])


class DoorTests(unittest.TestCase):
    """Shekley S9P4: the man at the open rear door was missing from the car sketch and its block."""

    def door_panel(self, where='outside the SUV at the open rear door, 0.5m from Girl', scale='MS'):
        return panel([actor('Father', where, gaze='Girl', seat='outside'), actor('Girl', 'rear-right', gaze='Father')],
                     scale=scale, camera_position='side-rear-right')

    def test_who_stands_at_a_door_is_drawn_there_and_the_door_opens(self):
        b = blocking(self.door_panel())
        self.assertEqual([(u.name, u.door) for u in b.outsiders], [('Father', 'rear-right')])
        self.assertNotIn('Father', b.hidden)
        text = vg.blocking_block(b)
        self.assertIn('Father — standing outside the car at the open rear right door', text)
        self.assertIn('The rear right door stands open', text)
        spec = vg.sketch_spec(b)
        self.assertEqual(spec['open_doors'], ['rear right door'])
        father = next(o for o in spec['occupants'] if o['name'] == 'Father')
        self.assertEqual(father['posture'], 'standing')
        self.assertGreater(father['hip'][0], vg.BODIES['suv'].half_width)

    def test_the_seated_one_looks_out_at_them(self):
        girl = next(o for o in blocking(self.door_panel()).occupants if o.name == 'Girl')
        self.assertEqual(girl.gaze, 'Father')
        self.assertLess(vg.head_yaw(girl, vg.BODIES['suv'], 'lhd')[0], -45)  # toward the vehicle's right

    def test_a_named_door_wins_and_a_passer_by_beyond_the_window_is_not_at_it(self):
        self.assertEqual(blocking(self.door_panel('by the rear left door')).outsiders[0].door, 'rear-left')
        self.assertEqual(blocking(self.door_panel('on the sidewalk, beyond the right rear window')).outsiders, ())


class AspectTests(unittest.TestCase):
    def test_wide_mounts_fix_horizontal_fov(self):
        p = panel(REAR_PAIR, scale='WS', vehicle_shot='front-center-back')
        tall, wide = blocking(p, '9:16').camera, blocking(p, '16:9').camera
        self.assertAlmostEqual(tall.hfov, wide.hfov)
        self.assertGreater(tall.vfov, tall.hfov)
        self.assertLess(wide.vfov, wide.hfov)
        # both rear passengers stay in frame either way
        for aspect in ('9:16', '16:9'):
            b = blocking(p, aspect)
            self.assertTrue(place(b, 'Kidnapper')[1] and place(b, 'Girl')[1], aspect)

    def test_tight_scales_fit_their_orientations_subject_size_on_the_short_side(self):
        """A portrait CU fits 0.32 m across its width, a landscape CU 0.6 m down its height: one table cut 16:9 CUs at
        the chin."""
        from lib.studio.blocking import scale_frame_m
        p = panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right')
        for aspect, ratio in (('9:16', (9, 16)), ('16:9', (16, 9))):
            cam = blocking(p, aspect).camera
            short = 2 * math.dist(cam.position, cam.target) * math.tan(math.radians(min(cam.hfov, cam.vfov)) / 2)
            self.assertAlmostEqual(short, scale_frame_m('CU', ratio), delta=0.02)

    def test_sketch_size_follows_aspect(self):
        p = panel(REAR_PAIR, vehicle_shot='mirror-back')
        tall = vg.sketch_spec(blocking(p, '9:16'))
        self.assertEqual((tall['frame_width_px'], tall['height_px']), (576, 1024))  # widened: the frame is its band
        self.assertEqual((vg.sketch_spec(blocking(p, '16:9'))['width_px'], vg.sketch_spec(blocking(p, '16:9'))['height_px']), (1024, 576))

    def test_portrait_sketch_shows_cabin_beside_the_frame_band(self):
        """A 9:16 car sketch is at least CAR_SKETCH_WIDTH frames wide (the 3:4 interior view alone gave thin side
        bands), wider still for a wider view, the 100° sketch lens capping both; the block says the dimmed sides are
        not the frame. Landscape keeps its frame unless the view is wider."""
        import dataclasses
        from lib.studio.blocking import SKETCH_HFOV_MAX
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'))
        spec = vg.sketch_spec(b)
        self.assertEqual((spec['frame_width_px'], spec['height_px']), (576, 1024))
        self.assertAlmostEqual(spec['width_px'] / spec['frame_width_px'], vg.CAR_SKETCH_WIDTH, delta=0.01)
        self.assertGreater(spec['camera']['hfov'], b.camera.hfov)
        self.assertIn('dimmed sides only show the cabin', vg.blocking_block(b, with_sketch=True))
        wide = vg.sketch_spec(dataclasses.replace(b, view_aspect=16 / 9))
        self.assertGreater(wide['width_px'], spec['width_px'])
        mirror = blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'))
        self.assertLessEqual(vg.sketch_spec(mirror)['camera']['hfov'], SKETCH_HFOV_MAX + 1e-6)
        landscape = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'), '16:9')
        self.assertNotIn('frame_width_px', vg.sketch_spec(landscape))


class CacheTests(unittest.TestCase):
    def test_sketch_key_is_content_addressed(self):
        ref_dir = Path('/nonexistent')
        a = blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'))
        self.assertEqual(sketch_path(ref_dir, a), sketch_path(ref_dir, blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'))))
        self.assertNotEqual(sketch_path(ref_dir, a), sketch_path(ref_dir, blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'), '16:9')))

    @unittest.skipUnless(get_engine().available(), 'the AI_RENDER3D engine is not installed')
    @pytest.mark.render3d
    def test_engine_renders_and_caches(self):
        b = blocking(panel(REAR_PAIR, vehicle_shot='front-center-back'))
        with tempfile.TemporaryDirectory() as tmp:
            path = render_blockings([b], Path(tmp))[b]
            self.assertGreater(path.stat().st_size, 1000)
            mtime = path.stat().st_mtime_ns
            render_blockings([b], Path(tmp))
            self.assertEqual(path.stat().st_mtime_ns, mtime)


class WiringTests(unittest.TestCase):
    def test_interior_ref_label_is_materials_only(self):
        self.assertIn('materials', _ref_label('Black-SUV-Interior-To-Entrance', 'Vehicle', ''))
        self.assertIn('PROP', _ref_label('Black-SUV-Exterior', 'Vehicle', ''))

    def test_without_sketch_the_block_never_mentions_image_1(self):
        from lib.studio.artist.panels import _panel_blocking_context
        project = SimpleNamespace(character_info={'Black-SUV-Exterior': SUV}, character_images={},
                                  ref_dir=Path('/nonexistent'))
        p = panel(REAR_PAIR, camera_position='between-front-seats')
        with mock.patch('lib.studio.blocking_sketch.panel_sketch', side_effect=AssertionError('rendered')):
            text, sketch, _ = _panel_blocking_context({}, p, project, '9:16', with_sketch=False)
        self.assertIsNone(sketch)
        self.assertNotIn('IMAGE 1', text)
        self.assertNotIn('mannequin', text)

    def test_panel_context_replaces_anchor_block_and_respects_mode(self):
        from lib.studio.artist.panels import _panel_blocking_context
        project = SimpleNamespace(character_info={'Black-SUV-Exterior': SUV}, character_images={},
                                  ref_dir=Path('/nonexistent'))
        p = panel(REAR_PAIR, camera_position='between-front-seats')
        with mock.patch.dict(os.environ, {'AI_BLOCKING': 'text'}):
            text, sketch, _ = _panel_blocking_context({}, p, project, '16:9')
        self.assertIn('VEHICLE BLOCKING', text)
        self.assertIsNone(sketch)
        self.assertNotIn('IMAGE 1', text)
        with mock.patch.dict(os.environ, {'AI_BLOCKING': 'off'}):
            self.assertEqual(_panel_blocking_context({}, p, project, '9:16'), ('', None, False))
        with mock.patch.dict(os.environ, {'AI_BLOCKING': '', 'AI_CAR_BLOCKING': 'off'}):  # legacy name still read
            self.assertEqual(_panel_blocking_context({}, p, project, '9:16'), ('', None, False))

    def test_qa_block_uses_judged_image_aspect(self):
        from lib.studio.critic import _blocking_qa_block
        catalog = {'Black-SUV-Exterior': {'json': SUV}}
        p = panel(REAR_PAIR, camera_position='between-front-seats')
        block, replaces_anchors, _, rows = _blocking_qa_block(p, {}, catalog, (1360, 768))
        self.assertTrue(replaces_anchors)
        self.assertIn("prefix each with 'BLOCKING:'", block)
        self.assertIn('Kidnapper — rear left seat (behind the driver): frame-right', block)
        # the driver sits beside the lens, out of frame: the block does not draw him, so no seat to check
        self.assertEqual({k: v[:3] for k, v in rows.items()}, {'Kidnapper': ('rear', 'frame-right', 'camera'),
                                'Girl': ('rear', 'frame-left', 'camera')})  # the camera looks back from the front seats
        self.assertIn('so here every seat faces the camera', block)
        self.assertIn('SEATS SEEN', block)
        street = panel(REAR_PAIR, location_references=['Street-View-Primary'])
        self.assertEqual(_blocking_qa_block(street, {}, catalog, (9, 16)), ('', False, None, {}))


    def test_panel_judge_seat_report_is_held_to_the_blocking(self):
        from PIL import Image
        from lib.studio.critic import analyze_panel
        seen = {}

        class Judge:
            def analyze_image(self, image=None, prompt=None, schema=None):
                seen['prompt'] = prompt
                return {'fidelity': 9, 'character_consistency': 9, 'composition_match': 9, 'dramatic_intensity': 9,
                        'artifacts': [], 'needs_refinement': False, 'fix_action': 'none',
                        'seats_seen': [{'name': 'Girl', 'row': 'front'}, {'name': 'Kidnapper', 'row': 'rear'}]}

        p = panel(REAR_PAIR, camera_position='between-front-seats', visual_start='v')
        with mock.patch.dict(os.environ, {'AI_BLOCKING': 'text'}):
            r = analyze_panel(llm=Judge(), panel_img=Image.new('RGB', (9, 16)), panel_meta=p,
                              scene_meta={'scene_id': 1, 'panels': []},
                              ref_catalog={'Black-SUV-Exterior': {'json': SUV}}, scene_id=1, panel_id=1, threshold=5)
        self.assertIn('SEATS SEEN', seen['prompt'])
        self.assertTrue(r['needs_refinement'])
        self.assertIn('[CRITICAL] BLOCKING: Girl sits in the front row; the blocking seats them in the rear row.',
                      r['artifacts'])

if __name__ == '__main__':
    unittest.main()


class InteriorViewTests(unittest.TestCase):
    """Pass 1B writes no view: a bare vehicle name gives car blocking, and its camera picks the interior view."""
    REFS = {'Black-SUV-Exterior': SUV,
            'Black-SUV-Interior-From-Entrance': {'name': 'Black-SUV-Interior-From-Entrance', 'type': 'Vehicle'}}

    def bare(self, camera_position=''):
        return {**panel(REAR_PAIR, camera_position=camera_position), 'location_references': []}

    def test_bare_vehicle_name_gives_car_blocking(self):
        b = vg.panel_blocking(self.bare(), {'location': 'Black-SUV'}, self.REFS.get)
        self.assertEqual(b.vehicle, 'Black-SUV')
        self.assertIsNone(vg.panel_blocking(self.bare(), {'location': 'Black-SUV'}, {'Black-SUV-Exterior': SUV}.get))

    def test_view_follows_the_camera(self):
        scene = {'location': 'Black-SUV'}
        cases = {'through the windshield': 'Black-SUV-Interior-From-Entrance',  # looking back, as from the mirror
                 'through the rear window': 'Black-SUV-Interior-To-Entrance'}  # looking toward the hood
        for cam, view in cases.items():
            self.assertEqual(vg.panel_blocking(self.bare(cam), scene, self.REFS.get).view, view, cam)

    def test_annotate_rewrites_an_old_interior_view_and_keeps_an_exterior(self):
        """A screenplay written when From-Entrance looked toward the hood keeps it for a camera looking back."""
        from lib.studio.room_blocking import annotate
        scene = {'location': 'Black-SUV', 'panels': [
            {**panel(REAR_PAIR, camera_position='through the windshield'),
             'location_references': ['Black-SUV-Interior-To-Entrance']},
            {**panel(REAR_PAIR, camera_position='through the windshield'), 'panel_index': 2,
             'location_references': ['Black-SUV-Exterior']}]}
        annotate([scene], self.REFS.get)
        self.assertEqual([p['location_references'] for p in scene['panels']],
                         [['Black-SUV-Interior-From-Entrance'], ['Black-SUV-Exterior']])

    def test_annotate_drops_whom_the_block_does_not_draw(self):
        """Billionaire-fresh S2P4: Pass 2 copied an older block's 'foreground shoulder' for the over-the-shoulder
        owner; kept in the text and references, the render drew him and widened the CU."""
        from lib.studio.room_blocking import annotate
        p = {**panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'),
             'references': ['Kidnapper', 'Girl'], 'location_references': ['Black-SUV-Interior-From-Entrance'],
             'visual_start': 'CU 85mm eye-level\nKidnapper: frame-right FG, back of the head\nGirl: frame-center MG'}
        annotate([{'location': 'Black-SUV', 'panels': [p]}], self.REFS.get)
        self.assertEqual(p['references'], ['Girl'])
        self.assertEqual(p['visual_start'], 'CU 85mm eye-level cam@ots:rear-left>rear-right\nGirl: frame-center MG')
        self.assertEqual({a['name']: a['in_frame'] for a in p['state']['actors']},
                         {'Driver': False, 'Kidnapper': False, 'Girl': True})

    def test_annotate_writes_the_profile_token_and_a_square_chest(self):
        """Billionaire-fresh S1P4: Pass 2 wrote '3Q-REAR, chest->rear-left-seat' for a front passenger the block had in
        profile, square in his seat; every render turned his seat round. A rear passenger is unbelted: her chest stays."""
        from lib.studio.room_blocking import annotate
        crew = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-left', gaze='Ruslan')]
        p = {**panel(crew, scale='MS', vehicle_shot='mirror-back'), 'references': ['Ruslan', 'Alisa'],
             'visual_start': 'MS 19mm eye-level\nRuslan: frame-left MG, 3Q-REAR→gaze:Alisa,chest->[rear-left-seat],'
                             'head->Alisa, seated\nAlisa: frame-right BG, FRONTAL→gaze:Ruslan,chest->front-passenger-seat,'
                             'head->Ruslan, seated'}
        annotate([{'location': 'Black-SUV', 'panels': [p]}], self.REFS.get)
        ruslan, alisa = p['visual_start'].splitlines()[1:]
        self.assertIn('SIDE→gaze:Alisa,chest->windshield,head->Alisa', ruslan)
        self.assertIn('→gaze:Ruslan,chest->front-passenger-seat,head->Ruslan', alisa)

    def test_a_car_panel_takes_the_seat_cameras_header_and_no_street_anchors(self):
        """Billionaire S1: Pass 2 stood the camera at a bus shelter of the street the windows show, with a 133 mm lens,
        and Pass 1B seated Alisa 'at [station-double-arm-lantern]' beside the VEHICLE BLOCKING's own seat camera."""
        from lib.studio.room_blocking import annotate
        alisa = {**actor('Alisa', 'in the rear passenger-side seat at [station-double-arm-lantern], 1.2m toward '
                                  '[behind-end-building-facade] from Kidnapper', gaze='[right-stalinist-highrise-facade]'),
                 'chest_direction': 'toward [far-intersection-traffic-lights]'}
        p = {**panel([actor('Driver', "in the driver's seat", in_frame=False), alisa], scale='CU'),
             'references': ['Alisa'],
             'visual_start': 'CU 133mm eye-level cam@[right-bus-shelter-30m]\n'
                             'Alisa: frame-center BG, eyes on [right-stalinist-highrise-facade]'}
        annotate([{'location': 'Black-SUV', 'panels': [p]}], self.REFS.get)
        header, line = p['visual_start'].splitlines()
        b = vg.panel_blocking(p, {'location': 'Black-SUV'}, self.REFS.get)
        self.assertEqual(header, f'CU {vg.equivalent_focal_mm(b.camera)}mm eye-level cam@{b.shot}')
        self.assertEqual(line, 'Alisa: frame-center BG, eyes on right stalinist highrise facade')
        seated = p['state']['actors'][1]
        self.assertEqual(seated['position'], 'in the rear passenger-side seat')
        self.assertEqual(seated['gaze_target'], 'right stalinist highrise facade')
        self.assertNotIn('chest_direction', seated)

    def test_a_speakers_back_of_the_head_turns_the_shot_even_one_pass_2_chose(self):
        """Billionaire S1P3: a mirror-back MS of the front passenger talking to the rear seat; every render turned his
        face to the lens and failed QA."""
        crew = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-right', gaze='Ruslan')]
        quiet = {**panel(crew, scale='MS', vehicle_shot='mirror-back'), 'references': ['Ruslan', 'Alisa']}
        self.assertEqual(vg.panel_blocking(quiet, {'location': 'Black-SUV'}, self.REFS.get).shot, 'mirror-back')
        talking = {**quiet, 'dialogue': 'Ruslan (m): "Как тебе ночная Москва?"'}
        b = vg.panel_blocking(talking, {'location': 'Black-SUV'}, self.REFS.get)
        self.assertNotEqual(b.shot, 'mirror-back')
        ruslan = next(o for o in b.occupants if o.name == 'Ruslan')
        self.assertGreater(vg._face_cos(b.camera, ruslan, b.body, b.side), vg._FACE_SEEN)
        listening = {**quiet, 'dialogue': 'Alisa (f): "Красиво."'}  # her face is seen: the shot stands
        self.assertEqual(vg.panel_blocking(listening, {'location': 'Black-SUV'}, self.REFS.get).shot, 'mirror-back')

    def test_seated_twists_fail_every_pass(self):
        """Pass 1A, 2 and 3 all wrote Ruslan's torso turned toward the rear (CAR_SEATED); a head turn is fine."""
        from lib.studio import panel_lint
        crew = [{'name': 'Ruslan', 'vehicle_position': 'front-passenger', 'in_frame': True,
                 'pose': 'seated, torso turned toward backseat, right elbow hooked on seatback'},
                {'name': 'Alisa', 'vehicle_position': 'rear-left', 'in_frame': True,
                 'pose': 'seated, body square in the seat, head turned toward Ruslan'}]
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': crew}}]}
        self.assertEqual([i.character for i in panel_lint.state_issues(p1a, 1)], ['Ruslan'])
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Ruslan: frame-left MG, SIDE, right arm draped over '
                          'passenger seatback\nAlisa: frame-right BG, body square in her seat, head turned to Ruslan'}]}
        self.assertEqual([i.character for i in panel_lint.visual_issues(p2, p1a, 1)], ['Ruslan'])
        p3 = {'panels': [{'panel_index': 1, 'motion_prompt': '0s→2s: Ruslan torso rotates 30 degrees further to '
                          '[rear-left-seat]. CONCURRENT: Alisa head turns toward Ruslan, chest rises.'}]}
        self.assertEqual([i.character for i in panel_lint.motion_issues(p3, 1, p1a=p1a)], ['Ruslan'])
        p1a['panels'][0]['state']['actors'] = [{**crew[0], 'pose': 'seated rotated toward rear, right palm on console'}]
        self.assertEqual(len(panel_lint.state_issues(p1a, 1)), 1)  # S2P5
        out = {'panels': [{'panel_index': 1, 'state': {'actors': [{**crew[0], 'vehicle_position': 'none'}]}}]}
        self.assertEqual(panel_lint.state_issues(out, 1), [])  # a room: no seat to keep square

    def test_a_rear_passenger_may_turn_in_the_seat(self):
        """Shekley S2P4: Frelain on a taxi's back seat, 'hips pivoting' to aim out of the window, failed Pass 2 as if
        belted in front."""
        from lib.studio import panel_lint
        rider = {'name': 'Stenton-Freleyn', 'vehicle_position': 'rear-right', 'in_frame': True,
                 'pose': 'seated, torso turned toward the open window, arm along the seatback'}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [rider]}}]}
        self.assertEqual(panel_lint.state_issues(p1a, 1), [])
        p2 = {'panels': [{'panel_index': 1, 'visual_end': 'Stenton-Freleyn: frame-left MG, hips pivoting toward the '
                          'window, pistol raised'}]}
        self.assertEqual(panel_lint.visual_issues(p2, p1a, 1), [])
        p1a['panels'][0]['state']['actors'] = [{**rider, 'vehicle_position': 'driver'}]
        self.assertEqual([i.character for i in panel_lint.state_issues(p1a, 1)], ['Stenton-Freleyn'])

    def test_pass2_gets_the_computed_view(self):
        from lib.studio.screenwriter import passes
        p1 = {'panels': [{'panel_index': 1, 'scale': 'MS'}, {'panel_index': 2, 'scale': 'WS'}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': REAR_PAIR}},
                          {'panel_index': 2, 'state': {'actors': []}}]}  # nobody in the car: no computed view
        p1b = {'panels': [{'panel_index': 1, 'camera_position': 'through the windshield'},
                          {'panel_index': 2, 'camera_position': 'outside, across the street'}]}
        llm = mock.Mock()
        llm.make_json.return_value = None
        passes._pass2_visual({'location': 'Black-SUV'}, p1, p1a, {}, {}, llm, self.REFS, {}, p1b_result=p1b)
        self.assertEqual(p1b['panels'][0]['location_references'], ['Black-SUV-Interior-From-Entrance'])
        prompt = str(llm.make_json.call_args)
        self.assertIn('Black-SUV-Interior-From-Entrance', prompt)
        self.assertNotIn('"location_references": []', prompt)  # an empty list read as "copy []"


class DriverTests(unittest.TestCase):
    """Billionaire: the bible had Ruslan's driver Mikhail only as a name, nobody sat at the wheel, and every clip drove
    a driverless Maybach."""
    CAST = {'Black-SUV-Exterior': SUV,
            'Black-SUV-Interior-From-Entrance': {'name': 'Black-SUV-Interior-From-Entrance', 'type': 'Vehicle'},
            'Mihail': {'type': 'Character', 'logline_subject_info': "Ruslan's personal driver."},
            'Ruslan': {'type': 'Character', 'logline_subject_info': 'A billionaire.'}}
    RIDERS = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-left', gaze='Ruslan')]

    def seat(self, actors, cast=CAST, scene=None, **extra):
        p = {**panel(actors, **extra), 'location_references': []}
        return p, vg.seat_driver(p, scene or {'location': 'Black-SUV'}, cast)

    def test_the_driving_character_takes_a_free_wheel(self):
        p, seated = self.seat([dict(a) for a in self.RIDERS])
        self.assertTrue(seated)
        driver = p['state']['actors'][-1]
        self.assertEqual((driver['visual_ref'], driver['vehicle_position'], driver['implied_driver']), ('Mihail', 'driver', True))
        self.assertTrue(vg.seat_driver(p, {'location': 'Black-SUV'}, self.CAST))  # a re-run seats them afresh, once
        self.assertEqual(sum(a.get('implied_driver', False) for a in p['state']['actors']), 1)

    def test_a_rider_the_text_says_drives_takes_the_wheel(self):
        p, seated = self.seat([dict(a) for a in self.RIDERS], scene={'location': 'Black-SUV',
                                                                     'initial_disposition': 'Ruslan drives himself.'})
        self.assertTrue(seated)
        self.assertEqual([(a['name'], a['vehicle_position']) for a in p['state']['actors']],
                         [('Ruslan', 'driver'), ('Alisa', 'rear-left')])

    def test_an_extra_drives_when_no_character_does(self):
        cast = {k: v for k, v in self.CAST.items() if k != 'Mihail'}
        p, _ = self.seat([dict(a) for a in self.RIDERS], cast)
        self.assertEqual(p['state']['actors'][-1]['name'], vg.IMPLIED_DRIVER)
        self.assertNotIn('visual_ref', p['state']['actors'][-1])

    def test_no_driver_for_a_parked_car_or_a_taken_wheel(self):
        self.assertFalse(self.seat([dict(a) for a in self.RIDERS], scene={'location': 'Black-SUV',
                                                                          'scene_logline': 'They talk in the parked car.'})[1])
        self.assertFalse(self.seat([dict(a) for a in REAR_PAIR])[1])
        self.assertFalse(self.seat([])[1])

    def test_annotate_seats_and_references_a_drawn_driver(self):
        from lib.studio.room_blocking import annotate
        p = {**panel([dict(a) for a in self.RIDERS], vehicle_shot='windshield-front'), 'location_references': []}
        annotate([{'location': 'Black-SUV', 'panels': [p]}], self.CAST.get, cast=self.CAST)
        driver = next(a for a in p['state']['actors'] if a.get('implied_driver'))
        self.assertTrue(driver['in_frame'])
        self.assertIn('Mihail', p['references'])
        self.assertIn('- Mihail', vg.blocking_block(vg.panel_blocking(p, {'location': 'Black-SUV'}, self.CAST.get)))
