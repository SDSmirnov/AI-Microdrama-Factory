"""Panel lint voiceover behavior."""
import unittest
from lib.studio.qa import panel_lint


SOURCE = '\n\n'.join([
    '“Drive around the block very slowly,” he told the driver.',
    '“But why don’t you hire some spotters?” he asked.',
    '“Now I can join the Tens,” he heard her say elatedly as she squeezed the trigger.',
    'It’s too easy, he told himself. She must have known all along.',
])


class PassThreeVoiceoverTests(unittest.TestCase):
    def test_a_panels_voiceover_is_checked_against_the_source_and_the_scene(self):
        p3 = {'panels': [{'panel_index': 3, 'voiceover': 'This is too easy.'},
                         {'panel_index': 4, 'voiceover': 'Too easy for sport.'},
                         {'panel_index': 5, 'voiceover': 'The hammer falls now.'},
                         {'panel_index': 6, 'voiceover': ''}]}
        self.assertEqual([i.panel_index for i in panel_lint.voiceover_issues(p3, 1, SOURCE)], [4, 5])
        self.assertEqual([i.panel_index for i in panel_lint.voiceover_issues(p3, 1, '')], [4])  # no source: repeats only
