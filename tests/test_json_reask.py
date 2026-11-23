"""A reply that is not valid JSON (a looping or cut-off model) is asked again, not fatal to the scene."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.llm.base import JSON_ATTEMPTS, reask_on_bad_json
from lib.llm.openrouter import OpenRouterLLM

LOOPED = '{"scenes": [{"scene_id": 1, "panels": []}  ,  {"panels": [{"panel_index": 1}, {'


class ReaskTest(unittest.TestCase):
    def test_openrouter_reasks_after_looped_reply(self):
        llm = OpenRouterLLM(api_key="k", text_model="m", image_model="i")
        with mock.patch.object(llm, "_call_openrouter", side_effect=[LOOPED, '{"scenes": [{"scene_id": 1}]}']) as call:
            self.assertEqual(llm.make_json("p"), {"scenes": [{"scene_id": 1}]})
        self.assertEqual(call.call_count, 2)

    def test_gives_up_after_last_attempt(self):
        call = mock.Mock(side_effect=json.JSONDecodeError("bad", "", 0))
        with self.assertRaises(json.JSONDecodeError):
            reask_on_bad_json(call, "m")
        self.assertEqual(call.call_count, JSON_ATTEMPTS)

    def test_other_errors_are_not_reasked(self):
        call = mock.Mock(side_effect=ValueError("boom"))
        with self.assertRaises(ValueError):
            reask_on_bad_json(call, "m")
        self.assertEqual(call.call_count, 1)


if __name__ == "__main__":
    unittest.main()
