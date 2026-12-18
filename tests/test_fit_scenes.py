"""A scene is a unit of place and time, not of length: counts follow the P-blocks, a continuation in the same setting
joins the scene before it, a range style allows any count in its span (Learning E1: the editor cut the tutorial and
the lecture into 4+2-panel halves, each a false new_location)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.core import prompts as prompts_mod
from lib.core.prompts import PANEL_IS_SHOT, SCENE_GROWS
from lib.core.utils import panel_counts, panel_counts_text
from lib.studio.screenwriter import plan_lint
from lib.studio.screenwriter.episodes import episodes_brief, fit_scenes

RANGE = panel_counts({'format': {'panel_count_range': [2, 15]}})
GRID = [4, 9, 12]


def _blocks(place: str, first: int, n: int) -> str:
    return '\n'.join(f"P{i} [dialogue | MS | {place}]: ACTION: beat {i}. SONIC: as P{i}." for i in range(first, first + n))


def _scene(sid: int, place: str, n: int, transition: str = 'new_location', **extra) -> dict:
    return {'scene_local_id': sid, 'location': place, 'environment': {'kind': 'single', 'places': [place]},
            'panel_count': n, 'transition_in': transition, 'detour': 'none', 'setting': '',
            'scene_instructions': f"INITIAL SPATIAL DISPOSITION: {place} {sid}.\n{_blocks(place, 1, n)}",
            'entry_state': [{'character': 'Martin', 'place': f'in-{sid}'}],
            'exit_state': [{'character': 'Martin', 'place': f'out-{sid}'}], **extra}


def _plan(*scenes: dict) -> dict:
    return {'episodes': [{'episode_id': 1, 'scenes': list(scenes)}]}


class PanelCountsTests(unittest.TestCase):
    def test_a_range_allows_every_count_in_its_span(self):
        self.assertEqual(RANGE, list(range(2, 16)))
        self.assertEqual(panel_counts_text({'format': {'panel_count_range': [2, 15]}}), '2–15, any number')

    def test_options_without_a_range(self):
        self.assertEqual(panel_counts({'format': {'panel_count_options': GRID}}), GRID)
        self.assertEqual(panel_counts_text({'format': {'panel_count_options': GRID}}), '[4, 9, 12]')

    def test_wide_style_runs_on_a_range(self):
        _, config = prompts_mod.load_prompts('action_movie_16_9_wide')
        self.assertEqual(panel_counts(config), list(range(2, 21)))  # room for a climax after a long talk

    def test_the_plan_schema_states_the_range_and_the_rule(self):
        brief, schema = episodes_brief({'screenplay_episodes': 'allowed: __PANEL_COUNT_OPTIONS__'},
                                       {'format': {'panel_count_range': [2, 15]}})
        field = schema['properties']['episodes']['items']['properties']['scenes']['items']['properties']['panel_count']
        self.assertIn('2–15, any number', field['description'])
        self.assertIn(SCENE_GROWS, field['description'])
        self.assertIn(PANEL_IS_SHOT, field['description'])
        self.assertNotIn('a spoken line, a reaction', field['description'])
        self.assertIn('allowed: 2–15, any number', brief)


class PanelIsShotTests(unittest.TestCase):
    """DeepSeek gave «Janet.» / «Janet what?» / «Janet Patzig.» a panel each: a quick exchange shares one shot."""

    def test_every_planning_style_states_the_rule(self):
        for style in ('vertical_9_16_generic', 'action_movie_9_16', 'action_movie_16_9_wide'):
            text = prompts_mod.load_prompts(style)[0]['screenplay_episodes']
            self.assertIn(PANEL_IS_SHOT, text, style)
            self.assertNotIn('a spoken line, a reaction', text, style)

    def test_a_shared_seed_voices_each_line_of_the_exchange(self):
        source = '\n\n'.join(['“My name’s Stanton Frelaine,” he said.', '“Janet.”', '“Janet what?”', '“Janet Patzig.”'])
        scene = _scene(1, 'Cafe', 1)
        scene['scene_instructions'] = ('P1 [dialogue_exchange | MS | Cafe]:\n  ACTION: two-shot.\n  DIALOGUE SEED: '
                                       'Frelaine: “My name’s Stanton Frelaine.” / Janet: “Janet.” / '
                                       'Frelaine: “Janet what?” / Janet: “Janet Patzig.”')
        self.assertEqual(plan_lint.voiced(_plan(scene), source), 4)


class FitScenesTests(unittest.TestCase):
    def test_learning_e1_halves_join_their_scenes(self):
        plan = _plan(_scene(1, 'Tutorial', 4), _scene(2, 'Tutorial', 2),
                     _scene(3, 'Lecture', 4), _scene(4, 'Lecture', 2))
        scenes = fit_scenes(plan, RANGE)['episodes'][0]['scenes']
        self.assertEqual([(s['scene_local_id'], s['location'], s['panel_count']) for s in scenes],
                         [(1, 'Tutorial', 6), (2, 'Lecture', 6)])
        text = scenes[0]['scene_instructions']
        self.assertEqual([int(n) for n in plan_lint.P_BLOCK.findall(text)], [1, 2, 3, 4, 5, 6])
        self.assertIn('SONIC: as P6.', text)  # references inside the joined blocks follow their numbers
        self.assertNotIn('Tutorial 2.', text)  # the continuation's own opening disposition is dropped
        self.assertEqual(scenes[0]['entry_state'][0]['place'], 'in-1')
        self.assertEqual(scenes[0]['exit_state'][0]['place'], 'out-2')

    def test_a_long_conversation_joins_up_to_the_largest_count(self):
        plan = _plan(_scene(1, 'Apartment', 4), *(_scene(i, 'Apartment', 4, 'continuous') for i in (2, 3, 4)))
        self.assertEqual([s['panel_count'] for s in fit_scenes(plan, RANGE)['episodes'][0]['scenes']], [12, 4])

    def test_a_time_cut_or_a_detour_stays_its_own_scene(self):
        plan = _plan(_scene(1, 'Home', 4), _scene(2, 'Home', 4, 'time_skip'),
                     _scene(3, 'Home', 3, detour='flashback'), _scene(4, 'Home', 4))
        self.assertEqual(len(fit_scenes(plan, RANGE)['episodes'][0]['scenes']), 4)

    def test_another_place_stays_its_own_scene(self):
        plan = _plan(_scene(1, 'Home', 4), _scene(2, 'Cafe', 4))
        self.assertEqual(len(fit_scenes(plan, RANGE)['episodes'][0]['scenes']), 2)

    def test_a_grid_style_joins_only_into_a_layout_and_mends_the_false_cut(self):
        plan = _plan(_scene(1, 'Tutorial', 4), _scene(2, 'Tutorial', 4))  # 8 has no grid layout
        scenes = fit_scenes(plan, GRID)['episodes'][0]['scenes']
        self.assertEqual([s['panel_count'] for s in scenes], [4, 4])
        self.assertEqual(scenes[1]['transition_in'], 'continuous')  # else the ledger skips the boundary

    def test_panel_count_follows_the_blocks_written(self):
        scene = _scene(1, 'Cafe', 4)
        scene['scene_instructions'] = _blocks('Cafe', 1, 7)
        self.assertEqual(fit_scenes(_plan(scene), RANGE)['episodes'][0]['scenes'][0]['panel_count'], 7)

    def test_cast_requests_are_kept_once(self):
        ask = {'name': 'Cafe', 'type': 'Room', 'quote': 'q'}
        plan = _plan(_scene(1, 'Cafe', 4, cast_requests=[ask]), _scene(2, 'Cafe', 2, cast_requests=[ask]))
        self.assertEqual(fit_scenes(plan, RANGE)['episodes'][0]['scenes'][0]['cast_requests'], [ask])


class DetourScenesTests(unittest.TestCase):
    def test_one_flashback_joins_and_keeps_its_length(self):
        # Learning ~2: the marriage told as 9+9+6-block flashback scenes, each cut to an insert's 4
        memory = dict(detour='flashback', detour_id='d2')
        plan = _plan(_scene(1, 'Apartment', 9, **memory), _scene(2, 'Apartment', 6, 'continuous', **memory),
                     _scene(3, 'Apartment', 9, 'continuous', **memory))
        self.assertEqual([s['panel_count'] for s in fit_scenes(plan, RANGE)['episodes'][0]['scenes']], [15, 9])

    def test_the_present_never_joins_a_detour(self):
        plan = _plan(_scene(1, 'Home', 4, detour='flashback', detour_id='d1'), _scene(2, 'Home', 4, 'continuous'))
        self.assertEqual(len(fit_scenes(plan, RANGE)['episodes'][0]['scenes']), 2)


class RemedyWordingTests(unittest.TestCase):
    def test_lint_grows_scenes_instead_of_splitting_them(self):
        scene = _scene(1, 'Cafe', 4)
        scene['scene_instructions'] = _blocks('Cafe', 1, 5)
        message = plan_lint.count_issues(_plan(scene))[0].message
        self.assertIn(SCENE_GROWS, message)
        self.assertNotIn('split the scene', message)
        self.assertIn(SCENE_GROWS, prompts_mod.NARRATIVE_KEPT)
        self.assertNotIn('more scenes', prompts_mod.NARRATIVE_KEPT)


if __name__ == '__main__':
    unittest.main()
