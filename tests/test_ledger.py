"""Story ledger: unexplained moves, seat swaps and wardrobe changes, and their enforcement in the screenwriter."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio import ledger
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


class AreaTests(unittest.TestCase):
    def test_strips_only_a_view_suffix(self):
        """A place named '…-Interior-Crypt' keeps its name: cut to 'Montresor-Catacombs', its panels read the
        gallery's anchors and placed nobody (Amontillado S6-S7)."""
        for ref, place in (('Montresor-Catacombs-Interior-Crypt-View-From-Entrance', 'Montresor-Catacombs-Interior-Crypt'),
                           ('Montresor-Catacombs-Interior-Crypt', 'Montresor-Catacombs-Interior-Crypt'),
                           ('Maybach-Interior-To-Entrance', 'Maybach'), ('Maybach-exterior', 'Maybach'),
                           ('Ocean-View-Hotel-View-Ortho-Primary', 'Ocean-View-Hotel')):
            self.assertEqual(ledger.area_of(ref), place)


class PanelTests(unittest.TestCase):
    def test_seat_change_needs_a_move(self):
        s = scene(1, panel(1, actor('Girl', seat='rear-right')), panel(2, actor('Girl', seat='rear-center')))
        self.assertEqual(len(ledger.check([s])), 1)
        s['panels'][1]['state']['actors'][0]['motion_action'] = 'slides to the middle seat'
        self.assertEqual(ledger.check([s]), [])

    def test_a_time_cut_owes_no_move(self):
        """Sevens.07 S6: the Gladiatorials' acts follow each other; the next act's fighters stand on the sand."""
        s = scene(1, panel(1, actor('Girl', seat='rear-right')), panel(2, actor('Girl', seat='rear-center')))
        s['panels'][1]['state']['time_cut'] = True
        self.assertEqual(ledger.check([s]), [])

    def test_frame_words_do_not_excuse_a_move(self):
        s = scene(1, panel(1, actor('Girl', seat='rear-right')),
                  panel(2, actor('Girl', seat='rear-center', motion='glances toward frame-left'), motion='range of emotions'))
        self.assertEqual(len(ledger.check([s])), 1)

    def test_room_anchor_change_and_cargo_count_as_places(self):
        s = scene(1, panel(1, actor('Jack', 'at [sofa-left]'), location='Flat-View-From-Entrance'),
                  panel(2, actor('Jack', 'at [kitchen-door]'), location='Flat-View-To-Entrance'))
        self.assertIn('[sofa-left] → [kitchen-door]', str(ledger.check([s])[0]))
        s = scene(1, panel(1, actor('Girl', seat='cargo')), panel(2, actor('Girl', seat='rear-center')))
        self.assertEqual(len(ledger.check([s])), 1)

    def test_unpinned_hair_is_a_wardrobe_change(self):
        s = scene(1, panel(1, actor('Eve', look='Eve-Corset'), location=FLAT),
                  panel(2, actor('Eve', look='Eve-Loose-Hair'), location=FLAT, motion='he pulls the Hairpins out'))
        self.assertEqual(ledger.check([s]), [])

    def test_wardrobe_only_when_both_refs_named(self):
        s = scene(1, panel(1, actor('Girl', seat='rear-right', look='Girl-Casual')),
                  panel(2, actor('Girl', seat='rear-right', look='Girl-Gown')))
        self.assertIn('wardrobe', str(ledger.check([s])[0]))
        s['panels'][1]['state']['actors'][0]['visual_ref'] = None
        self.assertEqual(ledger.check([s]), [])


class BoundaryTests(unittest.TestCase):
    """Mafia S4 → S5 and S1 → S2."""

    def test_room_move_across_a_continuous_cut(self):
        s1 = scene(1, panel(9, placed('Man', 1.5, 3.0), location=FLAT))
        s2 = scene(2, panel(1, placed('Man', 4.4, 4.5), location=FLAT))
        self.assertIn('moves 3.3 m across a continuous cut', str(ledger.check([s1, s2])[0]))
        self.assertEqual(ledger.check([s1, {**s2, 'transition_in': 'time_skip'}]), [])
        self.assertEqual(ledger.check([s1, scene(2, panel(1, placed('Man', 1.8, 3.3), location=FLAT))]), [])

    def test_seat_swap_across_a_continuous_cut(self):
        s4 = scene(4, panel(9, actor('Girl', 'in the middle of the back seat')))
        s5 = scene(5, panel(1, actor('Girl', 'in the rear passenger-side seat of the stopped SUV'), location='Forest-View-Primary'))
        self.assertIn('rear-center, this one starts in rear-right', str(ledger.check([s4, s5])[0]))
        self.assertEqual(ledger.check([s4, {**s5, 'transition_in': 'time_skip'}]), [])

    def test_getting_out_between_scenes_is_allowed(self):
        s4 = scene(4, panel(9, actor('Kidnapper', seat='rear-left')))
        s5 = scene(5, panel(1, actor('Kidnapper', 'outside the rear passenger door', seat='outside'), location='Forest-View-Primary'))
        self.assertEqual(ledger.check([s4, s5]), [])

    def test_seated_without_entering(self):
        s1 = scene(1, panel(9, actor('Girl', 'leaning out of the open rear door of the Black-SUV-Exterior'),
                            location='Street-View-Primary'))
        s2 = scene(2, panel(1, actor('Girl', seat='rear-right'), actor('Kidnapper', seat='rear-left')))
        issues = ledger.check([s1, s2], {'Black-SUV'})
        self.assertEqual([i.character for i in issues], ['Kidnapper'])
        outdoor = scene(2, panel(1, actor('Kidnapper', 'in the rear left seat of the Black-SUV', seat='rear-left'),
                                 location='Forest-View-Primary'))
        self.assertEqual([i.character for i in ledger.check([s1, outdoor], {'Black-SUV'})], ['Kidnapper'])
        empty_street = scene(1, panel(9, actor('Girl', 'on the sidewalk'), location='Street-View-Primary'))
        self.assertEqual(ledger.check([empty_street, s2], {'Black-SUV'}), [])


class DeclaredTests(unittest.TestCase):
    def test_generated_panels_against_entry_and_exit_state(self):
        spec = {'scene_local_id': 3, 'location': CAR,
                'entry_state': [{'character': 'Girl', 'vehicle_position': 'rear-right', 'visual_ref': 'Girl-Casual'}],
                'exit_state': [{'character': 'Girl', 'vehicle_position': 'rear-center', 'visual_ref': 'Girl-Casual'}]}
        ok = [panel(1, actor('Girl', seat='rear-right', look='Girl-Casual')),
              panel(2, actor('Girl', seat='rear-center', look='Girl-Casual'))]
        self.assertEqual(ledger.declared_issues(ok, spec), [])
        bad = [panel(1, actor('Girl', seat='rear-left', look='Girl-Gown')), panel(2, actor('Girl', seat='rear-right'))]
        self.assertEqual(len(ledger.declared_issues(bad, spec)), 3)

    def test_room_place_against_the_contract(self):
        spec = {'scene_local_id': 2, 'location': 'Flat', 'entry_state': [{'character': 'Man', 'place': 'step-zone'}]}
        sofa = [panel(1, placed('Man', 4.4, 4.5, 'leather-sofa', 'at [step-zone]'), location=FLAT)]
        self.assertIn('entry_state declares place step-zone, panel has leather-sofa',
                      str(ledger.declared_issues(sofa, spec)[0]))
        self.assertEqual(ledger.declared_issues([panel(1, actor('Man', 'at [step-zone] on [carpet]'), location=FLAT)],
                                                spec), [])
        free_text = {**spec, 'entry_state': [{'character': 'Man', 'place': 'by the window'}]}
        self.assertEqual(ledger.declared_issues(sofa, free_text), [])

    def test_screenplay_exit_to_entry(self):
        def sc(i, entry, exit_, transition='continuous'):
            return {'scene_local_id': i, 'transition_in': transition, 'entry_state': entry, 'exit_state': exit_}
        girl_mid = {'character': 'Girl', 'place': 'back seat', 'vehicle_position': 'rear-center'}
        girl_right = {'character': 'Girl', 'place': 'back seat', 'vehicle_position': 'rear-right'}
        kid = {'character': 'Kidnapper', 'place': 'back seat', 'vehicle_position': 'rear-left'}
        play = {'episodes': [{'episode_id': 1, 'scenes': [sc(1, [girl_right], [girl_mid])]},
                             {'episode_id': 2, 'scenes': [sc(1, [girl_right, kid], [girl_right])]}]}
        self.assertEqual(sorted(i.character for i in ledger.screenplay_issues(play)), ['Girl', 'Kidnapper'])
        play['episodes'][1]['scenes'][0]['transition_in'] = 'time_skip'
        self.assertEqual(ledger.screenplay_issues(play), [])
        jack = {'character': 'Jack', 'place': 'sofa-left', 'vehicle_position': 'none'}
        moved = {**jack, 'place': 'kitchen-door'}
        play = {'episodes': [{'episode_id': 1, 'scenes': [sc(1, [jack], [jack]), sc(2, [moved], [moved])]}]}
        self.assertIn('sofa-left → kitchen-door', str(ledger.screenplay_issues(play)[0]))

    def test_a_seat_at_the_declared_zone_is_that_place(self):
        """Doppelganger S1: entry_state named head-of-table-zone, Pass 1A sat him in executive-chair-head 0.6 m off."""
        spec = {'scene_local_id': 1, 'location': 'Flat', 'entry_state': [{'character': 'Man', 'place': 'sofa-zone'}]}
        refs = {FLAT: {**FLAT_REFS[FLAT], 'anchor_points': {**FLAT_REFS[FLAT]['anchor_points'], 'zones': [
            *FLAT_REFS[FLAT]['anchor_points']['zones'], {'id': 'sofa-zone', 'x': 0.65, 'y': 0.55}]}}}
        on_sofa = [panel(1, actor('Man', 'seated on [leather-sofa]'), location=FLAT)]
        self.assertEqual(len(ledger.declared_issues(on_sofa, spec)), 1)  # by id alone: a false alarm
        self.assertEqual(ledger.declared_issues(on_sofa, spec, refs.get), [])
        self.assertEqual(ledger.declared_issues([panel(1, placed('Man', 4.6, 4.3), location=FLAT)], spec, refs.get), [])
        at_step = [panel(1, actor('Man', 'at [step-zone]'), location=FLAT)]  # 3 m away: a real contradiction
        self.assertEqual(len(ledger.declared_issues(at_step, spec, refs.get)), 1)

    def test_zone_and_its_seat_between_panels_is_no_move(self):
        """Doppelganger S1P5: P4 on [padded-chair-right] (resolved), P5 'at [right-seating-zone]' (Pass 1A text)."""
        refs = {FLAT: {**FLAT_REFS[FLAT], 'anchor_points': {**FLAT_REFS[FLAT]['anchor_points'], 'zones': [
            *FLAT_REFS[FLAT]['anchor_points']['zones'], {'id': 'sofa-zone', 'x': 0.65, 'y': 0.55}]}}}
        spec = {'scene_local_id': 1, 'location': 'Flat'}
        panels = [panel(1, actor('Man', 'seated on [leather-sofa]'), location=FLAT),
                  panel(2, actor('Man', 'at [sofa-zone]'), location=FLAT)]
        self.assertEqual(len(ledger.panel_issues(panels, spec)), 1)  # by id alone: a false alarm
        self.assertEqual(ledger.panel_issues(panels, spec, refs.get), [])
        panels[1] = panel(2, actor('Man', 'at [step-zone]'), location=FLAT)
        self.assertEqual(len(ledger.panel_issues(panels, spec, refs.get)), 1)

    def test_anchors_of_two_places_are_not_compared(self):
        """Doppelganger S3.2: the office's exit entrance-zone vs the corridor's entry entrance-threshold."""
        def sc(i, location, place):
            item = {'character': 'Accountant', 'place': place}
            return {'scene_local_id': i, 'location': location, 'transition_in': 'continuous',
                    'entry_state': [item], 'exit_state': [item]}
        play = {'episodes': [{'episode_id': 3, 'scenes': [sc(1, 'Office', 'entrance-zone'),
                                                          sc(2, 'Corridor', 'entrance-threshold')]}]}
        self.assertEqual(ledger.screenplay_issues(play), [])
        play['episodes'][0]['scenes'][1]['location'] = 'Office'
        self.assertEqual(len(ledger.screenplay_issues(play)), 1)

    def test_pov_character_and_cut_off_continuity_rules(self):
        """WWIMF episode 1: pov with no pov_character; its rules ended at "Believes Evelin's offer ("."""
        ep = {'episode_id': 1, 'episode_type': 'pov', 'pov_character': '', 'scenes': [],
              'visual_continuity_rules': "ACTIVE LIGHTING: daylight\nINFORMATION STATE:\n  Man: Believes Evelin's offer ("}
        self.assertEqual(len(ledger.screenplay_issues({'episodes': [ep]})), 2)
        ep.update(pov_character='Evelin', visual_continuity_rules=ep['visual_continuity_rules'] + ')\nCHARACTER STATE LEDGER:\n')
        self.assertEqual(ledger.screenplay_issues({'episodes': [ep]}), [])

    def test_no_style_asks_for_an_empty_pov_character(self):
        """The check above rejects it: a paid retry on every first draft."""
        styles = Path(__file__).resolve().parents[1] / 'lib' / 'prompting'
        for path in styles.glob('*/screenplay_episodes*.md'):
            for line in path.read_text(encoding='utf-8').splitlines():
                if 'episode_type: "pov"' in line:
                    self.assertNotIn('pov_character: ""', line, path)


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

    def test_a_crosscut_is_two_places(self):
        self.assertEqual(self.issues('Bar', refs=self.REFS, env={'kind': 'crosscut', 'places': ['Dzhukich-Office']}), [])
        [three] = self.issues('Bar', env={'kind': 'crosscut', 'places': ['Dzhukich-Office', 'Main-Street']})
        self.assertIn('3 place(s)', three.message)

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


if __name__ == '__main__':
    unittest.main()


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
