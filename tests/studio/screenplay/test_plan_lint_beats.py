"""Plan lint: dialogue seeds and narrative beats."""
import unittest
from lib.core.prompts import _substitute, keep_beats, resolve_style_config
from lib.studio.qa import plan_lint
from lib.studio.screenwriter import review
from tests.support import ROOT
from tests.studio.screenplay.test_script_review import CONFIG, PROMPTS


SOURCE = """Человечек подвел нас к машине.

— Сначала, — сказал он, — мы выпьем немного мартини.

— Я что-то не припомню, чтобы мне приходилось пользоваться левым мизинцем.

— Мне нужны гвозди и нож мясника, который вы одолжите на кухне.

— Он, наверное, поставил машину? — спросила женщина.

— Да, — ответил юноша. — «Кадиллак».

У меня до сих пор стоит перед глазами эта рука — на ней было всего два пальца, один из них большой."""


def scene(panels, count=None, sid=1):
    blocks = '\n'.join(f"P{i} [dialogue_exchange | MS | Room]:\nACTION: x\nDIALOGUE SEED: {seed}"
                       for i, seed in enumerate(panels, 1))
    return {'scene_local_id': sid, 'panel_count': count or len(panels), 'scene_instructions': blocks}


def plan(narrative, *scenes):
    return {'episodes': [{'episode_id': 1, 'rewritten_condensed_narrative': narrative, 'raw_narrative': SOURCE,
                          'scenes': list(scenes)}]}


# Billionaire S1E1, cut down: two people think in turn; the plan copied the whole chapter into raw_narrative and
# voiced its first lines only.
DUEL = """Руслан сидит на переднем сиденье машины и смотрит в окно.

«Ё‑маё, — подумал Руслан, поправляя запонку с бриллиантами, — сколько можно? Оплатил — получил. Утром такси».

«Ну вот, опять, — подумала Алиса, — мне не нужна шуба, а нужен ты. Весь. С особняком, счетами, фамилией».

— Как тебе ночная Москва? — Руслан повернулся боком. — Красиво, правда?

— Слушай, — Руслан сделал паузу, как опытный актёр, — может, заедем ко мне, выпьем по бокалу вина?

«Отказ, — внутренне ликовала Алиса, — пусть побегает за мной до самого утра».

— Я не люблю, когда всё так… быстро, — ответила Алиса.

«Она или гений манипуляции, или сумасшедшая, — размышлял он, — ладно, сыграем».

Машина остановилась у кованых ворот, и оба вышли в ночь под фонари комплекса.

— Пойдём, — ответила Алиса."""


def duel(*seeds, raw=DUEL, panels=None):
    return {'episodes': [{'episode_id': 1, 'raw_narrative': raw, 'rewritten_condensed_narrative': '',
                          'scenes': [scene(list(seeds), count=panels)]}]}


class SeedFormTests(unittest.TestCase):
    def test_straight_quoted_lines_split_on_slashes_are_lines(self):  # Billionaire: one blob with the speaker labels
        s = scene(['Ruslan-Vikontov (male): "Согласен," / Ruslan-Vikontov (male): "Суета убивает всё живое."',
                   'VO: Оплатил — получил. / Ruslan-Vikontov (male): "Есть потрясающий «Петрюс» пятого года."'])
        self.assertEqual(plan_lint._seeds(s), [(1, 'Согласен,', False), (1, 'Суета убивает всё живое.', False),
                                               (2, 'Оплатил — получил.', True),
                                               (2, 'Есть потрясающий «Петрюс» пятого года.', False)])

    def test_a_capitalised_attribution_keeps_the_line_after_it(self):
        said = plan_lint.source_sentences(DUEL)
        self.assertIn('слушай может заедем ко мне выпьем по бокалу вина', said)
        self.assertNotIn('руслан сделал паузу', ' '.join(said))

    def test_a_capital_after_a_comma_attribution_starts_a_sentence(self):  # Seventh S3.3 P2
        source = '— Думаю, да, — ответил Фрелэйн, — Съезд послезавтра закрывается.'
        split = plan('', scene(['Фрелэйн: «Думаю, да. Съезд послезавтра закрывается.»']))
        joined = plan('', scene(['Фрелэйн: «Думаю, да, съезд послезавтра закрывается.»']))
        self.assertEqual(plan_lint.fragment_issues(split, source), [])
        self.assertEqual(plan_lint.added_lines({}, joined['episodes'][0], source), [])
        self.assertEqual(plan_lint.added_lines({}, split['episodes'][0], source), [])

    def test_an_invitation_the_source_reports_may_be_spoken(self):
        """Sevens.07 S2 P12: the editor's 'Gladiatorials tonight?' was rejected as invented."""
        source = "When she accepted Frelaine's invitation to go to the Gladiatorials, he was pleased."
        added = lambda line: plan_lint.added_lines({}, plan('', scene([f'Frelaine: "{line}"']))['episodes'][0], source)
        self.assertEqual(added('Gladiatorials tonight?'), [])
        self.assertEqual(added('Dinner tonight?'), ['Dinner tonight?'])
        self.assertEqual(added('Tonight?'), ['Tonight?'])

    def test_a_trimmed_line_or_a_voiceover_is_not_invented(self):
        draft = duel('Руслан: "Как тебе ночная Москва?"')['episodes'][0]
        rewrite = duel('Руслан: "Как тебе ночная Москва?"', 'VO: Нужен весь. С особняком.',
                       'Руслан: "Может, заедем ко мне, выпьем по бокалу вина?"')['episodes'][0]
        self.assertEqual(plan_lint.added_lines(draft, rewrite, DUEL), [])


class BeatTests(unittest.TestCase):
    QUOTED = ('“Slowly, now,” he told the driver.\n\n'
              '“Nice to know you,” Frelaine said in a perfectly natural voice. “Are you doing anything tonight?”\n\n'
              '“Janet,” he said. “I love you.” She sat, just looking at him.')

    def test_quoted_paragraphs_are_spoken_lines_without_their_attributions(self):  # Sevens S1.2 P7, S3.1 P2, S5.1 P9
        self.assertEqual([kind for _, kind in plan_lint.beats(self.QUOTED)], ['line'] * 3)
        said = plan_lint.source_sentences(self.QUOTED)
        for line in ('slowly now', 'nice to know you', 'are you doing anything tonight', 'i love you'):
            self.assertIn(line, said)
        self.assertNotIn('slowly now he told the driver', said)
        play = duel('Frelaine: "Slowly, now."', 'Frelaine: "Nice to know you. Are you doing anything tonight?"',
                    'Frelaine: "Janet. I love you."', raw=self.QUOTED)
        self.assertEqual(plan_lint.fragment_issues(play, self.QUOTED), [])
        self.assertEqual(plan_lint.voiced(play, self.QUOTED), 3)

    def test_an_exchange_in_one_seed_is_its_speakers_lines(self):  # Sevens S3.1 P1
        self.assertEqual([line for _, line in plan_lint._lines('Frelaine: “Janet what?” Janet: “Janet Patzig.”')],
                         ['Janet what?', 'Janet Patzig.'])

    def test_paragraphs_spoken_or_thought_are_the_beats(self):
        self.assertEqual([kind for _, kind in plan_lint.beats(DUEL)],
                         ['thought', 'thought', 'line', 'line', 'thought', 'line', 'thought', 'line'])

    def test_a_plan_voicing_the_first_lines_only_leaves_the_rest_whatever_its_raw_narrative(self):
        short = duel('Руслан: "Как тебе ночная Москва?"')
        self.assertIn('может, заедем ко мне', plan_lint.uncovered(short, DUEL))
        self.assertIn('Ё‑маё', str(plan_lint.beat_issues(short, DUEL)))  # lost before where it stops

    def test_a_squeezed_plan_gets_one_issue_per_lost_beat_and_one_for_too_few_panels(self):
        squeezed = duel('Руслан: "Как тебе ночная Москва?"', 'Алиса: "Пойдём."')
        issues = plan_lint.beat_issues(squeezed, DUEL, episodes_count=3)
        self.assertIn('2 panels for 8 spoken and thought paragraphs', str(issues[0]))
        self.assertIn('(episodes configured: 3)', str(issues[0]))
        self.assertEqual(len(issues), 1 + 6)
        self.assertIn('a VO condensing it to its point in one short whole sentence', str(issues[1]))

    def test_a_plan_voicing_its_lines_and_condensed_thoughts_passes(self):
        full = duel('VO: Оплатил — получил. Утром такси.', 'VO: Нужен весь. С особняком.',
                    'Руслан: "Как тебе ночная Москва?"', 'Руслан: "Может, заедем ко мне, выпьем по бокалу вина?"',
                    'VO: Отказ. Пусть побегает.', 'Алиса: "Я не люблю, когда всё так… быстро."',
                    'VO: Гений манипуляции или сумасшедшая?', 'Алиса: "Пойдём."')
        self.assertEqual(plan_lint.beat_issues(full, DUEL), [])
        self.assertEqual(plan_lint.uncovered(full, DUEL), '')
        self.assertEqual(plan_lint.voiced(full, DUEL), 8)

    def test_a_short_voiceover_voices_one_thought_not_every_one_sharing_a_word(self):
        self.assertEqual(plan_lint.voiced(duel('VO: Отказ. Пусть побегает.'), DUEL), 1)

    def test_a_kept_thought_is_spoken_by_the_voiceover_condensing_it(self):
        ep = {'episode_id': 1, 'rewritten_condensed_narrative': 'Алиса думает: «Отказ. Пусть побегает за мной до утра».',
              'scenes': [scene(['VO: Отказ. Пусть побегает.'])]}
        self.assertEqual(plan_lint.coverage_issues({'episodes': [ep]}), [])

    def test_a_retry_voicing_more_is_better_though_it_has_more_beat_issues(self):
        short = duel('Руслан: "Как тебе ночная Москва?"')
        longer = duel('Руслан: "Как тебе ночная Москва?"', 'Алиса: "Я не люблю, когда всё так… быстро."')
        self.assertTrue(plan_lint.better(longer, short, DUEL, 0, 0))
        self.assertFalse(plan_lint.better(short, longer, DUEL, 0, 0))
        self.assertFalse(plan_lint.better(longer, short, DUEL, 1, 0))  # no trading continuity for coverage

    def test_a_lost_beat_falls_to_the_first_episode_getting_past_it(self):
        two = {'episodes': [duel('Руслан: "Как тебе ночная Москва?"')['episodes'][0],
                            {**duel('Алиса: "Пойдём."')['episodes'][0], 'episode_id': 2}]}
        first, second = (plan_lint.episode_beat_issues(two, DUEL, n) for n in (0, 1))
        self.assertIn('Ё‑маё', str(first))
        self.assertNotIn('Ё‑маё', str(second))
        self.assertIn('Отказ', str(second))

    def test_the_editor_gets_the_lost_beats_and_its_fuller_rewrite_stands(self):
        draft = duel('Руслан: "Как тебе ночная Москва?"', 'Алиса: "Пойдём."', panels=4)
        fuller = duel('VO: Оплатил — получил. Утром такси.', 'VO: Нужен весь. С особняком.',
                      'Руслан: "Как тебе ночная Москва?"', 'Алиса: "Пойдём."')['episodes'][0]
        prompts = []

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return {'issues': []} if 'SCRIPT REVIEW' in prompt and 'ISSUES:' not in prompt else {'episodes': [fuller]}

        fixed, _ = review.review(draft, PROMPTS, CONFIG, LLM(), text=DUEL)
        self.assertIn('no panel voices the thought «Ё‑маё', prompts[-1])
        self.assertEqual(fixed['episodes'][0]['scenes'], fuller['scenes'])

    def test_the_style_sets_the_share_of_beats_voiced(self):  # Seventh microdrama: 48 beats grew 60 panels
        half = duel('VO: Оплатил — получил. Утром такси.', 'Руслан: "Как тебе ночная Москва?"',
                    'VO: Отказ. Пусть побегает.', 'Алиса: "Пойдём."')
        self.assertEqual(plan_lint.voiced(half, DUEL), 4)
        self.assertTrue(plan_lint.beat_issues(half, DUEL))
        self.assertEqual(plan_lint.beat_issues(half, DUEL, keep=0.5), [])
        micro = resolve_style_config('vertical_9_16_microdrama')
        self.assertEqual((keep_beats({}), keep_beats(micro)), (0.7, 0.5))
        self.assertIn('fewer than 50% of them', _substitute('{{NARRATIVE_KEPT}}', micro))
        for bad in (0, 1.5):
            with self.assertRaises(ValueError):
                keep_beats({'screenplay': {'keep_beats': bad}})

    def test_the_plan_prompt_asks_for_thoughts(self):
        self.assertIn('NARRATIVE KEPT', _substitute('{{NARRATIVE_KEPT}}', {}))
        self.assertIn('fewer than 70% of them', _substitute('{{NARRATIVE_KEPT}}', {}))
        for style in ('vertical_9_16_generic', 'vertical_9_16_microdrama', 'vertical_9_16_long_arc'):
            text = (ROOT / 'lib/prompting' / style / 'screenplay_episodes.md').read_text()
            self.assertIn('{{NARRATIVE_KEPT}}', text, style)
