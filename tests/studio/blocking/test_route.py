"""Routes: people go from one street into the next, round a corner that both places and the frame agree on."""
import unittest

from lib.studio.continuity import ledger
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.screenwriter.episodes import _setting, canonical_places
from lib.studio.screenwriter.passes import environment_block
from tests.support import blocking_actor as actor, blocking_panel


def street(*zones):
    return {'room_m': [20, 40], 'room_height_m': 12, 'objects': [],
            'zones': [{'id': i, 'x': x, 'y': y} for i, x, y in zones]}


REFS = {f'{place}-{view}': {'type': 'Outdoor', **({'anchor_points': a} if view == 'View-Primary' else {})}
        for place, a in {'Elm-Street': street(('elm-mid', 0.5, 0.5), ('elm-corner', 0.5, 0.8), ('elm-start', 0.5, 0.1)),
                         'Oak-Street': street(('oak-start', 0.5, 0.15), ('oak-cafe', 0.5, 0.4))}.items()
        for view in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')}


def route(turn='right', **kw):
    return {'scene_id': 1, 'location': 'Elm-Street', 'environment': {
        'kind': 'route', 'places': ['Elm-Street', 'Oak-Street'],
        'turns': [{'from': 'Elm-Street', 'to': 'Oak-Street', 'turn': turn}]}, **kw}


def shot(place, anchor, action='', view='View-Primary', **kw):
    return blocking_panel(actor('Jack', f'standing at the [{anchor}]'), ref=f'{place}-{view}', motion_action=action, **kw)


def lines(scene, *panels):
    scene = {**scene, 'panels': [p | {'panel_index': i} for i, p in enumerate(panels, 1)]}
    annotate([scene], REFS.get, '16:9')
    return [[line for line in p.get('screen_directions') or [] if 'looks' not in line] for p in scene['panels']]


TURNS = 'Jack walks on and turns at the corner.'


class CornerMoveTests(unittest.TestCase):
    def test_the_turn_is_the_walkers_and_the_side_is_the_frames(self):
        """Seen from behind a right turn goes out right; seen from ahead, the same turn goes out left."""
        for turn, spot, view, side in (('right', 'elm-corner', 'View-Primary', 'right'), ('left', 'elm-corner', 'View-Primary', 'left'),
                                       ('right', 'elm-mid', 'View-Opposite', 'left'), ('left', 'elm-mid', 'View-Opposite', 'right')):
            with self.subTest(turn=turn, view=view):
                walk = shot('Elm-Street', spot, TURNS, view, scale='MS')
                [[leaves], _] = lines(route(turn), walk, shot('Oak-Street', 'oak-cafe'))
                self.assertEqual(walk['location_references'], [f'Elm-Street-{view}'])
                self.assertRegex(leaves, rf'^Jack goes out of frame .*\b{side};')

    def test_straight_on_stays_in_view(self):
        [[leaves], _] = lines(route('ahead'), shot('Elm-Street', 'elm-mid', TURNS), shot('Oak-Street', 'oak-cafe'))
        self.assertEqual(leaves, 'Jack goes on down the street, smaller and smaller, at the center of the frame.')

    def test_only_a_move_the_text_makes_leaves(self):
        first, _ = lines(route(), shot('Elm-Street', 'elm-corner', 'Jack pulls the lever.'), shot('Oak-Street', 'oak-cafe'))
        self.assertEqual(first, [])
        first, _ = lines(route(), shot('Elm-Street', 'elm-corner', 'Ann turns at the corner.'), shot('Oak-Street', 'oak-cafe'))
        self.assertEqual(first, [])

    def test_he_comes_into_the_next_street_from_its_near_end(self):
        panels = [shot('Elm-Street', 'elm-corner', TURNS)]
        for view, where in (('View-Primary', 'behind the camera'), ('View-Opposite', 'the center of the frame')):
            with self.subTest(view=view):
                _, [comes] = lines(route(), *panels, shot('Oak-Street', 'oak-cafe', 'Jack walks to the cafe.', view))
                self.assertIn(f'comes on from the corner, {where}', comes)
        unseen = blocking_panel(actor('Jack', 'standing at the [oak-cafe]', in_frame=False), actor('Ann', 'standing at the [oak-start]'),
                                ref='Oak-Street-View-Opposite', scale='CU', motion_action='Jack walks to the cafe.')
        self.assertEqual(lines(route(), *panels, unseen)[1], [])
        _, sits = lines(route(), *panels, shot('Oak-Street', 'oak-cafe', 'Jack sits down.'))
        self.assertEqual(sits, [])

    def test_the_way_back_leaves_by_the_near_end(self):
        [[leaves], _] = lines(route(), shot('Oak-Street', 'oak-cafe', TURNS, 'View-Opposite'), shot('Elm-Street', 'elm-mid'))
        self.assertIn('on down the street', leaves)

    def test_one_who_skips_a_panel_still_turned(self):
        """The robber turns, John gets up in the first street, the robber is seen again in the second."""
        john = blocking_panel(actor('John', 'standing at the [elm-start]'), ref='Elm-Street-View-Primary')
        first = lines(route(), shot('Elm-Street', 'elm-corner', TURNS), john, shot('Oak-Street', 'oak-cafe'))[0]
        self.assertEqual(len(first), 1)

    def test_no_route_no_corner(self):
        area = {**route(), 'environment': {**route()['environment'], 'kind': 'area'}}
        self.assertEqual(lines(area, shot('Elm-Street', 'elm-corner', TURNS), shot('Oak-Street', 'oak-cafe')), [[], []])


class PlanTests(unittest.TestCase):
    KINDS = {**REFS, 'Drugstore-View-From-Entrance': {'type': 'Room'}, 'Cab-Interior-To-Entrance': {'type': 'Vehicle'}}

    def issues(self, *envs):
        play = {'episodes': [{'episode_id': 1, 'scenes': [
            {'scene_local_id': i, 'location': e['places'][0], 'environment': e, 'transition_in': 'new_location'}
            for i, e in enumerate(envs, 1)]}]}
        return [i.message for i in ledger.screenplay_issues(play, self.KINDS) if 'turn' in i.message]

    def env(self, places=('Drugstore', 'Elm-Street', 'Oak-Street', 'Cab', 'Cab-Exterior'), turn='right', turns=None):
        return {'kind': 'route', 'places': list(places),
                'turns': [{'from': 'Elm-Street', 'to': 'Oak-Street', 'turn': turn}] if turns is None else turns}

    def test_rooms_and_cars_need_no_turn_and_each_street_does(self):
        self.assertEqual(self.issues(self.env()), [])
        [apart] = self.issues(self.env(turns=[]))
        self.assertIn('no turn leads to oak-street', apart)

    def test_a_turn_joins_streets_of_the_scene(self):
        for turn in ({'from': 'Drugstore', 'to': 'Oak-Street', 'turn': 'left'}, {'from': 'Elm-Street', 'to': 'Ash-Street', 'turn': 'left'}):
            with self.subTest(turn=turn):
                [stray] = self.issues(self.env(turns=[turn]))
                self.assertIn('no Outdoor place among', stray)

    def test_a_corner_keeps_its_side_in_every_scene(self):
        self.assertEqual(self.issues(self.env(), self.env()), [])
        [moved] = self.issues(self.env(), self.env(turn='left'))
        self.assertIn('turns left into Oak-Street, right in an earlier scene', moved)
        self.assertNotEqual(_setting(route('left')), _setting(route('right')))  # nor are the two one scene

    def test_turns_are_renamed_with_their_places(self):
        play = {'episodes': [{'scenes': [{'location': 'elm street', 'environment': {
            'kind': 'route', 'places': ['elm street', 'Oak-Street'],
            'turns': [{'from': 'elm street', 'to': 'Oak-Street', 'turn': 'left'}]}}]}]}
        env = canonical_places(play, {k: v for k, v in REFS.items() if k.startswith('Oak')})['episodes'][0]['scenes'][0]['environment']
        self.assertEqual([t['from'] for t in env['turns']], [env['places'][0]])
        self.assertEqual(env['places'][0], 'Elm-Street')

    def test_a_corner_walked_back_is_the_same_corner(self):
        def scene(a, b, turn):
            return {'location': a, 'environment': {'kind': 'route', 'places': [a, b], 'turns': [{'from': a, 'to': b, 'turn': turn}]}}
        play = {'episodes': [{'scenes': [scene('Elm-Street', 'Oak-Street', 'right'), scene('Oak-Street', 'Elm-Street', 'left')]}]}
        there, back = canonical_places(play, REFS)['episodes'][0]['scenes']
        self.assertEqual(back['environment']['turns'], there['environment']['turns'])
        self.assertEqual(there['environment']['turns'], [{'from': 'Elm-Street', 'to': 'Oak-Street', 'turn': 'right'}])

    def test_the_passes_get_the_corner(self):
        block = environment_block(route())
        self.assertIn('The far end of Elm-Street meets the near end of Oak-Street: right from Elm-Street', block)
        self.assertIn('people go from one street into the next', block)
