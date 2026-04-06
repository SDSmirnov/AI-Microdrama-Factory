"""Plan lint: shared shots, looks, cars and prompt rules."""
import unittest
from lib.core.prompts import _substitute
from lib.studio.geometry.blocking.panel_props import resting_props
from lib.studio.screenwriter import cast, episodes
from lib.studio.qa import plan_lint
from lib.studio.screenwriter.enforce import canonical_panel_refs, canonical_refs


def scene(panels, count=None, sid=1):
    blocks = '\n'.join(f"P{i} [dialogue_exchange | MS | Room]:\nACTION: x\nDIALOGUE SEED: {seed}"
                       for i, seed in enumerate(panels, 1))
    return {'scene_local_id': sid, 'panel_count': count or len(panels), 'scene_instructions': blocks}


REFS = {'Karlos': {'type': 'Character'}, 'English-Girl': {'type': 'Character'},
        'Unnamed-Tourist': {'type': 'Character'},
        'Cadillac-Exterior': {'type': 'Vehicle'}, 'Cadillac-Interior-From-Entrance': {'type': 'Vehicle'},
        'Annex-Driveway-View-Primary': {'type': 'Outdoor'}}


class SharedShotTests(unittest.TestCase):
    """Sevens S4 after one shot took a quick exchange (prompts.PANEL_IS_SHOT): a shared seed names its speakers, a
    person a panel shows is in the scene, a thought in plain narration is a beat."""
    FRELAINE = {'character': 'Stanton-Frelaine', 'place': 'Cab', 'visual_ref': 'Stanton-Frelaine'}
    DRIVER = {'character': 'Cab-Driver', 'place': 'Cab', 'visual_ref': ''}
    JANET = {'character': 'Janet-Marie-Patzig', 'place': 'zone-table', 'visual_ref': 'Janet-Marie-Patzig'}

    def _plan(self, action: str, entry: list, *more: dict) -> dict:
        cab = {'scene_local_id': 1, 'panel_count': 1, 'entry_state': entry, 'exit_state': entry,
               'scene_instructions': f"P1 [engage | CU | Cab]:\nACTION: {action}\nDIALOGUE SEED: — silence —"}
        return {'episodes': [{'episode_id': 4, 'scenes': [cab, *more]}]}

    def test_a_shared_seed_names_each_speaker(self):  # S4.2 P9: one speech in two parts read as two voices
        bare = scene(['“I am a bad, bad girl.” / “So I signed for ECB.”'])
        named = scene(['Frelaine: “Janet what?” / Janet: “Janet Patzig.”', '“Hello.” / — silence —', '“Sure.”'])
        self.assertEqual(len(plan_lint.speaker_issues({'episodes': [{'episode_id': 4, 'scenes': [bare]}]})), 1)
        self.assertEqual(plan_lint.speaker_issues({'episodes': [{'episode_id': 4, 'scenes': [named]}]}), [])

    def test_a_person_seen_from_a_scene_is_in_it(self):  # S4.1 P2: Janet through the window of a Cab-only scene
        cafe = {'scene_local_id': 2, 'entry_state': [self.JANET], 'scene_instructions': ''}
        seen = self._plan("Through the window, Janet's hands lie flat on the table. A waiter passes.",
                          [self.FRELAINE, self.DRIVER], cafe)
        issues = plan_lint.presence_issues(seen)
        self.assertEqual([(i.panel_index, i.character) for i in issues], [(1, 'Janet-Marie-Patzig')])
        self.assertIn('area of both places', issues[0].message)
        area = self._plan("Through the window, Janet's hands lie flat on the table.",
                          [self.FRELAINE, self.DRIVER, self.JANET])
        self.assertEqual(plan_lint.presence_issues(area), [])

    def test_one_speakers_run_is_one_sentence_for_the_fragment_check(self):  # S5.1 P4
        source = '“When I had my Victim in the sights—when I saw how easily I could—I could—”'
        seed = 'Janet: “When I had my Victim in the sights—” / Janet: “when I saw how easily I could—I could—”'
        self.assertEqual(plan_lint.fragment_issues({'episodes': [{'episode_id': 5, 'scenes': [scene([seed])]}]},
                                                   source), [])

    def test_a_sentence_split_in_two_by_the_seed_is_whole(self):  # Sevens.07 S4.3 P10
        source = '“I got the idea I’d like to commit a murder, so I signed for ECB.”'
        seed = 'Janet: “I got the idea I’d like to commit a murder. So I signed for ECB.”'
        self.assertEqual(plan_lint.fragment_issues({'episodes': [{'episode_id': 4, 'scenes': [scene([seed])]}]},
                                                   source), [])

    def test_time_passing_inside_a_scene_is_a_cut(self):  # S5.1 P7: afternoon talk, then supper at dusk
        block = 'P1 [dialogue | MS | Cafe]:\nACTION: talk.\nP2 [narrative | MS | Cafe]:\nACTION: Time has passed: the sun is low.'
        play = {'episodes': [{'episode_id': 5, 'scenes': [{'scene_local_id': 1, 'scene_instructions': block}]}]}
        [issue] = plan_lint.cut_issues(play)
        self.assertEqual(issue.panel_index, 2)

    def test_a_thought_in_plain_narration_is_a_beat(self):  # S4: the Tens Club motive was lost, every quote voiced
        source = ('The taxi crawled by the cafe.\n\n'
                  'It’s too easy, he told himself. He was used to a real chase.\n\n'
                  'How could he be proud of this one? What would the Tens Club say?\n\n'
                  '“Are you a Victim?” he asked.')
        self.assertEqual(plan_lint.beats(source), [(1, 'thought'), (2, 'thought'), (3, 'line')])


class LooksAndCarsTests(unittest.TestCase):
    def test_a_character_never_wears_another_persons_look(self):
        sp = {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 2, 'entry_state': [
            {'character': 'English-Girl', 'visual_ref': 'Unnamed-Tourist'}]}]}]}
        item = episodes.canonical_people(sp, REFS)['episodes'][0]['scenes'][0]['entry_state'][0]
        self.assertEqual(item['visual_ref'], 'English-Girl')

    def test_a_car_the_scene_is_not_set_in_is_its_exterior(self):
        self.assertEqual(cast.seen_from('Cadillac', REFS, ['Annex-Driveway']), 'Cadillac-Exterior')
        self.assertEqual(cast.seen_from('Cadillac', REFS, ['Cadillac']), 'Cadillac-Interior-From-Entrance')
        merged = {'location': 'Annex-Driveway', 'panels': [
            {'references': ['Cadillac'], 'location_references': ['Annex-Driveway'], 'state': {'actors': []}}]}
        canonical_panel_refs(merged, REFS)
        self.assertEqual(merged['panels'][0]['references'], ['Cadillac-Exterior'])
        p1a = {'panels': [{'state': {'actors': [], 'props': [{'name': 'Cadillac'}]}}]}
        canonical_refs(p1a, REFS, ['Annex-Driveway'])
        self.assertEqual(p1a['panels'][0]['state']['props'][0]['name'], 'Cadillac-Exterior')

    def test_an_area_listing_the_car_still_sees_it_from_where_the_panel_stands(self):  # nobody got in
        area = {'location': 'Annex-Driveway', 'environment': {'kind': 'area', 'places': ['Annex-Driveway', 'Cadillac']},
                'panels': [{'references': ['Cadillac-Interior-From-Entrance'],
                            'location_references': ['Annex-Driveway-View-Opposite'], 'state': {'actors': []}},
                           {'references': ['Cadillac'], 'location_references': ['Cadillac-Interior-From-Entrance'],
                            'state': {'actors': []}}]}
        canonical_panel_refs(area, REFS)
        self.assertEqual([p['references'] for p in area['panels']],
                         [['Cadillac-Exterior'], ['Cadillac-Interior-From-Entrance']])
        p1a = {'panels': [{'state': {'place': 'Annex-Driveway', 'actors': [], 'props': [{'name': 'Cadillac'}]}},
                          {'state': {'place': 'Cadillac', 'actors': [], 'props': [{'name': 'Cadillac'}]}}]}
        canonical_refs(p1a, REFS, ['Annex-Driveway', 'Cadillac'])
        self.assertEqual([p['state']['props'][0]['name'] for p in p1a['panels']],
                         ['Cadillac-Exterior', 'Cadillac-Interior-From-Entrance'])

    def test_a_car_parked_by_its_parallel_action_rests_at_its_anchor(self):
        anchors = {'room_m': [18, 16], 'objects': [], 'zones': [{'id': 'annex-verandah-apron', 'x': 0.52, 'y': 0.3}]}
        state = {'actors': [], 'props': [{'name': 'Cadillac-Exterior', 'position': 'at [annex-verandah-apron]',
                                          'parallel_action': 'parked stationary on the gravel apron'}]}
        self.assertEqual(resting_props(state, anchors), (('Cadillac-Exterior', 'annex-verandah-apron'),))


class PromptRuleTests(unittest.TestCase):
    def test_the_episode_plan_keeps_a_secret_until_its_reveal(self):
        self.assertIn('SECRET KEPT UNTIL ITS REVEAL', _substitute('{{SECRET_KEPT}}', {}))
