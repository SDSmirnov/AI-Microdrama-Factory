import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from lib.llm import openrouter, trace


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._body


class LlmTraceTest(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / ".llm_trace" / "requests.jsonl"
        env = mock.patch.dict(os.environ, {"AI_LLM_TRACE": str(self.log)})
        env.start()
        self.addCleanup(env.stop)

    def _events(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_request_and_response_share_id_schema_and_media_are_cut(self):
        schema = {"type": "object"}
        image = "data:image/png;base64," + base64.b64encode(b"x" * 300).decode()
        payload = {"messages": [{"content": [{"image_url": {"url": image}}]}],
                   "response_format": {"type": "json_schema", "json_schema": {"schema": schema}}}
        with mock.patch.object(openrouter.requests, "post", return_value=_Resp(200, {"data": [{"b64_json": "AAAA"}]})):
            openrouter._post_json("u", payload, {}, 1)
        req, resp = self._events()
        self.assertEqual((req["type"], resp["type"]), ("request", "response"))
        self.assertEqual(req["id"], resp["id"])
        self.assertEqual(req["schema"], schema)
        self.assertEqual(req["data"]["messages"][0]["content"][0]["image_url"]["url"], "<image/png, 300 bytes>")
        self.assertEqual((resp["status"], resp["data"]), (200, {"data": [{"b64_json": "<base64, 3 bytes>"}]}))
        self.assertIn("timestamp", req)

    def test_http_error_is_logged_and_raised(self):
        with mock.patch.object(openrouter.requests, "post", return_value=_Resp(429, {"error": "slow"})):
            with self.assertRaises(requests.HTTPError):
                openrouter._post_json("u", {}, {}, 1)
        resp = self._events()[1]
        self.assertEqual(resp["status"], 429)
        self.assertIn("slow", resp["error"])

    def test_empty_path_disables(self):
        with mock.patch.dict(os.environ, {"AI_LLM_TRACE": ""}), \
                mock.patch.object(openrouter.requests, "post", return_value=_Resp(200, {})):
            openrouter._post_json("u", {}, {}, 1)
        self.assertFalse(self.log.exists())


class LlmStatsTest(unittest.TestCase):
    def test_totals_per_model_with_errors_unanswered_and_bad_lines(self):
        log = Path(tempfile.mkdtemp()) / "requests.jsonl"
        usage = {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.01,
                 "completion_tokens_details": {"reasoning_tokens": 5}}
        at = lambda s: f"2026-12-10T10:00:{s:02d}+00:00"
        events = [{"type": "request", "id": "a", "data": {"model": "m1"}, "timestamp": at(0)},
                  {"type": "request", "id": "b", "data": {"model": "m1"}, "timestamp": at(1)},
                  {"type": "response", "id": "a", "status": 200, "data": {"usage": usage}, "timestamp": at(30)},
                  {"type": "response", "id": "b", "status": 429, "data": None, "error": "slow", "timestamp": at(3)},
                  {"type": "request", "id": "c", "data": {"model": "m2"}},
                  {"type": "request", "id": "d", "data": {"model": "m3"}, "timestamp": at(0)},
                  {"type": "response", "id": "d", "status": 200, "data": {}, "timestamp": at(10)}]
        log.write_text("\n".join(map(json.dumps, events)) + "\n{torn line")
        rows = trace.stats(log)
        self.assertEqual({k: rows["m1"][k] for k in trace.STAT_KEYS},
                         {"calls": 2, "errors": 1, "unanswered": 0, "seconds": 32, "max_seconds": 30, "prompt_tokens": 100, "completion_tokens": 20,
                          "reasoning_tokens": 5, "cost": 0.01})
        self.assertEqual((rows["m2"]["calls"], rows["m2"]["unanswered"]), (1, 1))
        self.assertEqual((rows[""]["calls"], rows[""]["unanswered"], rows[""]["cost"]), (4, 1, 0.01))
        self.assertEqual((rows[""]["seconds"], rows[""]["max_seconds"]), (42, 30))
        self.assertTrue(trace._table(rows).splitlines()[-1].startswith("TOTAL"))


if __name__ == "__main__":
    unittest.main()
