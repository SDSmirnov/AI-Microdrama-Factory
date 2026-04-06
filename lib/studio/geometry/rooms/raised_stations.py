"""Roofs, decks and bridges: how high a station stands over its ground."""
import re

from lib.studio.geometry.rooms.flights import STEP_REACH_M, underfoot_m
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.room_models import DEFAULT_HEIGHT_M, classify_object, is_aerial, is_perch, walkable_floor_m

# ---------------------------------------------------------------------------------------------------- raised stations
# Code's convention: z = 0 is the station's floor; a 'ground' object's z is from the ground, station_level_m below.
STATION_LEVEL_MAX_M = 300.0
STOREY_M = 3.0
_DECK_WORDS = re.compile(r'\b(?:deck|roof|rooftop|terrace|balcony|platform|landing|gallery|walkway|bridge|floor)\b')
_RAISED_NAME = re.compile(r'\b(?:roof|rooftop|balcony|terrace|bridge|cliff|ledge)\b')
_STOREYS = re.compile(r'\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)[- ]stor(?:e?y|ies|eys)\b', re.I)
_WORD_NUM = dict(one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10)
_TOUCH_M = 0.3  # decks this close are one floor (a roof beyond a party parapet)
_ROOF_GAP_M = 0.5  # a gutter or chimney between two surfaces of one roof (Opposite-Rooftop: 0.4 m)
_ROOF_PART = re.compile(r'\broof\b')
_NOT_OWN_ROOF = re.compile(r'\b(?:adjacent|neighbou?r(?:ing)?|next door|wall|parapet|balustrade|railing)\b')


def _foot_m(obj: dict, room_h: float) -> float:
    h = obj.get('height_m')
    h = float(h) if isinstance(h, (int, float)) and h > 0 else DEFAULT_HEIGHT_M.get(classify_object(obj), 1.0)
    return float(obj.get('z') or 0.0) * room_h - h / 2


def _box_m(obj: dict, room_m) -> tuple[float, float, float, float]:
    x, y = float(obj.get('x', 0.5)) * room_m[0], float(obj.get('y', 0.5)) * room_m[1]
    hx, hy = float(obj.get('width_x') or 0) * room_m[0] / 2, float(obj.get('depth_y') or 0) * room_m[1] / 2
    return x - hx, y - hy, x + hx, y + hy


def _overlap(a, b, pad: float = 0.0) -> bool:
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def _deck(obj: dict) -> bool:
    """A floor a station can stand on; a high wire over it is walked, never a deck (Sevens.07's cable over the
    View-Primary station made the whole arena a rooftop 14 m up)."""
    return not is_aerial(obj) and (walkable_floor_m(obj) is not None or classify_object(obj) == 'patch' or bool(
        _DECK_WORDS.search(f"{obj.get('id')} {obj.get('label') or ''}".lower().replace('-', ' '))))


def _station_point(anchors: dict) -> tuple[float, float, float, float]:
    room_m, (sx, sy) = anchors['room_m'], anchors['station'][:2]
    return (float(sx) * room_m[0], float(sy) * room_m[1]) * 2


def _under_station(anchors: dict) -> list[dict]:
    point = _station_point(anchors)
    return [o for o in anchors.get('objects', []) if _deck(o) and _overlap(_box_m(o, anchors['room_m']), point)]


def _station_decks(objects: list[dict], anchors: dict, room_h: float) -> list[dict]:
    """The deck under the station at z = 0 and every deck at that height touching it."""
    room_m, point = anchors['room_m'], _station_point(anchors)
    level = [o for o in objects if _deck(o) and abs(_foot_m(o, room_h)) <= STEP_REACH_M]
    decks = [o for o in level if _overlap(_box_m(o, room_m), point)]
    while more := [o for o in level if o not in decks
                   and any(_overlap(_box_m(o, room_m), _box_m(d, room_m), _TOUCH_M) for d in decks)]:
        decks += more
    return decks


def _street_deck_foot(anchors: dict, room_h: float) -> float:
    """Foot of the deck under the station when the anchors put z = 0 on the street below it (Opposite-Rooftop)."""
    if not anchors.get('room_m') or not anchors.get('station'):
        return 0.0
    feet = [_foot_m(o, room_h) for o in _under_station(anchors)]
    return min(feet) if feet and min(feet) > STEP_REACH_M else 0.0


def station_level_m(anchors: dict | None) -> float:
    anchors = anchors or {}
    stated = anchors.get('station_level_m')
    level = _street_deck_foot(anchors, resolve_room_height_m(anchors)[0]) or (
        float(stated) if isinstance(stated, (int, float)) and stated > 0 else 0.0)
    return min(level, STATION_LEVEL_MAX_M)


def _own_roof(obj: dict) -> bool:
    text = f"{obj.get('id')} {obj.get('label') or ''}".lower().replace('-', ' ')
    return bool(_ROOF_PART.search(text)) and not _NOT_OWN_ROOF.search(text)


def roof_box_m(anchors: dict | None) -> tuple[float, float, float, float] | None:
    """(x0, y0, x1, y1) in metres of the deck the station stands on, a rooftop's own roof: not the place's box,
    which reaches across the street to the facades opposite (Sniper-Rooftop: 40 × 55 m around a 7 × 8.2 m roof)."""
    if not (anchors or {}).get('room_m') or not anchors.get('station'):
        return None
    room_m = anchors['room_m']
    boxes = [_box_m(o, room_m) for o in _under_station(anchors)]
    # the building's other roof surfaces beside it: Opposite-Rooftop's station stood on a 1.4 m flat strip before its
    # pitched roof, and every edge camera was set out on the strip; a neighbour's roof is not this one
    roofs = [_box_m(o, room_m) for o in anchors.get('objects', []) if _deck(o) and _own_roof(o)]
    boxes += [r for r in roofs if any(_overlap(r, d, _ROOF_GAP_M) for d in boxes)]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else None


def raised_name(name: str, anchors: dict | None) -> bool:
    """A place or the deck under its station named for a height, with no station level."""
    if not (anchors or {}).get('station') or station_level_m(anchors):
        return False
    texts = [name, *(f"{o.get('id')} {o.get('label') or ''}" for o in _under_station(anchors))]
    return any(_RAISED_NAME.search(t.lower().replace('-', ' ')) for t in texts)


LEDGE_M = 2.0  # rocks or a floor this far up have people on a height, not beside a tall stone


def ledge_issues(anchors: dict) -> list[str]:
    """Standing zones on rocks or a floor planned up in the air with no station level: no floor is modelled there, so
    their people stand on the ground below (Unforgiven's riflemen on the canyon floor under their ledge)."""
    if station_level_m(anchors) or not anchors.get('room_m'):
        return []
    room_m, room_h = anchors['room_m'], resolve_room_height_m(anchors)[0]
    out = []
    for z in anchors.get('zones', []):
        x, y = float(z.get('x', 0.5)) * room_m[0], float(z.get('y', 0.5)) * room_m[1]
        feet = [_foot_m(o, room_h) for o in anchors.get('objects', []) if (is_perch(o) or classify_object(o) == 'patch')
                and _overlap(_box_m(o, room_m), (x, y, x, y))]
        if feet and max(feet) > LEDGE_M and underfoot_m(x, y, anchors, room_m) < LEDGE_M:
            out.append(f"zone {z.get('id')} is {max(feet):.0f} m up with the station on the ground below: put the station "
                       f"up there beside it (station_level_m {max(feet):.0f}, z = 0 that floor), its rocks and zones level "
                       "'station', and what lies below level 'ground'")
    return out


def level_check(name: str, anchors: dict, description: str = '') -> str | None:
    """A warning when the station level is over the description's storeys × STOREY_M (135 for 13.5)."""
    level = station_level_m(anchors)
    if not level or not (m := _STOREYS.search(description or '')):
        return None
    storeys = int(m[1]) if m[1].isdigit() else _WORD_NUM[m[1].lower()]
    if level > (storeys + 1) * STOREY_M:
        return f'{name}: station_level_m {level:g} m is over {storeys} storeys × {STOREY_M:g} m; check it'
    return None


def station_mass(anchors: dict) -> list[dict]:
    """A box from the ground up to each station deck of rebased anchors; under a bridge deck, a slab level / 10."""
    if not (level := anchors.get('station_level_m')):
        return []
    station = [o for o in anchors.get('objects', []) if o.get('level') == 'station']
    out = []
    for deck in _station_decks(station, anchors, resolve_room_height_m(anchors)[0]):
        x0, y0, x1, y1 = _box_m(deck, anchors['room_m'])
        thick = level / 10 if 'bridge' in f"{deck.get('id')} {deck.get('label') or ''}".lower() else level
        out.append({'center_m': [(x0 + x1) / 2, (y0 + y1) / 2, -thick / 2], 'size_m': [x1 - x0, y1 - y0, thick]})
    return out
