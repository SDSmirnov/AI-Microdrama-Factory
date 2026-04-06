"""Panel lint visual behavior."""
import unittest
from lib.studio.qa.panel_lint import visual_issues


class Pass2FrameLintTests(unittest.TestCase):
    P2 = {'panels': [{'panel_index': 3, 'visual_start': 'CU 50mm\nBride: frame-center FG, SIDE→gaze:Man,chest->Man,'
                                                        'head->Man, standing\nBG: far wall'}]}

    def test_an_actor_line_for_someone_the_blocking_does_not_draw_fails(self):
        issues = visual_issues(self.P2, None, 1, {3: ('Man', {'Bride', 'Evelin'})})
        texts = [i.message for i in issues]
        self.assertTrue(any('Bride' == i.character and 'does not frame them' in i.message for i in issues), texts)
        self.assertTrue(any('no ACTOR line for Man' in t for t in texts), texts)

    def test_a_variation_name_counts_as_the_subject_line(self):
        p2 = {'panels': [{'panel_index': 1, 'visual_start': 'Evelin-Exposed-Corset: standing, gaze:mirror-zone'}]}
        self.assertEqual(visual_issues(p2, None, 1, {1: ('Evelin', set())}), [])

    def test_a_stand_in_line_left_in_the_text_fails(self):
        """Billionaire S3P9: 'Distracting placeholder to be replaced below.' reached the render prompt."""
        lint = lambda text: visual_issues({'panels': [{'panel_index': 9, 'visual_start': text}]}, None, 3)
        self.assertIn('placeholder', lint('Distracting placeholder to be replaced below.\nAlisa: standing')[0].message)
        self.assertEqual(lint('Alisa: standing\nPROP: a placeholder card on the table'), [])

    def test_without_frames_only_pass_1a_flags_count(self):
        self.assertEqual(visual_issues(self.P2, None, 1), [])
