"""What a description says of its objects: rows, heights, which way a thing faces."""
import re

from lib.studio.geometry.rooms.plan_shapes import _num
from lib.studio.geometry.rooms.room_models import is_aerial, tiers
from lib.studio.geometry.rooms.stand_issues import _OVER, _SEAT_ROWS

_FACES = re.compile(r'\b(?:faces|facing|faced|oriented|turned)\s+(?:toward(?:s)?\s+|to\s+)?(?:the\s+)?'
                    r'(entrance|far(?:-|\s)wall|image-left|image-right)', re.I)
_FACING_DEG = {'entrance': 0.0, 'image right': 90.0, 'far wall': 180.0, 'image left': 270.0}

# Learning's gurney: 'Head end toward far wall (facing 180°)' — the plan took a bed's facing for its head's direction
_HEAD_AT = re.compile(r'\bhead(?:board|[- ]end)?\s+(?:is\s+|sits\s+|stands\s+)?(?:toward(?:s)?|against|at|by|to)\s+'
                      r'(?:the\s+)?(entrance|far(?:-|\s)wall|image-left|image-right)', re.I)


def _stated_head(notes: str) -> tuple[str, float] | None:
    """('the far wall', 0) when a bed's notes put its head end at a wall: its facing (its foot) is the opposite."""
    said = {re.sub(r'[-\s]+', ' ', m[1].lower()) for m in _HEAD_AT.finditer(notes)}
    return (f'its head end at the {(name := said.pop())}', (_FACING_DEG[name] + 180) % 360) if len(said) == 1 else None


def _stated_facing(notes: str) -> tuple[str, float] | None:
    """('the entrance', 0) when the notes say what the object faces; None when they say nothing or disagree."""
    said = {re.sub(r'[-\s]+', ' ', m[1].lower()) for m in _FACES.finditer(notes)}
    return (f'the {(name := said.pop())}', _FACING_DEG[name]) if len(said) == 1 else None


_RISE_SAID = re.compile(r'\btier_rise_m\W{0,3}(\d+(?:\.\d+)?)|\brising (\d+(?:\.\d+)?) ?m (?:a|per|each) (?:row|tier)\b')


def rows_described(anchors: dict, vocabulary: list[dict] | None) -> dict:
    """Each seating block's rows and rise (`tiers`), read from its vocabulary description too: Shekley's Kino planned
    'four rows of cinema seats' with no tiers and came out flat."""
    said = {p['id']: p.get('description') or '' for p in vocabulary or [] if p.get('id')}

    def counted(o: dict) -> dict:
        text = f"{o.get('description') or ''} {said.get(o.get('id'), '')}"
        # a stand its anchors called a generic block, 'ten concrete tiers with benches' (Sevens.07's arena)
        seats = {} if tiers(o)[0] or _OVER.search(o.get('id') or '') or not _SEAT_ROWS.search(text) else {
            'category': 'bench'}
        if stated := _RISE_SAID.search(text):
            seats['tier_rise_m'] = float(stated[1] or stated[2])
        rows, rise = tiers({**o, **seats, 'description': text})
        if not rows:
            return o
        w, d = (anchors.get('room_m') or (0, 0))[:2]
        inner = {k: min(0.95, float(m[1]) / (span * _num(o.get(size)))) for k, span, size in (
            ('inner_x', w, 'width_x'), ('inner_y', d, 'depth_y'))
            if o.get(k) is None and span and _num(o.get(size)) and (m := re.search(rf'\b{k}\W{{0,3}}(\d+(?:\.\d+)?) ?m\b', text))}
        return {**o, 'tiers': rows, 'tier_rise_m': seats.get('tier_rise_m', rise), **inner}

    return {**anchors, 'objects': [counted(o) for o in anchors.get('objects', [])]}


# '18 m tall', '2.5 m wide x 3 m tall', '14 m steel lattice tower': the height a description states
_HEIGHT_SAID = re.compile(r'\b(\d+(?:\.\d+)?) ?m (?:tall|high)\b|\b(\d+(?:\.\d+)?) ?m (?:[\w-]+ ){0,3}?'
                          r'(?:tower|mast|pole|pylon|pillar|column|wall|fence)\b', re.I)


def heights_described(anchors: dict, vocabulary: list[dict] | None) -> dict:
    """Each object's height_m its vocabulary entry gives, as a field or in its description, where the anchors left it
    out: Sevens.07's arena anchors gave no object a height, and an 18 m floodlight mast is drawn as a default box."""
    said = {p['id']: p for p in vocabulary or [] if p.get('id')}

    def sized(o: dict) -> dict:
        entry = said.get(o.get('id'), {})
        m = _HEIGHT_SAID.search(entry.get('description') or '')
        stated = _num(entry.get('height_m')) or (float(m[1] or m[2]) if m else 0)
        return {**o, 'height_m': stated} if stated > 0 and not _num(o.get('height_m')) > 0 else o

    return {**anchors, 'objects': [sized(o) for o in anchors.get('objects', [])]}


_ABOVE = re.compile(r'\b(\d+(?:\.\d+)?) ?m (?:above|over|up)\b', re.I)


def described(anchors: dict, vocabulary: list[dict] | None) -> dict:
    """An outdoor plan as its vocabulary states it where a weak anchor reading drifted (Sevens.07's arena): rows,
    rises and openings (rows_described), heights (heights_described), a wire's stated height over the ground, z in
    metres back to a share of the height, and
    no room-wide entry (the place, its ground) drawn as one object over all of it."""
    anchors = heights_described(rows_described(anchors, vocabulary), vocabulary)
    said = {p['id']: p.get('description') or '' for p in vocabulary or [] if p.get('id')}
    room_h = _num(anchors.get('room_height_m'))
    up = {o['id']: float(m[1]) / room_h for o in anchors.get('objects', []) if room_h and is_aerial(o)
          and (m := _ABOVE.search(said.get(o['id'], '')))}  # 'a steel cable 14 m above the sand'
    anchors = {**anchors, 'objects': [{**o, 'z': up[o['id']]} if o.get('id') in up else o
                                      for o in anchors.get('objects', [])]}
    wide = {p['id'] for p in vocabulary or [] if p.get('kind') == 'room-wide'}
    metres = room_h > 1 and any(_num(o.get('z')) > 1 for o in anchors.get('objects', []))
    return {**anchors, 'objects': [
        {**o, 'z': _num(o.get('z')) / room_h} if metres else o
        for o in anchors.get('objects', []) if o.get('id') not in wide or o.get('tiers')]}
