"""OpenRouter Image API support in the OpenRouter backend.

Several image models on OpenRouter (bytedance-seed/seedream-5-0-flash,
minimax/minimax-h3-image, ...) are served ONLY by POST /api/v1/images —
the chat/completions endpoint returns 404 for them. The production
pipeline (make refs -> panel-by-panel-with-qa) calls llm.make_image() and
llm.edit_image(), so the backend must be able to route to the Image API.

Tests cover: payload shape, refs -> input_references conversion, the
source image leading the refs on an edit, chat-first with Image-API
fallback, and the forced-backend switch.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.llm.openrouter import REPLY_TOKENS, OpenRouterLLM


def _llm(image_model="bytedance-seed/seedream-5-0-flash", **kw):
    return OpenRouterLLM(api_key="k", text_model="google/gemini-4-argon",
                         image_model=image_model, video_model="", **kw)


class ImageApiPayloadTests(unittest.TestCase):
    def setUp(self):
        self.llm = _llm()
        self.captured = {}

        def fake_post(payload):
            self.captured.update(payload)
            return {"data": [{"b64_json": "aGk=", "media_type": "image/png"}],
                    "usage": {"cost": 0.018}}

        self.llm._post_image_api = fake_post

    def test_make_image_payload_shape(self):
        self.llm._make_image_via_api("PROMPT", refs=[], aspect_ratio="9:16",
                                      image_size="1K")
        p = self.captured
        self.assertEqual(p["model"], "bytedance-seed/seedream-5-0-flash")
        self.assertEqual(p["prompt"], "PROMPT")
        self.assertEqual(p["aspect_ratio"], "9:16")
        self.assertEqual(p["resolution"], "1K")
        self.assertEqual(p["n"], 1)
        self.assertNotIn("input_references", p)

    def test_refs_become_input_references_and_text_appends_to_prompt(self):
        img = {"type": "image_url",
               "image_url": {"url": "data:image/png;base64,AAAA"}}
        txt = {"type": "text", "text": "REF DESCRIPTION"}
        self.llm._make_image_via_api("PROMPT", refs=[img, txt],
                                      aspect_ratio="9:16", image_size="1K")
        p = self.captured
        self.assertEqual(len(p["input_references"]), 1)
        self.assertEqual(p["input_references"][0]["type"], "image_url")
        self.assertIn("REF DESCRIPTION", p["prompt"])

    def test_edit_puts_source_first_then_refs(self):
        src = {"type": "image_url",
               "image_url": {"url": "data:image/png;base64,SOURCE"}}
        ref = {"type": "image_url",
               "image_url": {"url": "data:image/png;base64,REF"}}
        self.llm._make_image_via_api("PROMPT", refs=[src, ref],
                                      aspect_ratio="9:16", image_size="1K")
        urls = [r["image_url"]["url"] for r in
                self.captured["input_references"]]
        self.assertEqual(urls[0], "data:image/png;base64,SOURCE")
        self.assertIn("data:image/png;base64,REF", urls)

    def test_response_bytes_decoded(self):
        out = self.llm._make_image_via_api("PROMPT", refs=[],
                                            aspect_ratio="9:16",
                                            image_size="1K")
        self.assertEqual(out, b"hi")


class ImageApiRoutingTests(unittest.TestCase):
    def test_chat_404_falls_back_to_image_api(self):
        llm = _llm()
        calls = {"chat": 0, "api": 0}

        def fake_chat(*a, **kw):
            calls["chat"] += 1
            raise RuntimeError("404 Client Error: Not Found for url: "
                               "https://openrouter.ai/api/v1/chat/completions")

        def fake_api(payload):
            calls["api"] += 1
            return {"data": [{"b64_json": "aGk="}],
                    "usage": {"cost": 0.018}}

        llm._call_chat_image = fake_chat
        llm._post_image_api = fake_api
        out = llm.make_image("P", refs=[], aspect_ratio="9:16",
                             image_size="1K")
        self.assertEqual(out, b"hi")
        self.assertEqual(calls["chat"], 1)
        self.assertEqual(calls["api"], 1)

    def test_forced_image_backend_skips_chat(self):
        llm = _llm()
        llm.image_backend = "image"
        calls = {"chat": 0, "api": 0}
        llm._call_chat_image = lambda *a, **kw: calls.__setitem__(
            "chat", calls["chat"] + 1)
        llm._post_image_api = lambda p: (calls.__setitem__(
            "api", calls["api"] + 1) or
            {"data": [{"b64_json": "aGk="}], "usage": {"cost": 0.018}})
        out = llm.make_image("P", refs=[], aspect_ratio="9:16",
                             image_size="1K")
        self.assertEqual(out, b"hi")
        self.assertEqual(calls["chat"], 0)
        self.assertEqual(calls["api"], 1)

    def test_backend_switch_from_env(self):
        import os
        os.environ["AI_IMAGE_BACKEND"] = "image"
        try:
            self.assertEqual(_llm().image_backend, "image")
        finally:
            os.environ.pop("AI_IMAGE_BACKEND", None)


class ChatEditPayloadTests(unittest.TestCase):
    def test_edit_sampling_fields_are_top_level(self):
        llm = _llm()
        llm.image_backend = "chat"
        captured = {}

        def fake_post(payload, timeout=None):
            captured.update(payload)
            return {"choices": [{"message": {"images": [
                {"image_url": {"url": "data:image/png;base64,aGk="}}]}}]}

        llm._post_openrouter = fake_post
        self.assertEqual(llm.edit_image("data:image/png;base64,AAAA", "fix"), b"hi")
        self.assertNotIn("config", captured)
        self.assertEqual(captured["temperature"], 0.25)
        self.assertIsInstance(captured["seed"], int)

class ImageApiRetryTests(unittest.TestCase):
    def test_a_503_is_retried(self):
        from unittest import mock
        import requests
        bad = mock.Mock(status_code=503, text='busy')
        bad.raise_for_status.side_effect = requests.HTTPError('503', response=bad)
        good = mock.Mock(status_code=200)
        good.json.return_value = {'data': []}
        with mock.patch('lib.llm.openrouter.requests.post', side_effect=[bad, good]) as post, \
                mock.patch('lib.llm.base.time.sleep'):
            self.assertEqual(_llm()._post_image_api({}), {'data': []})
        self.assertEqual(post.call_count, 2)


if __name__ == "__main__":
    unittest.main()


class ReasoningBudgetTests(unittest.TestCase):
    """A capped thinking budget is sent and added on top of the reply budget; no cap sends no reasoning field."""

    def payload(self, **kw):
        llm, sent = _llm(), {}

        def fake_post(payload, timeout=300):
            sent.update(payload)
            return {"choices": [{"message": {"content": "{}"}}]}

        llm._post_openrouter = fake_post
        llm.make_json("P", {"type": "object"}, max_tokens=1000, **kw)
        return sent

    def test_a_json_reply_reserves_reply_tokens_by_default(self):
        llm, sent = _llm(), {}
        llm._post_openrouter = lambda payload, timeout=300: sent.update(payload) or {
            "choices": [{"message": {"content": "{}"}}]}
        llm.make_json("P", {"type": "object"})
        self.assertEqual((sent["max_tokens"], REPLY_TOKENS), (164_000, 164_000))

    def test_cap_is_sent_and_added_to_max_tokens(self):
        sent = self.payload(reasoning_tokens=300)
        self.assertEqual((sent["reasoning"], sent["max_tokens"]), ({"max_tokens": 300}, 1300))

    def test_no_cap_no_reasoning_field(self):
        sent = self.payload()
        self.assertNotIn("reasoning", sent)
        self.assertEqual(sent["max_tokens"], 1000)

    def test_plain_text_takes_the_same_cap(self):
        llm, sent = _llm(), {}

        def fake_post(payload, timeout=300):
            sent.update(payload)
            return {"choices": [{"message": {"content": "ok"}}]}

        llm._post_openrouter = fake_post
        llm.make_text("P", max_tokens=1000, reasoning_tokens=300)
        self.assertEqual((sent["reasoning"], sent["max_tokens"]), ({"max_tokens": 300}, 1300))
        sent.clear()
        llm.make_text("P", max_tokens=1000)
        self.assertEqual(("reasoning" in sent, sent["max_tokens"]), (False, 1000))



SEEDREAM = {"resolution": {"type": "enum", "values": ["1K", "1.5K", "2K"]},
            "aspect_ratio": {"type": "enum", "values": ["9:16", "16:9", "auto"]},
            "output_format": {"type": "enum", "values": ["png", "jpeg"]},
            "n": {"type": "range", "min": 1, "max": 1},
            "input_references": {"type": "range", "min": 0, "max": 2}}


class ListingRoutingTests(unittest.TestCase):
    """Oldie 2026-12-11: every seedream render went to chat first and 404'd, 161 times, each with all its refs."""

    def setUp(self):
        from unittest import mock
        from lib.llm import image_models
        patcher = mock.patch.object(image_models, '_listing', {
            "bytedance-seed/seedream-5-5": SEEDREAM, "google/gemini-nano-banana-3": {}})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []

    def _wire(self, llm, chat_error=None):
        def chat(*a, **kw):
            self.calls.append("chat")
            if chat_error:
                raise chat_error
            return b"chat"
        llm._call_chat_image = chat
        llm._post_image_api = lambda p: self.calls.append("api") or {"data": [{"b64_json": "aGk="}]}
        return llm

    def test_a_listed_model_never_calls_chat(self):
        llm = self._wire(_llm("bytedance-seed/seedream-5-5"))
        llm.make_image("P", refs=[], image_size="1K")
        llm.make_image("P", refs=[], image_size="1K")
        self.assertEqual(self.calls, ["api", "api"])

    def test_a_listed_model_with_a_routing_suffix_is_still_listed(self):
        llm = self._wire(_llm("bytedance-seed/seedream-5-5:floor"))
        llm.make_image("P", refs=[], image_size="1K")
        self.assertEqual(self.calls, ["api"])

    def test_chat_first_models_stay_on_chat(self):
        llm = self._wire(_llm("google/gemini-nano-banana-3"))
        self.assertEqual(llm.make_image("P", refs=[], image_size="1K"), b"chat")
        self.assertEqual(self.calls, ["chat"])

    def test_an_unlisted_404_falls_back_once_then_goes_straight_to_the_api(self):
        llm = self._wire(_llm("minimax/minimax-h3-image"), RuntimeError("404 Not Found"))
        llm.make_image("P", refs=[], image_size="1K")
        llm.make_image("P", refs=[], image_size="1K")
        self.assertEqual(self.calls, ["chat", "api", "api"])

    def test_another_chat_error_is_raised_not_rerouted(self):
        llm = self._wire(_llm("minimax/minimax-h3-image"), RuntimeError("400 Bad Request"))
        with self.assertRaises(RuntimeError):
            llm.make_image("P", refs=[], image_size="1K")
        self.assertEqual(self.calls, ["chat"])

    def test_an_edit_of_a_listed_model_goes_to_the_api_source_first(self):
        llm = _llm("bytedance-seed/seedream-5-5")
        sent = {}
        llm._post_image_api = lambda p: sent.update(p) or {"data": [{"b64_json": "aGk="}]}
        llm._with_image_reasoning = lambda call: self.fail("chat called")
        llm.edit_image("data:image/png;base64,SRC", "fix")
        self.assertEqual(sent["input_references"][0]["image_url"]["url"], "data:image/png;base64,SRC")


class FitTests(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        from lib.llm import image_models
        self.im = image_models
        patcher = mock.patch.object(image_models, '_listing', {"m": SEEDREAM})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_extra_references_are_cut_from_the_end(self):
        refs = [{"n": i} for i in range(4)]
        self.assertEqual(self.im.fit({"model": "m", "input_references": refs}, "m")["input_references"], refs[:2])

    def test_resolution_takes_the_nearest_listed(self):
        self.assertEqual([self.im.fit({"resolution": r}, "m")["resolution"] for r in ("2K", "4K", "1.2K")],
                         ["2K", "2K", "1K"])

    def test_unlisted_parameters_are_not_sent(self):
        self.assertEqual(self.im.fit({"model": "m", "prompt": "p", "seed": 7, "n": 1}, "m"),
                         {"model": "m", "prompt": "p", "n": 1})

    def test_an_unknown_aspect_is_not_sent(self):
        self.assertNotIn("aspect_ratio", self.im.fit({"aspect_ratio": "5:4"}, "m"))

    def test_an_unknown_model_is_sent_as_is(self):
        payload = {"model": "x", "seed": 7, "resolution": "4K"}
        self.assertEqual(self.im.fit(payload, "x"), payload)


class ListingCacheTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from unittest import mock
        from lib.llm import image_models
        self.im = image_models
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "listing.json"
        for patcher in (mock.patch.object(image_models, '_listing', None),
                        mock.patch.object(image_models, 'CACHE', self.cache)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _listing(self, fetched):
        from unittest import mock
        with mock.patch.object(self.im, '_fetch', return_value=fetched) as fetch:
            return self.im.listing(), fetch.call_count

    def test_a_fetch_is_cached(self):
        listing, _ = self._listing([{"id": "a", "supported_parameters": {"n": {}}}])
        self.assertEqual((listing, self.cache.exists()), ({"a": {"n": {}}}, True))

    def test_a_fresh_cache_is_not_fetched_again(self):
        self.cache.write_text('[{"id": "a"}]')
        self.assertEqual(self._listing(None), ({"a": {}}, 0))

    def test_a_failed_fetch_falls_back_to_the_stale_cache(self):
        import os
        self.cache.write_text('[{"id": "a"}]')
        os.utime(self.cache, (0, 0))
        self.assertEqual(self._listing(None), ({"a": {}}, 1))

    def test_no_fetch_and_no_cache_is_an_empty_listing(self):
        self.assertEqual(self._listing(None), ({}, 1))
