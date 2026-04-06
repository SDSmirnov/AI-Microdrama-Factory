"""Rules of a furnished room, prompt text and check together: layout, dressing, counters, cabins, hall scale."""
import re

from lib.core.prompts import HALL_SCALES, article
from lib.studio.geometry.rooms.room_models import classify_object, is_cabin

# Nothing hides what is watched or bars what is opened (Martin-Daphne: the vocabulary set a lamp table between two
# armchairs before the TV console, square in the sofa's sightline). The vocabulary, its critique and the plan prompt
# all read FUNCTIONAL_LAYOUT; plan_issues._front_issues checks the plan against the same numbers.
FRONT_CLEAR_M = {'monitor': 0.8, 'cabinet': 0.5, 'shelf': 0.5}  # floor kept clear before the face, across its width
LOW_M = 0.45  # a coffee table or a stool this low stands in front of anything
FUNCTIONAL_LAYOUT = (f"FUNCTIONAL LAYOUT: nothing creates an unintended obstacle to SEE or USE other furniture, unless "
                     f"the story needs that exact obstruction. Keep {FRONT_CLEAR_M['monitor']:g} m before a screen (TV, "
                     f"monitor) and {FRONT_CLEAR_M['cabinet']:g} m before a cabinet, console, bookshelf or appliance, "
                     f"across its width, free of anything taller than {LOW_M:g} m (a coffee table may stand there); no "
                     f"lamp, side table, plant or chair back stands between a seat and the screen, fireplace or mirror "
                     f"it faces. A wall too short for everything along it in one row: move side tables, lamps and "
                     f"accent chairs to open corners or flanking spots, or drop set dressing the story does not name; "
                     f"never layer them in front of a console or shelf. Every seat turns toward what it is used with: "
                     f"the table, screen or people of its group; seats flanking one table face it from both sides, "
                     f"never the same way.")
# Shekley, a weak vocabulary model: a kitchen of a table, a stove and a counter, chairs, sink and icebox missing; a
# hotel room with no wardrobe or lamp; "the right wall is bare plaster" written where nothing said so. The renders
# looked like an empty 3D model. The vocabulary and its critique read DRESSED_SET; dressing_issues counts the pieces.
M2_PER_PIECE, PIECES = 4.0, (6, 12)  # a dressed room holds a piece per this many m², within these bounds
DRESSED_SET = ("DRESSED SET: the room is furnished as a real one of its kind and era in use, never a bare stage: the "
               "furniture, appliances, storage, lighting, textiles, wall decor and surface clutter such a room "
               f"typically holds, about one piece per {M2_PER_PIECE:g} m² of floor ({PIECES[0]} to {PIECES[1]} or "
               "more), unless the text says it is bare. A table people eat or work at has its chairs; a kitchen its "
               "sink, cupboards and refrigerator or icebox; a bedroom its wardrobe and lamps; a shop its till, stock "
               "and display. A wall is called bare only to forbid an invented door or window, never to leave it "
               "empty of what such a room puts there.")
# A bookcase or a box in the middle of a floor stands before every view of the room and every walk across it. Waist high,
# a desk, a counter, a shop's gondola is seen and acted over. Read by the vocabulary, its critique and PLAN_RULES;
# center_issues checks the vocabulary, plan_issues._center_issues the plan.
WAIST_M, WIDE_M = 1.1, 0.8  # nothing taller than the one and wider than the other stands in the middle
OPEN_CENTER = (f"OPEN CENTRE: the middle of a room stays open to the eye. Nothing both taller than {WAIST_M:g} m (waist "
               f"height) and wider than {WIDE_M:g} m stands there: a bookcase, wardrobe, cabinet, refrigerator, stack of "
               "crates or screen stands with its back against a wall. A desk, table, counter, sofa or bed may stand in "
               "the middle. The exceptions are a column, stairs or a cabin of the building, the shelving aisles of a shop, "
               "library or warehouse, and the one thing such a room is built round (a machine, a stage, an altar), "
               "whose description says it stands in the centre.")
_STORAGE = frozenset({'cabinet', 'shelf', 'crate'})
_AISLED = re.compile(r'\b(?:shop|store|supermarket|grocery|pharmacy|drugstore|bookshop|bookstore|library|archive|warehouse|'
                     r'stock ?room|storage|depot|cargo hold|cellar)\b', re.I)
_CENTRAL = re.compile(r'\b(?:(?:room|floor|cent(?:er|re)|middle)[- ]cent(?:er|re)|(?:in|at|on|near) the (?:\w+ )?(?:cent(?:er|re)|middle)|'
                      r'cent(?:er|re) of the (?:room|floor)|middle of the (?:room|floor)|central(?:ly)?|free-?standing|island)\b', re.I)


def built_round(category: str, description: str, room: str) -> bool:
    """A tall thing OPEN_CENTER lets stand in the middle: shelving of a shop, library or store, else what is no
    storage and is described as standing there."""
    return bool(_AISLED.search(room)) if category in _STORAGE else bool(_CENTRAL.search(description))


_IN_THE_MIDDLE = re.compile(r'\b(?:cent(?:er|re)|middle) of the (?:room|floor)\b|\bfree-?standing\b', re.I)
_WALL_OR_LOW = re.compile(r'\b(?:walls?|corner|low|waist|knee)\b', re.I)  # 'against the left wall, near the middle'


def center_issues(vocabulary: list[dict], room: str) -> list[str]:
    """OPEN_CENTER in the vocabulary: storage described in the middle of the floor, at no wall and not low."""
    if _AISLED.search(room):
        return []
    return [f"{p['id']} stands in the middle of the room: storage stands with its back against a wall"
            for p in vocabulary if p.get('kind') == 'object' and p.get('id')
            and classify_object({'id': p['id'], 'label': p['id'].replace('-', ' ')}) in _STORAGE
            and _IN_THE_MIDDLE.search(said := p.get('description') or '') and not _WALL_OR_LOW.search(said)]


# HALL_SCALES (prompts): scale_issues checks a room against the table HALL_SCALE states
_HALL_KINDS = [(kind, re.compile(rf'\b(?:{words})s?\b', re.I), h, area)  # whole words: 'cinematic' is no cinema
               for kind, words, h, area in HALL_SCALES]


def hall_scale(text: str) -> tuple[str, float, float] | None:
    """(kind, least height m, least floor m²) of the hall its first clause names ('Small neighborhood cinema
    auditorium, 10 x 7 m'); None for any other room."""
    head = re.split(r'[,.;\n]', re.sub(r'^\W*room size:\s*', '', text or '', flags=re.I), maxsplit=1)[0]
    return next(((kind, h, area) for kind, words, h, area in _HALL_KINDS if words.search(head)), None)


def scale_issues(text: str, room_m, height_m: float | None) -> list[str]:
    """HALL_SCALE in code: a hall lower or smaller than its kind."""
    if not (scale := hall_scale(text)) or not scale[1]:
        return []
    kind, least_h, least_area = scale
    issues = []
    if height_m and height_m < least_h:
        issues.append(f"{article(kind)} {kind} {height_m:g} m high: a real one is at least {least_h:g} m; raise its ceiling")
    if room_m and (area := room_m[0] * room_m[1]) < least_area:
        issues.append(f"{article(kind)} {kind} of {area:.0f} m²: a real one is at least {least_area:g} m²; give it its real "
                      f"size")
    return issues


_NOT_PIECES = frozenset({'door', 'window', 'gate', 'panel'})
_TABLES, _SEATS_AT = frozenset({'table'}), frozenset({'chair', 'sofa', 'bench'})


def dressing_issues(vocabulary: list[dict], room_m) -> list[str]:
    """DRESSED_SET in code: fewer pieces than the room's floor asks for, or a table with no seat in the room."""
    kinds = [classify_object({'id': p['id'], 'label': p['id'].replace('-', ' ')})
             for p in vocabulary if p.get('kind') == 'object' and p.get('id')]
    pieces = [k for k in kinds if k not in _NOT_PIECES]
    issues = []
    if room_m and len(pieces) < (need := int(min(PIECES[1], max(PIECES[0], room_m[0] * room_m[1] / M2_PER_PIECE)))):
        issues.append(f"{len(pieces)} pieces of furniture and dressing in {room_m[0] * room_m[1]:.0f} m²: a furnished "
                      f"room of this kind holds at least {need}; add what it typically holds")
    if _TABLES & set(kinds) and not _SEATS_AT & set(kinds):
        issues.append("a table with no chair, bench or sofa in the room: give it its seats")
    return issues


# A bar or shop counter pushed against the wall leaves the barman or cashier nowhere to stand (frequent in earlier
# plans). Read by the vocabulary, its critique and PLAN_RULES; plan_issues._service_issues checks STAFF_AISLE_M.
SERVICE_AISLE_M, STAFF_AISLE_M = 0.9, 0.6  # asked for, and the least a person stands in
SERVICE_COUNTER = (f"SERVICE COUNTERS: a counter served across (a bar, a shop, café or pharmacy counter, a checkout, "
                   f"a reception or ticket desk) stands out from the wall, with about {SERVICE_AISLE_M:g} m (never "
                   f"under {STAFF_AISLE_M:g} m) of free floor behind it where the barman, cashier or clerk stands, and "
                   f"that spot is its own zone (bar-behind-counter); a back bar, till shelf or bottle shelves may line "
                   f"the wall behind that aisle. Customers stand and sit on the other side. A worktop used from its "
                   f"front (a kitchen counter, a galley) stands against the wall.")
# A booth row 0.54 m deep with its doors 0.9 m out and its zone outside it (Shekley's Drugstore): the man stood in front
# of the glass, and the close shot filmed through the back panel. Read by the vocabulary, its critique and PLAN_RULES;
# plan_issues._cabin_issues checks it, room_models.is_cabin names a cabin.
CABIN_INSIDE_M = 0.9  # the least a person stands in
CABIN_FACE_M = 0.15  # a door or zone this far off a cabin's footprint is on its face
CABIN = (f"CABINS: a booth, cubicle, kiosk or lift car a person stands in (a phone booth, a shower cabin) is one object "
         f"whose custom_shape draws its walls, roof and door, panes in tone glass, at least {CABIN_INSIDE_M:g} m inside "
         f"each way (a row of booths: one object, a partition between each). The zone of whoever stands in it lies "
         f"inside its footprint, and its door object, if any, on its front face.")


def cabin_at(x: float, y: float, anchors: dict, room_m) -> str | None:
    """The cabin (room_models.is_cabin) whose footprint, CABIN_FACE_M around, holds this point in metres: its door
    stands in the cabin's own wall, not in a partition across the room."""
    w, d = room_m
    for o in anchors.get('objects', []):
        if is_cabin(o):
            cx, cy = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
            hx, hy = float(o.get('width_x') or 0) * w / 2, float(o.get('depth_y') or 0) * d / 2
            if abs(x - cx) <= hx + CABIN_FACE_M and abs(y - cy) <= hy + CABIN_FACE_M:
                return o.get('id')
    return None


_GLASS_WORD = re.compile(r'\b(?:glass|glazed|glazing)\b', re.I)


def glazed(door: dict, anchors: dict, room_m) -> bool:
    """A door drawn as a pane in its frame: its id or label names glass, or it is a cabin's door and the cabin's
    custom_shape has glass parts (Shekley S2: the booth doors drew as solid leaves over the man inside)."""
    if _GLASS_WORD.search(f"{door.get('id', '').replace('-', ' ')} {door.get('label', '')}"):
        return True
    w, d = room_m
    cabin = cabin_at(float(door.get('x', 0.5)) * w, float(door.get('y', 0.5)) * d, anchors, room_m)
    shape = next((o.get('custom_shape') for o in anchors.get('objects', []) if cabin and o.get('id') == cabin), None)
    return any(op.get('tone') == 'glass' for op in (shape or {}).get('operations', []))
