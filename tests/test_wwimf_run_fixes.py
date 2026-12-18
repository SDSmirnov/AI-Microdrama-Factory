"""Defects from the WWIMF.S01E01 run: a gaze at one's own reflection faced the room, a back turned to someone
faced them, a bride gone to the hallway stood in the doorway, the disposition named whoever stood in line, a CU at
the doorway put the lens 0.1 m from the face, a far over-the-shoulder CU drew the subject full height, two people in
one third rendered swapped, an OTS CU's frame contradicted its 'collarbones' line, a gripped cane lay on the floor;
the QA gate followed the judge's mood, BLOCKING defects went to edits that cannot move people, and a cane named six
times got no ref."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.studio.archivist import needs_ref
from lib.studio.blocking import Camera, placement, project
from lib.studio.editor import _regen_reason
from lib.studio.positions import resolve
from lib.studio.qa_gate import apply_score_gate
from lib.studio.ledger import Issue
from lib.studio.screenwriter.enforce import _carry_over
from lib.studio.room_blocking import blocking_block, order_line, panel_blocking, resting_props, world_disposition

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


def facing(pose):
    rad = math.radians(pose.facing_deg)
    return math.sin(rad), -math.cos(rad)


class GazeTests(unittest.TestCase):
    def test_a_gaze_at_oneself_looks_into_the_mirror(self):
        """S2P7-P9: Pass 1A wrote gaze_target 'Evelin' for Evelin; she turned to the Groom, the sketch drew her
        back, and the judge failed S2P8 for a profile 'flipped relative to the mirror'."""
        p = panel(actor('Evelin', 'mirror-front', gaze='Evelin'), actor('Groom', 'carpet-center', gaze='Evelin'))
        poses = resolve(p, LOFT)
        self.assertLess(facing(poses['Evelin'])[0], -0.9)  # toward the left wall, 0.43 m off
        self.assertEqual(poses['Evelin'].looks_at, '')
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('Evelin standing at [mirror-front], facing [full-length-mirror]', world_disposition(b, p['state']['actors']))

    def test_a_back_turned_in_the_pose_beats_a_gaze_at_that_person(self):
        """S2P5: 'standing frozen with back turned to Evelin' and gaze_target 'Evelin' faced her."""
        p = panel(actor('Groom', 'doorway-threshold', gaze='Evelin', pose='standing frozen with back turned to Evelin'),
                  actor('Evelin', 'carpet-center', gaze='Groom'))
        poses = resolve(p, LOFT)
        to_evelin = (poses['Evelin'].x - poses['Groom'].x) * 7, (poses['Evelin'].y - poses['Groom'].y) * 9
        self.assertLess(sum(a * b for a, b in zip(facing(poses['Groom']), to_evelin)), 0)
        self.assertEqual(poses['Groom'].looks_at, '')

    def test_someone_who_left_the_room_is_not_placed_in_it(self):
        gone = actor('Bride', 'exit-doorway', in_frame=False, relation='behind', distance=3.0,
                     position='in the outer hallway beyond [exit-doorway], outside Loft')
        self.assertNotIn('Bride', resolve(panel(gone, actor('Evelin', 'carpet-center')), LOFT))
        self.assertIn('Bride', resolve(panel({**gone, 'in_frame': True}, actor('Evelin', 'carpet-center')), LOFT))

    def test_someone_departed_is_not_placed_even_in_frame(self):
        """Sevens S1P8: 'cab departed, not in scene' kept its anchor and in_frame, and was drawn at the curb table."""
        for position in ('cab departed, not in scene', 'gone', 'has left the room'):
            gone = actor('Bride', 'exit-doorway', position=position)
            self.assertNotIn('Bride', resolve(panel(gone, actor('Evelin', 'carpet-center')), LOFT), position)
        for position in ('at [exit-doorway], not in the scene light', 'at [exit-doorway], left hand on the frame'):
            stays = actor('Bride', 'exit-doorway', position=position)
            self.assertIn('Bride', resolve(panel(stays, actor('Evelin', 'carpet-center')), LOFT), position)

    def test_the_disposition_names_whom_they_look_at_not_who_stands_in_line(self):
        """S2P5: 'Evelin … facing Bride' while her gaze was the Groom."""
        p = panel(actor('Evelin', 'carpet-center', gaze='Groom'), actor('Groom', 'doorway-threshold'),
                  actor('Bride', 'window-side'))
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('Evelin standing at [carpet-center], facing Groom', world_disposition(b, p['state']['actors']))


    def test_sprawled_on_a_sofa_with_crossed_legs_sits(self):
        """S2P2: 'sprawled indolently on [leather-sofa] with one leg crossed' laid the Groom inside the sofa."""
        sofa = {**LOFT, 'objects': [*LOFT['objects'], {'id': 'leather-sofa', 'label': 'Leather Sofa', 'x': 0.929,
                                                       'y': 0.5, 'width_x': 0.143, 'depth_y': 0.289, 'height_m': 0.8,
                                                       'facing_degrees_y': 270}]}
        groom = actor('Groom', 'leather-sofa', relation='on',
                      pose='sprawled indolently on [leather-sofa] with one leg crossed over the other')
        groom['placement']['posture'] = 'seated'
        self.assertEqual(resolve(panel(groom), sofa)['Groom'].posture, 'seated')
        groom['pose'] = 'sprawled flat on the floor'
        self.assertEqual(resolve(panel(groom), sofa)['Groom'].posture, 'lying')


class ContinuityTests(unittest.TestCase):
    def test_a_move_across_a_continuous_cut_keeps_the_previous_placement_while_it_lasts(self):
        """S2P1: the Groom and Evelin slid 1.1 m toward the Bride through two Pass 1B answers."""
        prev = {'state': {'actors': [{'name': 'Evelin', 'placement': {
            'anchor': 'carpet-center', 'relation': 'in-front-of', 'target': '', 'distance_m': 1.1,
            'posture': 'standing'}}]}}
        at_centre = {'character': 'Evelin', 'anchor': 'carpet-center', 'relation': 'at', 'target': '',
                     'distance_m': 0, 'posture': 'standing'}
        p1b = {'panels': [{'panel_index': i, 'placements': [dict(at_centre, **extra)]}
                          for i, extra in ((1, {}), (2, {}), (3, {'anchor': 'mirror-front'}), (4, {}))]}
        carried = _carry_over(p1b, [Issue(2, 1, 'Evelin', 'moves 1.1 m across a continuous cut')], {'panel': prev}, {})
        spots = [(p['placements'][0]['anchor'], p['placements'][0]['relation']) for p in carried['panels']]
        self.assertEqual(spots, [('carpet-center', 'in-front-of')] * 2 + [('mirror-front', 'at'), ('carpet-center', 'at')])
        self.assertEqual(p1b['panels'][0]['placements'][0]['relation'], 'at')  # the original is untouched
        self.assertIsNone(_carry_over(p1b, [Issue(2, 1, 'Evelin', 'placement off')], {'panel': prev}, {}))


class CameraTests(unittest.TestCase):
    def test_a_close_up_in_the_doorway_keeps_its_distance_behind_the_wall(self):
        """S2P5 turned to View-From-Entrance and clamped the lens 0.1 m from the Groom's face."""
        p = panel(actor('Groom', 'doorway-threshold', gaze='[exit-doorway]'),
                  actor('Evelin', 'carpet-center', in_frame=False), scale='CU', focus={'primary_target': 'Groom'})
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(b.suffix, 'View-From-Entrance')
        self.assertGreater(math.dist(b.camera.position, b.camera.target), 0.5)
        self.assertGreater(b.cut_back, 0)

    def test_a_far_shallow_over_the_shoulder_close_up_keeps_the_close_up(self):
        """S2P5 as written: a CU over Evelin's shoulder 4 m off drew the Groom full height with the scale's 35 mm."""
        p = panel(actor('Groom', 'doorway-threshold', gaze='Evelin'), actor('Evelin', 'carpet-center', gaze='Groom'),
                  view='View-To-Entrance', scale='CU',
                  focus={'primary_target': 'Groom', 'secondary_target': 'Evelin', 'focus_depth': 'Shallow'})
        b = panel_blocking(p, None, REFS.get)
        self.assertEqual(b.ots, 'Evelin')
        c = b.camera
        self.assertLess(2 * math.dist(c.position, c.target) * math.tan(math.radians(c.hfov) / 2), 0.7)

    def test_a_close_shot_names_where_its_frame_ends_on_the_body(self):
        """S1P9: a 9:16 OTS CU frame runs to the upper chest; its line said 'nothing below the collarbones' and the
        judge demanded crops the frame cannot give."""
        ots = panel(actor('Evelin', 'carpet-center', gaze='Groom'),
                    actor('Groom', 'carpet-center', relation='in-front-of', distance=0.6, gaze='Evelin'),
                    scale='CU', focus={'primary_target': 'Evelin'})
        b = panel_blocking(ots, None, REFS.get)
        self.assertTrue(b.ots)
        self.assertIn('Bottom edge: the frame crosses Evelin at the upper chest; this 9:16 frame', blocking_block(b))
        self.assertNotIn('nothing below the collarbones', blocking_block(b))
        alone = panel(actor('Evelin', 'carpet-center'), scale='CU', focus={'primary_target': 'Evelin'})
        self.assertIn('crosses Evelin at the collarbones', blocking_block(panel_blocking(alone, None, REFS.get)))

    def test_a_tight_camera_stepped_back_past_someone_keeps_its_scale(self):
        """S1P7: an ECU camera stepped back past the Groom to 0.9 m kept the ECU lens and framed a CU."""
        p = panel(actor('Evelin', 'carpet-center', gaze='Groom'),
                  actor('Groom', 'carpet-center', relation='in-front-of', distance=0.35, gaze='Evelin', in_frame=False),
                  view='View-From-Right-Wall', scale='ECU', focus={'primary_target': 'Evelin'})
        b = panel_blocking(p, None, REFS.get)
        self.assertIn('crosses Evelin at the chin', blocking_block(b))


class FrameTextTests(unittest.TestCase):
    def test_people_in_one_third_get_their_left_to_right_order(self):
        """S1P8: Groom and Evelin both read 'frame-right'; the render swapped them."""
        p = panel(actor('Evelin', 'carpet-center', gaze='Groom'),
                  actor('Groom', 'carpet-center', relation='left-of', distance=0.5, gaze='Evelin'),
                  actor('Bride', 'window-side', gaze='Evelin'), view='View-To-Entrance')
        b = panel_blocking(p, None, REFS.get)
        xs = sorted((project(b.camera, (*pose.metres(b.room_m), pose.head_z))[0], n) for n, pose in b.poses.items())
        self.assertEqual(order_line(b), f"Left to right in frame: {', '.join(n for _, n in xs)}.")
        self.assertIn(order_line(b), blocking_block(b))

    def test_one_printed_distance_gets_one_depth_word(self):
        cam = Camera((0.0, 0.0, 1.6), (0.0, 1.0, 1.6), 40.0, 60.0)
        words = {placement(cam, (0.0, y, 1.6), (0.0, y, 1.2), (1.5, 4.0))[0] for y in (3.96, 4.04)}
        self.assertEqual(words, {'frame-center, mid-ground, 4.0 m from the lens'})

    def test_a_prop_gripped_by_someone_is_not_lying_on_the_floor(self):
        """S2P5: the cane 'planted on [floor-carpet] at [carpet-center]', 'gripped tightly by Evelin', was drawn
        lying there."""
        state = {'actors': [actor('Evelin', 'carpet-center')], 'props': [
            {'name': 'black-cane', 'position': 'planted on [floor-carpet] at [carpet-center]',
             'prop_change': 'unchanged — gripped tightly by Evelin'},
            {'name': 'photos', 'position': 'scattered across [floor-carpet] at [carpet-center]', 'prop_change': ''}]}
        self.assertEqual(resting_props(state, LOFT), (('photos', 'carpet-center'),))


class QaGateTests(unittest.TestCase):
    def test_the_scores_decide_not_the_judge(self):
        """Twelve panels passed at fidelity 7 under threshold 8; S2P4 failed on drama alone with no defect."""
        def verdict(**kw):
            return apply_score_gate({'fidelity': 8, 'character_consistency': 8, 'dramatic_intensity': 7,
                                     'artifacts': [], 'needs_refinement': False, **kw}, 8)['needs_refinement']
        self.assertTrue(verdict(fidelity=7))
        self.assertFalse(verdict(dramatic_intensity=5, needs_refinement=True))
        self.assertTrue(verdict(dramatic_intensity=4))
        self.assertTrue(verdict(needs_refinement=True, artifacts=['Frontal trap — Groom faces camera']))
        self.assertTrue(apply_score_gate({'api_error': True, 'needs_refinement': True, 'fidelity': 0}, 8)
                        ['needs_refinement'])

    def test_a_blocking_defect_is_re_rendered_not_edited(self):
        self.assertIn('BLOCKING', _regen_reason(7, 'Groom should stand to the left of Evelin',
                                                ['BLOCKING: Groom is positioned to the right of Evelin']))
        self.assertIn('fidelity', _regen_reason(2, '', []))
        self.assertEqual(_regen_reason(7, 'Tighten the jaw', ['Groom missing waistcoat']), '')


class CastingTests(unittest.TestCase):
    def test_an_object_named_often_gets_a_ref(self):
        """The cane: six mentions, two facts, in every panel of Evelin's; no ref was cast."""
        cane = {'type': 'Object', 'refs': [{}, {}], 'chapters': ['c1'], 'aliases': ['трость', 'трости']}
        self.assertTrue(needs_ref(cane, {'c1': 'трость ' * 3 + 'трости ' * 3}))
        self.assertFalse(needs_ref(cane, {'c1': 'трость'}))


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
        from lib.studio.qa_gate import drama_floor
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
        from lib.studio import blocking
        saved = {k: dict(v) for k, v in blocking._SCALE_FRAME.items()}
        self.addCleanup(lambda: [blocking._SCALE_FRAME[k].update(v) for k, v in saved.items()])
        blocking.configure({'blocking': {'scale_frame_m': {'landscape': {'CU': 0.45}, 'sideways': {'CU': 9}}}})
        self.assertEqual(blocking.scale_frame_m('CU', (16, 9)), 0.45)
        self.assertEqual(blocking.scale_frame_m('CU', (9, 16)), 0.32)


if __name__ == '__main__':
    unittest.main()
