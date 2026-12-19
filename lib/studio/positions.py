"""Actor positions in a location's anchor frame (x: image-left→right of the entrance/primary view,
y: entrance→far), from a Pass 1B placement or, for legacy panels, the position text.

The LLM names an anchor and a relation; code computes the metres.
"""
import functools
import json
import logging
import math
import re
from dataclasses import dataclass

from lib.studio.ledger import _room_m, area_of, location_anchors, panel_place, terrain  # noqa: F401  (re-exported)
from lib.studio.room_models import (DEFAULT_CATEGORY, DEFAULT_HEIGHT_M, FLOOR_STANDING, classify_object, is_backless, is_sloped,
                                     is_aerial, is_spot, row_count, tiers, walkable_floor_m)
from lib.studio.blocking import SCREEN_DEVICE
from lib.studio.room_geometry import flight_facing, on_level, underfoot_m, up_a_level
from lib.studio import seating
from lib.studio.vehicle_geometry import SEATS

log = logging.getLogger(__name__)

RELATIONS = ('at', 'on', 'in-front-of', 'behind', 'left-of', 'right-of', 'beside')
POSTURES = ('standing', 'seated', 'lying', 'kneeling', 'crouching')
HEAD_Z = {'standing': 1.6, 'seated': 1.2, 'kneeling': 1.0, 'crouching': 0.9, 'lying': 0.35}
_SITTABLE = {'chair', 'bench', 'sofa', 'bed'}
_SURFACES = frozenset({'sidewalk', 'patch'})  # ground one stands on: 'at [right-sidewalk]' is on it, not beside it
_WORKTOPS = frozenset({'table', 'counter'})
# 'across the table from Janet', 'opposite her at [f-janets-table]': seated on the table's other side from that person
_ACROSS = re.compile(r'\b(?:across|opposite)\b', re.I)
_ACROSS_M = 0.25  # a sitter's hips beyond the table's edge
# a seat's end by the room's ends, not an anchor: 'at its entrance end', 'at the far end of the couch' (Sevens S6P2)
_ROOM_END = re.compile(r'\b(entrance|door|near|front|far|back)[- ]end\b', re.I)
_GAP_M = 0.35        # standing clearance from furniture
_PERSONAL_M = 0.45   # minimum distance between two people
_MARGIN_M = 0.25     # distance kept from the location bounds
_BODY_CLEAR_M = 0.3  # a body's half depth: its spot keeps this far from a solid (Sniper S1P5 crouched 0.12 m off a
                     # parapet, half his body in the wall)
_ALONG_M = 3.0       # looking at what one stands on: the point this far ahead along one's facing
_SEAT_TURN_DEG = 60.0  # beyond it a seated person would sit sideways; the eyeline turns the rest
_SEAT_M = 0.6  # one seat of a bench, sofa or row of chairs: 'the left seat' is the end seat's centre
_SEAT_GAP_M = 0.25  # a chair pulled in: its sitter's centre this far off the table edge
_SEAT_INSET_M = 0.2  # a body sharing a seat sits this far inside its edge
_HEAD_INSET_M = 0.3  # a head lying on a bed or sofa: this far in from its head end (the body runs back from it)
_SIDE_M = 0.6  # 'on Martin's left': one seat's width from him
# 'the left-wall seat of [operator-chairs]', 'the right end of [bench]', 'the middle seat': image-left/right of the
# entrance view, as left-of/right-of (Lincor S1: everyone 'on' a 3.2 m row of chairs sat at its centre)
_SEAT_SIDE = re.compile(r'\b(?:image-)?(left|right|cent(?:er|re)|middle)(?:most|[- ](?:wall|hand))?[- ]'
                        r'(?:seat|chair|end|place|cushion|station|position)s?\b', re.I)
_CARRY_REACH_M = 0.25  # a carried person lies this far in front of the carrier's body axis
_CARRY_FLOOR_M = 0.85  # ... and this high: a lying head at 1.2 m, across the carrier's forearms
# Being carried, said of the one carried (the carrier is "cradling", "carrying"): "cradled in his arms", "the bridal carry"
_CARRIED = re.compile(r'\b(?:cradled|carried|in (?:his|her|their) arms|bridal carry|piggyback|'
                      r'slung over (?:his|her|their) shoulders?|held aloft)\b', re.I)
# 'on the lower treads', 'climbing', 'top landing'; not 'angled up toward the landing'
_WORDS = r'(?:the\s+)?(?:(?!(?:toward|towards|to|at|from|over|into|onto)\b)\w+\s+){0,2}'
_FLIGHT = r'(?:treads?|steps?|stairs?|staircase|stairway|flight)\b'
_ON_FLIGHT = re.compile(rf'\b(?:climb|ascend|descend)\w*|\btop landing\b|\b(?:on|onto)\s+{_WORDS}(?:{_FLIGHT}|landing\b)'
                        rf'|\bup\s+{_WORDS}{_FLIGHT}', re.I)
_CLIMBING = re.compile(rf'\b(?:climb|ascend)\w*|\bup\s+{_WORDS}{_FLIGHT}', re.I)
# '…, back to Groom', 'with her back turned to him', 'away from her', 'back to [front-brick-parapet]'; not 'walks back to Groom'
_TURNED_AWAY = re.compile(r'(?:(?:^|[,;(])\s*|\bwith\s+(?:(?:his|her|their)\s+)?)backs?\s+(?:turned\s+)?to\s+\[?([\w-]+)'
                          r'|\b(?:away|turn(?:s|ed|ing)?)\s+from\s+\[?([\w-]+)', re.I)
# out of frame and out of the place: 'outside Modern-Living-Room', 'beyond [exit-doorway]', 'in the outer hallway'
# 'on the hallway side of [exit-door]' (WWIMF S2P4-6) is out of the room, though it names the door
_OFFSTAGE = re.compile(r'\b(?:outside|beyond)\b|\b(?:in|into|along|down|on)\s+the\s+(?:outer\s+)?(?:hallway|corridor|street|stairwell)\b',
                       re.I)
# gone from the place whatever in_frame says (Sevens S1P8: 'cab departed, not in scene' kept its anchor, drawn on it)
_DEPARTED = re.compile(r'\bnot\s+in\s+(?:the\s+)?scene\s*(?:[,.;)]|$)|\b(?:departed|has\s+left|left\s+the\s+(?:scene|place))\b'
                       r'|^\W*gone\b', re.I)
# "his reflection in [full-length-mirror]", "her eyes in the mirror": looking into the mirror, not at the person
_REFLECTION = re.compile(r'\breflect\w*|\bin (?:the |a )?\[?[\w-]*mirror', re.I)
_STOP = {'the', 'a', 'an', 'of', 'on', 'at', 'in', 'to', 'by', 'near', 'and', 'with', 'his', 'her', 'its', 'their'}
_RELATION_TEXT = (
    ('in-front-of', r'\bin front of\b'), ('behind', r'\bbehind\b'),
    ('left-of', r'\b(?:to the )?(?:image-)?left(?: side)? of\b'), ('right-of', r'\b(?:to the )?(?:image-)?right(?: side)? of\b'),
    ('beside', r'\b(?:beside|next to|alongside)\b'), ('on', r'\b(?:on|in|onto) the\b'),
)
# 'in a stationary taxi … at the [street-curb]': inside a vehicle, not standing at the anchor
IN_VEHICLE = re.compile(r'\b(?:in|inside|into)\s+(?:an?\s+|the\s+|his\s+|her\s+|their\s+)?(?:\w+\s+){0,2}'
                         r'(?:taxi|cab|car|suv|van|truck|limo(?:usine)?|bus|sedan|vehicle)\b', re.I)
# 'sprawled' alone is lounging ('sprawled indolently on [leather-sofa] with one leg crossed': seated, S2P2 laid the
# Groom inside the sofa); sprawled flat or on the floor is lying
# Sniper S4P1's corpse got 'face toward the camera; eyeline … at Republican-Sniper'
_FACE_DOWN = re.compile(r'\b(?:prone|face[- ]?down|on (?:his|her|their) (?:stomach|front|belly))\b', re.I)
_LIMP = re.compile(r'\b(?:dead|corpse|lifeless|unconscious|killed)\b', re.I)
_POSTURE_TEXT = (('lying', r'\b(?:lying|lies|lie down|in bed|sprawled\s+(?:flat|face|on\s+(?:the|his|her|their)\s+'
                           r'(?:floor|ground|back|stomach|bed)))\b'),
                 ('seated', r'\b(?:seated|sitting|sits|sat)\b'),
                 ('kneeling', r'\bkneel'), ('crouching', r'\b(?:crouch|squat)'),
                 ('standing', r'\b(?:standing|stands|stood)\b'))


@dataclass(frozen=True)
class Pose:
    x: float            # normalized, anchor frame
    y: float
    facing_deg: float   # anchor convention: 0 = toward the entrance (y=0), 90 = toward image-right (x=1)
    posture: str
    anchor: str | None
    source: str         # placement | text | None when guessed
    floor_m: float = 0.0       # standing on stairs, a landing, a stage: the height of what is underfoot
    looks_at: str | None = None  # the person resolve turned them toward; '' = a landmark; None = not resolved
    landmark: tuple[float, float] | None = None  # normalized point of the landmark they look at
    carried_by: str | None = None  # in someone's arms: lying across their front at carrying height
    face_down: bool = False
    body_deg: float | None = None  # lying: where the head end points, when not where the face looks (_beside)
    rides: str = ''  # seated in a car seen from the street: 'in Taksi's rear right seat' (room_blocking.riders)

    @property
    def axis_deg(self) -> float:
        """A lying body's head end, from the hip spot: its own axis, else its facing."""
        return self.facing_deg if self.body_deg is None else self.body_deg

    def metres(self, room_m) -> tuple[float, float]:
        return self.x * room_m[0], self.y * room_m[1]

    @property
    def head_z(self) -> float:
        return HEAD_Z[self.posture] + self.floor_m

    def as_dict(self, room_m) -> dict:
        xm, ym = self.metres(room_m)
        return {'x': round(self.x, 3), 'y': round(self.y, 3), 'x_m': round(xm, 2), 'y_m': round(ym, 2),
                'facing_deg': round(self.facing_deg), 'posture': self.posture, 'anchor': self.anchor, 'source': self.source,
                **({'floor_m': round(self.floor_m, 2)} if self.floor_m else {}),
                **({'carried_by': self.carried_by} if self.carried_by else {}),
                **({'face_down': True} if self.face_down else {}),
                **({'body_deg': round(self.body_deg)} if self.body_deg is not None else {})}


def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r'[^a-z0-9]+', (text or '').lower()) if t and t not in _STOP}


def match_anchor(text: str, anchors: dict, strict: bool = False) -> dict | None:
    """Exact id, else the anchor whose id words best cover the text ('chair on street side of key table')."""
    items = [*anchors.get('objects', []), *anchors.get('zones', [])]
    key = re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-')
    exact = next((i for i in items if i.get('id') == key), None)
    if exact:
        return exact
    words = _tokens(text)
    best, best_score = None, 0.75 if strict else 0.6
    for item in items:
        target = _tokens(item.get('id', '')) or _tokens(item.get('label', ''))
        score = len(words & target) / len(target) if target else 0
        if score > best_score or (best and score == best_score and len(target) > len(_tokens(best.get('id', '')))):
            best, best_score = item, score
    return best


def _stated_posture(text: str) -> str | None:
    """The first posture the text states: a pose opening 'standing over the seated…' is not seated."""
    hits = [(m.start(), posture) for posture, pattern in _POSTURE_TEXT
            for m in [re.search(pattern, text, re.I)] if m]
    return min(hits)[1] if hits else None


def _posture(text: str) -> str:
    return _stated_posture(text) or 'standing'


def _relation(text: str, anchor_start: int) -> str:
    """The relation word closest before the anchor mention."""
    head = text[:anchor_start].lower() if anchor_start >= 0 else text.lower()
    hits = [(m.end(), rel) for rel, pattern in _RELATION_TEXT for m in re.finditer(pattern, head)]
    return max(hits)[1] if hits else 'at'


def legacy_placement(actor: dict, anchors: dict, others: list[str]) -> dict | None:
    """Placement parsed from the position text: '[anchor]' mentions, then actor-relative phrases."""
    text = actor.get('position') or ''
    posture = _posture(f"{text} {actor.get('pose', '')}")
    found = [(m, item) for m in re.finditer(r'\[([^\]]+)\]', text) if (item := match_anchor(m[1], anchors))]
    if posture in ('seated', 'lying'):  # 'seated at the [table], in the [chair]' sits on the chair
        found.sort(key=lambda hit: classify_object(hit[1]) not in _SITTABLE)
    if found:
        m, item = found[0]
        return {'anchor': item['id'], 'relation': _relation(text, m.start()), 'target': '', 'posture': posture}
    for name in others:
        found = re.search(re.escape(name.split('-')[-1]) if '-' in name else re.escape(name), text, re.I)
        if found:
            return {'anchor': '', 'relation': _relation(text, found.start()), 'target': name, 'posture': posture}
    item = match_anchor(text, anchors, strict=True)
    if item:
        return {'anchor': item['id'], 'relation': _relation(text, -1), 'target': '', 'posture': posture}
    return None


def _named_seat(actor: dict, placement: dict, anchors: dict) -> dict:
    """A seated placement on a zone or a non-seat while the Pass 1A position seats them on a named seat: on that
    seat. 'seated on [guo-improvised-seat-case] at [workstation-floor-zone]' placed at the zone put Guo straight
    behind Chen's chair, on one line with him (CRAB S2)."""
    if placement.get('target') or placement.get('posture') not in ('seated', 'lying'):
        return placement
    item = match_anchor(placement.get('anchor', ''), anchors)
    if item and classify_object(item) in _SITTABLE and not any(item is z for z in anchors.get('zones', [])):
        return placement
    text, prev = actor.get('position') or '', 0
    for m in re.finditer(r'\[([^\]]+)\]', text):
        seat = match_anchor(m[1], anchors, strict=True)
        # 'on the [area-rug] … away from the [couch]' named the couch as a landmark, not his bed (Sevens.07 S7P20)
        away, prev = _AWAY_FROM.search(text, prev, m.start()), m.end()
        if seat and seat is not item and classify_object(seat) in _SITTABLE and not away \
                and not any(seat is z for z in anchors.get('zones', [])) and _relation(text, m.start()) in ('on', 'at', 'in'):
            return {**placement, 'anchor': seat['id'], 'relation': 'on'}
    return placement


_AWAY_FROM = re.compile(r'\b(?:from|toward|towards|beyond|past|across|between|near|beside|behind)\b', re.I)


def _unit(vx: float, vy: float) -> tuple[float, float]:
    n = math.hypot(vx, vy) or 1.0
    return vx / n, vy / n


def _footprint(obj: dict, room_m) -> tuple[float, float]:
    return max(0.0, float(obj.get('width_x') or 0)) * room_m[0], max(0.0, float(obj.get('depth_y') or 0)) * room_m[1]


def _flush_side(obj: dict) -> tuple[float, float] | None:
    """Into the place, for a thin thing flush with one of its sides (a facade, a wall panel): it can face nothing
    else. Sevens.07's street planned its right facades at 180°, along the street; 'in front of' one slid along the
    wall and three people stood in a line at the kerb of the buildings."""
    x, y, wx, dy = (float(d if obj.get(k) is None else obj[k]) for k, d in
                    (('x', .5), ('y', .5), ('width_x', 0), ('depth_y', 0)))
    sides = (((1, 0), x - wx / 2 <= .01 and dy > wx), ((-1, 0), x + wx / 2 >= .99 and dy > wx),
             ((0, 1), y - dy / 2 <= .01 and wx > dy), ((0, -1), y + dy / 2 >= .99 and wx > dy))
    return next((v for v, flush in sides if flush), None)


def _facing_vec(obj: dict, toward_centre: tuple[float, float], anchors: dict | None = None) -> tuple[float, float]:
    if inward := _flush_side(obj):
        return inward
    deg = flight_facing(obj, anchors) if anchors is not None else obj.get('facing_degrees_y')
    if isinstance(deg, (int, float)) and deg >= 0:
        rad = math.radians(deg)
        return math.sin(rad), -math.cos(rad)
    return toward_centre


def _offset(relation: str, base: tuple[float, float], extent: tuple[float, float], front: tuple[float, float],
            centre: tuple[float, float], distance: float | None) -> tuple[float, float]:
    """Point at `relation` of a base with half-extents (along x, along y)."""
    bx, by = base
    if relation in ('left-of', 'right-of', 'beside'):
        sign = -1 if relation == 'left-of' else 1 if relation == 'right-of' else (1 if centre[0] >= bx else -1)
        return bx + sign * (extent[0] + (distance or 0.5)), by
    if relation in ('in-front-of', 'behind'):
        fx, fy = front if relation == 'in-front-of' else (-front[0], -front[1])
        reach = abs(fx) * extent[0] + abs(fy) * extent[1]
        return bx + fx * (reach + (distance or 0.6)), by + fy * (reach + (distance or 0.6))
    cx, cy = _unit(centre[0] - bx, centre[1] - by)  # 'at': the side facing the open floor
    # to the footprint's edge along that way: the sum of both half-extents put a seat at a long table 2 m out in the
    # road, off its corner (Shekley S2P2)
    reach = min((e / abs(c) for e, c in zip(extent, (cx, cy)) if abs(c) > 1e-9), default=0.0)
    return bx + cx * (reach + (distance or _GAP_M)), by + cy * (reach + (distance or _GAP_M))


def _stated_direction(actor: dict, placement: dict, anchors: dict, room_m) -> tuple[float, float] | None:
    """The point the position text sends this actor toward, away from their placement target: 'about 1m toward
    [inner-double-doors] from Bride' (or 'from him'). Only a target-relative depth placement carries one; a sideways
    phrase ('10cm toward the facade from him') belongs to another axis."""
    target = placement.get('target')
    if placement.get('relation') not in ('in-front-of', 'behind') or not target:
        return None
    text = actor.get('position') or ''
    who = rf'(?:{re.escape(target)}|him|her|them)\b'
    m = re.search(rf'\btoward\s+\[([^\]]+)\]\s+from\s+{who}', text, re.I) \
        or re.search(rf'\bfrom\s+{who}\s+toward\s+\[([^\]]+)\]', text, re.I)  # '20m from High-Wire-Duelist toward […]'
    if not m or not (item := match_anchor(m[1], anchors, strict=True)):
        return None
    return float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]


_WALKED = re.compile(r'\b(\d+(?:\.\d+)?)\s*m\s+(?:toward\s+\[(?P<to>[^\]]+)\]\s+from\s+\[(?P<at>[^\]]+)\]'
                     r'|from\s+\[(?P<at2>[^\]]+)\]\s+toward\s+\[(?P<to2>[^\]]+)\])', re.I)
# '[right-facade-01-cafe]', or in words up to the clause's end: 'the cafe facade' (Sevens.07 S4 sat Janet with her
# back to the street, the text's 'against the cafe facade, facing the passing sidewalk' unread)
_NAMED = r'(?:the\s+)?(?:\[([^\]]+)\]|([a-z][a-z -]{2,40}?)(?=\s*(?:[,;.]|$)))'
_FACING = re.compile(rf'\bfacing\s+{_NAMED}', re.I)
_CHEST_TOWARD = re.compile(rf'\btowards?\s+{_NAMED}', re.I)
_BACK_TO = re.compile(rf'\b(?:against|away from|(?:his|her|their) back to)\s+{_NAMED}', re.I)


def _said(m: re.Match | None, anchors: dict) -> dict | None:
    """The anchor a _NAMED match names: its [id], else the one whose id and label hold every word said, two at least
    ('the table' is any table), fewest words first ('cafe facade': right-facade-01-cafe, not its gap)."""
    if not m:
        return None
    if m[1]:
        return match_anchor(m[1], anchors, strict=True)
    words = _tokens(m[2])
    held = [(len(_tokens(i.get('id', ''))), n, i)
            for n, i in enumerate([*anchors.get('objects', []), *anchors.get('zones', [])])
            if len(words) > 1 and words <= _tokens(i.get('id', '')) | _tokens(i.get('label', ''))]
    return min(held, key=lambda h: h[:2])[2] if held else None


def _walked(actor: dict, anchors: dict, room_m) -> tuple[float, float] | None:
    """'1m toward [janets-table] from [right-lamppost-near-cafe]' ('10m from [near-tower] toward [far-tower]'): that
    point, in metres; None unsaid."""
    if not (m := _WALKED.search(actor.get('position') or '')):
        return None
    ends = [match_anchor(m[k] or m[f'{k}2'], anchors, strict=True) for k in ('to', 'at')]
    if not all(ends):
        return None
    (ax, ay), (bx, by) = ((float(o.get('x', 0.5)) * room_m[0], float(o.get('y', 0.5)) * room_m[1]) for o in ends)
    u = _unit(ax - bx, ay - by)
    return bx + u[0] * float(m[1]), by + u[1] * float(m[1])


def _faced(actor: dict, anchors: dict, room_m, at: dict | None = None) -> tuple[float, float] | None:
    """The point of the anchor the position text has them facing ('facing [roadway]'), else the one their chest turns
    toward ('away from [facade], toward [far-side]'), else, at an anchor, the point beyond it away from the one their
    back is to ('seated at [f-janets-table] against [right-facade-01-cafe]', Sevens.07 S3P5), in metres."""
    item = _said(_FACING.search(actor.get('position') or ''), anchors) \
        or _said(_CHEST_TOWARD.search(actor.get('chest_direction') or ''), anchors)
    if item:
        return float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]
    wall = _said(_BACK_TO.search(actor.get('position') or ''), anchors) \
        or _said(_BACK_TO.search(actor.get('chest_direction') or ''), anchors)
    if not at or not wall:
        return None
    bx, by = float(at.get('x', 0.5)) * room_m[0], float(at.get('y', 0.5)) * room_m[1]
    (wx, wy), (hx, hy) = ((float(wall.get('x', 0.5)) * room_m[0], float(wall.get('y', 0.5)) * room_m[1]),
                          (h / 2 for h in _footprint(wall, room_m)))
    nx, ny = min(wx + hx, max(wx - hx, bx)), min(wy + hy, max(wy - hy, by))  # the wall's nearest point: its normal
    return 2 * bx - nx, 2 * by - ny


def _own_words(actor: dict, names: list[str]) -> str:
    """Position and pose minus clauses naming someone else ('…, Bride on the lower treads')."""
    text = f"{actor.get('position') or ''}, {actor.get('pose') or ''}"
    others = [n for n in names if n != actor.get('name')]
    return ', '.join(c for c in re.split(r'[,;]', text) if not any(names_person(n, c.lower()) for n in others))


def _stated_relation(placement: dict, words: str, anchors: dict) -> str | None:
    """`on` for `at` stairs or a ramp whose text puts the person on it."""
    relation = placement.get('relation')
    if relation != 'at' or placement.get('target'):
        return relation
    item = match_anchor(placement.get('anchor', ''), anchors)
    return 'on' if item is not None and is_sloped(item) and _ON_FLIGHT.search(words) else relation


@dataclass
class _Spot:
    x: float
    y: float
    anchor: str | None
    face: tuple[float, float]
    sits: bool           # on the anchor's seat: furniture does not push them off
    floor_m: float = 0.0
    seat: tuple[float, float] | None = None  # the seat's facing: a seated body turns from it by _SEAT_TURN_DEG at most
    edge: bool = False   # the seat is a bed's edge, its facing code's: no stated facing to blame
    body: tuple[float, float] | None = None  # lying on furniture: toward the head end; the face turns on its own


def _place(p: dict, anchors: dict, room_m, placed: dict[str, _Spot]) -> _Spot | None:
    """Where a placement puts a person; None when its anchor/target is unknown. A zone is a standing spot: 'at' or
    'on' it is its point. 'on' stairs, a landing or a stage stands on it, raised; 'at' them stands beside."""
    w, d = room_m
    centre = (w / 2, d / 2)
    relation = p.get('relation') if p.get('relation') in RELATIONS else 'at'
    distance = p.get('distance_m') if isinstance(p.get('distance_m'), (int, float)) and p['distance_m'] > 0 else None
    target = placed.get(p.get('target') or '')
    if target and (table := match_anchor(p.get('across') or '', anchors, strict=True)):
        # across the table from them (Sevens S3P4: 'on the street side of [f-janets-table], across the table' read as
        # sitting on it, inside its top)
        tx, ty = float(table.get('x', 0.5)) * w, float(table.get('y', 0.5)) * d
        out = _unit(tx - target.x, ty - target.y)
        fw, fd = _footprint(table, room_m)
        reach = abs(out[0]) * fw / 2 + abs(out[1]) * fd / 2 + _ACROSS_M
        return _Spot(tx + out[0] * reach, ty + out[1] * reach, table['id'], (-out[0], -out[1]), False, target.floor_m)
    if target:
        if toward := p.get('toward'):
            face = _unit(toward[0] - target.x, toward[1] - target.y)
            reach = abs(face[0]) * 0.2 + abs(face[1]) * 0.2
            point = (target.x + face[0] * (reach + (distance or 0.6)),
                     target.y + face[1] * (reach + (distance or 0.6)))
        elif side := p.get('side'):  # on the target's own left or right (prompts.NEAR_SIDE)
            r = seating.right_of(target.seat or target.face)
            point = (target.x + r[0] * side * (distance or _SIDE_M), target.y + r[1] * side * (distance or _SIDE_M))
        else:
            point = _offset(relation, (target.x, target.y), (0.2, 0.2), target.face, centre, distance)
        face = _unit(target.x - point[0], target.y - point[1])
        bed = match_anchor(target.anchor, anchors, strict=True) if target.sits and target.anchor \
            and p.get('posture') in ('seated', 'lying') else None
        fw, fd = _footprint(bed, room_m) if bed else (0.0, 0.0)
        if max(fw, fd) >= 2 * _SEAT_M:  # sat beside someone on a bed or a sofa: on it, not pushed off it by _settle
            bx, by = float(bed.get('x', 0.5)) * w, float(bed.get('y', 0.5)) * d  # (Learning S1P1); an armchair seats one
            k = 0 if fw >= fd else 1  # along its length: 'beside' on a sofa along the depth sat across its cushion,
            off = (point[0] - target.x, point[1] - target.y)  # in front of him (Learning S3P8)
            end = p.get('end')
            if abs(off[k]) < abs(off[1 - k]) or end:
                mid, half, at = (bx, by)[k], (fw, fd)[k] / 2, (target.x, target.y)[k]
                sign = (seating.toward((1.0, 0.0) if k == 0 else (0.0, 1.0), (target.x, target.y), end) if end
                        else 0) or (1 if mid + half - at >= at - mid + half else -1)  # the stated end, else more room
                step = (math.hypot(*off) or _SIDE_M) * sign
                point = (target.x + step, target.y) if k == 0 else (target.x, target.y + step)
            mid, half, at = (bx, by)[k], max(0.0, (fw, fd)[k] / 2 - _SEAT_INSET_M), (target.x, target.y)[k]
            if abs(point[k] - mid) > half >= abs(2 * at - point[k] - mid):  # no cushion on that side of him: the other
                point = (2 * at - point[0], point[1]) if k == 0 else (point[0], 2 * at - point[1])  # (Sevens S7P6)
            point = tuple(min(c + max(0.0, half - _SEAT_INSET_M), max(c - max(0.0, half - _SEAT_INSET_M), v))
                          for v, c, half in zip(point, (bx, by), (fw / 2, fd / 2)))
            return _Spot(*point, target.anchor, face, True, target.floor_m, seat=target.seat)  # turned to them, as on a bed
        on = match_anchor(target.anchor, anchors, strict=True) if target.anchor else None
        fw, fd = _footprint(on, room_m) if on else (0.0, 0.0)
        if on and is_aerial(on) and abs(point[0] - float(on.get('x', 0.5)) * w) <= fw / 2 + _BODY_CLEAR_M \
                and abs(point[1] - float(on.get('y', 0.5)) * d) <= fd / 2:  # along the same wire, not under it
            return _Spot(float(on.get('x', 0.5)) * w, point[1], on['id'], face, True, target.floor_m) if fd >= fw \
                else _Spot(point[0], float(on.get('y', 0.5)) * d, on['id'], face, True, target.floor_m)
        return _Spot(*point, None, face, False, target.floor_m)
    item = match_anchor(p.get('anchor', ''), anchors)
    if not item:
        return None
    base = (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d)
    to_centre = _unit(centre[0] - base[0], centre[1] - base[1])
    fw, fd = _footprint(item, room_m)
    zone = any(item is z for z in anchors.get('zones', [])) or is_spot(item)
    if zone and relation in ('at', 'on'):
        return _Spot(*base, item['id'], to_centre, False)
    if classify_object(item) in _SURFACES and relation in ('at', 'on'):  # on it: where the text walks them, else mid
        x, y = p.get('walked') or base
        hx, hy = (max(0.0, half - _BODY_CLEAR_M) for half in (fw / 2, fd / 2))
        return _Spot(min(base[0] + hx, max(base[0] - hx, x)), min(base[1] + hy, max(base[1] - hy, y)), item['id'],
                     to_centre, False)
    if (faces := p.get('faces')) and p.get('posture') == 'seated' and classify_object(item) in _WORKTOPS \
            and relation in ('at', 'on', 'beside'):  # facing [roadway] at a table: on its far side, the table before them
        k = 0 if abs(faces[0] - base[0]) * fd >= abs(faces[1] - base[1]) * fw else 1
        sign = -1 if (faces[k] - base[k]) > 0 else 1
        half = (fw, fd)[k] / 2
        walls = [s for s in solids(anchors, room_m) if s[0] != item['id']]

        def walled(sg: int, reach: float) -> bool:
            c = base[k] + sg * reach
            return any(abs(c - (s[1], s[2])[k]) < (s[3], s[4])[k] and abs(base[1 - k] - (s[2], s[1])[k]) < (s[4], s[3])[k]
                       for s in walls)

        # a chair pulled in against a wall (Sevens.07: Janet's back to the cafe facade, 0.46 m behind the table); no
        # room even so (the Shekley terrace's tables ran into the cafe facade): the near side, never a wall
        reach = next((half + g for g in dict.fromkeys((distance or 0.5, _SEAT_GAP_M)) if not walled(sign, half + g)),
                     None)
        if reach is None:
            reach = half + (distance or 0.5)
            sign = -sign if not walled(-sign, reach) else sign
        point = list(base)
        point[k] += sign * reach
        return _Spot(*point, item['id'], _unit(base[0] - point[0], base[1] - point[1]), True)
    if relation == 'on' and walkable_floor_m(item) is not None:  # height: _underfoot
        front = _facing_vec(item, to_centre, anchors)  # a flight's foot is its front
        if not is_sloped(item):  # where the text walks them on it ('10m from [near-tower] along a wire'), else mid
            x, y = p.get('walked') or base
            return _Spot(min(base[0] + fw / 2, max(base[0] - fw / 2, x)), min(base[1] + fd / 2, max(base[1] - fd / 2, y)),
                         item['id'], front, True)
        run = abs(front[0]) * fw + abs(front[1]) * fd
        back = run / 2 - (min(distance, run) if distance else run / 2)
        face = (-front[0], -front[1]) if p.get('climbs') else front
        return _Spot(base[0] + front[0] * back, base[1] + front[1] * back, item['id'], face, True)
    sit = classify_object(item) in _SITTABLE and (relation == 'on' or relation in ('at', 'left-of', 'right-of')
                                                  and p.get('posture') in ('seated', 'lying'))
    if sit:  # left/right on a sofa, a bench or a row of chairs: its end seat; lying on a bed or sofa: that half
        seat = _facing_vec(item, to_centre)
        if classify_object(item) == 'bed' and p.get('posture') != 'lying':
            # sat on a bed: on the edge of its open long side, feet on the floor, not mid-mattress facing its foot
            # with the headboard at the back (Learning S1P3: a CU from the foot turned him 90° off the edge)
            out = max((-seat[1], seat[0]), (seat[1], -seat[0]), key=lambda n: n[0] * to_centre[0] + n[1] * to_centre[1])
            inset = (abs(out[0]) * fw + abs(out[1]) * fd) / 2 - _SEAT_INSET_M
            return _Spot(base[0] + out[0] * inset, base[1] + out[1] * inset, item['id'], out, True, seat=out, edge=True)
        if rows := tiers(item)[0]:  # a raked block: onto the named row, else its middle one
            depth = abs(seat[0]) * fw + abs(seat[1]) * fd
            back = depth / 2 - ((rows // 2 if p.get('row') is None else p['row']) + 0.5) * depth / rows
            base = (base[0] + seat[0] * back, base[1] + seat[1] * back)
            fw, fd = (fw, depth / rows) if abs(seat[1]) >= abs(seat[0]) else (depth / rows, fd)
        row = seating.row(seat)  # along the seats, toward image-right (else the far wall)
        # 'the end toward [entrance-door]' holds whichever way the seat runs; image left/right only along x (Learning
        # S5: a sofa along the left wall sat Martin and Daphne both at its centre)
        side = (seating.toward(row, base, p['end']) if p.get('end') else 0) or (
            ({'left-of': -1, 'right-of': 1}.get(relation) or p.get('seat_side', 0)) if abs(row[0]) >= 0.5 else 0)
        if p.get('posture') == 'lying':
            return _lying(item, base, seat, row, side, p.get('lies'), (fw, fd))
        length = abs(row[0]) * fw + abs(row[1]) * fd
        seats = row_count(item) or max(1, round(length / _SEAT_M))
        shift = side * (length / 2 - length / (2 * seats))
        return _Spot(base[0] + row[0] * shift, base[1] + row[1] * shift, item['id'], seat, True,
                     seat=None if is_backless(item) else seat)
    # a zone has no front: in front of it is toward the entrance
    front = _facing_vec(item, (0.0, -1.0) if zone else to_centre)
    point = _offset(relation, base, (fw / 2, fd / 2), front, centre, distance)
    return _Spot(*point, item['id'], _unit(base[0] - point[0], base[1] - point[1]), False)


def _aisle(text: str, anchors: dict, seat: dict | None) -> dict | None:
    """'the aisle seat', 'by the aisle': the end of a row toward the aisle anchor nearest the seat, else toward the
    room's centre."""
    if not seating.AISLE.search(text or '') or not seat:
        return None
    at = float(seat.get('x', 0.5)), float(seat.get('y', 0.5))
    aisles = [o for o in (*anchors.get('zones', []), *anchors.get('objects', [])) if 'aisle' in (o.get('id') or '')]
    return min(aisles, key=lambda o: math.dist(at, (float(o.get('x', 0.5)), float(o.get('y', 0.5)))),
               default=None) or {'x': 0.5, 'y': 0.5}


def _lying(item: dict, base, front, row, side: int, lies, extent) -> _Spot:
    """On a bed, gurney or sofa: the head near its head end — a bed's headboard, else the end the text puts the head
    or feet toward — the body back along it; on a bed, `side` takes that half of its width. Learning S13 laid the
    head at the foot, the axis along the bed's facing (its foot)."""
    head = seating.head_end(item) or row
    axis = front if classify_object(item) == 'bed' else row
    if lies and (sign := seating.toward(axis, base, lies[0]) * lies[1]):
        stated = (axis[0] * sign, axis[1] * sign)
        if classify_object(item) == 'bed' and stated != head:
            log.warning('[%s] the text lays the head at its foot: check its facing_degrees_y (its foot)', item.get('id'))
        head = stated
    across = (-head[1], head[0])
    length = abs(head[0]) * extent[0] + abs(head[1]) * extent[1]
    width = abs(across[0]) * extent[0] + abs(across[1]) * extent[1]
    reach = max(0.0, length / 2 - _HEAD_INSET_M)
    lateral = side * width / 4 * seating.toward(across, (0.0, 0.0), row) if classify_object(item) == 'bed' else 0.0
    return _Spot(base[0] + head[0] * reach + across[0] * lateral, base[1] + head[1] * reach + across[1] * lateral,
                 item['id'], head, True, body=head)


_underfoot = underfoot_m


def _up_there(anchor_id: str | None, anchors: dict) -> bool:
    """Placed at a structure or a spot named for a floor above: under a deck, on it, not on the ground beneath. A zone
    is never a structure ('Ground Passage Foot of Stairs' stood Sniper's hero on the attic deck)."""
    item = match_anchor(anchor_id, anchors) if anchor_id else None
    structure = any(item is o for o in anchors.get('objects', ())) and walkable_floor_m(item) is not None
    return bool(item) and (structure or up_a_level(item))


def _level(anchor_id: str | None, anchors: dict) -> str:
    item = match_anchor(anchor_id, anchors) if anchor_id and anchors.get('station_level_m') else None
    return (item or {}).get('level') or 'station'


def _floor(x: float, y: float, anchor_id: str | None, anchors: dict, room_m) -> float:
    level = _level(anchor_id, anchors)
    drop = anchors.get('station_level_m', 0.0) if level == 'ground' else 0.0
    return _underfoot(x, y, on_level(anchors, level), room_m, upper=_up_there(anchor_id, anchors)) - drop


_BUILT = re.compile(r'\b(?:facade|façade|wall|partition|building)\b')
_WALL_THICK_M = 1.0  # thicker 'wall' anchors are cladding spanning the room


OVERHEAD_M = 2.0  # a part whose foot stands this far over its object's is walked and filmed under (a tightrope)
KERB_M = 0.2  # a part no taller over its object's foot is stepped onto (a ditch's floor slab)
Part = tuple[str, tuple[float, float, float], tuple[float, float, float]]  # id, low corner, high corner (metres)


def solid_parts(anchors: dict, room_m, level: str = 'station', glass: bool = True) -> list[Part]:
    """What people and cameras keep out of: floor-standing furniture and walls with a footprint, not stairs, landings,
    doors or raked seating (sat and walked in: `tiers`); on one level of a raised station. An object with a
    custom_shape is its parts as the sketch draws them (`shapes.custom_parts`: a hollow fence, a booth's walls and
    glass), none OVERHEAD_M up or under KERB_M; glass=False leaves out the glass a lens sees through."""
    w, d = room_m
    shaped = _shaped_parts({'room_m': list(room_m), **anchors})
    out = []
    for obj in on_level(anchors, level).get('objects', []):
        fw, fd = _footprint(obj, room_m)
        category = classify_object(obj)
        built = category in ('panel', DEFAULT_CATEGORY) and min(fw, fd) <= _WALL_THICK_M and bool(_BUILT.search(
            f"{obj.get('id') or ''} {obj.get('label') or ''}".lower().replace('-', ' ')))
        floor_solid = category != 'parasol' and (  # a parasol or awning: its canopy is overhead, sat under
            category in FLOOR_STANDING - {'door'} or obj.get('placement') == 'floor'
            and category not in ('door', 'window', 'patch', 'curb', 'sidewalk', 'pool', 'skip'))
        # a wire is walked up on it; its posts stand in the way below
        if not ((built or floor_solid) and (walkable_floor_m(obj) is None or is_aerial(obj)) and not tiers(obj)[0]
                and fw > 0.1 and fd > 0.1):
            continue
        oid = obj.get('id')
        if oid in shaped:
            out += [(oid, lo, hi) for tone, lo, hi, foot, top in shaped[oid]
                    if foot < OVERHEAD_M and top > KERB_M and (glass or tone != 'glass')]
            continue
        h = obj.get('height_m')
        height = float(h) if isinstance(h, (int, float)) and h > 0 else DEFAULT_HEIGHT_M.get(category, 3.0)
        x, y = float(obj.get('x', 0)) * w, float(obj.get('y', 0)) * d
        out.append((oid, (x - fw / 2, y - fd / 2, 0.0), (x + fw / 2, y + fd / 2, height)))
    return out


def solids(anchors: dict, room_m, level: str = 'station', glass: bool = True) -> list[tuple[str, float, float, float, float, float]]:
    """(id, x, y, half width, half depth, top) in metres of each solid part (solid_parts), for walking and standing;
    glass=False for a lens, which sees through glass."""
    return [(oid, (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (hi[0] - lo[0]) / 2, (hi[1] - lo[1]) / 2, hi[2])
            for oid, lo, hi in solid_parts(anchors, room_m, level, glass)]


def _shaped_parts(anchors: dict) -> dict[str, list]:
    """Object id → its custom_shape parts as (tone, low corner, high corner, foot and top over the object's foot)."""
    if not any((o.get('custom_shape') or {}).get('operations') for o in anchors.get('objects', [])
               if isinstance(o.get('custom_shape'), dict)):
        return {}
    return _shaped_from_spec(json.dumps(anchors, sort_keys=True, default=str))


@functools.lru_cache(maxsize=64)  # positions asks per panel and per camera move; the spec takes up to ~30 ms
def _shaped_from_spec(key: str) -> dict[str, list]:
    from lib.studio.render3d.shapes import custom_parts
    from lib.studio.room_sketch import build_sketch_spec  # imports artist, which imports this module
    out = {}
    for obj in build_sketch_spec(json.loads(key), [], {})['objects']:
        (cx, cy, cz), foot = obj['center_m'], obj['center_m'][2] - obj['size_m'][2] / 2
        a = math.radians(obj['yaw_degrees'])
        c, s = math.cos(a), math.sin(a)
        for tone, (lx, ly, lz), (sx, sy, sz) in custom_parts(obj):
            x, y = cx + lx * c - ly * s, cy + lx * s + ly * c
            hx, hy = (abs(c) * sx + abs(s) * sy) / 2, (abs(s) * sx + abs(c) * sy) / 2
            lo = (x - hx, y - hy, cz + lz - sz / 2)
            hi = (x + hx, y + hy, cz + lz + sz / 2)
            out.setdefault(obj['id'], []).append((tone, lo, hi, lo[2] - foot, hi[2] - foot))
    return out


def _settle(points: dict[str, list], anchors: dict, room_m, seated_on: dict[str, str],
            levels: dict[str, str] | None = None) -> None:
    """Keep people inside the bounds, out of the solids of their level, and apart (a later name gives way)."""
    w, d = room_m
    blocks = {lv: solids(anchors, room_m, lv) for lv in ('station', 'ground')}
    # a raked block's rows are its floor: a wall or mast the plan stands in it pushed Janet, sat beside Frelaine, two
    # rows up (Sevens.07 S5P1)
    raked = {n for n, s in seated_on.items() if (item := match_anchor(s or '', anchors, strict=True)) and tiers(item)[0]}
    for name, pt in points.items():
        clear = 0.0 if name in seated_on else _BODY_CLEAR_M  # a seat, not the spot, places a seated body
        for oid, ox, oy, hx, hy, _ in () if name in raked else blocks[(levels or {}).get(name, 'station')]:
            if oid == seated_on.get(name) or abs(pt[0] - ox) >= hx + clear or abs(pt[1] - oy) >= hy + clear:
                continue
            gaps = [(hx - (pt[0] - ox), (1, 0)), (hx + (pt[0] - ox), (-1, 0)), (hy - (pt[1] - oy), (0, 1)), (hy + (pt[1] - oy), (0, -1))]
            # the nearest side inside the place: nothing is behind a facade at its edge
            gap, (dx, dy) = min((g for g in gaps if _MARGIN_M <= pt[0] + g[1][0] * (g[0] + _BODY_CLEAR_M) <= w - _MARGIN_M
                                 and _MARGIN_M <= pt[1] + g[1][1] * (g[0] + _BODY_CLEAR_M) <= d - _MARGIN_M), default=min(gaps))
            pt[0] += dx * (gap + _BODY_CLEAR_M)
            pt[1] += dy * (gap + _BODY_CLEAR_M)
        pt[0] = min(w - _MARGIN_M, max(_MARGIN_M, pt[0]))
        pt[1] = min(d - _MARGIN_M, max(_MARGIN_M, pt[1]))
    names = list(points)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            pa, pb = points[a], points[b]
            dist = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            if dist < _PERSONAL_M:
                u = _unit(pb[0] - pa[0], pb[1] - pa[1]) if dist > 1e-6 else (1.0, 0.0)
                # away from them, else sideways when a bound stops it (Sevens.07 S4P1: the Waiter 'behind' Janet at
                # the cafe facade was pushed into the bound and stayed on her)
                spots = [(min(w - _MARGIN_M, max(_MARGIN_M, pa[0] + vx * _PERSONAL_M)),
                          min(d - _MARGIN_M, max(_MARGIN_M, pa[1] + vy * _PERSONAL_M)))
                         for vx, vy in (u, (-u[1], u[0]), (u[1], -u[0]))]
                pb[0], pb[1] = max(spots, key=lambda s: math.hypot(s[0] - pa[0], s[1] - pa[1]) >= _PERSONAL_M - 1e-6)


def names_person(name: str, text: str) -> bool:
    """'Frelaine' or 'Stanton' names Stanton Frelaine; 'Kidnapper' names The-Kidnapper."""
    return any(re.search(rf'\b{re.escape(t)}\b', text) for t in re.split(r'[- ]+', name.lower()) if len(t) > 2 and t != 'the')


def _whole(name: str, text: str) -> bool:
    return bool(re.search(rf'(?<![\w-]){re.escape(name.lower())}(?![\w-])', text))


def persons_named(text: str, names) -> list[str]:
    """The names the text names (names_person), less one matched by a word it shares with a name the text gives
    whole: 'Gang-Boy' names Gang-Boy, not the Gang, and 'the gang' the Gang, not Gang-Boy (Learning S2P1 turned
    Martin to the gang behind him, away from the boy he faced)."""
    text = text.lower()
    hit = [n for n in names if names_person(n, text)]
    whole = {n for n in hit if _whole(n, text)}
    words = {n: set(re.split(r'[- ]+', n.lower())) for n in hit}
    return [n for n in hit if n in whole or not any(words[n] & words[m] for m in whole)]


def person_named(text: str, names) -> str | None:
    return next(iter(persons_named(text, names)), None)


_WORN_ON = (r"wrists?|neck|finger|hair|updo|bun|braid|head|ears?|earlobes?|lapels?"
            # carried on the body: a radio in a breast pocket, a pouch on a vest (CRAB S1P4 framed Lin's face, not the radio)
            r"|(?:\w+\s+)?pockets?|pouch(?:es)?|vest|belt|holster|chest|breast|jacket|shirt|coat|harness|shoulders?")
BODY_WORDS = r"pockets?|pouch(?:es)?|vest|belt|holster|chest|breast|jacket|shirt|coat|harness"
BODY_WORN = re.compile(rf"\b(?:{BODY_WORDS})\b", re.I)


def prop_holder(state: dict, prop: str, field: str = 'position') -> str | None:
    """The actor who holds or wears this prop by its state position ('in the Bride's left fist', 'gripped by Max',
    "worn on Evelin's frame", "on Max's left wrist", "in Lin's breast pocket"): a look at a dress someone wears is a
    look at them (WWIMF S1P8 faced away from her)."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    text = str((item or {}).get(field) or '').lower()
    return next((a['name'] for a in state.get('actors') or [] if a.get('name') and re.search(
        # 'in Janet's extended right hand' (Sevens S7P14: two words between, read as held by nobody)
        rf"{_name_ref(a['name'])}'s\s+(?:\w+\s+){{0,2}}(?:hands?|fists?|grip|fingers|arms|palms?)\b"
        # no possessive: 'in Stanton-Frelaine right hand' (Sevens S1P2)
        rf"|\bin\s+(?:the\s+)?{_name_ref(a['name'])}\s+(?:left\s+|right\s+|both\s+)?(?:hands?|fists?|grip|palms?)\b"
        # worn: "on The-Man's left wrist", "set in Evelin's pinned updo" (not "beside Evelin's shoulder": a blade there)
        rf"|\b(?:on|in|around)\s+(?:the[- ])?{_name_ref(a['name'])}'s\s+(?:\w+\s+)?(?:{_WORN_ON})\b"
        rf"|\b(?:held|gripped|clutched|grasped|worn)\s+(?:\w+\s+)?(?:by|on)\s+(?:the\s+)?{_name_ref(a['name'])}(?![\w-])",
        text)), None)


def worn_by(state: dict, prop: str) -> str | None:
    """The actor who carries this prop on the body (a pocket, pouch, vest, belt, holster), not in a hand."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    text = str((item or {}).get('position') or '')
    return holder if (holder := prop_holder(state, prop)) and BODY_WORN.search(text) and not re.search(
        r"\b(?:hands?|fists?|grip|fingers|palms?)\b", text, re.I) else None


def _device_words(text: str) -> set[str]:
    return {w.lower() for w in SCREEN_DEVICE.findall(text)}


def holder_of(state: dict, device: str, names) -> str | None:
    """Who among `names` holds a prop the text names, or one sharing its device word ('Phone' for "her phone")."""
    text, words = device.lower(), _device_words(device)
    return next((holder for prop in state.get('props') or [] if (name := (prop.get('name') or '').lower())
                 and (re.search(rf'\b{re.escape(name)}\b', text) or words & _device_words(name))
                 and (holder := prop_holder(state, prop['name'])) in names), None)


def screen_viewer(state: dict, device: str, names) -> str | None:
    """Who among `names` reads the device: its holder, else whom its prop stands in front of ('on [tutor-desk] in
    front of Philosophy-Tutor': Learning S1P3, Martin's gaze across the room named the terminal too), else whoever's
    gaze names it."""
    text, words = device.lower(), _device_words(device)
    item = next((p for p in state.get('props') or [] if p.get('name') and p['name'].lower() in text), None)
    owner = next(iter(persons_named(str((item or {}).get('position') or ''), names)), None)
    return holder_of(state, device, names) or owner or next(
        (a['name'] for a in state.get('actors') or [] if a.get('name') in names
         and (gaze := (a.get('gaze_target') or '').lower()) and (text in gaze or words & _device_words(gaze))), None)


def _name_words(name: str) -> str:
    return '|'.join(re.escape(t) for t in re.split(r'[- ]+', name.lower()) if len(t) > 2 and t != 'the') or '$^'


def _name_ref(name: str) -> str:
    """A mention of the person: one of their name words, alone or as a segment of a hyphenated ref name
    ('L-N-Vey-M-N's vest' names L-N-Vey-M-N by 'vey')."""
    return rf"(?<![\w-])(?:[a-z0-9]+-)*(?:{_name_words(name)})(?:-[a-z0-9]+)*"


def _deg(vx: float, vy: float) -> float:
    return math.degrees(math.atan2(vx, -vy)) % 360


_SIDE_BY_SIDE_M = 1.2  # two lying on the ground this near lie side by side, whatever they look at


def _beside(face_deg: float) -> float:
    """The axis of a body lying beside someone (the bearing to them): across the line to them, the head toward the far
    wall (a tie: image-right). Two lying together share it, side by side; the head end at each other laid them head
    to head, legs apart (Learning S4P1-P3, P9)."""
    return min(((face_deg + 90) % 360, (face_deg - 90) % 360),
               key=lambda d: (abs(d - 180), -math.sin(math.radians(d))))


def _turned_from(base: tuple[float, float], face: tuple[float, float], limit: float) -> tuple[float, float]:
    turn = (_deg(*face) - _deg(*base) + 180) % 360 - 180
    a = math.radians(_deg(*base) + max(-limit, min(limit, turn)))
    return math.sin(a), -math.cos(a)


@functools.cache
def _warn_seat(anchor: str) -> None:
    log.warning('[%s] faces away from whom its sitters look at: check its facing_degrees_y', anchor)


def _check_seat(spot: '_Spot') -> None:
    if not spot.edge and abs((_deg(*spot.face) - _deg(*spot.seat) + 180) % 360 - 180) > 2 * _SEAT_TURN_DEG:
        _warn_seat(spot.anchor)


def _gazed_anchor(gaze: str, anchors: dict, room_m) -> tuple[tuple[float, float], dict] | tuple[None, None]:
    """The point and item of the anchor a gaze_target names ('[ridge-crest-zone]', 'the ridge-crest-zone')."""
    for token in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)+', gaze.lower()):
        if (item := match_anchor(token, anchors, strict=True)) is not None:
            return (float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]), item
    return None, None


# 'toward [cafe-passage-opening]', 'facing [roadway]': where they look or go, not where they are
_AIMED = re.compile(r'\b(?:toward|towards|from|facing|past|beyond)\s+(?:the\s+)?$', re.I)


def ungrounded(plans: dict[str, dict], anchors: dict) -> list[str]:
    """Names whose placement reaches no anchor of the place: an id it lacks ([bentwood-chairs] planned before the
    room was re-planned), a target no one placed, or people placed on each other in a ring (each 'in-front-of'
    the other: neither has a spot to start from)."""
    fixed = {n for n, p in plans.items() if not p.get('target') and match_anchor(p.get('anchor') or '', anchors)}
    while grown := {n for n, p in plans.items() if p.get('target') in fixed} - fixed:
        fixed |= grown
    return [n for n in plans if n not in fixed]


def _text_anchor(actor: dict, anchors: dict, names: list[str]) -> tuple[dict, bool] | None:
    """The first anchor the position text sets this actor at (not one it sends them toward), and whether it comes
    before anyone else the text names: 'seated at [janets-table], opposite Stenton' holds the table, 'opposite Zhanet
    at [janets-table]' sits by her at it."""
    text = actor.get('position') or ''
    for m in re.finditer(r'\[([^\]]+)\]', text):
        head = text[:m.start()]
        if not _AIMED.search(head) and (item := match_anchor(m[1], anchors)):
            own = not any(names_person(n, head.lower()) for n in names if n != actor.get('name'))
            return {'anchor': item['id'], 'relation': _relation(text, m.start()), 'target': ''}, own
    return None


def _grounded(stated: list[tuple], anchors: dict, names: list[str]) -> list[tuple]:
    """(actor, placement, source) with every ungrounded placement set, one at a time, on the anchor its actor's
    position text names: the text holding its anchor first, so whoever is placed on them keeps their relation.
    Sidewalk-Cafe S8P4: Stenton in front of Zhanet, Zhanet in front of Stenton; her text seats her at [janets-table]."""
    stated = list(stated)
    while loose := set(ungrounded({a['name']: p for a, p, _ in stated}, anchors)):
        # each placement is set from its text once: two actors of one name ('Arena-Attendant' twice, Sevens.07 S5)
        # share one plan, so setting the first left the name loose and looped forever
        hits = [(i, *hit) for i, (a, _, source) in enumerate(stated)
                if a['name'] in loose and source != 'text' and (hit := _text_anchor(a, anchors, names))]
        if not hits:
            break
        i, p, _ = min(hits, key=lambda h: not h[2])
        a, old, _ = stated[i]
        stated[i] = (a, {**old, **p, 'distance_m': 0}, 'text')
    return stated


def resolve(panel: dict, anchors: dict) -> dict[str, Pose]:
    """Character name → pose for every actor whose placement resolves; others are left out, not guessed."""
    room_m = _room_m(anchors)
    if not room_m:
        return {}
    actors = panel.get('state', {}).get('actors', [])
    names = [a.get('name', '') for a in actors]
    stated = []
    for a in actors:
        if a.get('vehicle_position') in SEATS or (not a.get('placement') and IN_VEHICLE.search(a.get('position') or '')):
            continue  # inside a vehicle: car blocking owns them, the room has no place for them
        if a.get('in_frame') is False and _OFFSTAGE.search(a.get('position') or '') \
                or _DEPARTED.search(a.get('position') or ''):
            continue  # left the place ('in the outer hallway beyond [exit-doorway]'): no spot inside it
        if p := a.get('placement') or legacy_placement(a, anchors, [n for n in names if n != a.get('name')]):
            stated.append((a, _named_seat(a, p, anchors), 'placement' if a.get('placement') else 'text'))
    todo, grounded = [], _grounded(stated, anchors, names)
    aims = {a['name']: (p.get('target'), p.get('anchor')) for a, p, _ in grounded}
    for a, p, source in grounded:
        words = _own_words(a, names)
        side = {'left': -1, 'right': 1}.get((m := _SEAT_SIDE.search(words)) and m[1].lower(), 0)
        position = a.get('position') or ''
        item = match_anchor(p.get('anchor') or '', anchors) if not p.get('target') else None
        end = match_anchor(seating.end_anchor(position) or '', anchors, strict=True) if seating.end_anchor(position) \
            else _aisle(position, anchors, item)
        if not end and item and (m := _ROOM_END.search(position)):  # toward the entrance (y=0) or the far wall
            end = {'x': item.get('x', 0.5), 'y': 0.0 if m[1].lower() in ('entrance', 'door', 'near', 'front') else 1.0}
        # across a table from a mate who sits at it, unless the mate is placed from this actor (one of the two anchors)
        mate = p.get('target') or person_named(position.lower(), [n for n in names if n != a.get('name')])
        table = item or match_anchor((aims.get(mate) or (None, ''))[1] or '', anchors)
        if (a.get('posture') or p.get('posture')) == 'seated' and mate and table \
                and classify_object(table) in _WORKTOPS and _ACROSS.search(position) \
                and (aims.get(mate) or (None,))[0] != a.get('name'):
            p = {**p, 'target': mate, 'across': table['id']}
        lies = seating.lies_toward(f"{position}; {a.get('pose') or ''}")
        lain = match_anchor(lies[0], anchors, strict=True) if lies else None
        p = {**p, 'toward': _stated_direction(a, p, anchors, room_m), 'seat_side': side,
             'walked': _walked(a, anchors, room_m), 'faces': _faced(a, anchors, room_m, item),
             'relation': _stated_relation(p, words, anchors), 'climbs': bool(_CLIMBING.search(words)),
             'end': end and seating.point(end, room_m), 'lies': lain and (seating.point(lain, room_m), lies[1]),
             'side': seating.person_side(position, p.get('target'), names),
             'row': seating.row_named(position, tiers(item)[0]) if item else None}
        todo.append((a, p, source))
    placed: dict[str, _Spot] = {}
    looks: dict[str, str | None] = {}
    landmarks: dict[str, tuple[float, float]] = {}
    carriers = {a['name']: carrier for a, p, _ in todo if (carrier := _carrier(a, p, names))}

    def settle_and_face(group: list) -> None:
        """Settle everyone placed so far (a carried person moves with their carrier, not apart from them), then turn
        this group to whom or what they look at."""
        points = {n: [s.x, s.y] for n, s in placed.items() if n not in carriers}
        _settle(points, anchors, room_m, {n: s.anchor for n, s in placed.items() if s.sits},
                {n: _level(s.anchor, anchors) for n, s in placed.items()})
        for n, (x, y) in points.items():
            placed[n].x, placed[n].y = x, y
            placed[n].floor_m = _floor(x, y, placed[n].anchor, anchors, room_m)
        for a, _, _ in group:
            name = a['name']
            if name not in placed:
                continue
            here = placed[name]
            position = a.get('position') or ''
            gaze_text = a.get('gaze_target') or ''
            said = (gaze_text or _TURNED_AWAY.sub('', position)).lower()
            mirror = next((o['id'] for o in anchors.get('objects', []) if 'mirror' in o.get('id', '')), '')
            # a person looked at, else a landmark the gaze names: facing the anchor one stands at would face the floor;
            # a gaze at oneself ('Evelin' for Evelin) is at one's reflection when the place has a mirror
            mirrored = bool(_REFLECTION.search(gaze_text) or mirror and names_person(name, gaze_text.lower()))
            others = [n for n in placed if n != name]
            person = None if mirrored else person_named(said, others) or (
                gaze_text and holder_of(panel.get('state', {}), said, others))
            # 'back turned to Evelin' in the position or pose: their back is to that person, whatever the gaze says
            away = ' '.join(m[1] or m[2] for m in _TURNED_AWAY.finditer(f"{position}; {a.get('pose') or ''}"))
            shunned = person_named(away, others)
            behind = None if shunned else _gazed_anchor(away, anchors, room_m)[0]
            if shunned and shunned == person:
                person, gaze_text = None, ''
            elif gaze_text:
                shunned = None
            gazed = f"{gaze_text} {mirror if mirrored else ''}"
            point, item = (None, None) if person else _gazed_anchor(gazed, anchors, room_m)
            if behind and point == behind:
                point, item, gaze_text = None, None, ''
            elif gaze_text:
                behind = None
            # a stated gaze at nothing placed ('the ceiling', a prop on no one): the body faces whom chest_direction
            # names (WWIMF S1P8 faced away from the woman he cut); the eyeline still names nobody
            chest = None if person or shunned or behind or point or not gaze_text else person_named(a.get('chest_direction') or '', others)
            if point and math.dist(point, (here.x, here.y)) <= 0.5 and (
                    item.get('id') == here.anchor or walkable_floor_m(item) is not None):
                # the thing they stand on ('the [grand-staircase] top landing' from its steps): they look along it
                point, gaze = (here.x + here.face[0] * _ALONG_M, here.y + here.face[1] * _ALONG_M), None
            else:
                gaze = (placed[toward].x, placed[toward].y) if (toward := person or chest) else point
            if here.body and not (person or chest):  # in bed looking at the ceiling, the lamp: the head stays on the
                point, gaze = None, None                # pillow (Eagan S13 turned Martin's face to his feet)
            if point:
                landmarks[name] = point[0] / room_m[0], point[1] / room_m[1]
            if gaze:
                here.face = _unit(gaze[0] - here.x, gaze[1] - here.y)
            elif shunned or behind:
                bx, by = (placed[shunned].x, placed[shunned].y) if shunned else behind
                here.face = _unit(here.x - bx, here.y - by)
            elif faced := _faced(a, anchors, room_m):  # 'her own hands': the body as the text faces it, 'facing
                here.face = _unit(faced[0] - here.x, faced[1] - here.y)  # [sand-floor]' (Sevens.07 S5P4)
            if here.seat:
                _check_seat(here)
                here.face = _turned_from(here.seat, here.face, _SEAT_TURN_DEG)
            # a stated gaze that is no placed person (a lens, a landmark) looks at nobody, not at whoever is in line
            looks[name] = person or ('' if gaze or a.get('gaze_target') else None)

    # anchored people first, settled and facing their gaze; people placed relative to them read the result;
    # the carried go last, into their carrier's arms
    anchored = [t for t in todo if not t[1].get('target') and t[0]['name'] not in carriers]
    relative = [t for t in todo if t[1].get('target') and t[0]['name'] not in carriers]
    for group in (anchored, relative):
        for a, p, _ in group:
            if spot := _place(p, anchors, room_m, placed):
                placed[a['name']] = spot
        settle_and_face(group)
    for a, p, _ in todo:
        if (carrier := carriers.get(a['name'])) is None:
            continue
        if c := placed.get(carrier):  # across their front, head toward the carrier's left arm
            placed[a['name']] = _Spot(c.x + c.face[0] * _CARRY_REACH_M, c.y + c.face[1] * _CARRY_REACH_M, c.anchor,
                                      (c.face[1], -c.face[0]), False, c.floor_m + _CARRY_FLOOR_M)
        elif spot := _place(p, anchors, room_m, placed):  # no carrier to hold them: placed as stated
            placed[a['name']] = spot
    settle_and_face([*anchored, *relative])  # gazes at the people placed later
    face_of = {n: s.face for n, s in placed.items()}
    settle_and_face([t for t in todo if t[0]['name'] in carriers])  # whom they look at; the body stays across
    carried_by = {n: c for n, c in carriers.items() if c in placed}

    def posture_of(a: dict, p: dict) -> str:
        stated = _stated_posture(a.get('pose') or '')
        return 'lying' if a['name'] in carried_by else stated or (p.get('posture') if p.get('posture') in POSTURES
                                                                  else 'standing')

    # lying on the ground, not on a seat or bed (those keep their own axis) and not in someone's arms
    ground = {a['name']: placed[a['name']] for a, p, _ in todo if a['name'] in placed and a['name'] not in carried_by
              and not placed[a['name']].sits and posture_of(a, p) == 'lying'}
    poses = {}
    for a, p, source in todo:
        name = a['name']
        if (spot := placed.get(name)) is None:
            continue
        carried = carried_by.get(name)
        posture = posture_of(a, p)
        face = face_of[name] if carried else spot.face
        words = f"{a.get('position') or ''}; {a.get('pose') or ''}"
        face_down = posture == 'lying' and bool(_FACE_DOWN.search(words))
        blind = face_down or bool(_LIMP.search(words)) and not a.get('gaze_target')
        looked = '' if blind else looks.get(name)
        body = None
        if name in ground:
            near, mate = min(((math.hypot(s.x - spot.x, s.y - spot.y), s) for n, s in ground.items() if n != name),
                             key=lambda t: t[0], default=(math.inf, None))
            body = (_beside(_deg(mate.x - spot.x, mate.y - spot.y)) if near <= _SIDE_BY_SIDE_M
                    else _beside(_deg(*face)) if looked else None)
        elif spot.body and posture == 'lying':  # on a bed or sofa: along it, whatever the face turns to
            body = _deg(*spot.body)
        # looking at nobody (the sky, eyes shut): the head lies along the body
        facing = body if body is not None and not looked and not landmarks.get(name) else _deg(*face)
        poses[name] = Pose(spot.x / room_m[0], spot.y / room_m[1], facing, posture, spot.anchor, source,
                           spot.floor_m, looked, landmarks.get(name), carried, face_down, body)
    return poses


def _carrier(actor: dict, placement: dict, names: list[str]) -> str | None:
    """Whom this actor is carried by: their placement target, else the other person their pose names. A pose that
    puts another person in the carried phrase ('Bride cradled in both arms') says this actor carries them."""
    pose = actor.get('pose') or ''
    if not _CARRIED.search(pose):
        return None
    if any(re.search(rf'\b{re.escape(n)}\b[^.;]{{0,40}}?{_CARRIED.pattern}', pose, re.I)
           for n in names if n != actor['name']):
        return None
    if (target := placement.get('target')) in names and target != actor['name']:
        return target
    return person_named(pose, [n for n in names if n != actor['name']])


def coverage(scenes: list[dict], lookup) -> dict:
    """In-frame actors placed, by source, over panels whose location has anchors."""
    stats = {'panels': 0, 'in_frame': 0, 'placed': 0, 'placement': 0, 'text': 0, 'unresolved': []}
    for scene in scenes:
        for panel in scene.get('panels', []):
            anchors = location_anchors(panel_place(panel, scene), lookup)
            if not anchors:
                continue
            stats['panels'] += 1
            poses = resolve(panel, anchors)
            for a in panel.get('state', {}).get('actors', []):
                if not a.get('in_frame'):
                    continue
                stats['in_frame'] += 1
                pose = poses.get(a.get('name'))
                if pose:
                    stats['placed'] += 1
                    stats[pose.source] += 1
                else:
                    stats['unresolved'].append((scene.get('scene_id'), panel.get('panel_index'), a.get('name'),
                                                (a.get('position') or '')[:80]))
    return stats


ACTIVE_VIEWS = ('View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')  # never View-Primary: it is truth


def active_stations(scenes: list[dict], lookup, rendered) -> dict[str, dict[str, list | None]]:
    """Per outdoor place on the ground, a station (view_geometry.active_station) for each derived view not yet
    rendered (rendered(name) False), framing where the story's panels there show people: each in-frame actor's
    resolved pos, else their placement anchor's middle (a 12 m counter's footprint would frame the whole frontage);
    None where the default station serves. A rendered view keeps its camera, so its image and the blocking agree."""
    from lib.studio.artist.view_catalog import rooftop
    from lib.studio.artist.view_geometry import active_station
    spots: dict[str, list] = {}
    for scene in scenes:
        for panel in scene.get('panels', []):
            for actor in (panel.get('state') or {}).get('actors', []):
                if not actor.get('in_frame'):
                    continue
                pos, anchor = actor.get('pos'), (actor.get('placement') or {}).get('anchor')
                spots.setdefault(area_of(panel_place(panel, scene)), []).append(
                    (pos['x'], pos['y']) if isinstance(pos, dict) and {'x', 'y'} <= pos.keys() else anchor)
    out = {}
    for base, placed in spots.items():
        anchors = (lookup(f'{base}-View-Primary') or {}).get('anchor_points')
        if not anchors or not (room := _room_m(anchors)) or rooftop(base) or anchors.get('station_level_m'):
            continue
        by_id = {a.get('id'): a for a in [*anchors.get('objects', []), *anchors.get('zones', [])]}
        points = [(x * room[0], y * room[1]) for x, y in (
            spot if isinstance(spot, tuple) else (float(by_id[spot].get('x', 0.5)), float(by_id[spot].get('y', 0.5)))
            for spot in placed if isinstance(spot, tuple) or spot in by_id)]
        if not points:
            continue
        xs, ys = zip(*points)
        views = {s: active_station(s, anchors, (min(xs), min(ys), max(xs), max(ys))) for s in ACTIVE_VIEWS
                 if lookup(f'{base}-{s}') and not rendered(f'{base}-{s}')}
        if views:
            out[base] = {s: list(v) if v else None for s, v in views.items()}
    return out
