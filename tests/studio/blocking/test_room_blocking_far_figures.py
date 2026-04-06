"""Room blocking far figures behavior."""
import unittest


class FarFigureTests(unittest.TestCase):
    """S6P1: five fighters 50 px tall in a WS sent five portrait cards; far, they are one text line each."""
    def blocking(self):
        from lib.studio.geometry.blocking.blocking import Camera
        from lib.studio.geometry.positions.positions import Pose
        from lib.studio.geometry.blocking.room_model import RoomBlocking
        poses = {'Hero': Pose(0.5, 0.1, 180, 'standing', None, 'placement'),
                 'Guard': Pose(0.5, 0.9, 0, 'standing', None, 'placement'),
                 'Guard-2': Pose(0.52, 0.9, 0, 'standing', None, 'placement')}
        return RoomBlocking('Arena', 'View-Primary', Camera((5.0, 0.0, 1.6), (5.0, 50.0, 1.3), 60.0, 34.0), poses,
                            (10, 50), 10.0, {}, None, (16, 9), 0.0)

    def test_a_far_person_is_a_text_line_not_a_reference(self):
        from lib.studio.geometry.blocking.annotation import far_figures
        actors = [{'name': n, 'visual_ref': r, 'in_frame': True} for n, r in
                  (('Hero', 'Hero'), ('Guard', 'Guard'), ('Guard-2', 'Guard'))]
        self.assertEqual({r: (n, round(m)) for r, (n, m) in far_figures(self.blocking(), actors, set()).items()},
                         {'Guard': ('Guard', 45)})
        self.assertEqual(far_figures(self.blocking(), actors, {'Guard'}), {})  # the focus keeps its card

    def test_the_render_lists_far_figures_with_their_look_and_distance(self):
        from lib.studio.geometry.blocking.annotation import far_block
        panel = {'far_refs': [{'name': 'Guard', 'ref': 'Guard', 'm': 44}]}
        self.assertEqual(far_block(panel, {'Guard': {'video_visual_desc': 'a stooped man in grey'}}.get).splitlines()[1],
                         '- Guard — a stooped man in grey — 44 m from the camera')
        self.assertEqual(far_block({}, {}.get), '')
