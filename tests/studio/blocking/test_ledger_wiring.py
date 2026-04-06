"""Ledger: screenplay wiring, placement enforcement and scene settings."""
import unittest
from unittest import mock
from lib.studio.continuity import ledger
from lib.studio.screenwriter import enforce, episodes, passes, scenes


CAR = 'Black-SUV-Interior-To-Entrance'


FLAT = 'Flat-View-From-Entrance'


FLAT_REFS = {FLAT: {'type': 'Room', 'anchor_points': {'room_m': [6, 8], 'objects': [
    {'id': 'leather-sofa', 'label': 'Leather Sofa', 'x': 0.733, 'y': 0.5625, 'width_x': 0.15, 'depth_y': 0.3,
     'facing_degrees_y': 270}], 'zones': [{'id': 'step-zone', 'x': 0.25, 'y': 0.375},
                                        {'id': 'wardrobe-front', 'x': 0.1, 'y': 0.9}]}}}


def actor(name, position='', seat=None, look=None, motion=''):
    return {'name': name, 'position': position, 'vehicle_position': seat, 'visual_ref': look,
            'motion_action': motion, 'in_frame': True}


def panel(idx, *actors, location=CAR, motion=''):
    return {'panel_index': idx, 'location_references': [location] if location else [],
            'motion_action': motion, 'state': {'actors': list(actors)}}


def placed(name, x, y, anchor=None, position=''):
    return {**actor(name, position), 'pos': {'x_m': x, 'y_m': y, 'anchor': anchor}}


def scene(sid, *panels, **extra):
    return {'scene_id': sid, 'location': CAR, 'panels': list(panels), **extra}


class ScreenwriterWiringTests(unittest.TestCase):
    SPEC = {'scene_local_id': 2, 'location': CAR}
    PREV = {'panel': panel(9, actor('Girl', seat='rear-center')), 'scene': scene(1)}

    def p1a(self, seat):
        return {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'actors': [actor('Girl', seat=seat)]}}]}

    def test_retry_is_kept_only_when_it_reduces_issues(self):
        fixed = self.p1a('rear-center')
        rerun = mock.Mock(return_value=fixed)
        self.assertIs(enforce._enforce_ledger(self.p1a('rear-right'), rerun, self.SPEC, self.PREV, set()), fixed)
        self.assertIn('rear-center', rerun.call_args[0][0])
        first = self.p1a('rear-right')
        self.assertIs(enforce._enforce_ledger(first, mock.Mock(return_value=self.p1a('rear-left')), self.SPEC, self.PREV, set()), first)

    def test_a_retry_short_of_panels_is_not_kept(self):
        """Sevens S6: an empty one-panel stub has no continuity issues; it would replace all 13 states."""
        first = self.p1a('rear-right')
        stub = {'panels': []}
        self.assertIs(enforce._enforce_ledger(first, mock.Mock(return_value=stub), self.SPEC, self.PREV, set()), first)

    def test_clean_answer_makes_no_retry(self):
        rerun = mock.Mock()
        enforce._enforce_ledger(self.p1a('rear-center'), rerun, self.SPEC, self.PREV, set())
        rerun.assert_not_called()

    def test_every_scene_gets_the_previous_scene_exit(self):
        seen = []

        def fake(**kw):
            seen.append(kw['prev_episode_exit'])
            sid = kw['scene_spec']['scene_local_id']
            return {'scene_id': sid, 'panels': [panel(1, actor('Girl', seat=f'rear-{"right" if sid == 1 else "left"}'))]}

        episode = ('{"scenes": [{"scene_local_id": 1, "panel_count": 9}, {"scene_local_id": 2, "panel_count": 9},'
                   ' {"scene_local_id": 3, "panel_count": 9, "transition_in": "new_location"}]}')
        with mock.patch.object(scenes, 'generate_scene_4pass', side_effect=fake):
            scenes.analyze_scenes_for_episode(1, episode, {}, {'format': {}}, None, [], prev_episode_exit={'visual_end': 'x'})
        self.assertEqual(seen[0], {'visual_end': 'x'})
        self.assertEqual(seen[1]['state']['actors'][0]['vehicle_position'], 'rear-right')
        self.assertIsNone(seen[2])

    def test_pass2_block_for_car_scenes_and_none_without_anchors(self):
        p1 = {'panels': [{'panel_index': 1, 'scale': 'MS'}]}
        p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [actor('Girl', seat='rear-right'), actor('Kid', seat='rear-left')]}}]}
        refs = {'Black-SUV-Exterior': {'visual_desc': 'black SUV'}}
        block = passes._pass2_blocking_block({'location': CAR}, p1, p1a, None, refs, {})
        self.assertIn('P1: vehicle_shot=front-center-back', block)
        self.assertIn('Kid — rear left seat (behind the driver): frame-right', block)
        self.assertEqual(passes._pass2_blocking_block({'location': 'Flat-View-From-Entrance'}, p1, p1a, None, refs, {}), '')

    def test_screenplay_retry_on_declared_contradiction(self):
        def play(seat):
            entry = [{'character': 'Girl', 'place': 'x', 'vehicle_position': seat, 'visual_ref': 'G'}]
            exit_ = [{'character': 'Girl', 'place': 'x', 'vehicle_position': 'rear-center', 'visual_ref': 'G'}]
            return {'episodes': [{'episode_id': 1, 'scenes': [
                {'scene_local_id': 1, 'panel_count': 9, 'transition_in': 'continuous', 'entry_state': exit_, 'exit_state': exit_},
                {'scene_local_id': 2, 'panel_count': 9, 'transition_in': 'continuous', 'entry_state': entry, 'exit_state': exit_}]}]}
        llm = mock.Mock()
        llm.make_json.side_effect = [play('rear-right'), play('rear-center')]
        out = episodes.analyze_episodes_master('story', {}, {'format': {'panel_count_options': [9]}}, llm)
        self.assertEqual(out['episodes'][0]['scenes'][1]['entry_state'][0]['vehicle_position'], 'rear-center')
        self.assertIn('CONTINUITY ERRORS', llm.make_json.call_args_list[1][0][0])
        self.assertIn(episodes.FIELD_LANGUAGE, llm.make_json.call_args_list[0][0][0])


class PositionEnforcerTests(unittest.TestCase):
    """WWIMF fresh run S1 → S2: Pass 1A kept The-Man at the step zone, Pass 1B sat him on the sofa 3 m away."""
    SPEC = {'scene_local_id': 2, 'location': 'Flat', 'entry_state': [{'character': 'Man', 'place': 'step-zone'}]}
    PREV = {'panel': panel(9, {**placed('Man', 1.5, 3.0, 'step-zone'), 'visual_ref': 'Man'}, location=FLAT),
            'scene': scene(1)}

    def issues(self, anchor, position='at [step-zone] on [carpet], 0.4 m from Evelin', look=None):
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '',
                           'state': {'actors': [actor('Man', position, look=look)]}}]}
        p1b = {'panels': [{'panel_index': 1, 'location_references': [FLAT],
                           'placements': [{'character': 'Man', 'anchor': anchor, 'relation': 'at',
                                           'posture': 'standing'}]}]}
        return [str(i) for i in enforce._position_issues(p1a, p1b, self.SPEC, FLAT_REFS, '9:16', self.PREV)]

    def test_placement_kept_on_the_pass1a_anchor(self):
        self.assertEqual(self.issues('step-zone'), [])

    def test_wardrobe_is_left_to_pass1a_but_not_a_wardrobe_anchor(self):
        self.assertEqual(self.issues('step-zone', look='Man-Coat'), [])
        self.assertIn('panel has wardrobe-front', ' | '.join(self.issues('wardrobe-front', 'at [wardrobe-front]')))

    def test_seat_at_the_pass1a_zone_is_on_it(self):
        """Doppelganger S1: Pass 1A 'at [head-of-table-zone]', Pass 1B on [executive-chair-head] 0.6 m off."""
        refs = {FLAT: {**FLAT_REFS[FLAT], 'anchor_points': {**FLAT_REFS[FLAT]['anchor_points'], 'zones': [
            *FLAT_REFS[FLAT]['anchor_points']['zones'], {'id': 'sofa-zone', 'x': 0.65, 'y': 0.55}]}}}
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '',
                           'state': {'actors': [actor('Man', 'at [sofa-zone]')]}}]}
        p1b = {'panels': [{'panel_index': 1, 'placements': [{'character': 'Man', 'anchor': 'leather-sofa',
                                                             'relation': 'on', 'posture': 'seated'}]}]}
        spec = {'scene_local_id': 2, 'location': 'Flat', 'entry_state': [{'character': 'Man', 'place': 'sofa-zone'}]}
        self.assertEqual([str(i) for i in enforce._position_issues(p1a, p1b, spec, refs, '9:16')], [])

    def unnamed(self, anchor):
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'must_show': ['Man'], 'actors': [
            actor('Man', 'at [step-zone]'), actor('Evelin', 'at [wardrobe-front], beyond Man')]}}]}
        p1b = {'panels': [{'panel_index': 1, 'location_references': [FLAT], 'placements': [
            {'character': 'Man', 'anchor': 'step-zone', 'relation': 'at', 'posture': 'standing'},
            {'character': 'Evelin', 'anchor': anchor, 'relation': 'at', 'posture': 'standing'}]}]}
        return [str(i) for i in enforce._position_issues(p1a, p1b, {'scene_local_id': 1, 'location': 'Flat'},
                                                         FLAT_REFS, '9:16') if 'matches no' in str(i)]

    def test_only_a_placement_naming_nothing_matches_no_anchor(self):
        self.assertEqual(self.unnamed('wardrobe-front'), [])  # off the camera's intent and 'beyond': unplaced
        self.assertIn("placement 'moon-crater' matches no ROOM ANCHOR id", ' | '.join(self.unnamed('moon-crater')))

    def test_a_loose_placement_the_spatial_check_also_reports_is_listed_once(self):
        p1a = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'actors': [
            actor('Man', 'at [step-zone]'), actor('Evelin', 'by the window')]}}]}
        p1b = {'panels': [{'panel_index': 1, 'location_references': [FLAT], 'placements': [
            {'character': 'Man', 'anchor': 'step-zone', 'relation': 'at', 'posture': 'standing'},
            {'character': 'Evelin', 'anchor': 'moon-crater', 'relation': 'at', 'posture': 'standing'}]}]}
        found = [str(i) for i in enforce._position_issues(p1a, p1b, {'scene_local_id': 1, 'location': 'Flat'},
                                                          FLAT_REFS, '9:16') if 'moon-crater' in str(i)]
        self.assertEqual(len(found), 1, found)

    def test_a_ring_of_people_placed_on_each_other_matches_no_anchor(self):
        """Sidewalk-Cafe S8P4: each in front of the other, neither on an anchor; one on [step-zone] grounds the ring."""
        def ring(anchor):
            p1a = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'actors': [
                actor('Man', 'at [step-zone]'), actor('Evelin', 'at [step-zone]')]}}]}
            p1b = {'panels': [{'panel_index': 1, 'location_references': [FLAT], 'placements': [
                {'character': 'Man', 'anchor': anchor, 'relation': 'in-front-of', 'target': '' if anchor else 'Evelin'},
                {'character': 'Evelin', 'anchor': '', 'relation': 'in-front-of', 'target': 'Man'}]}]}
            return [str(i) for i in enforce._position_issues(p1a, p1b, {'scene_local_id': 1, 'location': 'Flat'},
                                                             FLAT_REFS, '9:16') if 'matches no' in str(i)]
        self.assertEqual(len(ring('')), 2)
        self.assertEqual(ring('step-zone'), [])

    def test_placement_off_the_pass1a_anchor(self):
        issues = ' | '.join(self.issues('leather-sofa'))
        for wanted in ('is not where Pass 1A puts them', 'entry_state declares place step-zone, panel has leather-sofa',
                       'across a continuous cut'):
            self.assertIn(wanted, issues)


class SettingTests(unittest.TestCase):
    """A scene is one place: its panel beats ('P4 [narrative | WS | Dzhukich-Office]') stay there."""
    REFS = {'Pirrus-Odin-Exterior': {'type': 'Vehicle'}, 'Taxi-Interior-From-Entrance': {'type': 'vehicle'},
            'Dzhukich-Office-View-From-Entrance': {'type': 'Room'}, 'Main-Street-View-Primary': {'type': 'Outdoor'},
            'Bar-View-From-Entrance': {'type': 'Room'}, 'Kestrel-Launcher': {'type': 'Object'}}

    def issues(self, location, *tags, refs=REFS, disposition='', env=None, entry=()):
        beats = ' '.join(f'P{i} [narrative | WS | {t}]: ACTION: …' for i, t in enumerate(tags, 1))
        play = {'episodes': [{'episode_id': 2, 'scenes': [{'scene_local_id': 1, 'location': location,
                                                           'scene_instructions': beats, 'environment': env,
                                                           'initial_disposition': disposition,
                                                           'entry_state': list(entry)}]}]}
        return [i for i in ledger.screenplay_issues(play, refs) if i.panel_index == 'scene']

    def test_a_ship_in_orbit_then_the_office_is_two_scenes(self):
        # Lincor EP2: repair in orbit, landing, the admiral's office, one scene
        [issue] = self.issues('Pirrus-Odin', 'Pirrus-Odin', 'Pirrus-Odin-Exterior', 'Dzhukich-Office')
        self.assertIn('pirrus-odin, dzhukich-office', issue.message)

    def test_two_places_on_foot_are_two_scenes(self):
        self.assertEqual(len(self.issues('Bar', 'Bar', 'Main-Street-View-Primary')), 1)

    def test_a_car_intercuts_with_its_street(self):
        self.assertEqual(self.issues('Main-Street', 'Main-Street', 'Taxi-Interior-From-Entrance', 'Taxi'), [])

    def test_a_cabin_cuts_to_the_place_its_vehicle_moves_through_as_an_area(self):
        """Microplastic EP2: the riders in the bathyscaphe's cockpit, the vessel in the abyss outside."""
        refs = {**self.REFS, 'Pirrus-Odin-Bridge-View-From-Entrance': {'type': 'Room'},
                'Pirrus-Odin-Hold-View-From-Entrance': {'type': 'Room'}}
        beats = ('Pirrus-Odin-Bridge', 'Pirrus-Odin-Exterior', 'Main-Street-View-Primary')
        self.assertEqual(len(self.issues('Pirrus-Odin-Bridge', *beats, refs=refs)), 1)  # single: one place
        area = {'kind': 'area', 'places': ['Pirrus-Odin-Exterior', 'Main-Street']}
        self.assertEqual(self.issues('Pirrus-Odin-Bridge', *beats, refs=refs, env=area), [])
        [outside] = self.issues('Pirrus-Odin-Bridge', *beats, 'Bar', refs=refs, env=area)
        self.assertIn('outside the scene', outside.message)
        [two] = self.issues('Pirrus-Odin-Bridge', refs=refs, env={'kind': 'area', 'places': ['Pirrus-Odin-Hold']})
        self.assertIn('2 interiors', two.message)

    def test_a_complex_is_rooms_of_one_building(self):
        refs = {**self.REFS, 'Hall-View-From-Entrance': {'type': 'Room', 'complex': 'villa'},
                'Bath-View-From-Entrance': {'type': 'Room', 'complex': 'villa'},
                'Pirrus-Odin-Bridge-View-From-Entrance': {'type': 'Room'}}
        walk = {'kind': 'complex', 'places': ['Hall', 'Bath']}
        self.assertEqual(self.issues('Hall', 'Hall', 'Bath', refs=refs, env=walk), [])
        [other] = self.issues('Hall', refs=refs, env={'kind': 'complex', 'places': ['Bar']})
        self.assertIn('share no complex', other.message)
        ship = {'kind': 'complex', 'places': ['Pirrus-Odin-Exterior']}  # named under one vessel
        self.assertEqual(self.issues('Pirrus-Odin-Bridge', refs=refs, env=ship), [])

    def test_a_crosscut_is_two_places_or_more(self):
        for others in (['Dzhukich-Office'], ['Dzhukich-Office', 'Main-Street']):
            self.assertEqual(self.issues('Bar', refs=self.REFS, env={'kind': 'crosscut', 'places': others}), [])
        [one] = self.issues('Bar', env={'kind': 'crosscut', 'places': []})
        self.assertIn('two places or more', one.message)

    def test_objects_and_unknown_tags_are_no_places(self):
        self.assertEqual(self.issues('Bar', 'Bar', 'Kestrel-Launcher', 'dim amber key light', 'Bar-View-To-Entrance'), [])

    def test_riders_are_in_the_vehicle_not_the_place_it_passes(self):
        # Doppelganger EP2: the carriage enters a tunnel, the scene set in the tunnel; blocking sat them on the rails
        [issue] = self.issues('Main-Street', disposition='Dima and Kolya ride inside the suburban train carriage '
                                                         'streaking along right-railway-track.')
        self.assertIn("are 'inside the suburban train carriage", issue.message)

    def test_riders_seen_from_the_place_they_pass_stay_in_the_vehicle(self):
        """Doppelganger EP2 S2: a drunk shouts on the platform at 'Dima … behind the side window of the moving
        carriage'; the story is told from inside, so he is a window view of the carriage's scene."""
        for disposition in ('Drunk-Man stands at curb-zone; the tram carrying Dima pulls past.',
                            'Drunk-Man stands on platform-edge-zone. Dima is visible behind the side window of the moving '
                            'carriage on railway-track.'):
            self.assertEqual(len(self.issues('Main-Street', disposition=disposition)), 1, disposition)
        self.assertEqual(self.issues('Main-Street', disposition='Drunk-Man stands at curb-zone; a tram pulls past.'), [])
        self.assertEqual(self.issues('Bar', disposition='Max sits inside the taxi.'), [])  # outdoors only

    def test_a_later_beat_boarding_a_vehicle_leaves_the_scene_outdoors(self):
        # Sevens S4.1 P4: 'Janet is half inside the cab' at the curb, the scene's last beat; only its opening places it
        play = {'episodes': [{'episode_id': 4, 'scenes': [{
            'scene_local_id': 1, 'location': 'Main-Street', 'initial_disposition': 'Frelaine sits at the cafe table.',
            'scene_instructions': 'P1 [scene_open | WS | Main-Street]:\n  ACTION: They talk.\n'
                                  'P4 [scene_close | WS | Main-Street]:\n  STATE: Janet is half inside the cab.'}]}]}
        self.assertEqual([i for i in ledger.screenplay_issues(play, self.REFS) if i.panel_index == 'scene'], [])
        play['episodes'][0]['scenes'][0]['scene_instructions'] = 'P1 [scene_open | WS | Main-Street]: Max sits inside the taxi.'
        self.assertEqual(len([i for i in ledger.screenplay_issues(play, self.REFS) if i.panel_index == 'scene']), 1)

    def test_a_seated_entry_in_a_street_only_scene_is_a_rider_issue(self):
        # Sevens S1: 'Cab-Driver in cab at curb' seated as driver, the cab no place; the sketch drew no cab
        driver = {'character': 'Cab-Driver', 'place': 'zone-curb', 'vehicle_position': 'driver'}
        [issue] = self.issues('Main-Street', entry=[driver])
        self.assertIn('entry_state seats Cab-Driver (driver)', issue.message)
        self.assertEqual(self.issues('Main-Street', entry=[{**driver, 'vehicle_position': 'none'}]), [])
        self.assertEqual(len(self.issues('Main-Street', disposition='Cab-Driver sits in the cab at curb.')), 1)

    def test_without_refs_nothing_is_checked(self):
        self.assertEqual(self.issues('Bar', 'Bar', 'Main-Street', refs=None), [])


class SpotTests(unittest.TestCase):
    """Sevens S4.1: Janet at the cafe's f-janets-table in a Cab-only scene, seen through its window."""
    STREET = {'room_m': [20, 30], 'zones': [{'id': 'f-janets-table', 'x': 0.5, 'y': 0.5}]}
    REFS = {'Cab-Interior-From-Entrance': {'type': 'Vehicle'},
            'Side-Street-View-Primary': {'type': 'Outdoor', 'anchor_points': STREET}}

    def issues(self, env, entry=(), exit_=()):
        scene = {'scene_local_id': 1, 'location': 'Cab', 'environment': env, 'scene_instructions': '',
                 'entry_state': list(entry), 'exit_state': list(exit_)}
        return [i for i in ledger.screenplay_issues({'episodes': [{'episode_id': 4, 'scenes': [scene]}]}, self.REFS)
                if 'spot of' in i.message]

    def test_a_person_starting_at_another_places_spot(self):
        janet = {'character': 'Janet', 'place': 'f-janets-table'}
        [issue] = self.issues({'kind': 'single', 'places': ['Cab']}, [janet])
        self.assertEqual((issue.panel_index, issue.character), ('entry', 'Janet'))
        self.assertIn('an area of both places', issue.message)
        self.assertEqual(self.issues({'kind': 'area', 'places': ['Cab', 'Side-Street']}, [janet]), [])

    def test_getting_out_onto_the_street_ends_a_car_scene(self):
        out = {'character': 'Frelaine', 'place': 'f-janets-table'}
        self.assertEqual(self.issues({'kind': 'single', 'places': ['Cab']}, exit_=[out]), [])
