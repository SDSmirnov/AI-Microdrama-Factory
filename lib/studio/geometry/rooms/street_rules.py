"""Rules of an outdoor place, prompt text and check together: landmarks, frontages, street ground."""
import math
import re

from lib.studio.geometry.rooms.raked_floor import ring_share, ringed, seats_in_rows
from lib.studio.geometry.rooms.room_models import classify_object, is_facade, is_ring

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

# Sheckley's Mille Miglia was cast as one 12 × 32187 m road: its camera stood 24 km from the driver. A gully and the woods
# a car ride away became one place, the registry holding "the same place" to one name.
OUTDOOR_MAX_M = 200
OUTDOOR_SIZE = (f"OUTDOOR SIZE: an outdoor place is what one crew films without moving: a yard, one street block, an "
                f"arena, a clearing, never over {OUTDOOR_MAX_M} × {OUTDOOR_MAX_M} m, the action within some 20 × 20 m of it. "
                f"A longer road, course, shore or chase is several short places, only those where something happens, each "
                f"its own name and size (the start line, a hairpin, the finish straight): never one place kilometres long. "
                f"Somewhere people come to by a ride, or by minutes on foot, is another place than the one they left, "
                f"however alike (two different woods).")


# Unforgiven's riflemen fire from a ledge up a canyon wall: its camera stood on the canyon floor, and so did they.
STATION_LEVEL = ("STATION LEVEL: the camera station stands on the level the story's people act on. Where they act from a "
                 "height (a ledge or boulders up a canyon wall, a cliff edge, a roof, a bridge), that is the station's own "
                 "ground, and what they look down on lies below it, its drop stated in metres; never the low ground, "
                 "looking up at them.")


def size_issues(anchors: dict) -> list[str]:
    """An outdoor place's box over OUTDOOR_MAX_M."""
    room_m = [float(v) for v in anchors.get('room_m') or ()]
    return [f"room_m {' x '.join(f'{v:g}' for v in room_m)} m is over {OUTDOOR_MAX_M} m: give only the stretch where the "
            f"action happens"] if max(room_m, default=0) > OUTDOOR_MAX_M else []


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


CROSSROAD = ("CROSSROAD: a street the story has someone turn out of at a corner, or go on from over a crossing, ends in a "
             "crossroad at its far end, and only such a street: open roadway 8 to 14 m long from one side of the place to "
             "the other. Unlike in a street without one, the facades, sidewalks and curbs of both sides stop at it, so a cross street runs off left and "
             "right between corner buildings, and past it the view goes on down the street.")
CROSSROAD_ENTRY = ("It is one object entry (id crossroad, side middle, frontage_m its length along the street, width_m the "
                   "place's whole width, height_m 0.05); a side's frontages then add up to the length before it.")


def crossroad(place: dict) -> dict | None:
    """The crossroad among a street's anchors."""
    return next((o for o in place.get('objects', []) if o.get('id') == 'crossroad'), None)


def frontage_issues(vocabulary: list[dict], length_m: float, place: str = '') -> list[str]:
    """Facades unsized, and on a street a built side's short of its length or overrunning it (STREET_FRONTAGE): a wood
    with three houses at its edge was asked for seventeen."""
    issues = []
    length_m -= sum(float(p.get('frontage_m') or 0) for p in vocabulary if p.get('id') == 'crossroad')
    if unsized := [p['id'] for p in vocabulary if (is_facade(p) or p.get('id') == 'crossroad')
                   and not (float(p.get('frontage_m') or 0) > 0 and float(p.get('height_m') or 0) > 0)]:
        issues.append(f"give frontage_m and height_m for {', '.join(unsized)}")
    for side in () if open_ground(place) else ('left', 'right'):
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


# A street's ground is not one room-wide entry but strips running its whole length, edge to edge across it (Sevens'
# side street had no ground, roadway, sidewalk or curb to stand on or put a camera on).
STREET_GROUND = (
    "STREET GROUND: a street has no room-wide ground entry. Its ground is separate object entries running the "
    "whole length of the street: the roadway (id roadway, side middle, width_m its full width across the street), "
    "a sidewalk on each side (ids left-sidewalk and right-sidewalk; side left or right; width_m its width) and a "
    "curb on each side between its sidewalk and the roadway (ids left-curb and right-curb; side left or right; "
    "width_m its width). Each states width_m and height_m, spans the street's whole length on the ground (y = 0.5, "
    "depth_y = 1.0), and they lie edge to edge across the street in the order left facades, left sidewalk, left "
    "curb, roadway, right curb, right sidewalk, right facades, the roadway centred at x = 0.5. Every street has "
    "its roadway, and a side with buildings or street furniture its sidewalk and curb. One of dirt, mud or "
    "gravel (a frontier town) says 'unpaved' in its roadway's description and has no curb, and a sidewalk only where a "
    "boardwalk or footpath runs. A room-wide entry, if any, "
    "states only the light and the era, never the ground.")
_ROADWAY_RE = re.compile(r'\b(?:roadway|road|carriageway|asphalt|tarmac|cobblestone|cobbled|macadam)\b', re.I)
_UNPAVED_RE = re.compile(r'\b(?:unpaved|dirt[- ](?:road|roadway|street|track))\b', re.I)
_STREET_PLACE_RE = re.compile(
    r'\b(?:street|streets|road|roads|roadway|avenue|boulevard|lane|alley|highway|motorway|freeway|drive|crossing|'
    r'junction|intersection|sidewalk|sidewalks|pavement|curb|curbs|kerb|kerbs|tarmac|asphalt|cobblestone|cobbled|'
    r'macadam|carriageway|promenade|esplanade|quay|embankment)\b', re.I)
_OPEN_GROUND = (r'park|gardens?|meadow|field|forest|woods?|woodland|grove|tree|beach|island|desert|mountain|cave|ravine|'
                r'gully|canyon|valley|swamp|lake|glade|clearing|churchyard|graveyard|cemetery|grave|footpath|trail')
_OPEN_GROUND_RE = re.compile(rf'\b(?:{_OPEN_GROUND})\b', re.I)
_NOT_STREET_PLACE_RE = re.compile(
    rf'\b(?:arena|stadium|roof|rooftop|indoor|room|hall|temple|church|cathedral|castle|{_OPEN_GROUND})\b', re.I)
_PAVED_RE = re.compile(r'\b(?:sidewalk|pavement|curb|kerb)\b', re.I)
OPEN_GROUND = (
    "OPEN GROUND: this place is no street. It has no roadway, sidewalk or curb and no row of facades: its ground is one "
    "object entry (earth, grass, leaf litter; height_m 0.05) and any path or track an entry of its own at its true width. A building "
    "the story names here is one -facade entry at its real place, with frontage_m and height_m, and the ground between "
    "and beyond buildings stays open; none is added to fill a side. Trees are entries of their own, each at its place "
    "and at most 15 m of depth, never one entry over the whole place. Ground dug out or washed out (a ravine, a ditch, "
    "a grave) says so in its id and gives its depth below the ground in its description, never as height_m.")
_NOT_STREET_FACADE_RE = re.compile(r'\b(?:stands?|tiers?|seats?|bleachers?|benches|rows?|awning|canopy)\b', re.I)
_ROOM_WIDE_GROUND_RE = re.compile(
    r'\b(?:ground(?![-\s]+floors?)|grounds|roadway|road|roads|sidewalk|sidewalks|pavement|curb|curbs|kerb|kerbs|'
    r'tarmac|asphalt|cobblestone|cobbled|macadam|carriageway|paving|floor|street surface)\b', re.I)


def _ground_kind(p: dict) -> str | None:
    """The street ground strip a vocabulary entry is: 'roadway', 'sidewalk' or 'curb'; None for anything else."""
    if p.get('kind') in ('zone', 'room-wide') or not p.get('id') or is_facade(p):
        return None
    category = classify_object(p)
    if category in ('sidewalk', 'curb'):
        return category
    if category == 'patch' and _ROADWAY_RE.search(f"{p.get('id', '').replace('-', ' ')} {p.get('label') or ''}"):
        return 'roadway'
    return None


_LOCATION_TYPE_RE = re.compile(r'LOCATION TYPE:\s*(.+?)(?:\.\s|\n|$)')


def place_said(place: str, desc: str) -> str:
    """The place as the rules here read it: its name, and the LOCATION TYPE of its card when the name is neither a street's
    nor open ground's (Prize-v2: Split-Level-House, 'short country footpath … through birch and pine', got a roadway,
    curbs and sidewalks)."""
    name = place.replace('-', ' ')
    if _STREET_PLACE_RE.search(name) or _NOT_STREET_PLACE_RE.search(name) or not (m := _LOCATION_TYPE_RE.search(desc or '')):
        return place
    return f'{place}: {m[1]}'


def open_ground(place: str) -> bool:
    """A place its name says is no street: a wood, a graveyard, a park (OPEN_GROUND)."""
    name = (place or '').replace('-', ' ')
    return bool(_OPEN_GROUND_RE.search(name)) and not _STREET_PLACE_RE.search(name)


def open_ground_issues(vocabulary: list[dict], place: str) -> list[str]:
    """OPEN_GROUND in code: sidewalks and curbs in a place that is no street."""
    paved = [p['id'] for p in vocabulary if _PAVED_RE.search(p.get('id') or '')] if open_ground(place) else []
    return [f"{', '.join(paved)}: this place is no street; drop them and give its ground as one entry"] if paved else []


def _is_street(vocabulary: list[dict], place: str) -> bool:
    """A street by its name, its buildings or its ground; a named arena or park is none even if its stands are
    planned as -facade entries or a path classifies as sidewalk."""
    name = (place or '').replace('-', ' ')
    if _STREET_PLACE_RE.search(name):
        return True
    if _NOT_STREET_PLACE_RE.search(name):
        return False
    if any(_ground_kind(p) for p in vocabulary):
        return True
    return any(is_facade(p) and not _NOT_STREET_FACADE_RE.search(
        f"{p.get('id', '').replace('-', ' ')} {p.get('description') or ''}") for p in vocabulary)


def street_ground_issues(vocabulary: list[dict], place: str = '') -> list[str]:
    """STREET_GROUND in code: a street's ground is strips (one roadway, and a sidewalk and curb per built or
    represented side, unless unpaved), each sized width_m by height_m; a room-wide entry is never its ground."""
    vocabulary = vocabulary or []
    if not _is_street(vocabulary, place):
        return []
    issues = []
    for p in vocabulary:
        if p.get('kind') == 'room-wide' and _ROOM_WIDE_GROUND_RE.search(
                f"{p.get('id', '').replace('-', ' ')} {p.get('description') or ''}"):
            issues.append(
                f"room-wide entry [{p.get('id')}] is the ground: remove the ground from room-wide and mark it as "
                "street ground strips (roadway, <side>-sidewalk, <side>-curb) running the whole street length, each "
                "with width_m and height_m; a room-wide entry states only the light and era")
    strips = [(p, kind) for p in vocabulary if (kind := _ground_kind(p))]
    if unsized := [p['id'] for p, _ in strips
                   if not (float(p.get('width_m') or 0) > 0 and float(p.get('height_m') or 0) > 0)]:
        issues.append(f"give width_m and height_m for {', '.join(unsized)}: each street ground strip states its width "
                      "across the street and its height above the ground")
    if not any(kind == 'roadway' for _, kind in strips):
        issues.append("no roadway: add object entry id roadway (side middle, width_m its full width across the street, "
                      "height_m its height, spanning the whole street length from y = 0 to y = 1)")
    if any(kind == 'roadway' and _UNPAVED_RE.search(f"{p['id']} {p.get('description') or ''}") for p, kind in strips):
        return issues
    sides = {p.get('side') for p in vocabulary if p.get('side') in ('left', 'right')} or {'left', 'right'}
    for side in sorted(sides):
        if not any(kind == 'sidewalk' and p.get('side') == side for p, kind in strips):
            issues.append(f"the {side} side has no sidewalk: add object entry id {side}-sidewalk (side {side}, "
                          "width_m its width, height_m its height, spanning the whole street length from y = 0 to y = 1)")
        if not any(kind == 'curb' and p.get('side') == side for p, kind in strips):
            issues.append(f"the {side} side has no curb: add object entry id {side}-curb (side {side}, width_m its "
                          f"width, height_m its height, spanning the whole street length between {side}-sidewalk and "
                          "the roadway), or say 'unpaved' in the roadway's description if it is")
    return issues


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


# a canyon's or quarry's side is one rock face, not a row of buildings to tell apart
_ROCK_FACE = re.compile(r'\b(?:canyon|cliff|gorge|ravine|bluff|(?:rock|quarry) ?(?:face|wall))\b', re.I)


def _rock_face(o: dict) -> bool:
    return classify_object(o) == 'panel' and not is_facade(o) and bool(_ROCK_FACE.search(f"{o.get('id') or ''} {o.get('label') or ''}".replace('-', ' ')))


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


STATION_AHEAD_M, STATION_CLEAR_M = 2.5, 0.6  # ahead of the outdoor camera, and to each side of its axis
_HIDING_M = 1.0  # lower than this is looked over
_LOOKED_PAST = frozenset({'lamppost', 'tree', 'plant', 'fence', 'gate', 'platform', 'staircase', 'patch', 'pool'})


def station_issues(anchors: dict) -> list[str]:
    """Something tall right before the View-Primary station: a tombstone 1 m ahead of it hid the open grave the place
    is named for."""
    station, room_m = anchors.get('station'), anchors.get('room_m')
    if not (isinstance(station, (list, tuple)) and len(station) == 2 and room_m):
        return []
    (sx, sy), (w, d) = map(float, station), map(float, room_m[:2])
    hiding = []
    for o in anchors.get('objects', []):
        width, depth = (float(o.get(k) or 0) for k in ('width_x', 'depth_y'))
        ahead = (float(o.get('y', 0.5)) - depth / 2 - sy) * d
        if (0 <= ahead <= STATION_AHEAD_M and abs(float(o.get('x', 0.5)) - sx) * w <= width * w / 2 + STATION_CLEAR_M
                and float(o.get('height_m') or 0) >= _HIDING_M and classify_object(o) not in _LOOKED_PAST):
            hiding.append(f"{o.get('id')} ({ahead:.1f} m)")
    return [f"the station looks straight into {', '.join(hiding)}: move it to a spot with {STATION_AHEAD_M:g} m clear "
            f"ahead, so the place shows whole"] if hiding else []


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
    end = _span_m(cross, (w, d))[2] if (cross := crossroad(anchors)) else d  # nothing is built on a crossroad
    if unsized := [o['id'] for o in anchors.get('objects', []) if o.get('id') and not o.get('height_m')
                   and float(o.get('depth_y') or 0) * d <= LANDMARK_GAP_M and classify_object(o) not in _UNMARKING]:
        issues.append(f"give height_m for {', '.join(unsized)}: a landmark is told by its height")
    for side, band in (('left', lambda x: x < 0.35), ('right', lambda x: x > 0.65)):
        tall = [o for o in anchors.get('objects', []) if band(float(o.get('x', 0.5)))
                and float(o.get('height_m') or 0) >= LANDMARK_HEIGHT_M]
        if not tall or any(map(_rock_face, tall)):
            continue  # open water, a field's edge, a rock face: nothing built to mark
        ys = sorted(float(o.get('y', 0.5)) * d for o in marks if band(float(o.get('x', 0.5))))
        gaps = [(b - a, a) for a, b in zip([0.0, *ys], [*ys, end])]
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
        level = z.get('level')  # a slope below a ledge is no landmark of who stands on it
        near = nearest_landmark({**anchors, 'objects': [o for o in anchors.get('objects', [])
                                                        if not level or o.get('level') in (None, level)]},
                                float(z.get('x', 0.5)) * w, float(z.get('y', 0.5)) * d)
        if not near or near[1] > LANDMARK_REACH_M:
            issues.append(f"zone {z['id']} is {f'{near[1]:.0f} m from [{near[0]}]' if near else 'far from any landmark'}"
                          f": put it by a landmark, within {LANDMARK_REACH_M:g} m, or add one beside it")
        elif not _words(f"{z['id']} {z.get('label') or ''}") & _words(near[0]):
            issues.append(f"zone {z['id']} lies by [{near[0]}]: name it after it")
    return issues
