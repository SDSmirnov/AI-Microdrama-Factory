"""Vehicle geometry: interior views, drivers and prompt wiring."""
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_drivers, car_people, car_prompt, car_shots
from lib.studio.artist.render_utils import _ref_label
from lib.studio.geometry.blocking.blocking import equivalent_focal_mm


SUV = {'name': 'Black-SUV-Exterior', 'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}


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


class WiringTests(unittest.TestCase):
    def test_interior_ref_label_is_materials_only(self):
        self.assertIn('materials', _ref_label('Black-SUV-Interior-To-Entrance', 'Vehicle', ''))
        self.assertIn('PROP', _ref_label('Black-SUV-Exterior', 'Vehicle', ''))

    def test_without_sketch_the_block_never_mentions_image_1(self):
        from lib.studio.artist.panels import _panel_blocking_context
        project = SimpleNamespace(character_info={'Black-SUV-Exterior': SUV}, character_images={},
                                  ref_dir=Path('/nonexistent'))
        p = panel(REAR_PAIR, camera_position='between-front-seats')
        with mock.patch('lib.studio.artist.panels.panel_sketch', side_effect=AssertionError('rendered')):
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
            self.assertEqual(_panel_blocking_context({}, p, project, '9:16'), ('', None, None))
        with mock.patch.dict(os.environ, {'AI_BLOCKING': '', 'AI_CAR_BLOCKING': 'off'}):  # legacy name still read
            self.assertEqual(_panel_blocking_context({}, p, project, '9:16'), ('', None, None))

    def test_qa_block_uses_judged_image_aspect(self):
        from lib.studio.qa.critic import _blocking_qa_block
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
        from lib.studio.qa.critic import analyze_panel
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
        from lib.studio.geometry.blocking.annotation import annotate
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
        from lib.studio.geometry.blocking.annotation import annotate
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
        from lib.studio.geometry.blocking.annotation import annotate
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
        from lib.studio.geometry.blocking.annotation import annotate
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
        self.assertEqual(header, f'CU {equivalent_focal_mm(b.camera)}mm eye-level cam@{b.shot}')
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
        self.assertGreater(car_people._face_cos(b.camera, ruslan, b.body, b.side), car_shots._FACE_SEEN)
        listening = {**quiet, 'dialogue': 'Alisa (f): "Красиво."'}  # her face is seen: the shot stands
        self.assertEqual(vg.panel_blocking(listening, {'location': 'Black-SUV'}, self.REFS.get).shot, 'mirror-back')

    def test_seated_twists_fail_every_pass(self):
        """Pass 1A, 2 and 3 all wrote Ruslan's torso turned toward the rear (CAR_SEATED); a head turn is fine."""
        from lib.studio.qa import panel_lint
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
        from lib.studio.qa import panel_lint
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
        return p, car_drivers.seat_driver(p, scene or {'location': 'Black-SUV'}, cast)

    def test_the_driving_character_takes_a_free_wheel(self):
        p, seated = self.seat([dict(a) for a in self.RIDERS])
        self.assertTrue(seated)
        driver = p['state']['actors'][-1]
        self.assertEqual((driver['visual_ref'], driver['vehicle_position'], driver['implied_driver']), ('Mihail', 'driver', True))
        self.assertTrue(car_drivers.seat_driver(p, {'location': 'Black-SUV'}, self.CAST))  # a re-run seats them afresh, once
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
        self.assertEqual(p['state']['actors'][-1]['name'], car_drivers.IMPLIED_DRIVER)
        self.assertNotIn('visual_ref', p['state']['actors'][-1])

    def test_no_driver_for_a_parked_car_or_a_taken_wheel(self):
        self.assertFalse(self.seat([dict(a) for a in self.RIDERS], scene={'location': 'Black-SUV',
                                                                          'scene_logline': 'They talk in the parked car.'})[1])
        self.assertFalse(self.seat([dict(a) for a in REAR_PAIR])[1])
        self.assertFalse(self.seat([])[1])

    def test_annotate_seats_and_references_a_drawn_driver(self):
        from lib.studio.geometry.blocking.annotation import annotate
        p = {**panel([dict(a) for a in self.RIDERS], vehicle_shot='windshield-front'), 'location_references': []}
        annotate([{'location': 'Black-SUV', 'panels': [p]}], self.CAST.get, cast=self.CAST)
        driver = next(a for a in p['state']['actors'] if a.get('implied_driver'))
        self.assertTrue(driver['in_frame'])
        self.assertIn('Mihail', p['references'])
        self.assertIn('- Mihail', car_prompt.blocking_block(vg.panel_blocking(p, {'location': 'Black-SUV'}, self.CAST.get)))
