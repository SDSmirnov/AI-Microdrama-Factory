"""Style aspects behavior."""
import unittest
from lib.studio.qa.qa_gate import apply_score_gate
from lib.studio.geometry.blocking.prompt_block import blocking_block
from lib.studio.geometry.blocking.room_blocking import panel_blocking


# The run's loft living room, cut down: the mirror on the left wall, the door in the entrance wall.
LOFT = {'room_m': [7, 9], 'room_height_m': 3, 'objects': [
    {'id': 'exit-doorway', 'label': 'Exit Doorway', 'x': 0.5, 'y': 0.0, 'width_x': 0.157, 'depth_y': 0.05,
     'height_m': 2.1, 'facing_degrees_y': 180},
    {'id': 'full-length-mirror', 'label': 'Full-Length Mirror', 'x': 0.01, 'y': 0.444, 'width_x': 0.02,
     'depth_y': 0.111, 'height_m': 1.9, 'facing_degrees_y': 90},
    {'id': 'floor-carpet', 'label': 'Floor Carpet', 'x': 0.536, 'y': 0.5, 'width_x': 0.5, 'depth_y': 0.556,
     'height_m': 0.01}],
    'zones': [{'id': 'carpet-center', 'x': 0.536, 'y': 0.5}, {'id': 'mirror-front', 'x': 0.107, 'y': 0.444},
              {'id': 'doorway-threshold', 'x': 0.5, 'y': 0.03}, {'id': 'window-side', 'x': 0.55, 'y': 0.3}]}


VIEWS = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall')


REFS = {f'Loft-{v}': {'type': 'Room', **({'anchor_points': LOFT} if v == 'View-From-Entrance' else {})}
        for v in VIEWS}


def actor(name, anchor, gaze='', in_frame=True, relation='at', distance=0, position='', pose=''):
    return {'name': name, 'visual_ref': name, 'in_frame': in_frame, 'gaze_target': gaze, 'vehicle_position': 'none',
            'position': position or f'at [{anchor}]', 'pose': pose,
            'placement': {'anchor': anchor, 'relation': relation, 'target': '', 'distance_m': distance,
                          'posture': 'standing'}}


def panel(*actors, view='View-From-Entrance', scale='MS', focus=None, props=()):
    return {'panel_index': 1, 'scale': scale, 'location_references': [f'Loft-{view}'],
            'drama_requirements': {'focus_priority': focus or {}},
            'state': {'actors': list(actors), 'props': list(props)}}


class AspectConfigTests(unittest.TestCase):
    """The new rules are injectable per style, for 9:16 and 16:9 alike."""

    def test_each_style_words_the_frame_scale_rule_for_its_aspect(self):
        from lib.core.prompts import load_prompts
        for style, words in (('vertical_9_16_microdrama', '9:16 vertical'), ('action_movie_9_16', '9:16 vertical'),
                             ('action_movie_16_9_wide', '16:9 widescreen')):
            prompts, config = load_prompts(style)
            self.assertIn(words, prompts['qa_frame_scale'])
            self.assertEqual(config['qa']['drama_floor'], 5)
            self.assertIn('landscape', config['blocking']['scale_frame_m'])

    def test_the_drama_floor_comes_from_config(self):
        from lib.studio.qa.qa_gate import drama_floor
        verdict = {'fidelity': 9, 'character_consistency': 9, 'dramatic_intensity': 6, 'artifacts': []}
        self.assertFalse(apply_score_gate(dict(verdict), 8, drama_floor({}))['needs_refinement'])
        self.assertTrue(apply_score_gate(dict(verdict), 8, drama_floor({'qa': {'drama_floor': 7}}))['needs_refinement'])

    def test_a_close_up_ends_at_the_same_body_line_in_both_orientations(self):
        """One short-side table cut a 16:9 CU at the chin."""
        p = panel(actor('Evelin', 'carpet-center'), scale='CU', focus={'primary_target': 'Evelin'})
        tall, wide = (blocking_block(panel_blocking(p, None, REFS.get, a)) for a in ('9:16', '16:9'))
        self.assertIn("crosses Evelin at the collarbones; this 9:16 frame's width", tall)
        self.assertIn("crosses Evelin at the collarbones; this 16:9 frame's height", wide)

    def test_a_style_overrides_the_scale_table(self):
        from lib.core import style_limits
        from lib.studio.geometry.blocking import blocking
        saved = {k: dict(v) for k, v in style_limits.SCALE_FRAME.items()}
        self.addCleanup(lambda: [style_limits.SCALE_FRAME[k].update(v) for k, v in saved.items()])
        style_limits.configure({'blocking': {'scale_frame_m': {'landscape': {'CU': 0.45}, 'sideways': {'CU': 9}}}})
        self.assertEqual(blocking.scale_frame_m('CU', (16, 9)), 0.45)
        self.assertEqual(blocking.scale_frame_m('CU', (9, 16)), 0.32)
