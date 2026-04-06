"""Ledger: continuity changes, boundaries and declared state."""
import unittest
from lib.studio.continuity import ledger
from tests.support import ROOT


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

    def test_the_action_names_the_look_it_ends_in(self):
        """Sevens S6P10: the bullet turns him 'into Man-Wounded'; the next panel wears it."""
        def issues(*steps):
            return [str(i) for i in ledger.check([scene(1, *(panel(n, actor('Man', look=look, motion=motion), location=FLAT)
                                                             for n, (look, motion) in enumerate(steps, 1)))])]
        shot, wolf = 'takes the bullet into Man-Wounded, staggers', 'his back arches as he transforms into Man-Werewolf'
        self.assertEqual(issues(('Man-Suit', shot), ('Man-Wounded', 'gasps')), [])
        self.assertEqual(issues(('Man', wolf), ('Man-Werewolf', 'shrinks back into Man'), ('Man', 'pants')), [])
        self.assertIn('turns them into Man-Werewolf', issues(('Man', wolf), ('Man', 'howls'))[0])
        self.assertIn("'into Man-Wounded'", issues(('Man-Suit', 'gasps'), ('Man-Wounded', 'gasps'))[0])

    def test_someone_crashed_into_is_not_changed(self):
        man = actor('Man', look='Man-Suit', motion='braces')
        self.assertIsNone(ledger.end_look({'motion_action': 'Eve crashes into Man'}, man))
        self.assertIsNone(ledger.end_look({'motion_action': 'Eve crashes into Man-Suit'}, man))
        crowd = {'motion_action': 'Man runs into Man-Friday', 'state': {'actors': [man, actor('Man-Friday')]}}
        self.assertIsNone(ledger.end_look(crowd, man))
        self.assertEqual(ledger.end_look({'motion_action': 'Man turns into Man-Werewolf.'}, man), 'Man-Werewolf')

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
        styles = ROOT / 'lib' / 'prompting'
        for path in styles.glob('*/screenplay_episodes*.md'):
            for line in path.read_text(encoding='utf-8').splitlines():
                if 'episode_type: "pov"' in line:
                    self.assertNotIn('pov_character: ""', line, path)
