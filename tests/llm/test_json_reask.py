"""A reply that is not valid JSON (a looping or cut-off model) is asked again, not fatal to the scene."""
import json
import unittest
from unittest import mock

import requests


from lib.llm.base import JSON_ATTEMPTS, parse_json, reask_on_bad_json
from lib.llm.manual import ManualLLM
from lib.llm.openrouter import OpenRouterLLM

LOOPED = '{"scenes": [{"scene_id": 1, "panels": []}  ,  {"panels": [{"panel_index": 1}, {'


class ReaskTest(unittest.TestCase):
    def test_openrouter_reasks_after_looped_reply(self):
        llm = OpenRouterLLM(api_key="k", text_model="m", image_model="i")
        with mock.patch.object(llm, "_call_openrouter", side_effect=[LOOPED, '{"scenes": [{"scene_id": 1}]}']) as call:
            self.assertEqual(llm.make_json("p"), {"scenes": [{"scene_id": 1}]})
        self.assertEqual(call.call_count, 2)

    def test_the_manual_backend_reasks_a_cut_off_reply(self):
        with mock.patch("lib.llm.manual._ask", side_effect=[LOOPED, '{"scenes": []}']) as ask:
            self.assertEqual(ManualLLM().make_json("p"), {"scenes": []})
        self.assertEqual(ask.call_count, 2)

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


EPISODES = {'type': 'object', 'properties': {'episodes': {'type': 'array'}}, 'required': ['episodes']}
QA = {'type': 'object', 'properties': {'fidelity': {'type': 'integer'}}, 'required': ['fidelity', 'drama']}


class ExtraBracketsTest(unittest.TestCase):
    def test_a_whole_reply_closed_once_too_often_is_kept(self):
        whole = '{"panels": [{"panel_index": 1, "tags": ["a"]}, {"panel_index": 2}]}'
        for extra in (']}', '}]}', ']', '\n  ]\n}\n', ']}\n```'):
            self.assertEqual(len(parse_json(whole + extra)['panels']), 2, extra)

    def test_a_reply_that_goes_on_after_its_first_value_is_asked_again(self):
        with self.assertRaises(json.JSONDecodeError):
            parse_json('{"a": 1} {"b": 2}')


class BareArrayTest(unittest.TestCase):
    """A weak model answers an object schema with a bare array (ernie, review editor, 2026-12-12)."""

    def test_an_array_goes_under_the_only_required_array_key(self):
        self.assertEqual(parse_json('[{"episode_id": 2}]', EPISODES), {'episodes': [{'episode_id': 2}]})

    def test_a_one_item_array_holding_the_object_is_unwrapped(self):
        self.assertEqual(parse_json('[{"episodes": []}]', EPISODES), {'episodes': []})
        self.assertEqual(parse_json('[{"fidelity": 3}]', QA), {'fidelity': 3})

    def test_no_schema_or_an_array_schema_keeps_the_array(self):
        self.assertEqual(parse_json('[1]'), [1])
        self.assertEqual(parse_json('[1]', {'type': 'array'}), [1])

    def test_an_unfittable_reply_is_asked_again(self):
        llm = OpenRouterLLM(api_key="k", text_model="m", image_model="i")
        with mock.patch.object(llm, "_call_openrouter", side_effect=['[1, 2]', '{"fidelity": 3}']) as call:
            self.assertEqual(llm.make_json("p", QA), {"fidelity": 3})
        self.assertEqual(call.call_count, 2)



def _reply(finish: str, reasoning: int, content: str = '{"a": 1}') -> dict:
    return {"model": "m", "choices": [{"finish_reason": finish, "message": {"content": content}}],
            "usage": {"completion_tokens_details": {"reasoning_tokens": reasoning}}}


class OverthoughtTest(unittest.TestCase):
    """A reply cut off after the model thought past its cap is asked again with the overspend added."""

    def _post(self, *replies):
        llm = OpenRouterLLM(api_key="k", text_model="m", image_model="i")
        post = mock.patch.object(llm, "_post_openrouter", side_effect=list(replies)).start()
        self.addCleanup(mock.patch.stopall)
        return llm, post

    def test_cut_off_past_the_cap_asks_again_with_the_overspend(self):
        # gemini-4-hydrogen, 2026-12-09: 12k reply + 4k cap, thought 9850 and cut the JSON off
        llm, post = self._post(_reply("length", 9850, '{"time": {"cues": ['), _reply("stop", 9000))
        self.assertEqual(llm.make_json("p", max_tokens=12_000, reasoning_tokens=4_000), {"a": 1})
        self.assertEqual([c.args[0]["max_tokens"] for c in post.call_args_list], [16_000, 16_000 + 5_850])

    def test_cut_off_within_the_cap_is_a_loop_not_retried_here(self):
        llm, post = self._post(_reply("length", 3_000, "{"), _reply("stop", 3_000))
        self.assertEqual(llm.make_json("p", max_tokens=12_000, reasoning_tokens=4_000), {"a": 1})
        self.assertEqual([c.args[0]["max_tokens"] for c in post.call_args_list], [16_000, 16_000])

    def test_whole_or_uncapped_replies_are_sent_once(self):
        llm, post = self._post(_reply("stop", 9_850), _reply("length", 9_850))
        self.assertEqual(llm.make_text("p", max_tokens=12_000, reasoning_tokens=4_000), '{"a": 1}')
        self.assertEqual(llm.make_text("p", max_tokens=12_000), '{"a": 1}')
        self.assertEqual(post.call_count, 2)

    def test_make_text_retries_too(self):  # logic goes through make_text
        llm, post = self._post(_reply("length", 10_000, "cut"), _reply("stop", 10_000, "whole"))
        self.assertEqual(llm.make_text("p", max_tokens=32_000, reasoning_tokens=8_000), "whole")
        self.assertEqual(post.call_args_list[1].args[0]["max_tokens"], 42_000)


    def test_a_refused_budget_keeps_the_cut_off_reply_for_the_reask(self):
        refused = requests.HTTPError("400", response=mock.Mock(status_code=400))
        llm, post = self._post(_reply("length", 40_000, "{"), refused, _reply("stop", 3_000))
        self.assertEqual(llm.make_json("p", max_tokens=32_000, reasoning_tokens=8_000), {"a": 1})
        self.assertEqual(post.call_count, 3)

    def test_other_http_errors_still_raise(self):
        llm, _ = self._post(_reply("length", 9_850, "{"), requests.HTTPError("403", response=mock.Mock(status_code=403)))
        with self.assertRaises(requests.HTTPError):
            llm.make_text("p", max_tokens=12_000, reasoning_tokens=4_000)


