"""OpenRouter's Image API listing (GET /api/v1/images/models; for people, openrouter.ai/<model>/llms.txt): which image
models the Image API serves and the parameters each accepts. A listed model goes straight to the Image API: the
chat-first guess sent every seedream render twice, once to a chat endpoint that 404s, with all its refs."""
import json
import logging
import time
from pathlib import Path

import requests

from lib.core.utils import atomic_write

logger = logging.getLogger(__name__)

LISTING_URL = "https://openrouter.ai/api/v1/images/models"
CACHE = Path.home() / '.cache' / 'ai-microdrama-factory' / 'openrouter-image-models.json'
TTL_S = 24 * 3600
# Listed, but also served on chat, where every run so far rendered them: moving them waits on a side-by-side render.
CHAT_FIRST = frozenset({'google/gemini-nano-banana-2.1', 'google/gemini-nano-banana-3',
                        'google/gemini-3.1-flash-image-preview'})
ALWAYS_SENT = ('model', 'prompt')

_listing: dict[str, dict] | None = None


def _fetch(url: str) -> list | None:
    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        return resp.json()['data']
    except (requests.RequestException, ValueError, KeyError) as e:
        logger.warning(f"⚠️  OpenRouter model listing {url} unavailable ({e})")
        return None


def cached(url: str, cache: Path) -> list | None:
    """An OpenRouter listing's `data`, fetched at most daily; a stale copy when the fetch fails, else None."""
    fresh = cache.exists() and time.time() - cache.stat().st_mtime < TTL_S
    data = None if fresh else _fetch(url)
    if data is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(cache, json.dumps(data))
    elif cache.exists():
        try:
            data = json.loads(cache.read_text(encoding='utf-8'))
        except ValueError:
            data = None
    return data


def listing() -> dict[str, dict]:
    """{model id: supported_parameters} from the cached listing, else {}."""
    global _listing
    if _listing is not None:
        return _listing
    data = cached(LISTING_URL, CACHE)
    _listing = {e['id']: e.get('supported_parameters') or {} for e in data or [] if isinstance(e, dict) and 'id' in e}
    if not _listing:
        logger.warning("⚠️  No image model listing: image models go to chat first, the Image API on a 404")
    return _listing


def base_id(model: str) -> str:
    """'google/gemini-nano-banana-3:floor' → 'google/gemini-nano-banana-3'."""
    return model.split(':', 1)[0]


def image_api_first(model: str) -> bool:
    return (m := base_id(model)) in listing() and m not in CHAT_FIRST


def _pixels(resolution: str) -> float:
    return float(resolution[:-1]) * 1000 if resolution.upper().endswith('K') else float(resolution)


def _nearest(value: str, values: list[str]) -> str | None:
    try:
        return min(values, key=lambda v: (abs(_pixels(v) - _pixels(value)), _pixels(v)))
    except ValueError:  # a non-numeric value on either side
        return None


def fit(payload: dict, model: str) -> dict:
    """The payload cut to what the model's listing accepts: unlisted parameters are not sent, extra references are
    dropped from the end (the caller orders them by importance), a resolution off the list takes the nearest.
    A model the listing does not know: unchanged."""
    params = listing().get(base_id(model))
    if not params:
        return payload
    out = {}
    for key, value in payload.items():
        spec = params.get(key)
        if key not in ALWAYS_SENT and not isinstance(spec, dict):
            logger.info(f"    {model} does not take {key}: not sent")
            continue
        if key == 'input_references' and isinstance(hi := spec.get('max'), int) and len(value) > hi:
            logger.warning(f"⚠️  {model} takes {hi} reference images: the last {len(value) - hi} dropped")
            value = value[:hi]
        elif spec and spec.get('type') == 'enum' and value not in (values := spec.get('values') or []):
            fixed = _nearest(value, values) if key == 'resolution' else None
            logger.warning(f"⚠️  {model} takes {key} {values}: {value!r} "
                           + (f"sent as {fixed!r}" if fixed else "not sent"))
            if fixed is None:
                continue
            value = fixed
        out[key] = value
    return out
