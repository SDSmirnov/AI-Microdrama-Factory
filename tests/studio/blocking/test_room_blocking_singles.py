"""Room blocking: single lines and screen direction."""
import math
import unittest
from lib.studio.geometry.blocking.blocking import project
from tests.support import CAFE_REFS as REFS, blocking_actor as actor, blocking_panel as panel
from lib.studio.geometry.blocking.camera_rig import _faces, _off_side
from lib.studio.geometry.blocking.annotation import annotate
from lib.studio.geometry.blocking.room_blocking import panel_blocking


class SingleLineTests(unittest.TestCase):
    """Amontillado: shot/reverse singles of Montresor and Fortunato, the partner off-frame, crossed the 180° line."""
    VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
             'View-Center-To-Far', 'View-Center-To-Entrance', 'View-By-Far-Wall', 'View-By-Entrance')
    PAIR = ('Montresor', 'Fortunato')

    def single(self, who, view, spots, views=VIEWS):
        room = {'room_m': [8, 8], 'room_height_m': 3, 'objects': [], 'zones': [
            {'id': 'entrance-threshold', 'x': 0.5, 'y': 0.04},
            *({'id': f'{n.lower()}-spot', 'x': x, 'y': y} for n, (x, y) in zip(self.PAIR, spots))]}
        refs = {f'Den-{v}': {'type': 'Room', **({'anchor_points': room} if v == 'View-From-Entrance' else {})}
                for v in views}
        other = ({*self.PAIR} - {who}).pop()
        p = panel(*(actor(n, '', in_frame=n == who, gaze_target=o, placement={
            'anchor': f'{n.lower()}-spot', 'relation': 'at', 'posture': 'standing'}) for n, o in zip(self.PAIR, self.PAIR[::-1])),
                  ref=f'Den-{view}', scale='CU', drama_requirements={'shot_scale': 'CU', 'focus_priority': {'primary_target': who}})
        b = panel_blocking(p, None, refs.get, '9:16')
        return b, _off_side(b.camera, who, other, b.poses, b.room_m)

    def looks_right(self, b, who):
        """The subject's eyeline points to frame-right."""
        x, y = b.poses[who].metres(b.room_m)
        rad = math.radians(b.poses[who].facing_deg)
        return project(b.camera, (x + math.sin(rad), y - math.cos(rad), 1.6))[0] > project(b.camera, (x, y, 1.6))[0]

    def test_a_single_from_across_the_line_turns_to_the_master_side(self):
        b, off = self.single('Montresor', 'View-To-Entrance', ((0.35, 0.6), (0.6, 0.4)))
        self.assertFalse(off)
        self.assertEqual(b.suffix, 'View-Center-To-Far')  # the depth station nearest the camera, 4 m in
        self.assertIn('crosses the line between Montresor and Fortunato', b.turned)
        self.assertTrue(_faces(b.camera, b.poses, ['Montresor'], b.room_m))

    def test_shot_and_reverse_singles_look_to_opposite_frame_sides(self):
        shots = [self.single(who, 'View-To-Entrance', ((0.35, 0.6), (0.6, 0.4))) for who in self.PAIR]
        self.assertEqual([off for _, off in shots], [False, False])
        self.assertNotEqual(*(self.looks_right(b, who) for (b, _), who in zip(shots, self.PAIR)))

    def test_the_face_wins_over_the_line(self):
        """Only the far-wall camera sees Montresor's face, across the line: the single keeps it."""
        for view in ('View-From-Entrance', 'View-To-Entrance'):
            b, off = self.single('Montresor', view, ((0.3, 0.3), (0.7, 0.7)), ('View-From-Entrance', 'View-To-Entrance'))
            self.assertEqual((b.suffix, off), ('View-To-Entrance', True), view)
            self.assertTrue(_faces(b.camera, b.poses, ['Montresor'], b.room_m))


class ScreenDirectionTests(unittest.TestCase):
    """Entries, exits and off-frame looks in screen terms, from the actor's spot in the next panel."""

    def scene(self, scale='CU'):
        first = panel(actor('Max', 'standing at the [long-sofa]', gaze_target='Ann'),
                      actor('Ann', 'standing at the [window-zone]', in_frame=False), scale=scale)
        second = panel(actor('Max', 'standing at the [window-zone]'), actor('Ann', 'standing at the [long-sofa]'))
        scene = {'scene_id': 1, 'panels': [{**first, 'panel_index': 1}, {**second, 'panel_index': 2}]}
        annotate([scene], REFS.get)
        return scene['panels']

    def test_a_time_cut_ahead_makes_no_exit(self):
        scene = {'scene_id': 1, 'panels': [{**p, 'panel_index': i} for i, p in enumerate(self.scene(), 1)]}
        scene['panels'][1]['state']['time_cut'] = True
        annotate([scene], REFS.get)
        self.assertEqual(scene['panels'][0]['screen_directions'], ['Max looks off-screen to the right.'])

    def test_a_next_panel_in_another_place_makes_no_exit(self):
        scene = {'scene_id': 1, 'panels': self.scene()}
        elsewhere = {**REFS, **{name.replace('Cafe', 'Bar'): info for name, info in REFS.items()}}
        scene['panels'][1]['location_references'] = ['Bar-View-From-Entrance']
        annotate([scene], elsewhere.get)
        self.assertTrue(scene['panels'][1]['location_references'][0].startswith('Bar-'))
        self.assertEqual(scene['panels'][0]['screen_directions'], ['Max looks off-screen to the right.'])

    def test_exit_entry_and_off_frame_look(self):
        from lib.animation.prompt_builder import _location_map
        first, second = self.scene()
        self.assertEqual(first['screen_directions'], [
            'Max walks out of frame off-screen right; the camera holds and does not follow.',
            'Max looks off-screen to the right.',
            'Ann enters from off-screen right and moves toward the center of the frame.'])
        self.assertNotIn('screen_directions', second)  # the last panel has no next spot
        self.assertIn('On screen: Max walks out of frame', _location_map(first))
