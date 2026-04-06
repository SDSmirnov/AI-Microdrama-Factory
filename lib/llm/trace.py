"""Request/response trace of LLM calls: one JSON line per event in `AI_LLM_TRACE` (`.llm_trace/requests.jsonl`; '' = off).

A request and its response share `id`. Base64 `data:` URLs (refs, renders, audio) are cut to their size: the log
keeps the prompts and replies, not megabytes of media. `python -m lib.llm.trace [PATH]` (`make llm-stats`) prints totals.
"""
import json
import logging
import os
import re
import sys
import threading
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_PATH = ".llm_trace/requests.jsonl"
_DATA_URL = re.compile(r"^data:([\w/+.-]+);base64,(.*)$", re.S)
_lock = threading.Lock()


def _path() -> Path | None:
    path = os.getenv("AI_LLM_TRACE", DEFAULT_PATH).strip()
    return Path(path) if path else None


def _strip_media(value):
    """`value` with every base64 data URL and Image API `b64_json` replaced by its size."""
    if isinstance(value, dict):
        return {k: f"<base64, {len(v) * 3 // 4} bytes>" if k == "b64_json" and isinstance(v, str) else _strip_media(v)
                for k, v in value.items()}
    if isinstance(value, list):
        return [_strip_media(v) for v in value]
    if isinstance(value, str) and (m := _DATA_URL.match(value)):
        return f"<{m[1]}, {len(m[2]) * 3 // 4} bytes>"
    return value


def _schema(payload: dict):
    fmt = payload.get("response_format")  # a dict in chat JSON mode, an audio format string in the Speech API
    return (fmt.get("json_schema") or {}).get("schema") if isinstance(fmt, dict) else None


def _write(event: dict) -> None:
    if not (path := _path()):
        return
    line = json.dumps({**event, "timestamp": datetime.now(timezone.utc).isoformat()},
                      ensure_ascii=False, default=str)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError as e:  # a full disk or a read-only dir must not fail the paid call
        logger.warning(f"    ⚠️  LLM trace not written to {path}: {e}")


def request(url: str, payload: dict) -> str:
    """Log a request; returns the id its response is logged under."""
    rid = uuid.uuid4().hex
    _write({"type": "request", "id": rid, "url": url, "schema": _schema(payload), "data": _strip_media(payload)})
    return rid


def response(rid: str, status: int | None, data=None, error: str | None = None) -> None:
    _write({"type": "response", "id": rid, "status": status, "data": _strip_media(data), "error": error})


STAT_KEYS = ("calls", "errors", "unanswered", "seconds", "max_seconds", "prompt_tokens", "completion_tokens",
             "reasoning_tokens", "cost")


def _parse(line: str) -> dict | None:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:  # a line torn by a killed run
        return None
    return event if isinstance(event, dict) else None


def _time(event: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(event["timestamp"])
    except (KeyError, TypeError, ValueError):
        return None


def stats(path: Path) -> dict[str, Counter]:
    """Totals per model of a trace: calls, errors (HTTP error or exception), unanswered (no response line: the run
    died mid-call), seconds spent waiting (request → response timestamps; summed over parallel calls, so not wall
    time) and the longest call, tokens and cost (USD) from each reply's `usage`; key '' sums all models. Bad lines
    are skipped."""
    models, started, out = {}, {}, defaultdict(Counter)
    with path.open(encoding="utf-8") as f:
        for event in filter(None, map(_parse, f)):
            rid, data = event.get("id"), event.get("data") or {}
            if event.get("type") == "request":
                models[rid] = model = data.get("model") or "?"
                started[rid] = _time(event)
                out[model]["calls"] += 1
                out[model]["unanswered"] += 1
                continue
            model = models.get(rid, "?")
            row = out[model]
            row["unanswered"] -= rid in models
            row["errors"] += bool(event.get("error"))
            if (start := started.pop(rid, None)) and (end := _time(event)):
                took = (end - start).total_seconds()
                row["seconds"] += took
                row["max_seconds"] = max(row["max_seconds"], took)
            usage = (data.get("usage") if isinstance(data, dict) else None) or {}
            row["prompt_tokens"] += usage.get("prompt_tokens") or 0
            row["completion_tokens"] += usage.get("completion_tokens") or 0
            row["reasoning_tokens"] += (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            row["cost"] += usage.get("cost") or 0
    if out:
        total = sum(out.values(), Counter())
        total["max_seconds"] = max(row["max_seconds"] for row in out.values())
        out[""] = total
    return dict(out)


def _cell(key: str, value) -> str:
    return f"{value:>13.4f}" if key == "cost" else f"{value:>13,.1f}" if "seconds" in key else f"{value:>13,}"


def _table(rows: dict[str, Counter]) -> str:
    """One line per model, TOTAL last."""
    width = max(map(len, ["model", "TOTAL", *rows]))
    lines = [f"{'model':<{width}}" + "".join(f"{k.replace('_tokens', ''):>13}" for k in STAT_KEYS)]
    for name, row in sorted(rows.items(), key=lambda r: (not r[0], r[0])):
        lines.append(f"{name or 'TOTAL':<{width}}" + "".join(_cell(k, row[k]) for k in STAT_KEYS))
    return "\n".join(lines)


if __name__ == "__main__":
    trace = Path(sys.argv[1]) if len(sys.argv) > 1 else _path()
    if not trace or not trace.is_file():
        sys.exit(f"no LLM trace at {trace or '(AI_LLM_TRACE is empty)'}")
    rows = stats(trace)
    print(_table(rows) if rows else f"{trace}: no requests")
