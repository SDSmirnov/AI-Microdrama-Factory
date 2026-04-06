"""Pass 3 and its lint read the frame the blocking computed, as Pass 2 drew it, not Pass 1A's in_frame flags."""
import unittest
from unittest import mock


from lib.studio.screenwriter import scenes
from lib.studio.screenwriter.passes import framed_state


def actor(name, in_frame, ref=None):
    return {'name': name, 'visual_ref': ref or name, 'in_frame': in_frame}


P1A = {'panels': [
    {'panel_index': 1, 'motion_action': '', 'state': {'actors': [actor('Alisa', False), actor('Ruslan', True)]}},
    {'panel_index': 2, 'motion_action': '', 'state': {'actors': [actor('Alisa', True, 'Alisa-Coat'),
                                                                 actor('Driver', True)]}},
    {'panel_index': 3, 'motion_action': '', 'state': {'actors': [actor('Alisa', True)]}}]}
FRAMING = {1: ({'Alisa'}, {'Ruslan'}), 2: ({'Driver'}, {'Alisa-Coat'})}


def flags(p1a):
    return [[a['in_frame'] for a in p['state']['actors']] for p in p1a['panels']]


class FramedStateTests(unittest.TestCase):
    def test_blocking_flags_replace_pass_1a_on_a_copy(self):
        """Panel 3 has no blocking; Pass 1A itself is untouched."""
        self.assertEqual(flags(framed_state(P1A, FRAMING)), [[True, False], [False, True], [True]])
        self.assertEqual(flags(P1A), [[False, True], [True, True], [True]])

    def test_an_unplaced_actor_keeps_its_flag(self):
        framing = {1: (set(), {'Ruslan'})}
        self.assertEqual(flags(framed_state(P1A, framing))[0], [False, False])
        self.assertIsNone(framed_state(None, FRAMING))


class GenerateSceneWiringTests(unittest.TestCase):
    def test_pass_3_and_its_lint_get_the_blocking_flags(self):
        seen = {}
        p1 = {'panels': [{'panel_index': 1}]}
        p1a = {'panels': [P1A['panels'][0]]}

        def pass3(spec, p1_, p1a_, *args, **kwargs):
            seen['pass3'] = flags(p1a_)
            return {'panels': [{'panel_index': 1, 'motion_prompt': '', 'dialogue': ''}]}

        def lint(r, scene_id, p1a_, *args):
            seen['lint'] = flags(p1a_)
            return []

        with mock.patch.object(scenes, '_pass1_architecture', return_value=p1), \
                mock.patch.object(scenes, '_pass1a_state', return_value=p1a), \
                mock.patch.object(scenes, '_pass1b_disposition', return_value=None), \
                mock.patch.object(scenes, '_enforce_positions', return_value=None), \
                mock.patch.object(scenes, '_enforce_ledger', side_effect=lambda r, *a, **k: r), \
                mock.patch.object(scenes, '_pass2_visual', return_value={'panels': [{'panel_index': 1}]}), \
                mock.patch.object(scenes, 'pass2_frames', return_value=({}, {}, {1: FRAMING[1]})), \
                mock.patch.object(scenes, '_pass3_motion_audio', side_effect=pass3), \
                mock.patch.object(scenes.panel_lint, 'motion_issues', side_effect=lint), \
                mock.patch.object(scenes.annotation, 'annotate', return_value={'conflicts': [], 'notes': []}):
            merged = scenes.generate_scene_4pass({'scene_local_id': 1, 'location': 'Office'}, {}, {}, {}, None,
                                                 {}, '', '')
        self.assertEqual(seen, {'pass3': [[True, False]], 'lint': [[True, False]]})
        self.assertEqual([a['in_frame'] for a in merged['panels'][0]['state']['actors']], [False, True])


class UnframedFocusTests(unittest.TestCase):
    def test_a_focus_no_camera_frames_is_an_error_and_keeps_the_scene(self):
        """Prize-v2 S4: one such panel of 32 threw the whole episode away."""
        one = {'panels': [{'panel_index': 1}]}
        conflict = (1, 1, 'Ann', f'{scenes.panel_checks.UNFRAMED_FOCUS} on Nave-View-Primary frames them')
        with mock.patch.multiple(scenes, _pass1_architecture=mock.Mock(return_value=one),
                                 _pass1a_state=mock.Mock(return_value=one), _pass1b_disposition=mock.Mock(return_value=None),
                                 _pass2_visual=mock.Mock(return_value=one), _pass3_motion_audio=mock.Mock(return_value=one),
                                 pass2_frames=mock.Mock(return_value=({}, {}, {}))), \
                mock.patch.object(scenes, '_enforce_lint', side_effect=lambda r, *a, **k: r), \
                mock.patch.object(scenes.annotation, 'annotate', return_value={'conflicts': [conflict], 'notes': []}), \
                self.assertLogs(scenes.logger, 'ERROR') as log:
            done, saved = [], []
            missing = scenes.analyze_scenes_for_episode(
                1, '{"scenes": [{"scene_local_id": 1, "panel_count": 1, "location": "Nave"}]}', {}, {'format': {}},
                None, done, character_info={}, save=saved.append)
        self.assertEqual((missing, len(done[0][1]['scenes']), len(saved)), ([], 1, 1))
        self.assertIn('no camera', log.output[0])


class StubStateTests(unittest.TestCase):
    def test_a_short_state_chain_is_retried_then_loses_the_scene(self):
        """Sevens S6: Pass 1A wrote one empty panel of 13; every later step drew nobody, with no error."""
        p1 = {'panels': [{'panel_index': i} for i in (1, 2)]}
        stub = {'panels': [{'panel_index': 1, 'motion_action': '', 'state': {'actors': []}}]}
        with mock.patch.object(scenes, '_pass1_architecture', return_value=p1), \
                mock.patch.object(scenes, '_pass1a_state', return_value=stub) as pass1a, \
                mock.patch.object(scenes, '_pass2_visual') as pass2, \
                self.assertLogs(scenes.logger, 'ERROR'):
            self.assertIsNone(scenes.generate_scene_4pass({'scene_local_id': 6, 'location': 'Arena', 'panel_count': 2},
                                                          {}, {}, {}, None, {}, '', ''))
        self.assertEqual(pass1a.call_count, 3)
        self.assertIn('write exactly 2', pass1a.call_args.kwargs['correction'])
        pass2.assert_not_called()


class PackedFallWiringTests(unittest.TestCase):
    def test_pass_1_is_asked_again_for_a_hit_and_its_fall_in_one_panel(self):
        packed = {'panels': [{'panel_index': 1, 'motion_intent': 'Janet fires; he staggers and collapses.'}]}
        with mock.patch.object(scenes, '_pass1_architecture', return_value=packed) as pass1, \
                mock.patch.object(scenes, '_pass1a_state', side_effect=InterruptedError), self.assertRaises(InterruptedError):
            scenes.generate_scene_4pass({'scene_local_id': 1, 'panel_count': 1, 'location': 'Office'}, {}, {}, {}, None,
                                        {}, '', '')
        self.assertIn('both the hit and the fall', str(pass1.call_args))
