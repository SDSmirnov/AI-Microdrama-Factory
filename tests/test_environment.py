"""Scene environment: a scene may cut between the places of one complex, one open area, or a two-place cross-cut."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation.prompt_builder import build_spatial_map
from lib.studio import ledger, panel_lint
from lib.studio.room_blocking import panel_view
from lib.studio.screenwriter.enforce import _carry_over, fill_places
from lib.studio.screenwriter.passes import _merge_scene_passes, environment_block
from tests.test_spatial_map import _StubCatalog


def scene(kind='complex', places=('Hall', 'Corridor'), **kw):
    return {'scene_local_id': 1, 'location': places[0], 'environment': {'kind': kind, 'places': list(places)}, **kw}


def panel(i, place, *actors, action=''):
    return {'panel_index': i, 'motion_action': action,
            'state': {'place': place, 'actors': [{'name': n, 'position': pos, 'motion_action': ''}
                                                 for n, pos in actors]}}


class PlacesTests(unittest.TestCase):
    def test_old_metadata_is_one_place(self):
        self.assertEqual(['Bar'], ledger.scene_places({'location': 'Bar'}))
        self.assertEqual('single', ledger.environment_kind({'environment': {'kind': 'bogus'}}))
        self.assertEqual(['Hall', 'Corridor', 'Bath'],
                         ledger.scene_places(scene(places=('Hall', 'Corridor', 'Bath', 'Hall'))))

    def test_a_panel_is_where_its_view_or_its_state_puts_it(self):
        s = scene()
        self.assertEqual('Corridor', ledger.panel_place(panel(1, 'Corridor'), s))
        self.assertEqual('Bath-View-To-Entrance',
                         ledger.panel_place({**panel(1, 'Corridor'), 'location_references': ['Bath-View-To-Entrance']}, s))
        self.assertEqual('Hall', ledger.panel_place({'panel_index': 1}, s))
        views = {'Corridor-View-From-Entrance': {'type': 'Room'}}
        self.assertEqual('Corridor-View-From-Entrance', panel_view(panel(1, 'Corridor'), s, views.get))

    def test_fill_places_spells_them_as_listed(self):
        p1a = {'panels': [panel(1, 'corridor-view-from-entrance'), panel(2, ''), panel(3, 'Attic')]}
        fill_places(p1a, scene())
        self.assertEqual(['Corridor', 'Hall', 'Attic'], [p['state']['place'] for p in p1a['panels']])
        single = {'panels': [panel(1, 'Anywhere')]}
        fill_places(single, {'location': 'Bar'})
        self.assertEqual('Bar', single['panels'][0]['state']['place'])


class ScopeTests(unittest.TestCase):
    def test_every_place_of_the_environment_keeps_its_refs(self):
        from lib.studio.screenwriter.cast import scoped
        from lib.studio.screenwriter.episodes import _scope_refs_to_scene
        refs = {f'{p}-View-From-Entrance': {'type': 'Room', 'visual_desc': p} for p in ('Hall', 'Bathroom', 'Garage')}
        s = scene(places=('Hall', 'Bathroom'), scene_instructions='P1 [narrative | WS | Hall]')
        text = ' '.join([s['location'], s['scene_instructions'], *ledger.scene_places(s)])
        self.assertEqual({'Hall-View-From-Entrance', 'Bathroom-View-From-Entrance'}, set(_scope_refs_to_scene(refs, text)))
        self.assertIn('Bathroom-View-From-Entrance', scoped(refs, s))


class LedgerTests(unittest.TestCase):
    def test_going_to_another_room_needs_a_move(self):
        s = scene()
        still = [panel(1, 'Hall', ('Anika', 'at [bar]')), panel(2, 'Corridor', ('Anika', 'at [door]'))]
        [issue] = ledger.panel_issues(still, s)
        self.assertIn('goes from Hall to Corridor', issue.message)
        walks = [still[0], {**still[1], 'motion_action': 'Anika walks into the corridor'}]
        self.assertEqual([], ledger.panel_issues(walks, s))

    def test_a_person_is_compared_with_their_last_panel_in_a_crosscut(self):
        s = scene('crosscut', ('Office', 'Street'))
        panels = [panel(1, 'Office', ('Max', 'at [office-desk]')), panel(2, 'Street', ('Eva', 'at [news-kiosk]')),
                  panel(3, 'Office', ('Max', 'at [office-window]'))]
        [issue] = ledger.panel_issues(panels, s)
        self.assertEqual(('Max', 3), (issue.character, issue.panel_index))
        self.assertIn('[office-desk] → [office-window]', issue.message)

    def test_a_single_scene_compares_consecutive_panels_only(self):
        panels = [panel(1, 'Bar', ('Max', 'at [bar-desk]')), panel(2, 'Bar'), panel(3, 'Bar', ('Max', 'at [bar-window]'))]
        self.assertEqual([], ledger.panel_issues(panels, {'location': 'Bar'}))


class LintTests(unittest.TestCase):
    def test_nobody_changes_place_in_an_area(self):
        s = scene('area', ('Cockpit', 'Vent-Field'))
        p1a = {'panels': [panel(1, 'Cockpit', ('Lin', '')), panel(2, 'Vent-Field', ('Lin', '')),
                          panel(3, 'Attic')]}
        issues = [str(i) for i in panel_lint.place_issues(p1a, s, 1)]
        self.assertEqual(2, len(issues))
        self.assertIn("place 'Attic' is none of the scene's places", issues[0])
        self.assertIn('Lin: is in Cockpit, Vent-Field', issues[1])
        walk = {'panels': p1a['panels'][:2]}
        self.assertEqual([], panel_lint.place_issues(walk, scene('complex', ('Cockpit', 'Vent-Field')), 1))
        self.assertEqual([], panel_lint.place_issues(p1a, {'location': 'Cockpit'}, 1))  # single


class CarryOverTests(unittest.TestCase):
    def test_a_placement_is_carried_only_into_the_place_the_last_scene_ended_in(self):
        prev = {'panel': {'location_references': ['Hall-View-From-Entrance'], 'state': {'actors': [
            {'name': 'Eva', 'placement': {'anchor': 'bar', 'relation': 'at'}}]}}, 'scene': {'location': 'Hall'}}
        p1b = {'panels': [{'panel_index': i, 'placements': [{'character': 'Eva', 'anchor': 'door', 'relation': 'at'}]}
                          for i in (1, 2)]}
        issues = [ledger.Issue(1, 1, 'Eva', 'moves 1.0 m across a continuous cut')]
        carried = _carry_over(p1b, issues, prev, {}, {1: 'Hall', 2: 'Corridor'})
        self.assertEqual(['bar', 'door'], [p['placements'][0]['anchor'] for p in carried['panels']])


class PromptTests(unittest.TestCase):
    def test_passes_get_the_places_and_the_metadata_keeps_them(self):
        s = scene(scene_instructions='')
        block = environment_block(s, lighting=True)
        self.assertIn('SCENE ENVIRONMENT (complex): Hall, Corridor', block)
        self.assertIn('lighting_master: one sentence per place', block)
        self.assertEqual('', environment_block({'location': 'Bar'}))
        merged = _merge_scene_passes(s, {'panels': []}, None, {'panels': []}, {'panels': []})
        self.assertEqual(s['environment'], merged['environment'])

    def test_landmarks_are_the_panels_own_place(self):
        catalog = _StubCatalog({
            'hall-view-from-entrance': {'anchor_points': {'objects': [{'id': 'bar-counter'}]}},
            'corridor-view-from-entrance': {'anchor_points': {'objects': [{'id': 'bathroom-door'}]}}})
        panels = [{'panel_index': i, 'location_references': [f'{p}-View-From-Entrance'], 'state': {}}
                  for i, p in ((1, 'Hall'), (2, 'Hall'), (3, 'Corridor'))]
        s = {'scene_id': 1, 'panels': panels}
        self.assertIn('[bathroom-door]', build_spatial_map(s, catalog, panels[2]))
        self.assertNotIn('[bar-counter]', build_spatial_map(s, catalog, panels[2]))
        self.assertIn('[bar-counter]', build_spatial_map(s, catalog))  # no panel: the dominant place


if __name__ == '__main__':
    unittest.main()
