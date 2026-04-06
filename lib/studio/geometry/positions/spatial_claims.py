"""What a panel says of where each person is: anchor, relation, posture, facing."""
import math
import re
from dataclasses import dataclass, field

from lib.core.utils import BRACKETED, ANCHOR_ID
from lib.studio.geometry.positions import seating
from lib.studio.geometry.positions.people_names import _own_words, names_person, person_named
from lib.studio.geometry.positions.room_solids import _footprint, _tokens, _unit, match_anchor, wall_window
from lib.studio.geometry.rooms.room_models import classify_object, is_sloped, tiers
from lib.studio.geometry.vehicles.seats import SEATS

RELATIONS = ('at', 'on', 'in-front-of', 'behind', 'left-of', 'right-of', 'beside')
_SITTABLE = {'chair', 'bench', 'sofa', 'bed'}
_WORKTOPS = frozenset({'table', 'counter'})
# 'across the table from Janet', 'opposite her at [f-janets-table]': seated on the table's other side from that person
_ACROSS = re.compile(r'\b(?:across|opposite)\b', re.I)
# a seat's end by the room's ends, not an anchor: 'at its entrance end', 'at the far end of the couch' (Sevens S6P2)
_ROOM_END = re.compile(r'\b(entrance|door|near|front|far|back)[- ]end\b', re.I)
# 'the left-wall seat of [operator-chairs]', 'the right end of [bench]', 'the middle seat': image-left/right of the
# entrance view, as left-of/right-of (Lincor S1: everyone 'on' a 3.2 m row of chairs sat at its centre)
_SEAT_SIDE = re.compile(r'\b(?:image-)?(left|right|cent(?:er|re)|middle)(?:most|[- ](?:wall|hand))?[- ]'
                        r'(?:seat|chair|end|place|cushion|station|position)s?\b', re.I)
# 'on the lower treads', 'climbing', 'top landing'; not 'angled up toward the landing'
_WORDS = r'(?:the\s+)?(?:(?!(?:toward|towards|to|at|from|over|into|onto)\b)\w+\s+){0,2}'
_FLIGHT = r'(?:treads?|steps?|stairs?|staircase|stairway|flight)\b'
_ON_FLIGHT = re.compile(rf'\b(?:climb|ascend|descend)\w*|\btop landing\b|\b(?:on|onto)\s+{_WORDS}(?:{_FLIGHT}|landing\b)'
                        rf'|\bup\s+{_WORDS}{_FLIGHT}', re.I)
_HANGING = re.compile(r'\b(?:hang(?:s|ing)|dangl(?:es|ing)|cling(?:s|ing))\b', re.I)
_CLIMBING = re.compile(rf'\b(?:climb|ascend)\w*|\bup\s+{_WORDS}{_FLIGHT}', re.I)
# out of frame and out of the place: 'outside Modern-Living-Room', 'beyond [exit-doorway]', 'in the outer hallway'
# 'on the hallway side of [exit-door]' (WWIMF S2P4-6) is out of the room, though it names the door
_OFFSTAGE = re.compile(r'\b(?:outside|beyond)\b|\b(?:in|into|along|down|on)\s+the\s+(?:outer\s+)?(?:hallway|corridor|street|stairwell)\b',
                       re.I)
# gone from the place whatever in_frame says (Sevens S1P8: 'cab departed, not in scene' kept its anchor, drawn on it)
_DEPARTED = re.compile(r'\bnot\s+in\s+(?:the\s+)?scene\s*(?:[,.;)]|$)|\b(?:departed|has\s+left|left\s+the\s+(?:scene|place))\b'
                       r'|^\W*gone\b', re.I)
_RELATION_TEXT = (
    ('in-front-of', r'\bin front of\b'), ('behind', r'\bbehind\b'),
    ('left-of', r'\b(?:to the )?(?:image-)?left(?: side)? of\b'), ('right-of', r'\b(?:to the )?(?:image-)?right(?: side)? of\b'),
    ('beside', r'\b(?:beside|next to|alongside)\b'), ('on', r'\b(?:on|in|onto) the\b'),
)
# 'in a stationary taxi … at the [street-curb]': inside a vehicle, not standing at the anchor
IN_VEHICLE = re.compile(r'\b(?:in|inside|into)\s+(?:an?\s+|the\s+|his\s+|her\s+|their\s+)?(?:\w+\s+){0,2}'
                         r'(?:taxi|cab|car|suv|van|truck|limo(?:usine)?|bus|sedan|vehicle)\b', re.I)
_POSTURE_TEXT = (('lying', r'\b(?:lying|lies|lie down|in bed|sprawled\s+(?:flat|face|on\s+(?:the|his|her|their)\s+'
                           r'(?:floor|ground|back|stomach|bed)))\b'),
                 ('seated', r'\b(?:seated|sitting|sits|sat)\b'),
                 ('crawling', r'\b(?:crawling|on all fours|on (?:his |her |their )?hands and (?:\w+ )?knees?)\b'),
                 ('kneeling', r'\bkneel'), ('crouching', r'\b(?:crouch|squat)'),
                 ('standing', r'\b(?:standing|stands|stood)\b'))


@dataclass
class SpatialClaim:
    """One actor's placement before coordinates; two actors of one name are two claims, told apart by key."""
    subject: str
    key: int
    actor: dict = field(repr=False)
    placement: dict
    source: str = 'placement'
    conflicts: list = field(default_factory=list)


def stated_posture(text: str) -> str | None:
    """The first posture the text states: a pose opening 'standing over the seated…' is not seated."""
    hits = [(m.start(), posture) for posture, pattern in _POSTURE_TEXT
            for m in [re.search(pattern, text, re.I)] if m]
    return min(hits)[1] if hits else None


def _posture(text: str) -> str:
    return stated_posture(text) or 'standing'


def _relation(text: str, anchor_start: int) -> str:
    """The relation word closest before the anchor mention."""
    head = text[:anchor_start].lower() if anchor_start >= 0 else text.lower()
    hits = [(m.end(), rel) for rel, pattern in _RELATION_TEXT for m in re.finditer(pattern, head)]
    return max(hits)[1] if hits else 'at'


def legacy_placement(actor: dict, anchors: dict, others: list[str]) -> dict | None:
    """Placement parsed from the position text: '[anchor]' mentions, then actor-relative phrases."""
    text = actor.get('position') or ''
    posture = _posture(f"{text} {actor.get('pose', '')}")
    found = [(m, item) for m in BRACKETED.finditer(text) if (item := match_anchor(m[1], anchors))]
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
    text, prev, away = actor.get('position') or '', 0, None
    for m in BRACKETED.finditer(text):
        seat = match_anchor(m[1], anchors, strict=True)
        # 'on the [area-rug] … away from the [couch]' named the couch as a landmark, not his bed (Sevens.07 S7P20)
        listed = away and text[prev:m.start()].strip() == 'and'  # 'between [left-kneeler] and [right-kneeler]'
        away, prev = listed or _AWAY_FROM.search(text, prev, m.start()), m.end()
        if seat and seat is not item and classify_object(seat) in _SITTABLE and not away \
                and not any(seat is z for z in anchors.get('zones', [])) and _relation(text, m.start()) in ('on', 'at', 'in'):
            return {**placement, 'anchor': seat['id'], 'relation': 'on'}
    return placement


_AWAY_FROM = re.compile(r'\b(?:from|toward|towards|beyond|past|across|between|near|beside|behind)\b', re.I)


def _stated_direction(actor: dict, placement: dict, anchors: dict, room_m) -> tuple[float, float] | None:
    """The point the position text sends this actor toward, away from their placement target: 'about 1m toward
    [inner-double-doors] from Bride' (or 'from him'). Only a target-relative depth placement carries one; a sideways
    phrase ('10cm toward the facade from him') belongs to another axis."""
    target = placement.get('target')
    if placement.get('relation') not in ('in-front-of', 'behind') or not target:
        return None
    text = actor.get('position') or ''
    who = rf'(?:{re.escape(target)}|him|her|them)\b'
    m = re.search(rf'\btoward\s+{BRACKETED.pattern}\s+from\s+{who}', text, re.I) \
        or re.search(rf'\bfrom\s+{who}\s+toward\s+{BRACKETED.pattern}', text, re.I)  # '20m from High-Wire-Duelist toward […]'
    if not m or not (item := match_anchor(m[1], anchors, strict=True)):
        return None
    return float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]


_WALKED = re.compile(r'\b(\d+(?:\.\d+)?)\s*m\s+(?:toward\s+(?P<to>' + BRACKETED.pattern + r')\s+from\s+(?P<at>'
                     + BRACKETED.pattern + r')|from\s+(?P<at2>' + BRACKETED.pattern + r')\s+toward\s+(?P<to2>'
                     + BRACKETED.pattern + r'))', re.I)
# '[right-facade-01-cafe]', or in words up to the clause's end: 'the cafe facade' (Sevens.07 S4 sat Janet with her
# back to the street, the text's 'against the cafe facade, facing the passing sidewalk' unread)
_NAMED = rf'(?:the\s+)?(?:{BRACKETED.pattern}|([a-z][a-z -]{{2,40}}?)(?=\s*(?:[,;.]|$)))'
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


_ON_WAY_M = 0.5  # a zone this near the line someone is measured along is a spot on it


def _walked(actor: dict, anchors: dict, room_m, zone: dict | None = None) -> tuple[float, float] | None:
    """'1m toward [janets-table] from [right-lamppost-near-cafe]' ('10m from [near-tower] toward [far-tower]'): that
    point, in metres; None unsaid, or for someone at a zone off that line (two ways of saying where: the zone holds)."""
    if not (m := _WALKED.search(actor.get('position') or '')):
        return None
    ends = [match_anchor(m[k] or m[f'{k}2'], anchors, strict=True) for k in ('to', 'at')]
    if not all(ends):
        return None
    (ax, ay), (bx, by) = ((float(o.get('x', 0.5)) * room_m[0], float(o.get('y', 0.5)) * room_m[1]) for o in ends)
    u = _unit(ax - bx, ay - by)
    if zone and abs((float(zone['x']) * room_m[0] - bx) * u[1] - (float(zone['y']) * room_m[1] - by) * u[0]) > _ON_WAY_M:
        return None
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


def _chest_way(actor: dict, anchors: dict, room_m, x: float, y: float) -> tuple[float, float] | None:
    """The way from (x, y) metres to the anchor `chest_direction` turns the body toward; None unsaid or stood at."""
    if not (item := _said(_CHEST_TOWARD.search(actor.get('chest_direction') or ''), anchors)):
        return None
    vx, vy = float(item.get('x', 0.5)) * room_m[0] - x, float(item.get('y', 0.5)) * room_m[1] - y
    return _unit(vx, vy) if math.hypot(vx, vy) > 1.0 else None


def _stated_relation(placement: dict, words: str, anchors: dict) -> str | None:
    """`on` for `at` stairs or a ramp whose text puts the person on it."""
    relation = placement.get('relation')
    if relation != 'at' or placement.get('target'):
        return relation
    item = match_anchor(placement.get('anchor', ''), anchors)
    return 'on' if item is not None and is_sloped(item) and _ON_FLIGHT.search(words) else relation


def _aisle(text: str, anchors: dict, seat: dict | None) -> dict | None:
    """'the aisle seat', 'by the aisle': the end of a row toward the aisle anchor nearest the seat, else toward the
    room's centre."""
    if not seating.AISLE.search(text or '') or not seat:
        return None
    at = float(seat.get('x', 0.5)), float(seat.get('y', 0.5))
    aisles = [o for o in (*anchors.get('zones', []), *anchors.get('objects', [])) if 'aisle' in (o.get('id') or '')]
    return min(aisles, key=lambda o: math.dist(at, (float(o.get('x', 0.5)), float(o.get('y', 0.5)))),
               default=None) or {'x': 0.5, 'y': 0.5}


def _gazed_anchor(gaze: str, anchors: dict, room_m) -> tuple[tuple[float, float], dict] | tuple[None, None]:
    """The point and item of the anchor a gaze_target names ('[ridge-crest-zone]', 'the ridge-crest-zone')."""
    for token in ANCHOR_ID.findall(gaze.lower()):
        if (item := match_anchor(token, anchors, strict=True)) is not None:
            return (float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]), item
    return None, None


# 'toward [cafe-passage-opening]', 'facing [roadway]': where they look or go, not where they are
_AIMED = re.compile(r'\b(?:toward|towards|from|facing|past|beyond)\s+(?:the\s+)?$', re.I)
# an anchor named in plain words after a placement cue ('at the dining table facing Bob'); the phrase ends at the
# next cue or clause mark, so a person named after it is no part of the anchor
_PLAIN_AT = re.compile(r'\b(?:in\s+front\s+of|at|on|in|near|by|beside|behind)\s+(?:the\s+)?', re.I)
_PLAIN_AT_END = re.compile(
    r'\b(?:in\s+front\s+of|at|on|in|near|by|beside|behind|facing|towards?|from|across|opposite|with|while|as|and|'
    r'then|before|after|where|who)\b|[,;.]', re.I)
_PLAIN_AT_WORDS = 6  # a longer phrase is a sentence, not an anchor name


def ungrounded(plans: dict, anchors: dict, names: dict | None = None) -> list:
    """Keys whose placement reaches no anchor of the place: an id it lacks ([bentwood-chairs] planned before the
    room was re-planned), a target no one placed, or people placed on each other in a ring (each 'in-front-of'
    the other: neither has a spot to start from). Keys are names, unless `names` maps each key to its name (two
    actors of one name)."""
    names = names or {k: k for k in plans}
    fixed = {k for k, p in plans.items() if not p.get('target') and match_anchor(p.get('anchor') or '', anchors)}
    while grown := {k for k, p in plans.items() if p.get('target') in {names[f] for f in fixed}} - fixed:
        fixed |= grown
    return [k for k in plans if k not in fixed]


def _plain_anchor(text: str, anchors: dict) -> tuple[dict, int] | None:
    """The first anchor a placement cue names in plain words ('at the dining table facing Bob'), with the cue's end:
    the phrase stops at the next cue or clause mark, so the person it faces is no part of the anchor. Longer phrases
    win over a word inside them ('dining' vs 'dining table')."""
    for cue in _PLAIN_AT.finditer(text):
        if _AIMED.search(text[:cue.start()]):
            continue
        tail = text[cue.end():]
        end = _PLAIN_AT_END.search(tail)
        segment = tail[:end.start()] if end else tail
        words = list(re.finditer(r"[A-Za-z0-9][\w'-]*", segment))
        found = None
        for n in range(1, min(len(words), _PLAIN_AT_WORDS) + 1):
            if item := match_anchor(segment[:words[n - 1].end()], anchors, strict=True):
                found = item
        if found:
            return found, cue.end()
    return None


def _text_anchor(actor: dict, anchors: dict, names: list[str]) -> tuple[dict, bool] | None:
    """The first anchor the position text sets this actor at (not one it sends them toward), and whether it comes
    before anyone else the text names: 'seated at [janets-table], opposite Stenton' holds the table, 'opposite Zhanet
    at [janets-table]' sits by her at it. An anchor named in plain words counts too ('at the dining table')."""
    text = actor.get('position') or ''
    for m in BRACKETED.finditer(text):
        head = text[:m.start()]
        if not _AIMED.search(head) and (item := match_anchor(m[1], anchors)):
            own = not any(names_person(n, head.lower()) for n in names if n != actor.get('name'))
            return {'anchor': item['id'], 'relation': _relation(text, m.start()), 'target': ''}, own
    if (plain := _plain_anchor(text, anchors)) is not None:
        item, at = plain
        head = text[:at]
        own = not any(names_person(n, head.lower()) for n in names if n != actor.get('name'))
        return {'anchor': item['id'], 'relation': _relation(text, at), 'target': ''}, own
    return None


# '1.0m outside [bay1-left-window]', 'behind the moving [bay1-left-window]'
_PAST_WINDOW = re.compile(r'(?:\b(?P<m>\d+(?:\.\d+)?)\s*m\s+)?\b(?:outside|beyond|behind)\s+'
                          rf'(?:(?:the|moving|closed|open|glass|panes?|of)\s+)*{BRACKETED.pattern}', re.I)
_PAST_WINDOW_M = 1.0  # from the wall, unsaid


def _past_window(actor: dict, placement: dict, anchors: dict) -> dict | None:
    """The placement of someone seen through a wall window of the room they are not in: `behind` that window, or in
    the text's words with an anchor the room lacks (the platform's, from the carriage: Doppelganger S2P4 stood the
    drunk in the aisle). None for a person at one of the room's own anchors."""
    if placement.get('target'):
        return None
    item = match_anchor(placement.get('anchor') or '', anchors, strict=True)
    m = next((m for m in _PAST_WINDOW.finditer(actor.get('position') or '')
              if wall_window(match_anchor(m[2], anchors, strict=True), anchors)), None)
    named = match_anchor(m[2], anchors, strict=True) if m else None
    if item and not (item is named or placement.get('relation') == 'behind'):
        return None
    if not (window := wall_window(named or item, anchors)):
        return None
    return {**placement, 'anchor': window.id, 'relation': 'behind', 'past': window,
            'distance_m': float(m['m']) if m and m['m'] else placement.get('distance_m') or _PAST_WINDOW_M}


def _is_offstage(actor: dict) -> bool:
    """Outside the place; outside a vehicle is in the street."""
    return actor.get('vehicle_position') != 'outside' and bool(_OFFSTAGE.search(actor.get('position') or ''))


_OUTSIDE = re.compile(rf'\boutside\s+(?:(?:the|closed)\s+)*{BRACKETED.pattern}', re.I)


def _shut_out(actor: dict, anchors: dict) -> bool:
    """Outside a closed door of the room and placed at nothing else in it: no camera shows them, whatever in_frame says."""
    door = next((d for m in _OUTSIDE.finditer(actor.get('position') or '')
                 if (d := match_anchor(m[1], anchors, strict=True)) and classify_object(d) == 'door'), None)
    if not door or not anchors.get('indoor') or (door.get('leaf_state') or 'closed') != 'closed':
        return False
    return match_anchor((actor.get('placement') or {}).get('anchor') or '', anchors, strict=True) in (None, door)


def extract_claims(panel: dict, anchors: dict) -> tuple[list[SpatialClaim], list[tuple[dict, str, int]]]:
    """Pass 0/1: normalize actors into spatial claims, recording hard exclusions (vehicle/offstage/departed)."""
    actors = (panel.get('state') or {}).get('actors') or []
    names = [a.get('name', '') for a in actors]
    claims, excluded = [], []
    for i, a in enumerate(actors):
        name = a.get('name', '')
        position = a.get('position') or ''
        if a.get('vehicle_position') in SEATS or (not a.get('placement') and IN_VEHICLE.search(position)):
            excluded.append((a, 'vehicle', i))
            continue
        shut_out = _shut_out(a, anchors)
        if shut_out or a.get('in_frame') is False and _is_offstage(a):
            excluded.append((a, 'shut out' if shut_out else 'offstage', i))
            continue
        if _DEPARTED.search(position):
            excluded.append((a, 'departed', i))
            continue
        placement = a.get('placement') or legacy_placement(a, anchors, [n for n in names if n != name])
        if placement and (past := _past_window(a, placement, anchors)):
            if a.get('in_frame') is False:
                excluded.append((a, 'offstage', i))
                continue
            placement = past
        if placement:
            claims.append(SpatialClaim(name, i, a, _named_seat(a, dict(placement), anchors),
                                       'placement' if a.get('placement') else 'text'))
    return claims, excluded


def _ground_claims(claims: list[SpatialClaim], anchors: dict, names: list[str]) -> None:
    """Set ungrounded claims on the anchor their position text names, one claim at a time (bounded)."""
    # Each claim takes an anchor from its text once, so no more than one round per claim is useful; a cycle with no
    # anchored side still ends here instead of looping.
    for _ in range(len(claims) + 1):
        loose = set(ungrounded({c.key: c.placement for c in claims}, anchors, {c.key: c.subject for c in claims}))
        hits = []
        for c in claims:
            if c.key not in loose:
                continue
            if hit := _text_anchor(c.actor, anchors, names):
                hits.append((c, *hit))
        if not hits:
            break
        c, p, _ = min(hits, key=lambda h: (not h[2], h[0].key))
        c.placement = {**c.placement, **p, 'distance_m': 0}
        c.source = 'text'


def _enrich_claims(claims: list[SpatialClaim], anchors: dict, room_m, names: list[str]) -> None:
    """Pass 1/2: extract relation, seat, across-table and facing cues into each claim."""
    aims = {}
    for c in claims:
        aims[c.subject] = (c.placement.get('target'), c.placement.get('anchor'))
    for c in claims:
        a, name, p = c.actor, c.subject, dict(c.placement)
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
        worktop = table if table is not None and classify_object(table) in _WORKTOPS else None
        across = bool((a.get('posture') or p.get('posture')) == 'seated' and mate and _ACROSS.search(position)
                      and (aims.get(mate) or (None,))[0] != a.get('name'))
        if across and worktop:
            p = {**p, 'target': mate, 'across': worktop['id']}
        elif across and (p.get('target') == mate or not p.get('anchor')):
            # only a relative across-table placement: an actor already anchored on their own seat mentions the
            # opposite person as orientation, not as a dependency
            relation = p.get('relation') if p.get('relation') in RELATIONS else 'at'
            if relation in ('beside', 'left-of', 'right-of', 'in-front-of', 'behind'):
                if not p.get('target') and mate:
                    p = {**p, 'target': mate}
            else:
                c.conflicts.append((name, 'unresolved across-table placement: no table anchor and no supported '
                                          'person-relative relation'))
        lies = seating.lies_toward(f"{position}; {a.get('pose') or ''}")
        lain = match_anchor(lies[0], anchors, strict=True) if lies else None
        p = {**p, 'toward': _stated_direction(a, p, anchors, room_m), 'seat_side': side,
             'walked': _walked(a, anchors, room_m, item if any(item is z for z in anchors.get('zones', [])) else None),
             'faces': _faced(a, anchors, room_m, item),
             'relation': _stated_relation(p, words, anchors), 'climbs': bool(_CLIMBING.search(words)),
             'hangs': bool(_HANGING.search(words)),
             # one after the other, not face to face
             'file': p.get('relation') == 'behind' or p.get('relation') == 'in-front-of' and bool(a.get('gaze_target'))
             and person_named(a['gaze_target'].lower(), [n for n in names if n != name]) != p.get('target'),
             'end': end and seating.point(end, room_m), 'lies': lain and (seating.point(lain, room_m), lies[1]),
             # the target on this person's own side fixes theirs only while both face one way: a stated relation wins
             'side': seating.person_side(position, p.get('target'), names) or (
                 0 if p.get('relation') in ('left-of', 'right-of')
                 else seating.company_side(position, p.get('target'), names)),
             'row': seating.row_named(position, tiers(item)[0]) if item else None}
        c.placement = p
