"""Ceiling height of a room: stated, or raised by its rake."""
import re

from lib.core.prompts import RAKE_HEADROOM_M
from lib.studio.geometry.rooms.raked_floor import rake_top_m

# web/index.js:1123 uses 3.0 m when a description gives no ceiling height.
FALLBACK_ROOM_HEIGHT_M = 3.0
# Accepted ceiling heights: a concert hall, cathedral nave or hangar is 15–40 m.
ROOM_HEIGHT_RANGE_M = (1.5, 40.0)

_CEILING_PATTERNS = (
    re.compile(r'(\d+(?:\.\d+)?)\s*m(?:eters?)?\s+(?:ceiling|high|height)', re.I),
    re.compile(r'ceiling\s*(?:height)?\s*[:=]?\s*(\d+(?:\.\d+)?)\s*m(?:eters?)?', re.I),
    # "a double-height 6m ceiling", "The ceiling is a double-height 6m"
    re.compile(r'double[- ]height\s+(\d+(?:\.\d+)?)\s*m(?:eters?)?', re.I),
    re.compile(
        r'ceiling\s+is\s+(?:a\s+)?(?:double[- ]height\s+)?(\d+(?:\.\d+)?)\s*m(?:eters?)?',
        re.I,
    ),
)


def resolve_room_height_m(anchor_points: dict, visual_desc: str = '') -> tuple[float, str]:
    """Return (ceiling_height_m, source) from anchors or the room description; never under RAKE_HEADROOM_M over a
    raked top row (Eagan's lecture theatre was planned 4.2 m high over eight rows)."""
    height, source = _stated_height_m(anchor_points, visual_desc)
    if (top := rake_top_m(anchor_points) + RAKE_HEADROOM_M) > height + 1e-9 and top > RAKE_HEADROOM_M:
        return top, f'raked rows: top row + {RAKE_HEADROOM_M:g} m'
    return height, source


def _stated_height_m(anchor_points: dict, visual_desc: str) -> tuple[float, str]:
    explicit = anchor_points.get('room_height_m')
    if isinstance(explicit, (int, float)) and ROOM_HEIGHT_RANGE_M[0] <= explicit <= ROOM_HEIGHT_RANGE_M[1]:
        return float(explicit), 'anchor_points.room_height_m'
    if (value := ceiling_stated_m(visual_desc)) is not None:
        return value, 'visual_desc ceiling phrase'
    return FALLBACK_ROOM_HEIGHT_M, '3.0 m fallback (web viewer constant)'


def ceiling_stated_m(text: str) -> float | None:
    """The first ceiling height a description states within ROOM_HEIGHT_RANGE_M; None when it states none."""
    for pattern in _CEILING_PATTERNS:
        if (match := pattern.search(text or '')) and ROOM_HEIGHT_RANGE_M[0] <= (value := float(match[1])) <= ROOM_HEIGHT_RANGE_M[1]:
            return value
    return None
