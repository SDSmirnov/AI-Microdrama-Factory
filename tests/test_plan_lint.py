"""Weak-model defects the episode plan and the scene passes are checked or repaired for: P-blocks that are not the
panel_count, kept lines no seed speaks, seeds cut mid-sentence, lines the script editor invents, a narrative squeezed
to a summary (Billionaire S1E1: the source's lines and thoughts no panel voices), another person's look on a character, a car seen from outside referenced by its interior view, a parked car left out of the frame."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.core.prompts import _substitute, keep_beats, resolve_style_config
from lib.studio.room_blocking import resting_props
from lib.studio.screenwriter import cast, episodes, plan_lint, review
from lib.studio.screenwriter.enforce import canonical_panel_refs, canonical_refs
from tests.test_script_review import CONFIG, PROMPTS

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


class SourceTests(unittest.TestCase):
    def test_attributions_are_cut_and_end_their_sentence(self):
        said = plan_lint.source_sentences(SOURCE)
        self.assertIn('сначала мы выпьем немного мартини', said)
        self.assertIn('он наверное поставил машину', said)
        self.assertIn('кадиллак', said)
        self.assertNotIn('сказал он', ' '.join(said))


class PlanTests(unittest.TestCase):
    def test_a_scene_with_more_blocks_than_its_panel_count_is_an_error(self):
        issues = plan_lint.count_issues(plan('', scene(['— silence —'] * 13, count=12)))
        self.assertEqual(len(issues), 1)
        self.assertIn('13 panel blocks but panel_count is 12', str(issues[0]))

    def test_a_panel_cutting_in_time_ends_its_scene(self):  # Learning E02 EP5: 'CUT TO a later time', 'a year later'
        s = scene(['— silence —'] * 3)
        s['scene_instructions'] = (s['scene_instructions'].replace('ACTION: x', 'ACTION: Months later, Martin lies', 1)
                                   .replace('P3 [dialogue_exchange | MS | Room]:\nACTION: x',
                                            'P3 [revelation | MS | Room]:\nACTION: CUT TO a later time in a bay'))
        issues = plan_lint.cut_issues(plan('', s))
        self.assertEqual([(i.panel_index, 'CUT TO' in i.message) for i in issues], [(3, True)])  # P1 opens on its time

    def test_a_kept_question_without_its_answer_is_an_error(self):
        narrative = 'Женщина говорит: «Он, наверное, поставил машину?» Юноша говорит: «Да. „Кадиллак“». «кадиллак» стоит.'
        issues = plan_lint.coverage_issues(plan(narrative, scene(['Женщина: «Он, наверное, поставил машину?»'])))
        self.assertEqual(len(issues), 1)
        self.assertIn('«Да. „Кадиллак“»', str(issues[0]))
        self.assertNotIn('«кадиллак»', str(issues[0]))  # a name in quotes is no line
        answered = scene(['Женщина: «Он, наверное, поставил машину?»', 'Юноша: «Да. „Кадиллак“.»'])
        self.assertEqual(plan_lint.coverage_issues(plan(narrative, answered)), [])

    def test_a_seed_cut_mid_sentence_is_an_error_a_whole_or_voiceover_one_is_not(self):
        cut = plan_lint.fragment_issues(plan('', scene(['Юноша: «Я что-то не припомню.»'])), SOURCE)
        self.assertEqual(len(cut), 1)
        self.assertIn('пользоваться левым мизинцем', str(cut[0]))
        whole = ['Карлос: «Сначала мы выпьем немного мартини.»',
                 'Карлос: «Мне нужны гвозди и нож мясника.»',  # cut before a relative clause: still whole
                 'VO: «У меня до сих пор стоит перед глазами эта рука.»']
        self.assertEqual(plan_lint.fragment_issues(plan('', scene(whole)), SOURCE), [])

    def test_a_line_neither_the_draft_nor_the_source_has_is_invented(self):
        draft = plan('', scene(['Юноша: «Да.»']))['episodes'][0]
        rewrite = plan('', scene(['Юноша: «Да.»', 'Карлос: «Вы будете судьей.»',
                                  'Женщина: «Он, наверное, поставил машину?»']))['episodes'][0]
        self.assertEqual(plan_lint.added_lines(draft, rewrite, SOURCE), ['Вы будете судьей.'])

    def test_speech_the_source_reports_may_be_staged_as_the_line(self):
        """Learning S1: 'my parents told me there was a jewel' staged as the father's line threw the rewrite away."""
        source = ('I was six years old when my parents told me that there was a small, dark jewel inside my skull, '
                  'learning to be me. His wife ran into the room, shouting something in Spanish. The sun was hot.')
        draft = plan('', scene(['VO: «Learning to be me.»']))['episodes'][0]
        rewrite = plan('', scene(['Father: «There is a jewel inside your skull, Martin.»', 'Wife: «Carlos! No! No!»',
                                  'Father: «The jewel will replace you, and we will sell your body.»',
                                  'Wife: «Hello there.»']))['episodes'][0]
        self.assertEqual(plan_lint.added_lines(draft, rewrite, source),
                         ['The jewel will replace you, and we will sell your body.', 'Hello there.'])


class PlanRetryTests(unittest.TestCase):
    def test_the_plan_is_asked_again_with_its_script_errors(self):
        bad = {'title': 'T', 'episodes': plan('', scene(['— silence —'] * 3, count=4))['episodes']}
        good = {'title': 'T', 'episodes': plan('', scene(['— silence —'] * 4))['episodes']}
        prompts = []

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return json.loads(json.dumps(bad if len(prompts) == 1 else good))

        got = episodes.analyze_episodes_master(SOURCE, {}, CONFIG, LLM())
        self.assertIn('SCRIPT ERRORS', prompts[1])
        self.assertEqual(got['episodes'][0]['scenes'][0]['panel_count'], 4)

    def test_a_voiceover_opening_a_long_line_speaks_it(self):  # VO is capped at a few words
        line = 'У меня до сих пор стоит перед глазами эта рука — на ней было всего два пальца'
        ep = {'episode_id': 1, 'rewritten_condensed_narrative': f'Рассказчик: «{line}»',
              'scenes': [scene(['VO: У меня до сих пор стоит перед глазами эта рука'])]}
        self.assertEqual(plan_lint.coverage_issues({'episodes': [ep]}), [])
        ep['scenes'] = [scene(['Рассказчик (male): У меня до сих пор'])]
        self.assertEqual(len(plan_lint.coverage_issues({'episodes': [ep]})), 1)

    def test_seeds_are_read_quoted_or_after_their_speaker(self):  # Dahl: 'Karlos (male): Готов' read as no line
        s = scene(['Karlos (male): Вполне готов', '«Раз!»', 'VO: Я не знал, что и думать', '— silence —',
                   'Отлично. Начинайте'])
        self.assertEqual(plan_lint._seeds(s), [(1, 'Вполне готов', False), (2, 'Раз!', False),
                                               (3, 'Я не знал, что и думать', True), (5, 'Отлично. Начинайте', False)])

    def test_a_plan_that_stops_short_is_asked_for_the_rest(self):
        paras = [f"Абзац номер {i} длинного текста главы идёт дальше." for i in range(1, 11)]
        text = '\n\n'.join(paras)

        def answer(raw):
            return {'title': 'T', 'characters': [], 'episodes': [
                {'episode_id': 1, 'raw_narrative': raw, 'scenes': [scene(['— silence —'] * 4)]}]}

        prompts = []

        class LLM:
            def make_json(self, prompt, schema):
                prompts.append(prompt)
                return answer('\n\n'.join(paras[:3]) if len(prompts) == 1 else '\n\n'.join(paras[3:]))

        got = episodes.analyze_episodes_master(text, {}, CONFIG, LLM())
        self.assertEqual([e['episode_id'] for e in got['episodes']], [1, 2])
        self.assertIn('CONTINUATION', prompts[1])
        self.assertIn('MUST COVER THE FULL CHAPTER TEXT', prompts[0])
        self.assertIn('номер 10 длинного текста главы идёт дальше.»', prompts[0])  # the text's own last line
        self.assertIn(f'«{paras[2]}»', prompts[1])  # where the plan stopped
        self.assertNotIn(paras[0], prompts[1].split('<STORY>')[1])  # only the rest is sent
        self.assertEqual(plan_lint.uncovered(got, text), '')

    def test_a_retry_that_drops_the_text_to_lose_its_errors_is_refused(self):
        paras = [f"Абзац номер {i} длинного текста главы идёт дальше." for i in range(1, 11)]
        text = '\n\n'.join(paras)
        full = {'episodes': [{'episode_id': 1, 'raw_narrative': text, 'scenes': [scene(['— silence —'] * 3, count=4)]}]}  # 3 P-blocks, panel_count 4
        short = {'episodes': [{'episode_id': 1, 'raw_narrative': paras[0], 'scenes': [scene(['— silence —'] * 4)]}]}
        answers = iter([full, short, short])

        class LLM:
            def make_json(self, prompt, schema):
                return next(answers)

        got = episodes.analyze_episodes_master(text, {}, CONFIG, LLM())
        self.assertEqual(got['episodes'][0]['raw_narrative'], text)

    def test_a_continuation_that_gets_no_further_is_not_asked_again(self):
        paras = [f"Абзац номер {i} длинного текста главы идёт дальше." for i in range(1, 11)]
        calls = []

        class LLM:
            def make_json(self, prompt, schema):
                calls.append(prompt)
                return {'episodes': [{'episode_id': 1, 'raw_narrative': paras[0], 'scenes': [scene(['— silence —'] * 4)]}]}

        got = episodes.analyze_episodes_master('\n\n'.join(paras), {}, CONFIG, LLM())
        self.assertEqual(len(calls), 2)  # the plan, one continuation that adds nothing new
        self.assertEqual(len(got['episodes']), 1)  # and is not appended

    def test_the_editor_rewrite_that_invents_a_line_is_dropped(self):
        draft = {'episodes': [plan('', scene(['Юноша: «Да.»'] * 4))['episodes'][0]]}

        class LLM:
            def make_json(self, prompt, schema):
                if 'SCRIPT REVIEW' in prompt and 'ISSUES:' not in prompt:
                    return {'issues': [{'problem': 'stakes unstated', 'fix': 'state them'}]}
                return {'episodes': [plan('', scene(['Карлос: «Вы будете судьей.»'] * 4))['episodes'][0]]}

        fixed, _ = review.review(draft, PROMPTS, CONFIG, LLM())
        self.assertEqual(fixed['episodes'][0]['scenes'], draft['episodes'][0]['scenes'])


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
        self.assertIn('a VO condensing it to its point in 4–5 words', str(issues[1]))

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
            text = (Path(__file__).resolve().parent.parent / 'lib/prompting' / style / 'screenplay_episodes.md').read_text()
            self.assertIn('{{NARRATIVE_KEPT}}', text, style)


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


if __name__ == '__main__':
    unittest.main()
