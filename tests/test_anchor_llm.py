"""Anchors are read from images: a text model OpenRouter lists without image input hands them to the vision judge."""
import unittest
from types import SimpleNamespace
from unittest import mock

from lib.commands import common
from lib.llm import text_models

LISTED = {'baidu/ernie': ['text'], 'qwen/qwen-vl': ['text', 'image']}


class SeesImagesTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(text_models, '_inputs', lambda: LISTED)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_listed_text_only_model_does_not_see_images(self):
        self.assertFalse(text_models.sees_images('baidu/ernie:floor'))

    def test_a_listed_vision_model_and_an_unknown_one_do(self):
        self.assertTrue(text_models.sees_images('qwen/qwen-vl'))
        self.assertTrue(text_models.sees_images('local/unknown'))


class AnchorLlmTests(unittest.TestCase):
    def _anchor_llm(self, llm_type, text_model):
        vision = SimpleNamespace(text_model='qwen/qwen-vl')
        with mock.patch.object(text_models, '_inputs', lambda: LISTED), \
                mock.patch.object(common, '_make_llm', return_value='text llm'):
            return common._make_anchor_llm(llm_type, SimpleNamespace(text_model=text_model), vision), vision

    def test_text_only_model_hands_anchors_to_the_vision_judge(self):
        anchor, vision = self._anchor_llm('openrouter', 'baidu/ernie')
        self.assertIs(anchor, vision)

    def test_a_model_that_sees_images_keeps_them(self):
        self.assertEqual(self._anchor_llm('openrouter', 'qwen/qwen-vl')[0], 'text llm')

    def test_gemini_is_not_looked_up(self):
        self.assertEqual(self._anchor_llm('gemini', 'baidu/ernie')[0], 'text llm')


if __name__ == '__main__':
    unittest.main()
