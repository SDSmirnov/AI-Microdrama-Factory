"""Episodes with several scenes: story-order scene ids, files that follow them, no silent holes, carried exits."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands import screenplay
from lib.core.state import ProjectState
from lib.studio import ledger
from lib.studio.screenwriter import pipeline
from lib.studio.screenwriter.renumber import renumber


def sc(ep, sid=None, tag=''):
    return {'episode_id': ep, 'scene_id': sid, 'tag': tag, 'panels': [{'panel_index': 1, 'visual_end': tag}]}


class TmpDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def touch(self, *names):
        for name in names:
            (self.out / name).parent.mkdir(parents=True, exist_ok=True)
            (self.out / name).write_text(name, encoding='utf-8')

    def names(self, sub):
        return sorted(p.name for p in (self.out / sub).iterdir() if p.is_file())


class MergeTests(TmpDir):
    def setUp(self):
        super().setUp()
        self.OLD = {'scenes': [sc(1, 1, 'e1'), sc(2, 2, 'e2'), sc(3, 3, 'e3')]}

    def test_an_episode_that_gains_scenes_stays_in_story_order(self):
        new = [sc(1, tag='a'), sc(1, tag='b'), sc(1, tag='c')]
        merged = pipeline.merge_scenes(self.OLD, new, {1}, self.out)
        self.assertEqual([(s['scene_id'], s['episode_id'], s['tag']) for s in merged],
                         [(1, 1, 'a'), (2, 1, 'b'), (3, 1, 'c'), (4, 2, 'e2'), (5, 3, 'e3')])

    def test_files_follow_their_scene_through_a_chain_of_shifts(self):
        self.touch('panels/002_01_static.png', 'panels/002_01_static.qa.json', 'panels/003_01_static.png',
                   'scene_002_grid_combined.png', 'clips/clip_02_001.mp4', 'clips/clip_02_001.prompt.txt',
                   'clips/clip_03_001.mp4', 'cut/clip_3_001_cut.mp4', 'image_prompts/scene_003.md')
        (self.out / 'blocking_sketches.json').write_text(json.dumps({'S002_P01': 'x.png', 'S003_P01': 'y.png'}))
        pipeline.merge_scenes(self.OLD, [sc(1), sc(1), sc(1)], {1}, self.out)
        self.assertEqual(self.names('panels'), ['004_01_static.png', '004_01_static.qa.json', '005_01_static.png'])
        self.assertEqual((self.out / 'panels/004_01_static.png').read_text(), 'panels/002_01_static.png')
        self.assertEqual((self.out / 'panels/005_01_static.png').read_text(), 'panels/003_01_static.png')
        self.assertEqual(self.names('clips'), ['clip_04_001.mp4', 'clip_04_001.prompt.txt', 'clip_05_001.mp4'])
        self.assertEqual(self.names('cut'), ['clip_5_001_cut.mp4'])
        self.assertEqual(self.names('image_prompts'), ['scene_005.md'])
        self.assertTrue((self.out / 'scene_004_grid_combined.png').exists())
        self.assertEqual(json.loads((self.out / 'blocking_sketches.json').read_text()),
                         {'S004_P01': 'x.png', 'S005_P01': 'y.png'})

    def test_a_dropped_scene_is_set_aside_not_overwritten(self):
        old = {'scenes': [sc(1, 1), sc(1, 2), sc(1, 3), sc(2, 4)]}
        self.touch('panels/002_01_static.png', 'panels/003_01_static.png', 'panels/004_01_static.png')
        merged = pipeline.merge_scenes(old, [sc(1, tag='only')], {1}, self.out)
        self.assertEqual([(s['scene_id'], s['episode_id']) for s in merged], [(1, 1), (2, 2)])
        self.assertEqual((self.out / 'panels/002_01_static.png').read_text(), 'panels/004_01_static.png')
        self.assertEqual(self.names('panels/orphaned'), ['002_01_static.png', '003_01_static.png'])

    def test_a_rewritten_episode_does_not_inherit_old_renders(self):
        self.touch('panels/002_01_static.png', 'panels/003_01_static.png')
        pipeline.merge_scenes(self.OLD, [sc(2, tag='again')], {2}, self.out)
        self.assertEqual(self.names('panels'), ['003_01_static.png'])
        self.assertEqual(self.names('panels/orphaned'), ['002_01_static.png'])

    def test_a_re_reversed_episode_keeps_its_renders(self):
        self.touch('panels/002_01_static.png', 'panels/003_01_static.png')
        pipeline.merge_scenes({'scenes': [sc(1, 1), sc(1, 2), sc(2, 3)]}, [sc(1), sc(1)], {1}, self.out,
                              rewritten=set())
        self.assertEqual(self.names('panels'), ['002_01_static.png', '003_01_static.png'])
        self.assertFalse((self.out / 'panels/orphaned').exists())

    def test_a_full_run_moves_only_the_episodes_it_kept(self):
        self.touch('panels/001_01_static.png', 'panels/002_01_static.png')
        scenes = renumber(self.OLD['scenes'], [sc(1), sc(1), sc(2), sc(3)], self.out, fresh={1})
        self.assertEqual([s['scene_id'] for s in scenes], [1, 2, 3, 4])
        self.assertEqual(self.names('panels'), ['003_01_static.png'])
        self.assertEqual(self.names('panels/orphaned'), ['001_01_static.png'])


class ScenePhaseTests(TmpDir):
    EPISODES = [{'episode_id': 1}, {'episode_id': 2}]

    def run_phases(self, analyze, state, resume=False, episodes=None, prev=None):
        with mock.patch.object(pipeline, 'analyze_scenes_for_episode', side_effect=analyze), \
                mock.patch.object(pipeline, 'apply_reversal_pass', side_effect=lambda s, *a: s):
            return pipeline._scene_phases(episodes or self.EPISODES, self.EPISODES, {}, {'animation': {}}, None,
                                          self.out, {}, state, resume, prev)

    @staticmethod
    def analyzer(counts, fail=()):
        """Episode n yields counts[n] scenes; (episode, local id) in fail is a scene whose passes failed."""
        def analyze(ep_id, text, prompts, config, llm, all_episodes, prev_episode_exit=None, **kw):
            ok = [sc(ep_id, tag=f'{ep_id}.{k}') for k in range(1, counts[ep_id] + 1) if (ep_id, k) not in fail]
            all_episodes.append((ep_id, {'scenes': ok}))
            return [k for k in range(1, counts[ep_id] + 1) if (ep_id, k) in fail]
        return analyze

    def test_a_lost_scene_leaves_its_episode_unfinished(self):
        state = ProjectState.load(self.out / 'state.json')
        scenes, incomplete, fresh = self.run_phases(self.analyzer({1: 3, 2: 1}, fail={(1, 2)}), state)
        self.assertEqual(incomplete, [1])
        self.assertEqual([(s['scene_id'], s['tag']) for s in scenes], [(1, '1.1'), (2, '1.3'), (3, '2.1')])
        self.assertFalse(state.episode_raw_done(1))
        self.assertFalse(state.episode_refined_done(1))
        self.assertTrue(state.episode_refined_done(2))

        redo = mock.Mock(side_effect=self.analyzer({1: 3, 2: 1}))
        scenes, incomplete, fresh = self.run_phases(redo, state, resume=True)
        self.assertEqual((incomplete, fresh), ([], {1}))
        self.assertEqual([c.args[0] for c in redo.call_args_list], [1])  # episode 2 came from its checkpoints
        self.assertEqual([(s['scene_id'], s['tag']) for s in scenes],
                         [(1, '1.1'), (2, '1.2'), (3, '1.3'), (4, '2.1')])

    def test_a_crashed_episode_is_reported(self):
        def analyze(ep_id, *a, **kw):
            if ep_id == 1:
                raise RuntimeError('boom')
            return self.analyzer({2: 1})(ep_id, *a, **kw)
        scenes, incomplete, _ = self.run_phases(analyze, ProjectState.load(self.out / 'state.json'))
        self.assertEqual((incomplete, [s['tag'] for s in scenes]), ([1], ['2.1']))

    def test_a_chosen_episode_continues_from_the_one_before(self):
        seen = []

        def analyze(ep_id, *a, prev_episode_exit=None, **kw):
            seen.append(prev_episode_exit)
            return self.analyzer({2: 1})(ep_id, *a, **kw)

        metadata = {'scenes': [sc(1, 1, 'early'), sc(1, 2, 'late'), sc(2, 3, 'old')]}
        prev = screenplay._exit_before([self.EPISODES[1]], self.EPISODES, metadata)
        self.assertEqual(prev['visual_end'], 'late')
        self.run_phases(analyze, None, episodes=[self.EPISODES[1]], prev=prev)
        self.assertEqual(seen, [prev])
        self.assertIsNone(screenplay._exit_before([self.EPISODES[0]], self.EPISODES, metadata))

    def test_incomplete_episodes_exit_2(self):
        screenplay._exit_if_incomplete([])
        with self.assertRaises(SystemExit) as stop:
            screenplay._exit_if_incomplete([1])
        self.assertEqual(stop.exception.code, 2)


class TransitionTests(unittest.TestCase):
    def play(self, *scenes):
        return {'episodes': [{'episode_id': ep, 'scenes': [s]} for ep, s in enumerate(scenes, 1)]}

    def scene(self, location, transition, detour='none'):
        return {'scene_local_id': 1, 'location': location, 'transition_in': transition, 'detour': detour}

    def test_a_cut_to_the_same_place_is_flagged(self):
        issues = ledger.screenplay_issues(self.play(self.scene('Pine-Slope', 'new_location'),
                                                    self.scene('pine-slope', 'new_location')))
        self.assertEqual([i.message.split(',')[0] for i in issues], ['transition_in new_location'])
        for ok in (self.scene('Pine-Slope', 'continuous'), self.scene('Pine-Slope', 'time_skip'),
                   self.scene('Temple', 'new_location')):
            self.assertEqual(ledger.screenplay_issues(self.play(self.scene('Pine-Slope', 'new_location'), ok)), [])

    def test_the_return_from_a_flashback_is_checked_against_the_scene_before_it(self):
        play = {'episodes': [{'episode_id': 1, 'scenes': [
            self.scene('Pine-Slope', 'new_location'), self.scene('Ruins', 'new_location', 'flashback'),
            self.scene('Pine-Slope', 'new_location')]}]}
        self.assertEqual(len(ledger.screenplay_issues(play)), 1)


if __name__ == '__main__':
    unittest.main()
