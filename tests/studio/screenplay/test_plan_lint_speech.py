"""Plan lint speech behavior."""
import unittest
from lib.core.prompts import WORDS_PER_SEC, video_max_seconds
from lib.studio.qa import plan_lint


def _plan(*seeds: str) -> dict:
    blocks = '\n'.join(f"P{i} [dialogue_exchange | MS | Cafe]:\nACTION: x\nDIALOGUE SEED: {seed}"
                       for i, seed in enumerate(seeds, 1))
    return {'episodes': [{'episode_id': 6, 'scenes': [{'scene_local_id': 2, 'scene_instructions': blocks}]}]}


class CrowdedSeedTests(unittest.TestCase):
    def test_a_seed_longer_than_any_clip_gets_panels_of_its_own(self):
        cap = round(WORDS_PER_SEC * video_max_seconds())
        long = ' / '.join(f'Janet: “{"word " * 10}”' for _ in range(cap // 10 + 1))
        [issue] = plan_lint.crowded_issues(_plan(long, 'Frelaine: “Janet what?” / Janet: “Janet Patzig.”'))
        self.assertEqual(issue.panel_index, 1)


class NarrationSpokenTests(unittest.TestCase):
    SOURCE = ('But the moment had passed for him, irrevocably. You don’t kill the girl you love.\n\n'
              'She was silent for a moment. “I’ll be sorry to see you go. Send roses to my funeral.”\n\n'
              '“Janet,” he said. “I love you.”')

    def test_a_thought_said_aloud_is_flagged(self):
        """S6.2 P6: 'You don't kill the girl you love' as Frelaine's line."""
        plan = _plan('Frelaine: “You don’t kill the girl you love.”', 'Janet: “I’ll be sorry to see you go.”',
                     'VO: “You don’t kill the girl you love.”', 'Frelaine: “Janet. I love you.”')
        self.assertEqual([i.panel_index for i in plan_lint.narration_spoken_issues(plan, self.SOURCE)], [1])

    def test_a_dashed_line_after_narration_is_speech(self):
        source = '— Ты уезжаешь?\n\nОна помолчала. — Мне будет без тебя грустно.'
        self.assertEqual(plan_lint.narration_spoken_issues(_plan('Джанет: «Мне будет без тебя грустно.»'), source), [])

    def test_a_text_that_marks_no_speech_is_not_checked(self):
        source = 'Моя сестра совершила ошибку.\n\nОн отвернулся к окну.'
        self.assertEqual(plan_lint.narration_spoken_issues(_plan('Марк: «Моя сестра совершила ошибку.»'), source), [])
