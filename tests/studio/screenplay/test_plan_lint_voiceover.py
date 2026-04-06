"""Plan lint voiceover behavior."""
import unittest
from lib.studio.qa.plan_lint import _lines, _stems, attribution_issues, invented_vo, vo_issues


SOURCE = '\n\n'.join([
    '“Drive around the block very slowly,” he told the driver.',
    '“But why don’t you hire some spotters?” he asked.',
    '“Now I can join the Tens,” he heard her say elatedly as she squeezed the trigger.',
    'It’s too easy, he told himself. She must have known all along.',
])


def plan(*seeds: str) -> dict:
    blocks = '\n\n'.join(f'P{i} [MS | Cafe]:\n  DIALOGUE SEED: {s}' for i, s in enumerate(seeds, 1))
    return {'episodes': [{'episode_id': 1, 'scenes': [{'scene_local_id': 1, 'scene_instructions': blocks}]}]}


SEX = {'Stanton-Frelaine': 'male', 'Janet-Marie-Patzig': 'female', 'Cab-Driver': 'male'}.get


class PlanLintTests(unittest.TestCase):
    def test_a_models_word_count_is_no_part_of_the_line(self):
        self.assertEqual(_lines('VO: "Too easy, no sport." (4 words)'), [('VO:', 'Too easy, no sport.')])

    def test_the_one_spoken_to_is_not_the_speaker(self):
        issues = attribution_issues(plan('Cab-Driver: "Drive around the block very slowly."'), SOURCE, SEX)
        self.assertEqual([i.panel_index for i in issues], [1])
        self.assertIn('driver', issues[0].message)
        self.assertEqual(attribution_issues(plan('Stanton-Frelaine: "Drive around the block very slowly."'),
                                            SOURCE, SEX), [])

    def test_the_attributions_pronoun_names_the_speakers_sex(self):
        wrong = plan('Janet-Marie-Patzig: "But why don’t you hire some spotters?"')
        self.assertEqual(len(attribution_issues(wrong, SOURCE, SEX)), 1)
        self.assertEqual(attribution_issues(wrong, SOURCE), [])  # no sex known, nothing claimed
        self.assertEqual(len(attribution_issues(plan('Janet (female): "But why don’t you hire some spotters?"'),
                                                SOURCE)), 1)

    def test_who_hears_it_is_not_who_says_it(self):
        self.assertEqual(attribution_issues(plan('Janet-Marie-Patzig: "Now I can join the Tens."'), SOURCE, SEX), [])

    def test_a_russian_attribution_after_the_line(self):
        source = '— Мы выпьем мартини, — сказал он.'
        self.assertEqual(len(attribution_issues(plan('Janet: «Мы выпьем мартини.»'), source,
                                                {'Janet': 'female'}.get)), 1)

    def test_a_voiceover_of_the_sources_thought_passes_an_invented_or_repeated_one_does_not(self):
        issues = vo_issues(plan('VO: "Too easy."', 'VO: "She knew all along."', 'VO: "The trap snaps shut."',
                                'VO: "Too easy for sport."'), SOURCE)
        self.assertEqual([(i.panel_index, 'nothing' in i.message) for i in issues], [(3, True), (4, False)])


    def test_the_next_act_named_the_same_way_is_no_repeat(self):
        """S4 P5: 'Then lion fighting.' was a repeat of 'Bull fighting.', so one panel had to hold every act."""
        self.assertEqual(vo_issues(plan('VO: "Bull fighting."', 'VO: "Then lion fighting."', 'VO: "And rhino fighting."'),
                                   'He enjoyed the bull fighting, the lion fighting, the rhino fighting.'), [])


class RepeatTests(unittest.TestCase):
    def test_a_thought_voiced_in_an_earlier_scene_is_not_voiced_again(self):
        """Prize E04-E05: 'I was sane when I agreed.' then 'I was sane then.'; a shared 'want' is no repeat."""
        source = 'I was sane when I agreed. They want a killing. I do not want to die.'
        first, second = (plan(*vos)['episodes'][0] for vos in (
            ('VO: "I was sane when I agreed."', 'VO: "They want a killing."'),
            ('VO: "I was sane then."', 'VO: "I do not want to die."')))
        self.assertEqual([i.panel_index for i in vo_issues({'episodes': [first, second]}, source)], [1])


class FirstPersonTests(unittest.TestCase):
    def test_narration_of_the_pov_character_is_said_in_the_first_person(self):
        """Prize E01: 'He alone was responsible.' was read out over Jim's face."""
        source = 'He alone was responsible. She knew all along. He would collect the money if he could live out the week.'
        sheet = plan('VO: "He alone was responsible."', 'VO: "She knew all along."', 'VO: "I alone was responsible."',
                     'VO: "the money if he could live out the week"', 'VO: "He was to live."')
        sheet['episodes'][0]['pov_character'] = 'Jim'
        flagged = [i.panel_index for i in vo_issues(sheet, source, {'Jim': 'male'}.get) if 'third person' in i.message]
        self.assertEqual(flagged, [1, 4])
        self.assertFalse([i for i in vo_issues(sheet, source) if 'third person' in i.message])  # sex unknown

    def test_a_thought_retold_in_the_first_person_is_the_sources(self):
        """The example prompts.VO_FROM_SOURCE gives must pass its own check."""
        for source, voiced in (('He loved her, he realised.', 'I love her.'), ('Он понял, что любит её.', 'Я люблю её.'),
                               ('Она знает правду.', 'Я знаю.')):
            self.assertFalse(invented_vo(voiced, _stems(source)), voiced)
        self.assertTrue(invented_vo('The trap snaps shut.', _stems('He walked home, trapped; the bag snapped.')))
        self.assertTrue(invented_vo('Это ловушка.', _stems('Он идёт домой.')))
