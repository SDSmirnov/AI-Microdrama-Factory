"""A detour (flashback, foresight, vision) is its own scene: short, in its own place and setting, and the present
resumes from the scene before it. 'flashback': true is the older form of detour 'flashback'."""
import json
import unittest
from unittest import mock


import os

from lib.animation.prompt_builder import build_video_prompt
from lib.core.prompts import scene_arc, scene_setting
from lib.core.utils import DETOUR_PANEL_COUNTS, detour, grid_dims, has_grid, sheet_dims, timeline
from lib.studio.continuity import ledger
from lib.studio.screenwriter import scenes as scenes_mod
from lib.studio.screenwriter.episodes import DETOUR_RULE, fit_scenes, _extract_episode_exit


def actor(name, place, ref):
    return {'name': name, 'position': f'at [{place}]', 'visual_ref': ref, 'vehicle_position': 'none', 'in_frame': True}


def panel(i, *actors, motion=''):
    return {'panel_index': i, 'motion_action': motion, 'visual_end': f'end {i}',
            'state': {'actors': list(actors)}, 'location_references': []}


PRESENT = {'scene_id': 1, 'transition_in': 'continuous',
           'panels': [panel(1, actor('Kenne', 'station', 'Kenne')), panel(2, actor('Kenne', 'station', 'Kenne'))]}
MEMORY = {'scene_id': 2, 'flashback': True, 'transition_in': 'new_location',
          'panels': [panel(1, actor('Kenne', 'courtyard', 'Kenne-Boy')), panel(2, actor('Kenne', 'gate', 'Kenne-Boy'), motion='Kenne runs to the gate')]}
BACK = {'scene_id': 3, 'transition_in': 'continuous', 'panels': [panel(1, actor('Kenne', 'station', 'Kenne'))]}


class SceneArcTests(unittest.TestCase):
    def test_logline_and_turn(self):
        self.assertEqual(scene_arc({'scene_logline': 'Kerk pushes; Dzhukich stalls.', 'turn_panel': 5}),
                         'Kerk pushes; Dzhukich stalls. The scene turns at P5.')
        self.assertEqual(scene_arc({'scene_trajectories': [{'goal': 'x'}]}), '')
        self.assertEqual(scene_arc(None), '')

    def test_video_scene_context_opens_with_place_and_arc(self):
        scene = {'location': 'Dzhukich-Office', 'scene_logline': 'Kerk pushes; Dzhukich stalls.', 'turn_panel': 5}
        prompt = build_video_prompt({'motion_intent': 'Kerk leans in.', 'panel_index': 1}, [], [], 4, scene=scene)
        self.assertIn('SCENE CONTEXT: Scene at Dzhukich-Office. Kerk pushes; Dzhukich stalls. '
                      'This shot: Kerk leans in.', prompt)  # P1 is told nothing of the turn at P5 (CRAB S1P1)
        turn = build_video_prompt({'motion_intent': 'Kerk leans in.', 'panel_index': 5}, [], [], 4, scene=scene)
        self.assertIn("Kerk pushes; Dzhukich stalls. This shot is the scene's turn. This shot:", turn)
        self.assertIn('SCENE CONTEXT: This shot: Kerk leans in.', build_video_prompt({'motion_intent': 'Kerk leans in.'}, [], [], 4))


class FlashbackSceneTests(unittest.TestCase):
    def test_a_detour_is_a_short_insert_or_a_scene_never_cut_to_an_insert(self):
        sp = {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 1, 'panel_count': 6, 'flashback': True},
                                                        {'scene_local_id': 3, 'panel_count': 9, 'detour': 'vision'},
                                                        {'scene_local_id': 2, 'panel_count': 3}]}]}
        scenes = fit_scenes(sp, [4, 9, 12])['episodes'][0]['scenes']
        # a detour: 2-4 or a style count (Learning: a 9-block flashback cut to 4 lost five beats); present: style counts
        self.assertEqual([s['panel_count'] for s in scenes], [4, 9, 4])
        self.assertIn(', '.join(map(str, DETOUR_PANEL_COUNTS)), DETOUR_RULE)

    def test_the_exit_is_the_last_present_day_scene(self):
        self.assertEqual(_extract_episode_exit({'scenes': [PRESENT, MEMORY]})['visual_end'], 'end 2')
        self.assertIs(_extract_episode_exit({'scenes': [PRESENT, MEMORY]})['scene'], PRESENT)
        self.assertIsNone(_extract_episode_exit({'scenes': [MEMORY]}))

    def test_continuity_skips_the_flashback(self):
        # the boy's look and places never count as a change across the cut back to the present
        self.assertEqual(ledger.check([PRESENT, MEMORY, BACK]), [])
        moved = {**BACK, 'panels': [panel(1, actor('Kenne', 'Kenne-Boy-Seat', 'Kenne-Boy'))]}
        self.assertTrue(ledger.check([PRESENT, MEMORY, moved]))  # compared with PRESENT, not with MEMORY

    def test_scenes_of_one_detour_chain_to_each_other(self):
        # Learning ~2: three continuous flashback scenes on one sofa; the swap between them went unchecked
        first = {**MEMORY, 'detour_id': 'd2', 'flashback': False, 'detour': 'flashback',
                 'panels': [panel(1, actor('Kenne', 'sofa-left-end', 'Kenne-Boy'))]}
        same = {**first, 'scene_id': 3, 'transition_in': 'continuous'}
        moved = {**same, 'panels': [panel(1, actor('Kenne', 'sofa-right-end', 'Kenne-Boy'))]}
        self.assertEqual(ledger.check([PRESENT, first, same]), [])
        self.assertTrue(ledger.check([PRESENT, first, moved]))
        other = {**moved, 'detour_id': 'd1'}  # another detour is another time: nothing to compare
        self.assertEqual(ledger.check([PRESENT, first, other]), [])
        self.assertIs(_extract_episode_exit({'scenes': [PRESENT, first]}, timeline(first))['scene'], first)
        self.assertIs(_extract_episode_exit({'scenes': [PRESENT, first]})['scene'], PRESENT)

    def test_screenplay_contract_skips_the_flashback(self):
        state = lambda place, ref: [{'character': 'Kenne', 'place': place, 'vehicle_position': 'none',
                                     'visual_ref': ref}]
        sp = {'episodes': [{'episode_id': 1, 'scenes': [
            {'scene_local_id': 1, 'transition_in': 'continuous', 'exit_state': state('station', 'Kenne')},
            {'scene_local_id': 2, 'transition_in': 'new_location', 'flashback': True,
             'entry_state': state('courtyard', 'Kenne-Boy'), 'exit_state': state('gate', 'Kenne-Boy')},
            {'scene_local_id': 3, 'transition_in': 'continuous', 'entry_state': state('station', 'Kenne')}]}]}
        self.assertEqual(ledger.screenplay_issues(sp), [])

    def test_scene_chain_resumes_from_the_scene_before_the_flashback(self):
        seen = []

        def fake_4pass(scene_spec, prev_episode_exit=None, **_):
            seen.append((scene_spec['scene_local_id'], prev_episode_exit and prev_episode_exit['visual_end']))
            return json.loads(json.dumps([PRESENT, MEMORY, BACK][scene_spec['scene_local_id'] - 1]))

        episode = {'scenes': [{'scene_local_id': 1, 'transition_in': 'continuous'},
                              {'scene_local_id': 2, 'transition_in': 'new_location', 'flashback': True},
                              {'scene_local_id': 3, 'transition_in': 'continuous'}]}
        with mock.patch.object(scenes_mod, 'generate_scene_4pass', side_effect=fake_4pass):
            scenes_mod.analyze_scenes_for_episode(1, json.dumps(episode), {}, {'format': {}}, None, [],
                                                  prev_episode_exit={'visual_end': 'previous episode'})
        self.assertEqual(seen, [(1, 'previous episode'), (2, None), (3, 'end 2')])

    def test_a_resumed_episode_reuses_the_scenes_a_stopped_run_saved(self):
        episode = json.dumps({'scenes': [{'scene_local_id': 1, 'transition_in': 'continuous'},
                                         {'scene_local_id': 2, 'transition_in': 'new_location', 'flashback': True},
                                         {'scene_local_id': 3, 'transition_in': 'continuous'}]})
        scene = lambda spec: json.loads(json.dumps([PRESENT, MEMORY, BACK][spec['scene_local_id'] - 1]))
        saved = []

        def out_of_credit(scene_spec, **_):
            if scene_spec['scene_local_id'] == 3:
                raise SystemExit('402')
            return scene(scene_spec)

        with mock.patch.object(scenes_mod, 'generate_scene_4pass', side_effect=out_of_credit), \
                self.assertRaises(SystemExit):
            scenes_mod.analyze_scenes_for_episode(1, episode, {}, {'format': {}}, None, [],
                                                  save=lambda s: saved.append(json.loads(json.dumps(s))))
        asked, done = [], []
        with mock.patch.object(scenes_mod, 'generate_scene_4pass',
                               side_effect=lambda scene_spec, **_: asked.append(scene_spec['scene_local_id'])
                               or scene(scene_spec)):
            scenes_mod.analyze_scenes_for_episode(1, episode, {}, {'format': {}}, None, done, saved=saved[-1])
        self.assertEqual((len(saved[-1]), asked), (2, [3]))
        self.assertEqual([s['panels'] for s in done[0][1]['scenes']],
                         [s['panels'] for s in (PRESENT, MEMORY, BACK)])

    def test_a_scene_that_raises_is_the_only_one_lost(self):
        """Prize-v2: an unreadable reply in the last scene took the episode's finished scenes with it."""
        def fake(scene_spec, **_):
            if scene_spec['scene_local_id'] == 2:
                raise json.JSONDecodeError('bad', '', 0)
            return json.loads(json.dumps([PRESENT, None, BACK][scene_spec['scene_local_id'] - 1]))

        done, saved = [], {}
        with mock.patch.object(scenes_mod, 'generate_scene_4pass', side_effect=fake), \
                self.assertLogs(scenes_mod.logger, 'ERROR'):
            missing = scenes_mod.analyze_scenes_for_episode(
                1, json.dumps({'scenes': [{'scene_local_id': i} for i in (1, 2, 3)]}), {}, {'format': {}}, None, done,
                saved=saved, save=lambda s: None)
        self.assertEqual((missing, len(done[0][1]['scenes']), len(saved)), ([2], 2, 2))

    def test_no_grid_for_short_flashbacks(self):
        self.assertFalse(has_grid(2, '16:9'))
        self.assertFalse(has_grid(3, '9:16'))
        self.assertTrue(has_grid(4, '16:9'))


class SheetTests(unittest.TestCase):
    def test_rebuild_storyboard_sheets_any_panel_count(self):
        """rebuild-storyboard skipped every scene whose count had no generation grid (7, 8, 11 panels)."""
        self.assertEqual(sheet_dims(12, '9:16'), grid_dims(12, '9:16')[:2])
        self.assertEqual(sheet_dims(5, '9:16'), (3, 2))
        self.assertEqual(sheet_dims(7, '16:9'), (2, 4))
        for ar in ('9:16', '16:9'):
            for n in range(1, 30):
                cols, rows = sheet_dims(n, ar)
                self.assertTrue(cols * rows >= n > (rows - 1) * cols, (ar, n))  # every panel, no empty row


class DetourKindTests(unittest.TestCase):
    def test_kinds_and_the_older_form(self):
        for scene, kind in [({'detour': 'foresight'}, 'foresight'), ({'detour': 'none'}, ''), ({}, ''),
                            ({'flashback': True}, 'flashback'), ({'detour': 'dream'}, '')]:
            self.assertEqual(detour(scene), kind, scene)

    def test_every_detour_kind_is_skipped_by_continuity(self):
        for kind in ('foresight', 'vision'):
            vision = {k: v for k, v in MEMORY.items() if k != 'flashback'} | {'detour': kind}
            self.assertEqual(ledger.check([PRESENT, vision, BACK]), [], kind)
            self.assertIs(_extract_episode_exit({'scenes': [PRESENT, vision]})['scene'], PRESENT)

    def test_rule_names_the_setting_trigger(self):
        self.assertIn('Any change of time or reality, and any place outside its environment, starts a new scene',
                      ' '.join(DETOUR_RULE.split()))
        for kind in ('flashback', 'foresight', 'vision'):
            self.assertIn(kind, DETOUR_RULE)

    def test_a_memory_shown_in_images_is_a_detour_a_named_one_voiceover(self):
        rule = ' '.join(DETOUR_RULE.split())
        self.assertIn("is a detour even inside a character's thoughts, one detour per event", rule)
        self.assertIn('only an event named with no image stays in the present scene, as voiceover', rule)
        self.assertIn('a place with no reference is still a detour, never voiceover over a present face', rule)

    def test_people_outside_are_never_set_in_the_rooms_ahead(self):
        """Lincor S01E02: Yason and Kerk's flight through a meteor stream to the battleship was set in its nozzle,
        the nearest room the refs had: outside, a scene takes the Outdoor ref, else the Exterior, else ''."""
        rule = ' '.join(DETOUR_RULE.split())
        self.assertIn('not even the one they are headed for', rule)
        self.assertIn("Outdoor reference of where they are, else the vehicle's or building's Exterior reference, else ''",
                      rule)


class SceneSettingTests(unittest.TestCase):
    PAST = {'scene_id': 2, 'location': 'Glen-Field-View-Primary', 'detour': 'flashback',
            'setting': 'Scottish Highlands, 1792: swords and flintlocks, plaid, no electric light',
            'panels': [{'panel_index': 1, 'visual_start': 'Duncan raises his sword.', 'state': {'actors': []}}]}

    def test_block_only_when_the_scene_leaves_the_present_or_setting(self):
        self.assertEqual(scene_setting({'detour': 'none'}), '')
        self.assertEqual(scene_setting(None), '')
        block = scene_setting(self.PAST)
        self.assertIn('flashback', block)
        self.assertIn('1792', block)
        self.assertIn('overrides the book setting', block)
        self.assertIn('not real', scene_setting({'detour': 'vision'}))
        self.assertIn('Tokyo', scene_setting({'detour': 'none', 'setting': 'Tokyo, 2045'}))

    def test_panel_prompt_carries_the_setting(self):
        from lib.studio.artist.panels import _build_panel_prompt
        prompt = _build_panel_prompt(self.PAST, self.PAST['panels'][0], 'static', {'setting': 'New York, 1992'})
        self.assertIn('New York, 1992', prompt)
        self.assertIn('Scottish Highlands, 1792', prompt)

    def test_video_prompt_setting_replaces_the_era_lock(self):
        panel = {'panel_index': 1, 'visual_start': 'Duncan raises his sword.', 'duration': 4}
        with mock.patch.dict(os.environ, {'AI_ERA_LOCK': 'Strictly 1990s.'}):
            present = build_video_prompt(panel, [], [], 4)
            past = build_video_prompt(panel, [], [], 4, scene=self.PAST)
        self.assertIn('Strictly 1990s.', present)
        self.assertNotIn('Strictly 1990s.', past)
        self.assertIn('Scottish Highlands, 1792', past)


class MultiSettingRefTests(unittest.TestCase):
    """A T-800 in human skin in 1984 (the book's setting) and as bare metal in the 2029 war: one entity, two worlds."""
    PERIODS = [{'id': 'T01', 'label': '1984', 'setting': ''},
               {'id': 'T02', 'label': '2029', 'setting': 'Los Angeles, 2029: machine war, ruins', 'detour': 'foresight'}]
    T800 = {'key': 't-800', 'ref_name': 'T-800', 'type': 'Character', 'role': 'cyborg assassin', 'aliases': [],
            'visual_desc': 'bulky man', 'features': [], 'setting': '', 'variants': [
                {'label': 'bare-metal', 'variance': 'no skin', 'context': 'the war', 'description': 'metal endoskeleton',
                 'time_context': {'from': 'T02', 'to': 'T02'}, 'setting': 'Los Angeles, 2029: machine war, ruins'}]}

    def test_each_slot_carries_its_world_into_casting(self):
        from lib.studio.casting.bible_casting import _forced, _slot_line, entity_hash, plan
        bible = {'periods': self.PERIODS}
        base, metal = plan(bible, self.T800, None)
        self.assertEqual((base.setting, metal.setting), ('', 'Los Angeles, 2029: machine war, ruins'))
        self.assertNotIn('SETTING', _slot_line(self.T800, base))
        self.assertIn('SETTING: Los Angeles, 2029', _slot_line(self.T800, metal))
        self.assertEqual(_forced(self.T800, metal, [base, metal], {}, {}, 'h', {})['setting'],
                         'Los Angeles, 2029: machine war, ruins')
        self.assertNotEqual(entity_hash(self.T800), entity_hash({**self.T800, 'setting': '1994, alt history'}))

    def test_a_place_seen_only_in_another_world_takes_it(self):
        from lib.studio.casting.bible_casting import plan
        ruins = {**self.T800, 'key': 'ruins', 'ref_name': 'Ruins', 'type': 'Outdoor', 'variants': [],
                 'setting': 'Los Angeles, 2029: machine war, ruins'}
        self.assertEqual({s.setting for s in plan({'periods': self.PERIODS}, ruins, None)},
                         {'Los Angeles, 2029: machine war, ruins'})

    def test_screenwriter_sees_each_look_with_its_world(self):
        from lib.studio.screenwriter import cast
        refs = {'T-800': {'type': 'Character', 'variations': ['T-800-Bare-Metal']},
                'T-800-Bare-Metal': {'type': 'Character', 'character_ref': 'T-800', 'context': 'the war',
                                     'setting': 'Los Angeles, 2029'}}
        person = cast.entries(refs)['person'][0]
        self.assertEqual(person['variations'],
                         [{'ref_name': 'T-800-Bare-Metal', 'when': 'the war', 'setting': 'Los Angeles, 2029'}])
        self.assertIn('belongs to that world', cast.block(refs))


