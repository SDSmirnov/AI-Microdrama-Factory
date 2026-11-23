"""visual_disposition: computed from resolved positions, the scene contract in the metadata, and the LLM stages as fallback."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands import screenplay as cmd
from lib.studio.artist import _build_panel_prompt
from lib.studio.room_blocking import ROOM_BLOCKING_TITLE, annotate, has_blocking
from lib.studio.screenwriter.passes import _merge_scene_passes
from lib.studio.screenwriter.spatial import _apply_view_swap, _mirror_screen_directions
from test_room_blocking import REFS, ROOM, actor, panel

SOFA = {'anchor': 'long-sofa', 'relation': 'on', 'posture': 'seated'}


def annotated(*actors, **extra):
    scenes = [{'scene_id': 1, 'panels': [panel(*actors, **extra)]}]
    annotate(scenes, REFS.get)
    return scenes[0]['panels'][0]


class ComputedDispositionTests(unittest.TestCase):
    def test_states_anchor_facing_and_distance_in_brackets(self):
        p = annotated(actor('Max', 'on the sofa', placement=SOFA),
                      actor('Ann', 'x', placement={'anchor': '', 'relation': 'beside', 'target': 'Max'}))
        self.assertEqual(p['visual_disposition'],
                         'Max seated at [long-sofa], facing Ann, 1.3 m away. '
                         'Ann standing near [long-sofa], facing Max, 1.3 m away.')

    def test_out_of_frame_actor_is_marked(self):
        p = annotated(actor('Max', 'on the sofa', placement=SOFA), actor('Bob', 'at the [window-zone]', in_frame=False))
        self.assertIn('Bob standing at [window-zone], ', p['visual_disposition'])
        self.assertTrue(p['visual_disposition'].endswith('(out of frame).'))

    def test_says_nothing_that_depends_on_the_camera(self):
        """The same poses seen from the opposite view give the same text: frame sides belong to ROOM BLOCKING."""
        p = annotated(actor('Max', 'on the sofa', placement=SOFA), actor('Ann', 'at the [key-table]'))
        flipped = annotated(actor('Max', 'on the sofa', placement=SOFA), actor('Ann', 'at the [key-table]'),
                            ref='Cafe-View-To-Entrance')
        self.assertEqual(p['visual_disposition'], flipped['visual_disposition'])
        self.assertNotRegex(p['visual_disposition'].lower(), r'frame|left|right|foreground|background')

    def test_unplaced_panel_keeps_its_llm_disposition(self):
        p = annotated(actor('Max', 'standing in the void'), visual_disposition='LLM text.')
        self.assertFalse(has_blocking(p))
        self.assertEqual(p['visual_disposition'], 'LLM text.')

    def test_placed_panel_is_marked_as_blocked(self):
        self.assertTrue(has_blocking(annotated(actor('Max', 'on the sofa', placement=SOFA))))


class PanelPromptTests(unittest.TestCase):
    PANEL = {'panel_index': 1, 'visual_start': 'Max on the sofa.', 'visual_disposition': 'Max seated at [long-sofa].'}

    def test_room_blocking_replaces_the_disposition_line(self):
        prompt = _build_panel_prompt({'location': 'Cafe'}, self.PANEL, 'static', {},
                                     anchor_context=f'{ROOM_BLOCKING_TITLE} — AUTHORITATIVE:\n- Max ...')
        self.assertNotIn('Disposition:', prompt)

    def test_without_room_blocking_the_disposition_line_stays(self):
        prompt = _build_panel_prompt({'location': 'Cafe'}, self.PANEL, 'static', {})
        self.assertIn('Disposition: Max seated at [long-sofa].', prompt)


class SceneContractTests(unittest.TestCase):
    def test_merge_keeps_the_scene_contract(self):
        spec = {'transition_in': 'time_skip', 'initial_disposition': 'Max on the sofa.',
                'entry_state': 'Max alone.', 'exit_state': 'Ann arrives.'}
        merged = _merge_scene_passes(spec, {'panels': [{'panel_index': 1}]}, None, {'panels': []}, {'panels': []})
        self.assertEqual({k: merged[k] for k in spec}, spec)

    def test_merge_leaves_out_an_undeclared_contract(self):
        merged = _merge_scene_passes({}, {'panels': [{'panel_index': 1}]}, None, {'panels': []}, {'panels': []})
        self.assertNotIn('transition_in', merged)


class ViewSwapTests(unittest.TestCase):
    def test_mirroring_ignores_and_keeps_case(self):
        self.assertEqual(_mirror_screen_directions('Ann frame-LEFT, Max Frame-Center-Right; his left hand'),
                         'Ann frame-RIGHT, Max Frame-Center-Left; his left hand')

    def test_swap_drops_the_camera_placed_for_the_old_view(self):
        p = {'panel_index': 1, 'location_references': [ROOM], 'camera_x': 0.5, 'camera_y': 0.02,
             'camera_look_y': 1.0, 'camera_hfov': 60, 'visual_start': 'Max frame-left.'}
        self.assertTrue(_apply_view_swap(p, frozenset(), ''))
        self.assertEqual(p['location_references'], ['Cafe-View-To-Entrance'])
        self.assertFalse({'camera_x', 'camera_y', 'camera_look_y', 'camera_hfov'} & p.keys())
        self.assertEqual(p['visual_start'], 'Max frame-right.')


class DispositionFallbackTests(unittest.TestCase):
    """make disposition: only panels code could not place go to the LLM; non-continuous cuts carry nothing over."""

    def _run(self, scenes):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        (out / 'animation_metadata.json').write_text(json.dumps({'scenes': scenes}))
        project = SimpleNamespace(output_dir=out, character_info=REFS)
        calls = []

        def fake_pass(scene, anchors, llm, terminal_ctx, refs):
            calls.append(([p['panel_index'] for p in scene['panels']], terminal_ctx))
            for p in scene['panels']:
                p['visual_disposition'] = f"llm {p['panel_index']}"

        with mock.patch.object(cmd, 'load_project', return_value=(project, {'screenplay': ''}, {})), \
                mock.patch.object(cmd, '_make_llm'), mock.patch.object(cmd, 'load_character_refs'), \
                mock.patch.object(cmd, 'apply_spatial_disposition_pass', side_effect=fake_pass):
            cmd.cmd_disposition(SimpleNamespace(scene='all', style='s', llm='debug'))
        return calls

    def test_placed_panels_are_skipped(self):
        placed = annotated(actor('Max', 'on the sofa', placement=SOFA))
        unplaced = {**panel(actor('Max', 'standing in the void')), 'panel_index': 2}
        self.assertEqual(self._run([{'scene_id': 1, 'panels': [placed, unplaced]}]), [([2], '')])

    def test_time_skip_does_not_carry_the_last_position_over(self):
        scenes = [{'scene_id': i, 'panels': [panel(actor('Max', 'standing in the void'))], **extra}
                  for i, extra in ((1, {}), (2, {'transition_in': 'continuous'}), (3, {'transition_in': 'time_skip'}))]
        self.assertEqual([ctx for _, ctx in self._run(scenes)], ['', 'llm 1', ''])


if __name__ == '__main__':
    unittest.main()
