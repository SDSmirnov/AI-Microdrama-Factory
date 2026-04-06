"""Scene environment: a scene may cut between the places of one complex, one open area, or a two-place cross-cut."""
import unittest


from lib.animation.prompt_builder import build_spatial_map
from lib.studio.continuity import ledger
from lib.studio.qa import panel_lint
from lib.studio.geometry.blocking.street_cars import panel_view
from lib.studio.screenwriter.enforce import _carry_over, drop_elsewhere, fill_places
from lib.studio.screenwriter.passes import _merge_scene_passes, environment_block
from tests.animation.test_spatial_map import _StubCatalog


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
    def test_who_is_out_of_frame_in_the_other_place_is_no_actor_of_the_panel(self):
        anchors = {'Canyon': {'canyon-fire'}, 'Boulders': {'ledge'}}

        def roster(kind, **shown):
            p1a = {'panels': [panel(1, 'Canyon', ('Slim', 'at [canyon-fire]'), ('Ned', 'at [ledge]'), ('Lippy', 'behind Slim'))]}
            for a in p1a['panels'][0]['state']['actors']:
                a['in_frame'] = shown.get(a['name'], False)
            drop_elsewhere(p1a, scene(kind, ('Canyon', 'Boulders')), anchors)
            return [a['name'] for a in p1a['panels'][0]['state']['actors']]
        self.assertEqual(roster('crosscut'), ['Slim', 'Lippy'])
        self.assertEqual(roster('crosscut', Ned=True), ['Slim', 'Ned', 'Lippy'])  # in frame there: for the lint
        self.assertEqual(roster('complex'), ['Slim', 'Ned', 'Lippy'])

    def test_who_is_shown_only_in_the_other_place_is_there(self):
        p1a = {'panels': [panel(1, 'Canyon', ('Munny', 'behind Ned')), panel(2, 'Boulders', ('Munny', 'behind Ned'))]}
        p1a['panels'][0]['state']['actors'][0]['in_frame'] = False
        drop_elsewhere(p1a, scene('crosscut', ('Canyon', 'Boulders')), {})
        self.assertEqual([len(p['state']['actors']) for p in p1a['panels']], [0, 1])

    PLAN = ('ENTRY STATE: noon.\n\nP6 [action | WS | Box Canyon]:\nACTION: Davey crawls.\n'
            'DIALOGUE SEED: Slim (male, off-screen): “Go for them rocks behind you.”\n\n'
            'P7 [action | MS | Boulders]:\nACTION: Ned fires.\nDIALOGUE SEED: Munny: “Better get him before he gets clear.”\n\n'
            'P8 [action | MS | Box Canyon]:\nACTION: Dust.\nDIALOGUE SEED: — silence —')

    def test_a_panel_plays_its_own_block_of_the_plan(self):
        def issues(*seeds, plan=self.PLAN):
            p1 = {'panels': [{'panel_index': i, 'dialogue_seed': s} for i, s in enumerate(seeds, 1)]}
            return [(i.panel_index, i.message) for i in panel_lint.planned_issues(p1, {'scene_instructions': plan}, 1)]
        slim, munny = 'Slim: “Go for them rocks behind you.”', 'Munny: “Better get him before he gets clear.”'
        self.assertEqual(issues(slim, munny, ''), [])
        self.assertEqual(issues(slim, '', munny), [])  # pushed on to the next panel
        self.assertEqual(issues(slim, munny, 'VO: “Nothing here ends well tonight.”'), [])
        [(panel_index, message)] = issues(slim, "Munny: “I ain't much of a shot.”", '')
        self.assertEqual(panel_index, 2)
        self.assertIn('leaves out «Better get him before he gets clear.»', message)
        self.assertIn("«I ain't much of a shot.» is no line of it", message)
        self.assertEqual(issues('', ''), [])  # not a block per panel

    def test_a_line_without_its_speaker_gets_the_plans(self):
        def seed(text):
            p1 = {'panels': [{'panel_index': i, 'dialogue_seed': s} for i, s in enumerate(('', text, ''), 1)]}
            panel_lint.name_speakers(p1, {'scene_instructions': self.PLAN})
            return p1['panels'][1]['dialogue_seed']
        planned = 'Munny: “Better get him before he gets clear.”'
        for text in ('Better get him before he gets clear.', '“Better get him before he gets clear.”'):
            self.assertEqual(seed(text), planned)
        for text in ('', planned, 'Nothing here ends well tonight.', 'VO: “Better get him.”'):
            self.assertEqual(seed(text), text)

    def test_sweat_that_runs_is_no_walk(self):
        def moves(text):
            p1a = {'panels': [{'panel_index': 1, 'state': {'actors': [{'name': 'Ned', 'parallel_action': text}]}}]}
            return [i for i in panel_lint.state_issues(p1a, 1) if 'parallel_action moves' in i.message]
        self.assertEqual(moves('sweat runs into his eyes, he blinks rapidly'), [])
        self.assertEqual(len(moves('sweat runs into his eyes as he walks off')), 1)

    def test_an_unknown_place_is_the_one_its_block_names(self):
        spec = scene('crosscut', ('Box-Canyon', 'Boulders'), scene_instructions=self.PLAN)
        p1a = {'panels': [panel(i, 'Box-Canyon and Boulders') for i in (1, 2, 3)]}
        fill_places(p1a, spec)
        self.assertEqual([p['state']['place'] for p in p1a['panels']], ['Box-Canyon', 'Boulders', 'Box-Canyon'])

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


