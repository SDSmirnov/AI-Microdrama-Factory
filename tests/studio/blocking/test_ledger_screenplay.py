"""Ledger screenplay behavior."""
import unittest
from lib.studio.qa import plan_lint


class StoryCarTests(unittest.TestCase):
    def test_a_scene_showing_the_storys_car_has_it_among_its_places(self):
        """S5.2: 'a cab waits at the curb', Frelaine at its open door, in a single-street scene: no car drawn."""
        from lib.studio.continuity import ledger
        refs = {'Cab-Interior-From-Entrance': {'type': 'Vehicle'}, 'Street-View-Primary': {'type': 'Outdoor'}}
        curb = {'scene_local_id': 2, 'location': 'Street', 'environment': {'kind': 'single', 'places': ['Street']},
                'scene_instructions': 'P1 [scene_open | WS | Street]:\n  ACTION: a cab waits at the curb; he holds its door.'}
        ride = {'scene_local_id': 1, 'location': 'Cab', 'environment': {'kind': 'area', 'places': ['Cab', 'Street']},
                'scene_instructions': ''}
        plan = {'episodes': [{'episode_id': 5, 'scenes': [ride, curb]}]}
        [issue] = [i for i in ledger.screenplay_issues(plan, refs) if 'vehicle of the story' in i.message]
        self.assertEqual((issue.scene_id, issue.character), ('5.2', 'Cab'))
        curb['environment'] = {'kind': 'area', 'places': ['Street', 'Cab']}
        self.assertFalse([i for i in ledger.screenplay_issues(plan, refs) if 'vehicle of the story' in i.message])


class Sevens07PlanTests(unittest.TestCase):
    @staticmethod
    def plan(header, seed, **scene):
        return {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 2, 'location': 'Street', 'panel_count': 1,
                                                          'scene_instructions': f"{header}:\n  ACTION: x\n"
                                                                                f"  DIALOGUE SEED: {seed}\n", **scene}]}]}

    def test_a_two_word_speaker_is_named(self):
        seed = 'Frelaine: “Janet what?” / Janet-Marie Patzig: “Janet Patzig.”'
        self.assertEqual(plan_lint.speaker_issues(self.plan('P1 [dialogue | MS | Street]', seed)), [])
        self.assertEqual(len(plan_lint.speaker_issues(self.plan('P1 [dialogue | MS | Street]', '“Hi.” / he said: “Go.”'))), 1)

    def test_a_scale_that_is_no_scale_and_a_seed_of_five_turns(self):
        five = ' / '.join(f'{n}: “{w}.”' for n, w in zip(['Frelaine', 'Janet', 'Frelaine', 'Janet', 'Frelaine'], 'abcde'))
        issues = [str(x) for x in plan_lint.shot_issues(self.plan('P1 [dialogue_exchange | OTS | Street]', five))]
        self.assertEqual(len(issues), 2)
        self.assertIn("SCALE 'OTS'", issues[0])
        self.assertIn('5 turns', issues[1])
        run = 'Janet: “a.” / Janet: “b.” / Frelaine: “c.” / Janet: “d.” / Frelaine: “e.”'  # one speaker's run is one turn
        self.assertEqual(plan_lint.shot_issues(self.plan('P1 [dialogue | MCU | Street]', run)), [])

    def test_a_car_scene_seen_through_its_window_and_empty_states(self):
        from lib.studio.continuity import ledger
        refs = {'Cab-Interior-From-Entrance': {'type': 'Vehicle'}, 'Stanton-Frelaine': {'type': 'Character'}}
        scene = {'scene_local_id': 1, 'location': 'Cab', 'environment': {'kind': 'single', 'places': ['Cab']},
                 'initial_disposition': 'Stanton Frelaine in the rear seat; the cafe through the right-rear window.',
                 'scene_instructions': 'P1 [a | MS | Cab]:\n  ACTION: he waits', 'entry_state': [], 'exit_state': []}
        issues = [str(x) for x in ledger.screenplay_issues({'episodes': [{'episode_id': 1, 'scenes': [scene]}]}, refs)]
        self.assertTrue(any("seen 'through the right-rear window'" in x for x in issues), issues)
        self.assertEqual(sum('is empty' in x for x in issues), 2)
        nobody = {**scene, 'initial_disposition': 'An empty cab at the curb.'}
        issues = [str(x) for x in ledger.screenplay_issues({'episodes': [{'episode_id': 1, 'scenes': [nobody]}]}, refs)]
        self.assertFalse(any('is empty' in x or 'through' in x for x in issues), issues)
