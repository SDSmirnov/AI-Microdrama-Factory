"""OpenRouter's model listing (GET /api/v1/models): which inputs a chat model takes. Anchors are read from the
truth images, and a text-only model answers an image with a 404 ("No endpoints found that support image input")."""
from functools import cache

from lib.llm import image_models

LISTING_URL = "https://openrouter.ai/api/v1/models"
CACHE = image_models.CACHE.with_name('openrouter-models.json')


@cache
def _inputs() -> dict[str, list]:
    return {e['id']: (e.get('architecture') or {}).get('input_modalities') or []
            for e in image_models.cached(LISTING_URL, CACHE) or [] if isinstance(e, dict) and 'id' in e}


def sees_images(model: str) -> bool:
    """False only for a listed model without image input: an unknown model (or no listing) is given the benefit."""
    inputs = _inputs().get(image_models.base_id(model))
    return inputs is None or 'image' in inputs
