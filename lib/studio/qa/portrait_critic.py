"""Portrait QA: a character's reference shows the face its card describes. Panels are judged against the portrait, so a
feature the image model smoothed away there (Billionaire: Alisa's hooked nose) is lost in the whole film."""
import logging
from pathlib import Path

from PIL import Image

from lib.core.schemas import PORTRAIT_QA_SCHEMA, PORTRAIT_TRAITS
from lib.llm.base import BaseLLM

logger = logging.getLogger(__name__)

_HEAD = (0.25, 0.0, 0.75, 0.4)  # of a full-height figure: where its head is, with room to spare
_HEAD_SCALE = 2
_FAINT = {'eyes'}  # a few pixels on a full-height figure: noted, not worth a render


def missing_traits(llm: BaseLLM, png: Path, card: str, look: str = '') -> list[dict] | None:
    """The card's traits the portrait lacks (PORTRAIT_QA_SCHEMA), None when the judge gave no usable answer."""
    prompt = f"""You check a film character's reference portrait against the card it was rendered from. Every later image copies this face, so a feature lost here is lost for good.

CARD:
{card}

CAST LOOK (how attractive the style draws people): {look or 'as the card says'}

List each trait of the card ({', '.join(PORTRAIT_TRAITS)}) that the portrait plainly lacks or contradicts: a hooked nose drawn small and straight, a heavy man drawn fit, a gap between the teeth drawn as a missing tooth, a face twenty years younger. A trait softened as the cast look asks but still recognisable is present. What you cannot see clearly is present. A trait the card does not state is never listed. Ignore clothes, pose, light, and which side of the body a mark is on."""
    try:
        with Image.open(png) as img:
            figure = img.convert('RGB')
        w, h = figure.size
        head = figure.crop((int(_HEAD[0] * w), int(_HEAD[1] * h), int(_HEAD[2] * w), int(_HEAD[3] * h)))
        head = head.resize((head.width * _HEAD_SCALE, head.height * _HEAD_SCALE), Image.LANCZOS)
        reply = llm.analyze_image(image=["# PORTRAIT\n", figure, "\n# ITS HEAD, ENLARGED\n", head], prompt=prompt,
                                  schema=PORTRAIT_QA_SCHEMA)
    except Exception as e:
        logger.warning(f"  ⚠️  portrait not checked: {e}")
        return None
    found = reply.get('missing') if isinstance(reply, dict) else None
    return [m for m in found if isinstance(m, dict) and m.get('trait') in PORTRAIT_TRAITS] if isinstance(found, list) else None


def worth_a_render(missing: list[dict] | None) -> bool:
    return any(m['trait'] not in _FAINT for m in missing or [])


def correction(missing: list[dict]) -> str:
    """The lost traits as render instructions."""
    return ("CORRECTION: an earlier portrait lost these traits; each must be plain to see: "
            + '; '.join(f"{m['trait']}: {m.get('card', '')} (not {m.get('portrait', '')})" for m in missing) + '. ')


def summary(missing: list[dict]) -> str:
    return ', '.join(f"{m['trait']} ({m.get('card', '')})" for m in missing)
