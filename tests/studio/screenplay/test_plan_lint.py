"""Plan lint: source attributions, plan checks and retries."""
import json
import unittest
from lib.studio.screenwriter import episodes, review
from lib.studio.qa import plan_lint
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


    def test_a_condensed_spoken_line_is_not_invented(self):
        """Prize E03: the host's long sentence cut to the cap was thrown away as a line the source has not."""
        source = ('“Mr. Raeder is being hunted by a gang of trained killers, men who are licensed under the Voluntary '
                  'Suicide Act of this country.”\n\nThe rain fell on the empty studio roof all night long.')
        rewrite = plan('', scene(['Mike: «Trained killers, licensed under the Voluntary Suicide Act.»',
                                  'Mike: «The rain fell on the studio roof.»']))['episodes'][0]
        self.assertEqual(plan_lint.added_lines({}, rewrite, source), ['The rain fell on the studio roof.'])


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
