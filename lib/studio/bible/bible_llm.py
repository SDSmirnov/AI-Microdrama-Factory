"""LLM calls of the bible stages: retries, the reply cache, progress."""
import hashlib
import json
import logging
import threading
import time
from pathlib import Path

from lib.core.utils import atomic_write
from lib.llm.base import BaseLLM, accepted

logger = logging.getLogger(__name__)

VERSION = 7             # bump on any prompt/schema change: invalidates every cached call


def _hash(*parts) -> str:
    return hashlib.sha256(json.dumps([VERSION, *parts], ensure_ascii=False, sort_keys=True,
                                     default=str).encode()).hexdigest()


_local = threading.local()


def _fresh_calls() -> int:
    """Cache misses so far in this thread: a unit whose count did not move came from the cache."""
    return getattr(_local, 'misses', 0)


def _dur(seconds: float) -> str:
    return f"{int(seconds // 3600)}h{int(seconds % 3600 // 60):02d}m" if seconds >= 3600 else \
        f"{int(seconds // 60)}m{int(seconds % 60):02d}s"


class Progress:
    """Logs `[stage done/total · elapsed · ETA]` as units finish; the ETA rate counts only units that
    called the model (cache hits are instant and marked 💾)."""

    def __init__(self, stage: str, total: int):
        self.stage, self.total, self.done, self.fresh = stage, total, 0, 0
        self.start, self.lock = time.monotonic(), threading.Lock()

    def run(self, fn, describe):
        """Run fn() in this thread, log describe(result) (under the lock: it may update shared state)."""
        before = _fresh_calls()
        result = fn()
        cached = _fresh_calls() == before
        with self.lock:
            self.done += 1
            self.fresh += not cached
            elapsed = time.monotonic() - self.start
            eta = _dur(elapsed / self.fresh * (self.total - self.done)) if self.fresh else '?'
            logger.info(f"  [{self.stage} {self.done}/{self.total} · {_dur(elapsed)} · ETA {eta}] "
                        f"{'💾 ' if cached else ''}{describe(result)}")
        return result


_MISS = object()


def _cache_get(path: Path, key: str):
    """The result cached at path for key, else _MISS."""
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data.get('key') == key:
                return data['result']
        except (ValueError, KeyError) as e:
            logger.warning(f"  ⚠️  {path}: unreadable cache ({e}) — recomputing")
    return _MISS


def _cache_put(path: Path, key: str, result) -> None:
    """Store result for key; a None or partial result is not stored."""
    if result is not None and not (isinstance(result, dict) and result.get('partial')):
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, json.dumps({'key': key, 'result': result}, ensure_ascii=False, indent=1))


def _cached(path: Path, key: str, compute, force: bool):
    """Return the cached result for key, else compute and store it (a None or partial result is not stored)."""
    if not force and (hit := _cache_get(path, key)) is not _MISS:
        return hit
    _local.misses = _fresh_calls() + 1
    result = compute()
    _cache_put(path, key, result)
    return result


MAX_REPLY_TOKENS = 32_000  # a whole chapter or a batch replies in ~12k; a looping model stops here, not at 100k
# Thinking cap on top of the reply budget. Measured 2026-11-25, nemotron-3.5-super-vl:free: uncapped it spent all
# 16k tokens thinking (empty or cut-off replies, half the chunks lost); 3-4k gave whole, correct replies. A model
# that thinks past it (Gemini) is asked again with the overspend added: OpenRouterLLM._post_capped.
REASONING_TOKENS = 4_000

ASK_ATTEMPTS = 2  # an unusable reply is a bad sample more often than a bad prompt: one more draw


def _ask(llm: BaseLLM, prompt: str, schema: dict, max_tokens: int = MAX_REPLY_TOKENS) -> dict | None:
    """One structured call, drawn again once when the reply is unparseable (truncated, or a model looping on one
    line); still unusable → None, logged: this unit fails, not the whole build. HTTP errors still propagate."""
    kwargs = accepted(llm.make_json, max_tokens=max_tokens, reasoning_tokens=REASONING_TOKENS)
    for attempt in range(1, ASK_ATTEMPTS + 1):
        try:
            return llm.make_json(prompt, schema, **kwargs)
        except (ValueError, RuntimeError) as e:  # json.JSONDecodeError is a ValueError
            logger.error(f"  ❌ unusable reply {attempt}/{ASK_ATTEMPTS} ({type(e).__name__}): {str(e)[:120]}")
    return None
