"""Vehicle geometry: mirroring and shot selection."""
import math
import unittest
from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_body, car_people, car_prompt, car_shots
from lib.studio.geometry.vehicles.seats import SIDE_SEATS, vehicle_kind


SUV = {'name': 'Black-SUV-Exterior', 'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}


def shot_ids(body_key):
    seats = [s for s in vg.SEATS if car_body.has_seat(car_body.BODIES[body_key], s)]
    pairs = [f'{m}:{a}>{b}' for m in ('pov', 'ots') for a in seats for b in seats if a != b]
    return [*car_shots.SHOT_DESCRIPTIONS, *(f'side-{s}' for s in seats if s in SIDE_SEATS),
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


class MirroringTests(unittest.TestCase):
    """The failure that started this: rear-left rendered on frame-left in a rear-facing shot."""

    def test_rear_facing_two_shot_puts_vehicle_left_on_frame_right(self):
        b = blocking(panel(REAR_PAIR, camera_position='between-front-seats'))
        self.assertEqual(b.shot, 'front-center-back')
        self.assertTrue(place(b, 'Kidnapper')[0].startswith('frame-right'))
        self.assertTrue(place(b, 'Girl')[0].startswith('frame-left'))
        self.assertFalse(place(b, 'Driver')[1])
        self.assertIn("vehicle's left side appears on frame-right", car_prompt.blocking_block(b))

    def test_forward_facing_shots_keep_vehicle_left_on_frame_left(self):
        front = [actor('Driver', 'driver'), actor('Passenger', 'front passenger seat')]
        b = blocking(panel(front, scale='WS', vehicle_shot='rear-center-forward'))
        self.assertTrue(place(b, 'Driver')[0].startswith('frame-left'))
        b = blocking(panel(front, scale='WS', vehicle_shot='windshield-front'))
        self.assertTrue(place(b, 'Driver')[0].startswith('frame-right'))  # facing the car from the hood

    def test_sketch_legend_says_the_mannequin_face_is_only_a_direction_marker(self):
        from lib.core.prompts import MANNEQUIN_LEGEND
        b = blocking(panel(REAR_PAIR, vehicle_shot='front-center-back'))
        self.assertIn(MANNEQUIN_LEGEND, car_prompt.blocking_block(b, with_sketch=True))
        self.assertNotIn(MANNEQUIN_LEGEND, car_prompt.blocking_block(b))

    def test_block_states_shot_size_and_overrides_the_style_lens(self):
        from lib.studio.geometry.blocking.blocking import BLOCKING_OVERRIDES, SHOT_SIZES
        text = car_prompt.blocking_block(blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='front-center-back')))
        self.assertIn(f"Shot size: {SHOT_SIZES['CU']}.", text)
        self.assertIn(BLOCKING_OVERRIDES, text.splitlines()[0])

    def test_over_the_shoulder_owner_beside_the_lens_is_out_of_frame_as_the_sketch_shows(self):
        """Billionaire-fresh S1P2: the cabin puts the over-the-shoulder lens 0.2 m from the owner's head, so no part
        of them is on the frame and the sketch draws none; the block's 'foreground shoulder at frame-right' made the
        render seat Ruslan on the driver's side to fit Alisa in, and QA scored it 10."""
        from lib.studio.qa.panel_lint import visual_issues
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'))
        lines = {line.split(' ')[1]: line for line in car_prompt.blocking_block(b).splitlines() if line.startswith('- ')}
        self.assertIn('beside the lens, out of frame', lines['Kidnapper'])
        self.assertNotIn('foreground', lines['Kidnapper'])
        self.assertIn('frame-center', lines['Girl'])
        self.assertEqual({n for n, line in lines.items() if 'do not draw' in line}, set(b.hidden))
        self.assertIn('Kidnapper', b.hidden)
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Kidnapper', 'in_frame': False}]}}]}
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Kidnapper: frame-right FG, back of the head\nGirl: frame-center'}]}
        self.assertTrue(visual_issues(p2, p1a, 1, cars={1: set(b.hidden)}))  # an ACTOR line for whom the block hides
        self.assertNotIn('Kidnapper', car_prompt.seat_truth(b))  # Billionaire-fresh S2P4: his reversed seat was a 2nd artifact
        self.assertIn('Girl', car_prompt.seat_truth(b))

    def test_sketch_seats_have_no_headrests(self):
        """Film crews take headrests off for in-car shots: they hid the mannequins. The sketch is the camera and
        seating blueprint only, so the block says nothing of them and the render keeps the car's."""
        import inspect
        from lib.studio.geometry.render3d import shapes
        self.assertNotIn('-headrest', inspect.getsource(shapes))
        self.assertNotIn('headrest', car_prompt.blocking_block(blocking(panel(REAR_PAIR, scale='MS', vehicle_shot='mirror-back'))).lower())

    def test_a_shoulder_on_the_frame_is_named_with_its_side(self):
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'))
        owner = next(o for o in b.occupants if o.name == 'Kidnapper')
        hx, hy, hz = car_body.head_point(owner.seat, b.body, b.side)
        tx, ty, tz = car_body.head_point('rear-right', b.body, b.side)
        # 0.9 m behind the owner along the look (+x) and 0.25 m toward the rear: the owner, toward the hood of the
        # camera, is on its left
        back = vg.Camera((hx - 0.9, hy - 0.25, hz), (tx, ty, tz), 40.0, 65.0, None)
        self.assertEqual(car_shots._shoulder_side(back, owner, b.body, b.side), 'frame-left')

    def test_eyelines_follow_the_seats(self):
        b = blocking(panel(REAR_PAIR, scale='WS', vehicle_shot='front-center-back'))  # MS crops her head: see the WS
        lines = {x.split(' ')[1]: x for x in car_prompt.blocking_block(b).splitlines()
                 if x.startswith('- ')}
        self.assertIn('eyeline level, toward frame-left, at Girl', lines['Kidnapper'])  # he is frame-right, she frame-left
        self.assertIn('eyeline level, toward frame-right, at Kidnapper', lines['Girl'])
        down = [*REAR_PAIR[:2], actor('Girl', 'in the rear passenger-side seat', gaze='her phone')]
        girl = next(x for x in car_prompt.blocking_block(blocking(panel(down, vehicle_shot='front-center-back'))).splitlines()
                    if x.startswith('- Girl'))
        self.assertIn('eyes lowered', girl)

    def test_pov_owner_stays_invisible(self):
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='pov:rear-left>rear-right'))
        line = next(x for x in car_prompt.blocking_block(b).splitlines() if x.startswith('- Kidnapper'))
        self.assertIn('the camera IS this person', line)

    def test_background_names_the_glass_the_camera_faces(self):
        rear = car_prompt.blocking_block(blocking(panel(REAR_PAIR, vehicle_shot='front-center-back')))
        self.assertIn('rear window', rear)
        self.assertIn('windshield and dashboard are behind the camera', rear)
        fwd = car_prompt.blocking_block(blocking(panel(REAR_PAIR, scale='WS', vehicle_shot='rear-center-forward')))
        self.assertIn('Background: the dashboard and the windshield', fwd)
        self.assertIn('Camera outside, in front', car_prompt.blocking_block(blocking(panel(REAR_PAIR, vehicle_shot='windshield-front'))))

    def test_a_lens_behind_the_rear_seat_looks_forward_to_the_windshield(self):
        """Billionaire S3P3: 'the windshield … beyond' was read as the lens's place, and the hood saw a seatback."""
        cam = "behind Girl in the rear seat looking forward over her shoulder, the windshield and gates beyond"
        self.assertEqual(blocking(panel(REAR_PAIR, scale='MCU', camera_position=cam, camera_side='rear')).shot,
                         'rear-center-forward')
        self.assertEqual(blocking(panel(REAR_PAIR, camera_position='by the windshield looking rearward')).shot,
                         'windshield-front')

    def test_door_side_follows_the_seat(self):
        b = blocking(panel(REAR_PAIR, camera_position='between-front-seats'))
        doors = {o.name: car_prompt._door(b.camera, o, b.body, b.side) for o in b.occupants}
        self.assertIn('frame-right', doors['Kidnapper'])
        self.assertIn('frame-left', doors['Girl'])
        side = blocking(panel(REAR_PAIR, scale='MS', vehicle_shot='side-rear-right'))
        girl = next(o for o in side.occupants if o.name == 'Girl')
        self.assertIn('foreground', car_prompt._door(side.camera, girl, side.body, side.side))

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
        text = car_prompt.blocking_block(blocking(panel(crew, scale='MS', vehicle_shot='mirror-back')))
        ruslan = next(line for line in text.splitlines() if line.startswith('- Ruslan'))
        self.assertIn('seated with the body toward the camera, glancing back over the shoulder, the body square in the seat; head: in profile', ruslan)
        self.assertIn('so here every seat faces the camera', text)
        alisa = next(line for line in text.splitlines() if line.startswith('- Alisa'))
        self.assertNotIn('twisted', alisa)  # looking forward, at him: no twist

    def test_written_vehicle_shot_is_never_turned(self):
        """Billionaire S2P1/P4 re-renders: Pass 2 wrote 'cam@rear-view-mirror … 3Q-REAR' for mirror-back, the turned
        over-the-shoulder sketch contradicted it, and the still seated Ruslan in the rear (QA passed it)."""
        crew = [actor('Ruslan', 'x', seat='front-passenger', gaze='Alisa'), actor('Alisa', 'x', seat='rear-left', gaze='Ruslan')]
        with self.assertLogs('lib.studio.geometry.vehicles.vehicle_geometry', 'WARNING'):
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
        self.assertEqual(car_body.resolve_body([SUV]), 'suv')
        self.assertEqual(car_body.resolve_body([{'visual_desc': 'a minivan'}]), 'minivan')
        self.assertEqual(car_body.resolve_body([{'body': 'suv3', 'visual_desc': 'sedan'}]), 'suv3')
        self.assertIsNone(car_body.resolve_body([]))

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
            self.assertEqual(car_body.resolve_body([{'visual_desc': text}]), key, text)
        self.assertIsNone(car_body.resolve_body([{'body': 'none', 'visual_desc': 'a sedan'}]))

    def test_walk_in_vehicles(self):
        for text in ('a suburban electric train', 'the dining car of the night express', 'a city bus', 'a tram',
                     'a passenger airliner', 'a subway car', 'a white Gazelle minibus', 'marshrutka',
                     'route taxi minibus', 'a fixed-route taxi', 'streetcar', 'trolley car', 'a trolleybus',
                     'double-decker', 'a London omnibus', 'a yellow school bus', 'shuttle bus to the airport'):
            self.assertEqual(vehicle_kind(text), 'walk-in', text)
        for text, kind in (('a fishing boat', 'none'), ('a sports car', 'sedan'), ('the platform', None),
                           ('yellow taxi', 'sedan'), ('a black sedan by a bus stop', 'sedan'),
                           ('shuttle van', 'minivan'), ('the space shuttle', 'none'), ('in cab at curb', 'sedan'),
                           ('a taxicab', 'sedan'), ('single-cab pickup', 'pickup1'), ('cab of the truck', 'truck'),
                           ('a cab-over truck', 'truck'), ('the ship cabin', 'none'), ('a police cruiser', 'sedan'),
                           ('the X-2 rocket plane', 'none'), ('a single-engine P-51 fighter plane', 'none'),
                           ('a T-38 jet', 'none'), ('a private jet', 'walk-in'), ('a jet-black limousine', 'sedan'),
                           ('a jet engine test truck', 'truck'),
                           ('a roller coaster car', 'none'), ('an open mud wagon', 'none'), ('a stagecoach', 'none'),
                           ('a horse-drawn carriage', 'none'), ('a station wagon', 'sedan')):
            self.assertEqual(vehicle_kind(text), kind, text)

    def test_no_car_cabin_no_car_blocking(self):
        train = {'Suburban-Train-Exterior': {'visual_desc': 'a suburban electric train carriage'}}
        self.assertIsNone(vg.panel_blocking(panel(REAR_PAIR), None, train.get))

    def test_every_catalog_shot_builds_for_every_aspect(self):
        for key, body in car_body.BODIES.items():
            for shot in shot_ids(key):
                for aspect in ((9, 16), (16, 9)):
                    cam = car_shots.build_camera(shot, body, 'lhd', 'WS', aspect, 'rear-left' if body.rear_y else 'driver')
                    self.assertTrue(0 < cam.hfov < 120 and 0 < cam.vfov < 120, (key, shot, aspect))

    def test_turned_around_over_the_shoulder_clears_the_own_headrest(self):
        """Billionaire S1P3/P6/P9, S2P2: 'ots:front-passenger>rear-left' stood 5 cm before the passenger's own headrest
        and looked through it: an opaque grey sketch."""
        for key, body in car_body.BODIES.items():
            for side in ('lhd', 'rhd'):
                for a in SIDE_SEATS:
                    for b in SIDE_SEATS:
                        if not (car_body.has_seat(body, a) and car_body.has_seat(body, b)):
                            continue
                        (ax, ay, _), (_, by, _) = car_body.head_point(a, body, side), car_body.head_point(b, body, side)
                        if by >= ay - 0.3:
                            continue
                        for scale in ('CU', 'MS', 'WS'):
                            cam = car_shots.build_camera(f'ots:{a}>{b}', body, side, scale, (9, 16))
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
        self.assertGreater(car_people._face_cos(b.camera, o, b.body, b.side), car_shots._FACE_SEEN)
        # a medium shot keeps its mount
        b = blocking(panel(crew, scale='MS', vehicle_shot='front-center-back',
                           drama_requirements={'focus_priority': {'primary_target': 'Alisa'}}))
        self.assertEqual(b.shot, 'front-center-back')

    def test_side_shot_of_a_rear_seat_looks_past_the_sedan_c_pillar(self):
        """The raked C-pillar stands beside a sedan's rear head: straight in from the window, the sketch was the
        pillar. The camera moves forward until its sight line to the top of the head passes ahead of it."""
        from lib.studio.geometry.render3d.car_cabin import C_PILLAR_DEPTH_M, C_PILLAR_INSET_M, C_PILLAR_RAKE_M
        body = car_body.BODIES['sedan']
        for side in ('lhd', 'rhd'):
            for seat in ('rear-left', 'rear-right'):
                hx, hy, hz = car_body.head_point(seat, body, side)
                cam = car_shots.build_camera(f'side-{seat}', body, side, 'CU', (9, 16), seat)
                px = body.half_width + 0.06 - C_PILLAR_INSET_M
                t = (px - abs(hx)) / (abs(cam.position[0]) - abs(hx))
                sight_y = hy + (cam.position[1] - hy) * t
                rake = C_PILLAR_RAKE_M / (body.roof_z - body.belt_z)
                pillar_front = body.rear_wall_y + rake * (hz + 0.1 - body.belt_z) + C_PILLAR_DEPTH_M / 2 * math.hypot(1, rake)
                self.assertGreaterEqual(sight_y, pillar_front + 0.1 - 1e-6, (side, seat))
        # a front seat and a body without a raked pillar stay abeam
        hy = car_body.head_point('driver', body, 'lhd')[1]
        self.assertAlmostEqual(car_shots.build_camera('side-driver', body, 'lhd', 'CU', (9, 16), 'driver').position[1], hy + 0.05)
        suv = car_body.BODIES['suv']
        hy = car_body.head_point('rear-left', suv, 'lhd')[1]
        self.assertAlmostEqual(car_shots.build_camera('side-rear-left', suv, 'lhd', 'CU', (9, 16), 'rear-left').position[1], hy + 0.05)

    def test_one_row_cab_seats_only_the_front(self):
        truck = {'Kamaz-Exterior': {'visual_desc': 'a Kamaz truck'}}
        crew = [actor('Driver', 'driver', seat='driver', gaze='Mate'), actor('Mate', 'x', seat='front-passenger'),
                actor('Stowaway', 'x', in_frame=False, seat='rear-left')]
        for cam in ('', 'pov from the rear left seat', 'through the windshield', 'mirror'):
            p = {**panel(crew, camera_position=cam), 'location_references': ['Kamaz-Interior-From-Entrance']}
            b = vg.panel_blocking(p, None, truck.get)
            self.assertEqual([o.seat for o in b.occupants], ['driver', 'front-passenger'], cam)
            self.assertIn('1 seat row,', car_prompt.blocking_block(b))
            self.assertNotIn('rear-left', vg.sketch_spec(b)['seats'])
