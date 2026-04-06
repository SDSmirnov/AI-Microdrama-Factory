"""Which end of a seat, which side of a person, which way a body lies: read from the position text, measured on the
anchors. Shared by `positions` (where people go), `ledger` (ends swapped across a cut) and `panel_lint` (the near
hand, prompts.NEAR_SIDE).

Left and right of a seat as image-left/right fail once the seat runs toward the far wall (Learning S5: a sofa along
the left wall seated both at its centre); an end named by what it is toward, and a side named as the person's own,
hold whichever way the furniture stands."""
import math
import re

from lib.core.prompts import NEAR_SIDE
from lib.core.utils import BRACKETED
import hashlib

from lib.studio.geometry.rooms.room_models import classify_object, tiers

Vec = tuple[float, float]

# 'at the end toward [entrance-door]', 'the end of [sofa] nearest [lamp]', 'the [far-wall-windows] end'
_END = re.compile(rf"\bend\s+(?:of\s+(?:the\s+)?{BRACKETED.pattern}\s+)?(?:nearest|closest|toward|towards|by|near|at)\s+"
                  rf"(?:the\s+)?{BRACKETED.pattern}"
                  rf"|\b(?:toward|towards|nearest|near|by)?\s*(?:the\s+)?{BRACKETED.pattern}[- ]end\b",
                  re.I)
# 'head toward [wall-terminal]', 'feet toward [wardrobe]', 'head end at [window]'
_LIES = re.compile(r"\b(head(?:[- ]end)?|feet|legs)\s+(?:is\s+|are\s+|resting\s+|pointing\s+)?"
                   rf"(?:toward|towards|at|by|near|against)\s+(?:the\s+)?{BRACKETED.pattern}", re.I)
_LIMBS = r"hand|arm|foot|feet|leg|shoulder|knee|hip|elbow|wrist|cheek|ear|eye|fist|palm|thigh|temple"
# "on Martin's left", 'to his right', 'at her left side'; not 'his left hand'
_SIDE = re.compile(rf"\b(?:on|to|at|by)\s+(?:the\s+)?(?:([\w-]+)['’]s|his|her|their)\s+(left|right)\b"
                   rf"(?![\s-]*(?:{_LIMBS})s?\b)", re.I)
# 'on the right side of Stanton Frelaine' (Sevens.07 S5P4 put Janet on his left, P11's "on Stanton-Frelaine's right" not)
_SIDE_OF = re.compile(r"\b(?:on|to|at)\s+the\s+(left|right)(?:[\s-]+(?:hand[\s-]+)?side)?\s+of\s+([\w-]+(?:\s+[\w-]+)?)", re.I)

# 'with Alisa on his left side': Alisa is on this person's own left, the reverse of 'on Alisa's left'
_COMPANY = re.compile(rf"\bwith\s+([\w-]+(?:\s+[\w-]+)?)\s+(?:on|to|at)\s+(?:his|her|their)\s+(?:own\s+)?(left|right)\b"
                      rf"(?![\s-]*(?:{_LIMBS})s?\b)", re.I)


def _company(text: str, names) -> list[tuple[str, str, tuple[int, int]]]:
    """(name, 'left'/'right', span) of each person the text puts on this person's own side."""
    return [(who, m[2], m.span()) for m in _COMPANY.finditer(text or '') if (who := _names(m[1], names))]


def _sides_said(text: str, names):
    """(whom or None for 'his', 'left'/'right') for each side the text puts this person on."""
    company = [span for *_, span in _company(text, names)]
    yield from ((m[1], m[2]) for m in _SIDE.finditer(text or '')
                if not any(a <= m.start() < b for a, b in company))
    yield from ((m[2], m[1]) for m in _SIDE_OF.finditer(text or ''))


_BESIDE = re.compile(r"\b(?:beside|next to|alongside|against)\s+(?:the\s+)?([\w-]+)", re.I)
# "his right arm extended across Daphne's back", 'her left hand on Martin's right shoulder'
_AROUND = re.compile(r"\b(?:(?:his|her|their)\s+)?(left|right)\s+(?:arm|hand)\b[^.;:]{0,50}?\b(?:around|across|behind|over)"
                     r"\s+(?:\w+\s+){0,2}?([\w-]+)['’]s\s+(?:back|waist|shoulders|shoulder blades?)\b", re.I)
_ON_SHOULDER = re.compile(r"\b(?:(?:his|her|their)\s+)?(left|right)\s+hand\b[^.;:]{0,40}?\bon\s+([\w-]+)['’]s\s+"
                          r"(left|right)\s+shoulder\b", re.I)
SIDES = {'left': -1, 'right': 1}
_ORDINALS = ('first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth',
             'eleventh', 'twelfth')
# 'Tier 4 counting from stage side', 'row 3', 'the fourth row', 'back row'; counted from the back when it says so
_ROW = re.compile(rf"\b(?:(?:row|tier)\s+(\d+)|({'|'.join(_ORDINALS)})\s+(?:row|tier)|(front|back|last|top|rear|highest|"
                  rf"middle)\s+(?:row|tier))\b(?:[^.;,]{{0,30}}?\bfrom\s+the\s+(back|top|rear|entrance|door))?", re.I)
AISLE = re.compile(r'\baisle\b', re.I)


def facing(item: dict) -> Vec | None:
    """The way an object faces (anchor convention: 0° toward the entrance); None when it has no facing."""
    deg = item.get('facing_degrees_y')
    if not isinstance(deg, (int, float)) or deg < 0:
        return None
    return math.sin(math.radians(deg)), -math.cos(math.radians(deg))


def row(front: Vec) -> Vec:
    """Along a seat's places: toward image-right, else toward the far wall."""
    return (-front[1], front[0]) if -front[1] > 1e-9 or abs(front[1]) <= 1e-9 and front[0] > 0 else (front[1], -front[0])


def right_of(face: Vec) -> Vec:
    """A person's own right, for one facing `face`."""
    return face[1], -face[0]


def point(item: dict, room_m) -> Vec:
    return float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]


def toward(axis: Vec, origin: Vec, target: Vec) -> int:
    """+1 when `target` lies along `axis` from `origin`, -1 against it, 0 square to it."""
    dot = axis[0] * (target[0] - origin[0]) + axis[1] * (target[1] - origin[1])
    return (dot > 1e-6) - (dot < -1e-6)


def row_named(text: str, rows: int) -> int | None:
    """The row (0 = the front) the text seats someone in, of a block of `rows`; None when it names none."""
    m = _ROW.search(text or '')
    if not m or rows < 1:
        return None
    word = (m[3] or '').lower()
    i = (int(m[1]) - 1 if m[1] else _ORDINALS.index(m[2].lower()) if m[2]
         else rows // 2 if word == 'middle' else 0 if word == 'front' else rows - 1)
    i = rows - 1 - i if m[4] and word not in ('back', 'last', 'top', 'rear', 'highest') else i
    return min(rows - 1, max(0, i))


def end_anchor(text: str) -> str | None:
    """The anchor a seat's end is named by ('the end toward [entrance-door]')."""
    m = _END.search(text or '')
    return m and (m[2] or m[3])


def lies_toward(text: str) -> tuple[str, int] | None:
    """(anchor, +1) for 'head toward [anchor]', (anchor, -1) for 'feet toward [anchor]'."""
    m = _LIES.search(text or '')
    return m and (m[2], 1 if m[1].lower().startswith('head') else -1)


def head_end(item: dict) -> Vec | None:
    """Where a body on this furniture has its head by default: a bed's headboard (its facing is its foot), a sofa's
    or bench's image-right (else far) end."""
    front = facing(item)
    if not front:
        return None
    return (-front[0], -front[1]) if classify_object(item) == 'bed' else row(front)


def _names(word: str, names) -> str | None:
    """The name a word, or two ('Stanton Frelaine', 'Martin and'), names."""
    return next((n for w in dict.fromkeys((word.lower().replace(' ', '-'), word.lower().split()[0])) for n in names
                 if w == n.lower() or w in re.split(r'[- ]+', n.lower())), None)


def person_side(text: str, target: str | None, names) -> int:
    """-1/+1 when the text puts this person on the target's own left/right ('on Martin's left', 'to his right');
    0 when it says no side."""
    for whom, side in _sides_said(text, names):
        if whom is None or (who := _names(whom, names)) and who == target:
            return SIDES[side.lower()]
    return 0


def company_side(text: str, target: str | None, names) -> int:
    """The target's own side this person is on when the text has the target on theirs ('with Martin on his left'),
    the two facing one way; 0 unsaid."""
    return next((-SIDES[side.lower()] for who, side, _ in _company(text, names) if who == target), 0)


def sides(actors: list[dict]) -> dict[tuple[str, str], int]:
    """(a, b) → the side of b's own that a is on, -1 left / +1 right, from the actors' position texts; side by side
    and facing one way, b is then on a's other side."""
    names = [a.get('name', '') for a in actors]
    out = {}
    for a in actors:
        text = a.get('position') or ''
        for who, side, _ in _company(text, names):
            if who != a.get('name'):
                out[(who, a['name'])] = SIDES[side.lower()]
                out.setdefault((a['name'], who), -SIDES[side.lower()])
        for said, side in _sides_said(text, names):
            whom = _names(said, names) if said else (a.get('placement') or {}).get('target') or None
            if whom and whom != a.get('name') and whom in names:
                out[(a['name'], whom)] = SIDES[side.lower()]
                out.setdefault((whom, a['name']), -SIDES[side.lower()])
    return out


def hand_issues(actors: list[dict]) -> list[tuple[str, str]]:
    """(name, message) for a hand or arm the stated side contradicts (prompts.NEAR_SIDE), and for someone set beside
    or touching another with no side stated."""
    names = [a.get('name', '') for a in actors]
    side = sides(actors)
    out = []
    for a in actors:
        name, text = a.get('name', ''), f"{a.get('position') or ''}; {a.get('pose') or ''}"
        for m in _AROUND.finditer(text):
            if (other := _names(m[2], names)) and other != name and (where := side.get((other, name))) \
                    and SIDES[m[1].lower()] != where:
                out.append((name, f"{m[1].lower()} arm around {other}'s back, but {other} is on {name}'s "
                                  f"{'left' if where < 0 else 'right'}: that is the far arm. {NEAR_SIDE}"))
        for m in _ON_SHOULDER.finditer(text):
            other = _names(m[2], names)
            near = other and side.get((name, other))
            if near and SIDES[m[3].lower()] != near and SIDES[m[1].lower()] != -near:
                out.append((name, f"{m[1].lower()} hand on {other}'s far ({m[3].lower()}) shoulder reaches across both "
                                  f"bodies: {name} is on {other}'s {'left' if near < 0 else 'right'}. {NEAR_SIDE}"))
        touched = {o for m in [*_AROUND.finditer(text), *_ON_SHOULDER.finditer(text), *_BESIDE.finditer(text)]
                   if (o := _names(m[2] if m.re is not _BESIDE else m[1], names)) and o != name}
        out += [(name, f"beside or touching {o} with no side: say whose left or right ('on {o}'s left'). {NEAR_SIDE}")
                for o in sorted(touched) if (name, o) not in side]
    return out


SEAT_PITCH_M = 0.55  # one theatre seat along its row
_FILL = {'none': 0.0, 'empty': 0.0, 'sparse': 0.25, 'light': 0.3, 'low': 0.3, 'moderate': 0.55, 'medium': 0.55,
         'busy': 0.75, 'dense': 0.85, 'heavy': 0.85, 'packed': 0.95, 'full': 0.95}
_TAKEN_M = 0.4  # an actor this close to a seat sits in it


def _share(density: str) -> float:
    return next((v for k, v in _FILL.items() if k in (density or '').lower()), 0.5 if density else 0.0)


def audience(anchors: dict, room_m, density: str, actors=()) -> list[tuple[float, float, float, float]]:
    """(x, y, floor, facing) in metres and degrees of the extras seated in raked blocks (room_models.tiers): each
    seat filled by a hash of block, row and seat, so the same seats are taken in every panel and scene (stable
    neighbours); none in a seat an actor (x, y in metres) holds."""
    share, w, d = _share(density), *room_m
    out = []
    for b in anchors.get('objects', []) if share else ():
        rows, rise = tiers(b)
        if not rows or not (front := facing(b)):
            continue
        along = row(front)
        bx, by = float(b.get('x', 0.5)) * w, float(b.get('y', 0.5)) * d
        fw, fd = float(b.get('width_x') or 0) * w, float(b.get('depth_y') or 0) * d
        depth, length = abs(front[0]) * fw + abs(front[1]) * fd, abs(along[0]) * fw + abs(along[1]) * fd
        seats = max(1, int(length / SEAT_PITCH_M))
        for r in range(rows):
            back = depth / 2 - (r + 0.5) * depth / rows
            for k in range(seats):
                key = hashlib.sha1(f"{b.get('id')}:{r}:{k}".encode()).digest()[0] / 256
                off = (k + 0.5) * length / seats - length / 2
                x, y = bx + front[0] * back + along[0] * off, by + front[1] * back + along[1] * off
                if key < share and all(math.dist((x, y), a) > _TAKEN_M for a in actors):
                    out.append((x, y, r * rise, float(b['facing_degrees_y'])))
    return out


def neighbours(at: tuple[float, float], face: tuple[float, float], crowd, inside) -> dict[int, str]:
    """What is beside a sitter, one SEAT_PITCH_M along the row on their left (-1) and right (+1): 'taken' by an
    extra, 'empty', or the 'aisle' where `inside(x, y)` says the row has ended."""
    right = right_of(face)
    out = {}
    for side in (-1, 1):
        x, y = at[0] + right[0] * side * SEAT_PITCH_M, at[1] + right[1] * side * SEAT_PITCH_M
        out[side] = ('aisle' if not inside(x, y) else
                     'taken' if any(math.dist((x, y), c[:2]) < SEAT_PITCH_M / 2 for c in crowd) else 'empty')
    return out
