"""Limits a style's config.json sets once per run; load_project applies them, blocking and panel_lint read them."""
from lib.core.prompts import DIALOGUE_WORDS, captions_on, dialogue_words  # noqa: F401 (the default cap)

# Subject size (m) a tight scale fits across the frame's short side: a portrait frame's width, a landscape frame's
# height. One table cut a 16:9 CU at the chin, so each orientation has its own; config.json
# blocking.scale_frame_m.{portrait,landscape} overrides them per style (configure()).
SCALE_FRAME_M = {'ECU': 0.14, 'CU': 0.32, 'MCU': 0.5, 'MS': 0.8}  # portrait: CU to the collarbones
SCALE_FRAME = {'portrait': dict(SCALE_FRAME_M),
               'landscape': {'ECU': 0.26, 'CU': 0.6, 'MCU': 0.8, 'MS': 1.05}}  # to the chin/collarbones/mid-chest/waist
CAPTIONS = True


def configure(config: dict | None) -> None:
    """Apply a style's blocking.scale_frame_m.{portrait,landscape}, dialogue.max_words_per_line ({{DIALOGUE_WORDS}})
    and captions ({{REVEAL_REACTION}}) (config.json, custom_prompts/ wins)."""
    global DIALOGUE_WORDS, CAPTIONS
    for side, table in (((config or {}).get('blocking') or {}).get('scale_frame_m') or {}).items():
        if side in SCALE_FRAME:
            SCALE_FRAME[side].update({k: float(v) for k, v in table.items() if k in SCALE_FRAME[side]})
    DIALOGUE_WORDS, CAPTIONS = dialogue_words(config), captions_on(config)
