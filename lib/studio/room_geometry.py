"""Shared room-dimension helpers.

Used by both the room-view prompt builder (``artist.py``) and the Blender
sketch spec builder (``room_sketch.py``) so both sides resolve the ceiling
height and the view aspect ratio the same way.
"""
import logging
import math
import re

from lib.core.prompts import HALL_SCALES, RAKE_HEADROOM_M, RAKE_RISE_M, article
from lib.studio.render3d.shapes import HEADROOM_M
from lib.studio.room_models import (DEFAULT_HEIGHT_M, classify_object, is_aerial, is_cabin, is_facade, is_oval, is_ring,
                                   is_sloped, tiers, walkable_floor_m)

logger = logging.getLogger(__name__)

# web/index.js:1123 uses 3.0 m when a description gives no ceiling height.
FALLBACK_ROOM_HEIGHT_M = 3.0
# Accepted ceiling heights: a concert hall, cathedral nave or hangar is 15–40 m.
ROOM_HEIGHT_RANGE_M = (1.5, 40.0)

WALL_NAMES = {'x0': 'image-left wall', 'x1': 'image-right wall', 'y0': 'entrance wall', 'y1': 'far wall'}

# Wall views cut the room 0.5 m inside the camera wall: the wall and everything
# before the cut are hidden (behind the camera). Shared by the sketch (cut plane
# and culling) and by the render/QA anchor block (hidden objects, depths).
WALL_INSET_M = 0.5

# Adult eye level; _VIEW_CAMERA has no height component.
CAMERA_HEIGHT_M = 1.55
ROOM_EYE_MIN_M = 1.2


def room_eye_m(room_h: float) -> float:
    """Lens height of a room view: mid-wall, as an interior is photographed, so a level frame shows as much floor as
    ceiling; never above eye level nor below ROOM_EYE_MIN_M (at eye level a 2.7 m room's floor entered 4.5 m out)."""
    return min(CAMERA_HEIGHT_M, max(ROOM_EYE_MIN_M, room_h / 2))


def camera_z_scale_m(room_h: float) -> float:
    """Metres per unit of a panel's camera_z. The screenplay writes camera_z as a human-scale ladder for a 3 m room
    (0.55 = standing eye level, 0.80 = crane), so a taller room keeps that scale and a lower one squeezes it."""
    return min(room_h, FALLBACK_ROOM_HEIGHT_M)

# What each room view's camera cannot see. Descriptions written from the
# vocabulary routinely place these elements in frame; renders and QA must not.
BEHIND_CAMERA = {
    'View-From-Entrance': 'the entrance wall with its door, doorframe and threshold',
    'View-To-Entrance': 'the far wall with its windows and fixtures',
    'View-From-Left-Wall': 'the left wall (x=0) and everything mounted on it',
    'View-From-Right-Wall': 'the right wall (x=1) and everything mounted on it',
    'View-Center-To-Far': 'the entrance wall with its door, and the entrance half of the room',
    'View-Center-To-Entrance': 'the far wall with its windows, and the far half of the room',
    'View-Center-To-Left': 'the right wall (x=1) and the right half of the room',
    'View-Center-To-Right': 'the left wall (x=0) and the left half of the room',
    'View-By-Far-Wall': 'the entrance wall and all mid-room furniture: the room is cut ~1.5 m before the far wall',
    'View-By-Entrance': 'the far wall and all mid-room furniture: the room is cut ~1.5 m before the entrance wall',
    # Outdoor: View-Primary at the station, the others a quarter in looking across the middle (view_geometry.view_camera).
    'View-Primary': 'everything the description places BEHIND the station',
    'View-Opposite': 'the far end the description places AHEAD, beyond three quarters of the way',
    'View-Ortho-Primary': 'the LEFT side the camera stands on: its facade and edge',
    'View-Ortho-Opposite': 'the RIGHT side the camera stands on: its facade and edge',
    # Wide views (view_catalog.WIDE_VIEWS): from one side's curb, a three-quarter angle across at the other.
    'View-Primary-Ortho-Wide': 'the LEFT side the camera stands on, and the near end behind it',
    'View-Primary-Opposite-Ortho-Wide': 'the RIGHT side the camera stands on, and the far end behind it',
    # Rooftop edges (view_catalog.ROOFTOP_EDGE_VIEWS): inside one, looking out; outside one, looking onto the roof.
    **{f'View-{e}-Edge-Out': f"the rest of the roof behind the camera and its {o.lower()} edge" for e, o in (
        ('Front', 'Rear'), ('Rear', 'Front'), ('Left', 'Right'), ('Right', 'Left'))},
    **{f'View-{e}-Edge-In': f"whatever lies beyond the roof's {e.lower()} edge, behind the hovering camera"
       for e in ('Front', 'Rear', 'Left', 'Right')},
}


def behind_camera_rule(view_suffix: str) -> str:
    hidden = BEHIND_CAMERA.get(view_suffix)
    return (
        f"BEHIND THE CAMERA, NOT VISIBLE: {hidden}. Never show or require it, "
        "even where a description places it in frame."
    ) if hidden else ''


ROOM_VIEW_SUFFIXES = ('View-From-Entrance', 'View-To-Entrance', 'View-From-Left-Wall', 'View-From-Right-Wall',
                      'View-Center-To-Far', 'View-Center-To-Entrance', 'View-Center-To-Left', 'View-Center-To-Right',
                      'View-By-Far-Wall', 'View-By-Entrance')
# One walkable level is one room: an attic, loft, mezzanine, gallery or theatre balcony is a room of its own. Room
# detail, render and QA prompts all read it through view_rule; room_plan's check rejects a floor above HEADROOM_M.
LEVEL_OPENING = (f"ONE LEVEL, ONE ROOM: this room is one walkable floor. Stairs up to another level (an attic, a "
                 f"loft, a mezzanine, a gallery, a balcony) end at an opening at their head: a ceiling hatch, a "
                 f"doorway, a dark gap. The floor beyond it is another room, never shown or required here. A step, "
                 f"a stage, a podium or a half landing under {HEADROOM_M:g} m is part of this floor.")


# An outdoor place is told apart by its landmarks: a 105 m street of one uniform facade gave people and things nothing
# to stand by (Sniper's O'Connell Street: the 0.9 m barber pole was the only mark on its right side). Where the look is
# decided (casting, the View-Primary render and its QA) and the anchor reading take LANDMARKS; landmark_issues checks
# the anchors. Derived views copy the truth view, so they never get it: they would invent landmarks it lacks.
LANDMARK_HEIGHT_M = 2.0   # seen in a wide shot
LANDMARK_GAP_M = 15.0     # the most depth along a built or planted side without one
LANDMARK_REACH_M = 6.0    # a standing zone lies this close to the landmark it is named by
_UNMARKING = ('door', 'window', 'patch', 'panel', 'artwork', 'curb', 'sidewalk')  # alike everywhere: no landmark
LANDMARKS = (f"LANDMARKS: along each built or planted side, and at the far end, a distinct landmark at least every "
             f"{LANDMARK_GAP_M:g} m of depth, at least {LANDMARK_HEIGHT_M:g} m tall so a wide shot shows it (a lamppost "
             f"of its own kind, a pillar box, a tram pole, a statue, a tree, an awning of one colour, an arched "
             f"doorway, a church front). The left side and the right side differ. A long row of facades is several "
             f"buildings, each with one trait of its own (colour, storeys, awning, cornice), never lettering. Every "
             f"standing spot lies by a landmark and is named after it.")

# A street is its facades: a View-Primary text naming four buildings a side gave anchors of 4 m blocks with bare gaps
# between them (Sevens' side street off Lexington). detail-rooms lists every building along each built side, the
# outdoor anchor reading places them back to back; frontage_issues checks the list.
FRONTAGE_SHARE = 0.9  # facades cover this much of a built side: a gap, an alley, a side street is the rest
STREET_FRONTAGE = ("FRONTAGE: a side lined with buildings is one facade entry per building (its id ends in -facade), "
                   "listed in order from the near end, behind the View-Primary camera, to the far end. Their "
                   "frontages along the street add up to the place's whole length: no stretch is left bare but an "
                   "alley or side street the description names. Each states its storeys and height, wall material and "
                   "colour, its ground floor (a shop and its awning, a bar, an entrance with its stoop) and one trait "
                   "of its own (colour, storeys, awning, cornice, fire escape); a building the story names keeps its "
                   "place and look. Stands (rows of seats along an arena, pitch or track) are no facade: they are "
                   "seating blocks in rows (RAKED SEATING).")


def frontage_issues(vocabulary: list[dict], length_m: float) -> list[str]:
    """A built side's facades short of the place's length, or overrunning it, or unsized (STREET_FRONTAGE)."""
    issues = []
    if unsized := [p['id'] for p in vocabulary if is_facade(p)
                   and not (float(p.get('frontage_m') or 0) > 0 and float(p.get('height_m') or 0) > 0)]:
        issues.append(f"give frontage_m and height_m for {', '.join(unsized)}")
    for side in ('left', 'right'):
        if not (facades := [p for p in vocabulary if p.get('side') == side and is_facade(p)]):
            continue  # open ground, water, a park: nothing built to cover
        run = sum(float(p.get('frontage_m') or 0) for p in facades)
        if run < FRONTAGE_SHARE * length_m:
            issues.append(f"the {side} side's facades cover {run:g} of {length_m:g} m: add the buildings between and "
                          "beyond them, each with a trait of its own, until the side has no bare stretch")
        elif run > length_m / FRONTAGE_SHARE:
            issues.append(f"the {side} side's facades run {run:g} m along a {length_m:g} m place: shorten their "
                          "frontages to fit it")
    return issues


# Nothing hides what is watched or bars what is opened (Martin-Daphne: the vocabulary set a lamp table between two
# armchairs before the TV console, square in the sofa's sightline). The vocabulary, its critique and the plan prompt
# all read FUNCTIONAL_LAYOUT; room_plan._front_issues checks the plan against the same numbers.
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
# plans). Read by the vocabulary, its critique and PLAN_RULES; room_plan._service_issues checks STAFF_AISLE_M.
SERVICE_AISLE_M, STAFF_AISLE_M = 0.9, 0.6  # asked for, and the least a person stands in
SERVICE_COUNTER = (f"SERVICE COUNTERS: a counter served across (a bar, a shop, café or pharmacy counter, a checkout, "
                   f"a reception or ticket desk) stands out from the wall, with about {SERVICE_AISLE_M:g} m (never "
                   f"under {STAFF_AISLE_M:g} m) of free floor behind it where the barman, cashier or clerk stands, and "
                   f"that spot is its own zone (bar-behind-counter); a back bar, till shelf or bottle shelves may line "
                   f"the wall behind that aisle. Customers stand and sit on the other side. A worktop used from its "
                   f"front (a kitchen counter, a galley) stands against the wall.")
# A booth row 0.54 m deep with its doors 0.9 m out and its zone outside it (Shekley's Drugstore): the man stood in front
# of the glass, and the close shot filmed through the back panel. Read by the vocabulary, its critique and PLAN_RULES;
# room_plan._cabin_issues checks it, room_models.is_cabin names a cabin.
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


def view_rule(view_suffix: str) -> str:
    """What a view's prompts state about its frame: what is behind its camera and, for a room, LEVEL_OPENING."""
    return ' '.join(filter(None, [behind_camera_rule(view_suffix),
                                  LEVEL_OPENING if view_suffix in ROOM_VIEW_SUFFIXES else '']))


def _span_m(o: dict, room_m) -> tuple[float, float, float, float]:
    """(x0, x1, y0, y1) of an anchor's footprint in metres."""
    w, d = room_m
    x, y = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
    hw, hd = float(o.get('width_x') or 0) * w / 2, float(o.get('depth_y') or 0) * d / 2
    return x - hw, x + hw, y - hd, y + hd


def landmarks(anchors: dict, room_m=None) -> list[dict]:
    """The objects a wide shot tells apart: tall enough, short enough along the depth to mark one stretch, and not a
    thing every stretch has (a door, a curb). room_m: the box the anchors are fractions of, if not their own."""
    d = float((room_m or anchors['room_m'])[1])
    return [o for o in anchors.get('objects', []) if o.get('id')
            and float(o.get('height_m') or 0) >= LANDMARK_HEIGHT_M and float(o.get('depth_y') or 0) * d <= LANDMARK_GAP_M
            and classify_object(o) not in _UNMARKING]


_SHOW_FLOOR = re.compile(r'\b(?:arena|sand|ring|pitch|stage|circus|ice rink|field of play)\b', re.I)


def _on(o: dict, x: float, y: float) -> bool:
    """A point, in room fractions, on an object's footprint."""
    return (abs(x - float(o.get('x', 0.5))) <= float(o.get('width_x') or 0) / 2
            and abs(y - float(o.get('y', 0.5))) <= float(o.get('depth_y') or 0) / 2)


def nearest_landmark(anchors: dict, x_m: float, y_m: float, room_m=None) -> tuple[str, float] | None:
    """(id, metres from its footprint) of the landmark nearest this point."""
    room_m = room_m or anchors['room_m']
    gaps = [(math.hypot(max(x0 - x_m, 0, x_m - x1), max(y0 - y_m, 0, y_m - y1)), o['id'])
            for o in landmarks(anchors, room_m) for x0, x1, y0, y1 in [_span_m(o, room_m)]]
    return min(gaps)[::-1] if gaps else None


_SIDE_WORDS = frozenset({'left', 'right', 'image', 'foreground', 'midground', 'background', 'far', 'near', 'zone',
                         'side', 'the', 'of', 'and', 'spot', 'area', 'mid', 'front', 'rear'})


def _words(text: str) -> set[str]:
    return {w for w in re.split(r'[^a-z0-9]+', (text or '').lower()) if len(w) > 2 and w not in _SIDE_WORDS}


def landmark_issues(anchors: dict) -> list[str]:
    """An outdoor place's anchors short of LANDMARKS: a built or planted side with a stretch longer than
    LANDMARK_GAP_M and no landmark, one tall object running further than that (a facade row: split it), both sides
    marked alike, a standing zone farther than LANDMARK_REACH_M from every landmark or not named after the nearest."""
    if not anchors.get('room_m'):
        return []  # no box to measure in: the anchor reading failed elsewhere
    w, d = (float(v) for v in anchors['room_m'])
    if metric := [o['id'] for o in anchors.get('objects', []) if o.get('id')
                  and max(float(o.get('width_x') or 0), float(o.get('depth_y') or 0)) > 1]:
        return [f"width_x and depth_y are fractions of room_m ({w:g} x {d:g} m), not metres: rescale "
                f"{', '.join(metric)} and every other footprint given in metres"]  # nothing else measures right
    marks, issues = landmarks(anchors), []
    if unsized := [o['id'] for o in anchors.get('objects', []) if o.get('id') and not o.get('height_m')
                   and float(o.get('depth_y') or 0) * d <= LANDMARK_GAP_M and classify_object(o) not in _UNMARKING]:
        issues.append(f"give height_m for {', '.join(unsized)}: a landmark is told by its height")
    for side, band in (('left', lambda x: x < 0.35), ('right', lambda x: x > 0.65)):
        tall = [o for o in anchors.get('objects', []) if band(float(o.get('x', 0.5)))
                and float(o.get('height_m') or 0) >= LANDMARK_HEIGHT_M]
        if not tall:
            continue  # open water, a field's edge: nothing built to mark
        ys = sorted(float(o.get('y', 0.5)) * d for o in marks if band(float(o.get('x', 0.5))))
        gaps = [(b - a, a) for a, b in zip([0.0, *ys], [*ys, d])]
        if wide := [(g, a) for g, a in gaps if g > LANDMARK_GAP_M]:
            stretches = ', '.join(f'{a:.0f}-{a + g:.0f} m' for g, a in wide)
            issues.append(f"the {side} side has no landmark over {stretches} of depth: add one at least every "
                          f"{LANDMARK_GAP_M:g} m, {LANDMARK_HEIGHT_M:g} m or taller, each of its own kind")
        for o in tall:
            if float(o.get('depth_y') or 0) * d > LANDMARK_GAP_M:
                issues.append(f"{o['id']} runs {float(o.get('depth_y') or 0) * d:.0f} m along the {side} side as one "
                              f"object: split it into the buildings it is, each with a trait of its own")
    left, right = ({' '.join(sorted(_words(o.get('label') or o['id']))) for o in marks if band(float(o.get('x', 0.5)))}
                   for band in (lambda x: x < 0.35, lambda x: x > 0.65))
    if left and right and 2 * len(left & right) > min(len(left), len(right)):
        issues.append(f"the left and right sides have the same landmarks ({', '.join(sorted(left & right))}): make "
                      "them differ, or a turned view cannot be told from its mirror")
    floors = [o for o in anchors.get('objects', []) if classify_object(o) == 'patch' and _SHOW_FLOOR.search(
        f"{o.get('id') or ''} {o.get('label') or ''}")]
    rings = [o for o in ringed(seats_in_rows(anchors)).get('objects', []) if is_ring(o)]
    for z in anchors.get('zones', []):
        zx, zy = float(z.get('x', 0.5)), float(z.get('y', 0.5))
        if not z.get('id') or any(_on(o, zx, zy) for o in floors) or any(
                ring_share(o, zx * w, zy * d, (w, d)) is None for o in rings):
            continue  # a performer's mark on the sand, in the stands' opening, is told by the floor round it
        near = nearest_landmark(anchors, float(z.get('x', 0.5)) * w, float(z.get('y', 0.5)) * d)
        if not near or near[1] > LANDMARK_REACH_M:
            issues.append(f"zone {z['id']} is {f'{near[1]:.0f} m from [{near[0]}]' if near else 'far from any landmark'}"
                          f": put it by a landmark, within {LANDMARK_REACH_M:g} m, or add one beside it")
        elif not _words(f"{z['id']} {z.get('label') or ''}") & _words(near[0]):
            issues.append(f"zone {z['id']} lies by [{near[0]}]: name it after it")
    return issues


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


# A sill higher than this is another level (a gallery, the head of a stair shaft), not a step.
LEVEL_M = 0.5
_ENTRANCE_Y = 0.05   # door y (fraction of depth) on the entrance wall
_WALK_IN_M = 1.6     # an opening people walk through is at least this tall (not an intercom, a hatch or a lamp)


def door_sill_m(anchor_points: dict | None) -> float:
    """Sill height of the entrance-wall door nearest the wall's middle, as its z states it; 0 without one. Older
    anchors wrote z for a 3 m room, so in a tall hall this alone is no proof of a raised entrance."""
    anchor_points = anchor_points or {}
    room_h, _ = resolve_room_height_m(anchor_points)
    sills = []
    for o in anchor_points.get('objects', []):
        h = o.get('height_m') if isinstance(o.get('height_m'), (int, float)) and o['height_m'] > 0 else DEFAULT_HEIGHT_M['door']
        if classify_object(o) == 'door' and h >= _WALK_IN_M and float(o.get('y', 0.5)) <= _ENTRANCE_Y:
            sills.append((abs(float(o.get('x', 0.5)) - 0.5), float(o.get('z') or 0.0) * room_h - h / 2))
    return max(0.0, min(sills)[1]) if sills else 0.0


STEP_REACH_M = 1.0  # a floor this far from a height reaches it: a step up or down


def reaches(obj: dict, height: float) -> bool:
    """Stairs or a landing whose top is within a step's reach (1 m) of this height."""
    top = walkable_floor_m(obj, 1.0)
    return top is not None and abs(top - height) <= STEP_REACH_M


def entrance_floor_m(anchor_points: dict | None) -> float:
    """Height of the floor the View-From-Entrance camera stands on: the landing behind a rake rising toward the
    entrance (raked_floor_m), or the entrance door's sill when it is more than LEVEL_M above the room's floor and
    stairs or a landing reach it (the head of a stair shaft); else 0."""
    sill = door_sill_m(anchor_points)
    stair = sill if sill > LEVEL_M and any(reaches(o, sill) for o in (anchor_points or {}).get('objects', [])) else 0.0
    w, d = (anchor_points or {}).get('room_m') or (0.0, 0.0)
    rake = raked_floor_m(anchor_points, w / 2, 0.0) if w else 0.0
    return max(stair, rake if rake > LEVEL_M else 0.0)


def flight_facing(obj: dict, anchor_points: dict | None) -> float | None:
    """facing_degrees_y of stairs or a ramp (its foot's side): the stated one, else, for a flight whose top reaches
    an entrance above the floor, the one that runs it down from that entrance (the head of a stair shaft); else None."""
    deg = obj.get('facing_degrees_y')
    if isinstance(deg, (int, float)) and deg >= 0:
        return float(deg)
    sill = entrance_floor_m(anchor_points)
    if not sill or not is_sloped(obj) or not reaches(obj, sill):
        return None
    room_m = (anchor_points or {}).get('room_m') or [1.0, 1.0]
    if float(obj.get('depth_y', 0)) * room_m[1] >= float(obj.get('width_x', 0)) * room_m[0]:
        return 180.0  # along the depth: foot toward the far wall
    return 90.0 if float(obj.get('x', 0.5)) >= 0.5 else 270.0  # across: foot at the end away from the entrance


# A spot named for a floor above: under a deck it stands on the deck, not on the ground beneath it.
_UP_A_LEVEL = re.compile(r'\b(?:attic|loft|mezzanine|upstairs|upper|balcony|catwalk|half landing|top landing)\b')
_OFF_THE_FOOT_M = 0.3  # the landing a flight's foot steps off lies within this of its bottom tread


def up_a_level(anchor: dict | None) -> bool:
    """An anchor named for a floor above: an attic, loft, mezzanine, upper or half landing."""
    return bool(anchor) and bool(_UP_A_LEVEL.search(
        f"{anchor.get('id')} {anchor.get('label') or ''}".lower().replace('-', ' ')))


def _flight(obj: dict, anchors: dict, room_m) -> tuple[float, float, float, float, tuple[float, float]]:
    """(centre x, centre y, half width, half depth, toward the foot) in metres of a walkable structure."""
    w, d = room_m
    fw, fd = max(0.0, float(obj.get('width_x') or 0)) * w, max(0.0, float(obj.get('depth_y') or 0)) * d
    bx, by = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    deg = flight_facing(obj, anchors)
    if deg is None:
        n = math.hypot(w / 2 - bx, d / 2 - by) or 1.0
        front = (w / 2 - bx) / n, (d / 2 - by) / n
    else:
        front = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
    return bx, by, fw / 2, fd / 2, front


def flight_base_m(obj: dict, anchors: dict, room_m) -> float:
    """Height in metres a flight starts from: the landing its foot steps off when its stated foot (z) is up a level
    (Sniper's upper flight from the half-landing to the attic); a wire, its stated z (Sevens.07 S5P10: a high-wire duel
    drawn on the sand); 0 for a flight from the floor and anything else."""
    if is_aerial(obj):
        return max(0.0, float(obj.get('z') or 0) * resolve_room_height_m(anchors)[0] - (walkable_floor_m(obj) or 0.0) / 2)
    if not is_sloped(obj):
        return 0.0
    room_h, _ = resolve_room_height_m(anchors)
    stated = float(obj.get('z') or 0) * room_h - (walkable_floor_m(obj, 1.0) or 0.0) / 2
    if stated <= LEVEL_M:
        return 0.0
    bx, by, hx, hy, (fx, fy) = _flight(obj, anchors, room_m)
    reach = abs(fx) * hx + abs(fy) * hy + _OFF_THE_FOOT_M
    landings = [o for o in anchors.get('objects', []) if walkable_floor_m(o) is not None and not is_sloped(o)]
    return underfoot_m(bx + fx * reach, by + fy * reach, {'objects': landings}, room_m,
                       up_to=stated + STEP_REACH_M)


AISLE_STEP_M = 0.6  # an aisle beside a raked block steps up with its rows this far out (Eagan's martin-seat: 0.4 m)


def tier_of(obj: dict, x: float, y: float, room_m, aisle: float = 0.0) -> int | None:
    """The row (0 = the front) of a seating block in rows a point lies in, or beside it in the aisle up to `aisle`
    metres out along its rows; None elsewhere and for any other object."""
    rows, _ = tiers(obj)
    if not rows:
        return None
    if is_ring(obj):
        share = ring_share(obj, x, y, room_m)
        return None if share is None or share > 1 else min(rows - 1, int(share * rows))
    w, d = room_m
    bx, by = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    hx, hy = max(0.0, float(obj.get('width_x') or 0)) * w / 2, max(0.0, float(obj.get('depth_y') or 0)) * d / 2
    deg = obj.get('facing_degrees_y')
    if not isinstance(deg, (int, float)) or deg < 0:
        return None
    fx, fy = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
    if abs(x - bx) > hx + aisle * abs(fy) or abs(y - by) > hy + aisle * abs(fx):
        return None
    depth = abs(fx) * hx * 2 + abs(fy) * hy * 2
    back = depth / 2 - (x - bx) * fx - (y - by) * fy  # from the front edge
    return min(rows - 1, max(0, int(back / depth * rows))) if depth else 0


RAKE_LANDING_MAX_M = 4.0  # a landing behind the top row reaches a wall this near, or no farther than the rows run


def rake_floor_m(obj: dict, x: float, y: float, room_m) -> float | None:
    """Floor under a point of a raked block's rows, across the room's width (its aisles step with them), and of the
    landing behind its top row up to the wall it rises toward; None in front of it and for anything not raked."""
    rows, rise = tiers(obj)
    deg = obj.get('facing_degrees_y')
    if rise and is_ring(obj):  # around an arena: up from the opening's edge, none on the arena floor, the top row's
        # beyond its outer edge
        return None if (share := ring_share(obj, x, y, room_m)) is None else min(rows - 1, int(share * rows)) * rise
    if not rise or not isinstance(deg, (int, float)) or deg < 0:
        return None
    w, d = room_m
    fx, fy = math.sin(math.radians(deg)), -math.cos(math.radians(deg))
    bx, by = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    depth = abs(fx) * float(obj.get('width_x') or 0) * w + abs(fy) * float(obj.get('depth_y') or 0) * d
    back = depth / 2 - (x - bx) * fx - (y - by) * fy  # from its front edge
    if back < 0 or not depth:
        return None
    # behind the top row: a hall's landing runs to the wall the rows rise toward, a stand's ends at its back edge
    # when that wall is far (Sevens S5: the arena's 'rear-grandstand', rising toward the field, put a 10.75 m floor
    # under the whole arena and sat the couple at the far stands on it)
    ex, ey = bx - fx * depth / 2, by - fy * depth / 2  # its back edge
    gap = min([*([w - ex] if fx < -1e-6 else [ex] if fx > 1e-6 else []),
               *([d - ey] if fy < -1e-6 else [ey] if fy > 1e-6 else [])], default=0.0)
    if back > depth and gap > max(RAKE_LANDING_MAX_M, depth):
        return None
    return min(rows - 1, int(back / depth * rows)) * rise


def ring_share(obj: dict, x: float, y: float, room_m) -> float | None:
    """How far out through a ring's rows (room_models.is_ring) a point in metres lies: 0 at the opening's edge, 1 at
    the block's, more beyond it (the landing behind the top row, to the walls); None on the arena floor. A rect ring's
    rows run parallel to its sides, an oval's (is_oval) around the ellipses between the opening's and the block's."""
    w, d = room_m
    u, v = abs(x - float(obj.get('x', 0.5)) * w), abs(y - float(obj.get('y', 0.5)) * d)
    hx, hy = float(obj.get('width_x') or 0) * w / 2, float(obj.get('depth_y') or 0) * d / 2
    ix, iy = hx * obj['inner_x'], hy * obj['inner_y']
    if not is_oval(obj):
        return None if u <= ix and v <= iy else max((u - ix) / (hx - ix), (v - iy) / (hy - iy))
    if math.hypot(u / ix, v / iy) <= 1:
        return None
    rho = math.hypot(u, v)
    inner, outer = (1 / math.hypot(u / rho / ax, v / rho / ay) for ax, ay in ((ix, iy), (hx, hy)))
    return (rho - inner) / (outer - inner)


_RING_CENTRED = 0.1  # an arena floor this share of the stands' size off their centre lies in their middle
_WARNED_RINGS: set = set()


RING_TREAD_M = 0.85  # a stand's row front to back: bench and the gangway behind it
RING_OPENING_MIN_M = 5.0  # an arena floor at least this wide is left when its rows are measured off the block


def ringed(anchors: dict) -> dict:
    """Stands facing -1 around an arena (`tiers`) given their opening (`inner_x`, `inner_y`) when the plan left it
    out: the largest patch (the arena floor), else fence, centred inside them, else the rows' depth (RING_TREAD_M a
    row) off each side. One too small for that stays a block, flat, warned once (Shekley's gladiatorium stands drew one rake across the hall, the sand under it)."""
    if not (room_m := anchors.get('room_m')):
        return anchors
    w, d = room_m

    def box(o: dict) -> tuple[float, float, float, float]:
        return (float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d,
                float(o.get('width_x') or 0) * w, float(o.get('depth_y') or 0) * d)

    def opened(o: dict) -> dict:
        deg = o.get('facing_degrees_y')
        if not tiers(o)[0] or (isinstance(deg, (int, float)) and deg >= 0) or is_ring(o):
            return o
        bx, by, bw, bd = box(o)
        metres = {k: v / span for k, span in (('inner_x', bw), ('inner_y', bd))
                  if isinstance(v := o.get(k), (int, float)) and 1 < v < span}  # 'inner_x': 40, Sevens.07's sand
        if len(metres) == 2:
            return {**o, **metres}
        floors = [(classify_object(p) == 'patch', pw * pd, pw / bw, pd / bd)
                  for p in anchors.get('objects', []) if p is not o and classify_object(p) in ('patch', 'fence')
                  for px, py, pw, pd in [box(p)]
                  if abs(px - bx) <= _RING_CENTRED * bw and abs(py - by) <= _RING_CENTRED * bd and 0 < pw < bw
                  and 0 < pd < bd]
        if floors:
            _, _, ix, iy = max(floors)
            return {**o, 'inner_x': ix, 'inner_y': iy}
        band = 2 * tiers(o)[0] * RING_TREAD_M  # no floor drawn (Sevens.07 made its sand a zone): open by the rows' depth
        if min(bw, bd) - band >= RING_OPENING_MIN_M:
            return {**o, 'inner_x': 1 - band / bw, 'inner_y': 1 - band / bd}
        if isinstance(deg, (int, float)) and o.get('id') not in _WARNED_RINGS:
            _WARNED_RINGS.add(o.get('id'))
            logger.warning(f"  ⚠️  {o.get('id')}: rows facing -1 with no inner_x/inner_y and no arena floor inside "
                           f"them: drawn as one block")
        return o

    objects = [opened(o) for o in anchors.get('objects', [])]
    return {**anchors, 'objects': objects} if objects != anchors.get('objects', []) else anchors


def raked_floor_m(anchors: dict | None, x: float, y: float) -> float:
    """The rake's floor at a point (rake_floor_m), the point held inside the room; 0 without one."""
    w, d = (anchors or {}).get('room_m') or (1.0, 1.0)
    x, y = min(max(x, 0.01), w - 0.01), min(max(y, 0.01), d - 0.01)
    return max((f for o in (anchors or {}).get('objects', []) if (f := rake_floor_m(o, x, y, (w, d))) is not None),
               default=0.0)


_RAIL_M = 0.6  # the entrance view's lens stands this far behind the landing's edge, at its rail


def rake_rail_m(anchors: dict | None) -> float | None:
    """y in metres where the entrance view's lens stands over a rake rising toward the entrance: at the rail of the
    landing behind its top row, from where the rows are seen going down (Eagan's 4.3 m deep landing hid them all
    from the entrance wall); None without such a rake."""
    w, d = (anchors or {}).get('room_m') or (1.0, 1.0)
    edges = [float(o.get('y', 0.5)) * d - float(o.get('depth_y') or 0) * d / 2
             for o in (anchors or {}).get('objects', []) if tiers(o)[1]
             and isinstance(deg := o.get('facing_degrees_y'), (int, float)) and abs(deg % 360 - 180) <= 45]
    return max(0.0, min(edges) - _RAIL_M) if edges else None


def rake_top_m(anchors: dict | None) -> float:
    """Floor of the highest raked row; 0 without one."""
    return max(((rows - 1) * rise for o in (anchors or {}).get('objects', []) for rows, rise in [tiers(o)] if rows),
               default=0.0)


def stepped_by_rake(obj: dict, anchors: dict, room_m) -> bool:
    """A landing, pedestal or flight standing over a rake no higher than its top row (University-Lecture-Hall's
    stepped aisles and the 2.5 m block under martin-seat): the rake steps that floor, so it is neither drawn nor
    stood on."""
    if tiers(obj)[0] or (top := walkable_floor_m(obj, 1.0)) is None:
        return False
    x, y = float(obj.get('x', 0.5)) * room_m[0], float(obj.get('y', 0.5)) * room_m[1]
    return (top <= rake_top_m(anchors) + RAKE_RISE_M
            and any(rake_floor_m(o, x, y, room_m) is not None for o in anchors.get('objects', [])))


def underfoot_m(x: float, y: float, anchors: dict, room_m, up_to: float = math.inf, upper: bool = True) -> float:
    """Height in metres of the highest stairs, landing, stage or raked floor (`rake_floor_m`) under a point (metres from the image-left and entrance
    walls) whose floor there is no higher than up_to; 0 on the ground. A flight's floor rises from its foot, and from
    the landing it starts on. upper=False: on the ground under a deck people walk beneath (higher than HEADROOM_M)."""
    best = 0.0
    for obj in anchors.get('objects', []):
        if (floor := rake_floor_m(obj, x, y, room_m)) is not None:  # a raked row, its aisle or the landing behind
            best = max(best, floor) if floor <= up_to else best
            continue
        if walkable_floor_m(obj) is None or stepped_by_rake(obj, anchors, room_m):
            continue
        bx, by, hx, hy, front = _flight(obj, anchors, room_m)
        if abs(x - bx) > hx or abs(y - by) > hy:
            continue
        along, base = 0.5, flight_base_m(obj, anchors, room_m)
        if is_sloped(obj):
            run = abs(front[0]) * hx * 2 + abs(front[1]) * hy * 2
            along = (run / 2 - (x - bx) * front[0] - (y - by) * front[1]) / run if run else 0.5
        floor = base + walkable_floor_m(obj, along)
        if floor <= up_to and (upper or base + walkable_floor_m(obj, 0.0) <= HEADROOM_M):
            best = max(best, floor)
    return best


# ---------------------------------------------------------------------------------------------------- raised stations
# Code's convention: z = 0 is the station's floor; a 'ground' object's z is from the ground, station_level_m below.
STATION_LEVEL_MAX_M = 300.0
STOREY_M = 3.0
_DECK_WORDS = re.compile(r'\b(?:deck|roof|rooftop|terrace|balcony|platform|landing|gallery|walkway|bridge|floor)\b')
_RAISED_NAME = re.compile(r'\b(?:roof|rooftop|balcony|terrace|bridge|cliff)\b')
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


def level_check(name: str, anchors: dict, description: str = '') -> str | None:
    """A warning when the station level is over the description's storeys × STOREY_M (135 for 13.5)."""
    level = station_level_m(anchors)
    if not level or not (m := _STOREYS.search(description or '')):
        return None
    storeys = int(m[1]) if m[1].isdigit() else _WORD_NUM[m[1].lower()]
    if level > (storeys + 1) * STOREY_M:
        return f'{name}: station_level_m {level:g} m is over {storeys} storeys × {STOREY_M:g} m; check it'
    return None


_HALF_SEAT_M = 0.3
_SEATS = ('chair', 'bench', 'sofa')


def seats_in_rows(anchors: dict) -> dict:
    """A block the plan gave tiers is a chair block one seat high, whatever it called it: University-Lecture-Hall's
    two 4.5 m 'platform' blocks, the rake in their height, drew stepped masses with no seats."""
    def seats(o: dict) -> dict:
        if not (isinstance(o.get('tiers'), int) and o['tiers'] >= 2):
            return o
        o = o if classify_object(o) in _SEATS else {**o, 'category': 'chair'}
        rows, rise = tiers(o)
        h = o.get('height_m')
        return ({k: v for k, v in o.items() if k != 'height_m'}
                if rise and isinstance(h, (int, float)) and h >= (rows - 1) * rise else o)

    objects = [seats(o) for o in anchors.get('objects', [])]
    return {**anchors, 'objects': objects} if objects != anchors.get('objects', []) else anchors


def seated_in_blocks(anchors: dict) -> dict:
    """A single seat planned in the aisle beside a raked block (Eagan's martin-seat, 0.4 m out) moved into the block's
    end seat on its row: the screenplay is placed on its id, so the plan cannot be redone."""
    room_m = anchors.get('room_m')
    blocks = [o for o in anchors.get('objects', []) if tiers(o)[0]] if room_m else []
    if not blocks:
        return anchors
    w, d = room_m

    def moved(o: dict) -> dict:
        x, y = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        if classify_object(o) != 'chair' or tiers(o)[0] or any(tier_of(b, x, y, room_m) is not None for b in blocks):
            return o
        b = next((b for b in blocks if tier_of(b, x, y, room_m, AISLE_STEP_M) is not None), None)
        if b is None:
            return o
        bx, by = float(b['x']) * w, float(b['y']) * d
        hx, hy = float(b.get('width_x') or 0) * w / 2, float(b.get('depth_y') or 0) * d / 2
        x = min(max(x, bx - hx + _HALF_SEAT_M), bx + hx - _HALF_SEAT_M)
        y = min(max(y, by - hy + _HALF_SEAT_M), by + hy - _HALF_SEAT_M)
        return {**o, 'x': x / w, 'y': y / d}

    return {**anchors, 'objects': [moved(o) for o in anchors['objects']]}


def raked_up(anchors: dict) -> dict:
    """A hall the rake made taller than its stated room_height_m (resolve_room_height_m), its anchors kept at their
    planned heights: z rescaled to the new height, a wall object on the rake floor under it (a door exactly on it),
    the ceiling's at the ceiling. Eagan's lecture theatre, raised from 4.2 to 6.5 m, hung its boards 1.2 m higher,
    floated its exit door and buried its entrance under the top landing."""
    stated, new = anchors.get('room_height_m'), resolve_room_height_m(anchors)[0]
    if not isinstance(stated, (int, float)) or new <= stated:
        return anchors
    w, d = anchors.get('room_m') or (1.0, 1.0)

    def kept(o: dict) -> dict:
        if o.get('placement') == 'ceiling':
            return o
        z = float(o.get('z') or 0.0) * stated
        if o.get('placement') == 'wall':
            floor = raked_floor_m(anchors, float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d)
            h = o.get('height_m') if isinstance(o.get('height_m'), (int, float)) else 0.0
            z = floor + h / 2 if classify_object(o) == 'door' else z + floor
        return {**o, 'z': z / new}

    return {**anchors, 'room_height_m': new, 'objects': [kept(o) for o in anchors.get('objects', [])]}


def rebased(anchors: dict | None) -> dict | None:
    """Anchors in code's convention, every object and zone tagged 'station' or 'ground', blocks in rows as seats
    (`seats_in_rows`), stands around an arena opened (`ringed`), seats in their raked blocks (`seated_in_blocks`) and heights kept in a hall the rake raised
    (`raked_up`); unraised ones otherwise as they are."""
    anchors = raked_up(seated_in_blocks(ringed(seats_in_rows(anchors)))) if anchors else anchors
    level = station_level_m(anchors)
    if not level or not anchors.get('room_m'):
        return anchors
    room_m, stated_h = anchors['room_m'], resolve_room_height_m(anchors)[0]
    room_h = max(stated_h, level + STOREY_M)  # ground to top
    objects = [{**o, 'z': float(o.get('z') or 0.0) * stated_h / room_h} if room_h != stated_h else o
               for o in anchors.get('objects', [])]
    if _street_deck_foot(anchors, stated_h):  # z = 0 on the street: the station moves down to its floor
        objects = [{**o, 'level': 'ground'} if (o.get('level') or ('ground' if _foot_m(o, room_h) < level / 2
                                                                     else 'station')) == 'ground'
                   else {**o, 'level': 'station', 'z': float(o.get('z') or 0.0) - level / room_h} for o in objects]
        decks = _station_decks([o for o in objects if o['level'] == 'station'], anchors, room_h)
    else:
        decks = _station_decks(objects, anchors, room_h)
        boxes = [_box_m(d, room_m) for d in decks]
        objects = [{**o, 'level': o.get('level') or (
            'station' if any(_overlap(_box_m(o, room_m), b) for b in boxes) else 'ground')} for o in objects]
    boxes = [_box_m(d, room_m) for d in decks]
    zones = [{**z, 'level': z.get('level') or ('station' if any(_overlap(
        (float(z.get('x', 0.5)) * room_m[0], float(z.get('y', 0.5)) * room_m[1]) * 2, b, _TOUCH_M) for b in boxes)
        else 'ground')} for z in anchors.get('zones', [])]
    return {**anchors, 'objects': objects, 'zones': zones, 'station_level_m': level, 'room_height_m': room_h}


def on_level(anchors: dict, level: str) -> dict:
    return {**anchors, 'objects': [o for o in anchors.get('objects', []) if (o.get('level') or 'station') == level]}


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
