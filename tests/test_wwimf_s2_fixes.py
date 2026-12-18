"""WWIMF S01E01 scene 2: bracketed headers, a stale camera anchor, the Bride behind the door, tear film, worn props
read as lying on the floor, props raised into close-ups, and a QA fail that names no defect."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation.prompt_builder import _parse_header, _spatial_blocking
from lib.studio.blocking import below_frame_props
from lib.studio.editor import refine_plan
from lib.studio.panel_lint import _FLUIDS
from lib.studio.positions import _OFFSTAGE, prop_holder
from lib.studio.qa_gate import apply_score_gate
from lib.studio import room_blocking
from lib.studio.room_blocking import prop_lines, repoint_camera, resting_props
from lib.studio.screenwriter.enforce import canonical_panel_refs

ANCHORS = {'objects': [{'id': 'exit-door', 'x': 0.5, 'y': 0.0, 'width_x': 0.15, 'depth_y': 0.02},
                       {'id': 'right-wall-steel-column', 'x': 0.97, 'y': 0.5, 'width_x': 0.03, 'depth_y': 0.03},
                       {'id': 'full-length-mirror', 'x': 0.05, 'y': 0.3, 'width_x': 0.02, 'depth_y': 0.1}],
           'zones': [{'id': 'fallen-green-dress-zone', 'x': 0.5, 'y': 0.5}]}


class HeaderTests(unittest.TestCase):
    def test_bracketed_lens_and_angle_parse_and_near_is_no_anchor(self):
        m = _parse_header('[MS] [53]mm [low-angle] cam@near exit-door\nLIGHT: key left')
        self.assertEqual((m['scale'], m['lens'], m['angle'], m['anchor']), ('MS', '53', 'low-angle', 'exit-door'))
        self.assertEqual(_parse_header('[SCALE] WS 24mm eye-level cam@[center]')['anchor'], 'center')

    def test_light_lines_stay_out_of_spatial_blocking_even_without_a_header(self):
        vs = 'free prose\nLIGHT: key left'
        text = _spatial_blocking({'visual_start': vs, 'vs_clean': 'free prose', 'header': None, 'panel': {}})
        self.assertNotIn('LIGHT:', text)


class OffstageAndFluidTests(unittest.TestCase):
    def test_the_hallway_side_of_a_door_is_out_of_the_room(self):
        self.assertTrue(_OFFSTAGE.search('on the hallway side of [exit-door], 0.5 m out from [exit-door]'))
        self.assertFalse(_OFFSTAGE.search('on the far side of [leather-sofa]'))

    def test_tear_film_is_a_fluid_a_single_tear_is_not(self):
        self.assertTrue(_FLUIDS.search('tear film standing on the lower lids'))
        self.assertFalse(_FLUIDS.search('a single tear on her cheek'))


class WornPropTests(unittest.TestCase):
    STATE = {'actors': [{'name': 'The-Man'}, {'name': 'Evelin'}],
             'props': [{'name': 'Wristwatch', 'position': "on The-Man's left wrist at [fallen-green-dress-zone]"},
                       {'name': 'Hairpins', 'position': "set in Evelin's pinned updo at [fallen-green-dress-zone]"},
                       {'name': 'Knife', 'position': "blade beside Evelin's shoulder"},
                       {'name': 'Vase', 'position': 'standing upright at [fallen-green-dress-zone]'},
                       {'name': 'green-dress', 'position': 'heaped in folds on [carpet] at [fallen-green-dress-zone]'}]}

    def test_a_worn_prop_has_a_wearer(self):
        self.assertEqual(prop_holder(self.STATE, 'Wristwatch'), 'The-Man')
        self.assertEqual(prop_holder(self.STATE, 'Hairpins'), 'Evelin')
        self.assertIsNone(prop_holder(self.STATE, 'Knife'))

    def test_an_anchor_id_is_no_resting_verb(self):
        """'[fallen-green-dress-zone]' put the watch and the hairpins on the floor with 'draw it'."""
        self.assertEqual(resting_props(self.STATE, ANCHORS), (('green-dress', 'fallen-green-dress-zone'),))


class LowRestingPropTests(unittest.TestCase):
    def test_a_floor_prop_below_a_close_shot_gets_one_instruction(self):
        """A knife lying on the parquet is both a resting prop and below a CU's bottom edge: it got 'draw it' and
        'do not draw it' in one block."""
        state = {'actors': [{'name': 'Evelin', 'in_frame': True}],
                 'props': [{'name': 'Knife', 'position': 'lying on the parquet at [fallen-green-dress-zone]'}]}
        panel = {'scale': 'CU', 'references': ['Evelin', 'Knife'], 'state': state}
        b = SimpleNamespace(room_m=(6.0, 8.0), anchors=ANCHORS, camera=None, scale='CU', prop_actions=(), carried=(),
                            props=resting_props(state, ANCHORS), low_props=tuple(below_frame_props(panel)))
        self.assertEqual((b.props, b.low_props), ((('Knife', 'fallen-green-dress-zone'),), ('Knife',)))
        with mock.patch.object(room_blocking, 'project', return_value=(0.3, 0.9, 2.0)):
            lines = prop_lines(b)
        self.assertEqual(len(lines), 1)
        self.assertIn('do not draw it', lines[0])


class RepointCameraTests(unittest.TestCase):
    def _b(self, x, y, turned=None):
        return SimpleNamespace(camera=SimpleNamespace(position=(x, y, 1.5)), room_m=(6.0, 8.0), room_h=3.0, anchors=ANCHORS,
                               turned=turned)

    def test_a_far_anchor_is_replaced_by_the_one_by_the_camera(self):
        """S2P7: a left-wall view kept 'near right-wall-steel-column', 5.8 m ahead of the lens."""
        panel = {'camera_position': 'near right-wall-steel-column, eye level'}
        repoint_camera(panel, self._b(0.1, 2.5))
        self.assertEqual(panel['camera_position'], 'near full-length-mirror, eye level')

    def test_a_near_anchor_is_kept_and_a_turned_view_without_one_gets_one(self):
        panel = {'camera_position': 'near exit-door'}
        repoint_camera(panel, self._b(3.0, 0.5))
        self.assertEqual(panel['camera_position'], 'near exit-door')
        panel = {'camera_position': 'low, behind Evelin'}
        repoint_camera(panel, self._b(0.1, 2.5, turned='sees her back'))
        self.assertEqual(panel['camera_position'], 'near full-length-mirror')


    def test_only_the_cameras_own_anchor_is_replaced(self):
        """Every far anchor was replaced, the gaze target too."""
        cases = {
            'at fallen-green-dress-zone, Evelin looking toward right-wall-steel-column':
                'at full-length-mirror, Evelin looking toward right-wall-steel-column',
            'facing right-wall-steel-column from near fallen-green-dress-zone':
                'facing right-wall-steel-column from near full-length-mirror',
            'looking down from fallen-green-dress-zone': 'looking down from full-length-mirror',
            'near full-length-mirror, facing right-wall-steel-column':
                'near full-length-mirror, facing right-wall-steel-column',
            'looking toward right-wall-steel-column': 'looking toward right-wall-steel-column',
        }
        for before, after in cases.items():
            panel = {'camera_position': before}
            repoint_camera(panel, self._b(0.1, 2.5))
            self.assertEqual(panel['camera_position'], after, before)


class BelowFramePropTests(unittest.TestCase):
    def _panel(self, scale='CU', focus='Evelin', position="in The-Man's right hand on his knee at [leather-sofa]"):
        return {'drama_requirements': {'shot_scale': scale, 'focus_priority': {'primary_target': 'The-Man',
                                                                               'secondary_target': focus}},
                'references': ['The-Man', 'Folding-Knife'],
                'state': {'actors': [{'name': 'The-Man', 'in_frame': True, 'visual_ref': 'The-Man'}],
                          'props': [{'name': 'Folding-Knife', 'position': position}]}}

    def test_a_close_shot_drops_a_prop_resting_low_that_it_is_not_about(self):
        """S2P2/P4: the knife went from his knee to his throat."""
        self.assertEqual(below_frame_props(self._panel()), ['Folding-Knife'])
        self.assertEqual(below_frame_props(self._panel(focus='Folding-Knife')), [])
        self.assertEqual(below_frame_props(self._panel(scale='MS')), [])
        self.assertEqual(below_frame_props(self._panel(position="at his throat, two scraps on the parquet")), [])

    def test_canonical_refs_leave_it_out(self):
        merged = {'panels': [self._panel()]}
        canonical_panel_refs(merged, {'The-Man': {}, 'Folding-Knife': {}})
        self.assertEqual(merged['panels'][0]['references'], ['The-Man'])


class NoDefectNamedTests(unittest.TestCase):
    def test_a_score_fail_with_no_defect_is_re_rendered_not_edited_with_praise(self):
        """'Raise fidelity=7. Fix: The panel aligns well with blocking, characters, wardrobe…' went to an edit."""
        verdict = apply_score_gate({'fidelity': 7, 'character_consistency': 7, 'dramatic_intensity': 7,
                                    'artifacts': [], 'refinement_prompt': '',
                                    'reasoning': 'The panel aligns well with blocking.'}, 8)
        self.assertTrue(verdict['needs_refinement'])
        self.assertEqual(verdict['refinement_prompt'], '')
        self.assertEqual(refine_plan(verdict)[0], 'regen')


if __name__ == '__main__':
    unittest.main()
