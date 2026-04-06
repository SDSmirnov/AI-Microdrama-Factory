"""A room's anchors in code's convention (`rebased`), and the walls and eye heights its views share."""
import logging
import math

from lib.studio.geometry.rooms.flights import LEVEL_M
from lib.studio.geometry.rooms.raised_stations import (
    STOREY_M, _TOUCH_M, _box_m, _foot_m, _overlap, _station_decks, _street_deck_foot, station_level_m,
)
from lib.studio.geometry.rooms.raked_floor import raked_floor_m, ringed, seated_in_blocks, seats_in_rows
from lib.studio.geometry.rooms.room_height import FALLBACK_ROOM_HEIGHT_M, resolve_room_height_m
from lib.studio.geometry.rooms.room_models import classify_object

logger = logging.getLogger(__name__)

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


def raked_up(anchors: dict) -> dict:
    """A hall the rake made taller than its stated room_height_m (resolve_room_height_m), its anchors kept at their
    planned heights: z rescaled to the new height, a wall object on the rake floor under it, the ceiling's at the
    ceiling. A door planned off the ground stands exactly on the rake floor in any raked hall; one on the ground is a
    gate under the stands. Eagan's lecture theatre, raised from 4.2 to 6.5 m, hung its boards 1.2 m higher, floated its
    exit door and buried its entrance under the top landing."""
    stated, new = anchors.get('room_height_m'), resolve_room_height_m(anchors)[0]
    w, d = anchors.get('room_m') or (1.0, 1.0)

    def on_rake(o: dict) -> dict:
        h = o.get('height_m') if isinstance(o.get('height_m'), (int, float)) else 0.0
        if classify_object(o) != 'door' or float(o.get('z') or 0.0) * new - h / 2 < LEVEL_M:
            return o
        floor = raked_floor_m(anchors, float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d)
        return {**o, 'z': (floor + h / 2) / new} if floor else o

    if not isinstance(stated, (int, float)) or new <= stated:
        objects = [on_rake(o) for o in anchors.get('objects', [])]
        return {**anchors, 'objects': objects} if objects != anchors.get('objects', []) else anchors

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


def _finite_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fractional(anchors: dict | None) -> dict | None:
    """Footprints as fractions of room_m. A reader that gave width_x/depth_y in metres (a fraction above 1 cannot
    be) is rescaled: every object when most sized ones are metric (a 0.5 m bush among them too), else only those
    above 1. Clamping them to 1 instead spread a 2 m bush over the whole place."""
    if not isinstance(anchors, dict):
        return anchors
    room_m = anchors.get('room_m')
    if not (isinstance(room_m, (list, tuple)) and len(room_m) >= 2 and all(_finite_num(v) for v in room_m[:2])):
        return anchors  # no valid box to measure in
    w, d = float(room_m[0]), float(room_m[1])
    if w <= 0 or d <= 0:
        return anchors
    objects = anchors.get('objects')
    if not isinstance(objects, list):
        return anchors

    def _span(o: dict) -> float:
        return max((float(v) for k in ('width_x', 'depth_y') if _finite_num(v := o.get(k))), default=0.0)

    def _scale(o: dict) -> dict:
        upd = {k: float(o[k]) / s for k, s in (('width_x', w), ('depth_y', d))
               if _finite_num(o.get(k)) and o[k] > 0}
        return {**o, **upd} if upd else o

    metric = [o.get('id') for o in objects if isinstance(o, dict) and _span(o) > 1]
    if not metric:
        return anchors
    every = 2 * len(metric) > sum(isinstance(o, dict) and _span(o) > 0 for o in objects)
    logger.debug(f"anchor footprints in metres, rescaled to room_m {w:g} x {d:g}: {'all' if every else ', '.join(map(str, metric))}")
    return {**anchors, 'objects': [_scale(o) if isinstance(o, dict) and (_span(o) > 1 or every and _span(o) > 0) else o
                                   for o in objects]}


def rebased(anchors: dict | None) -> dict | None:
    """Anchors in code's convention: footprints as fractions (`fractional`), every object and zone tagged 'station'
    or 'ground', blocks in rows as seats (`seats_in_rows`), stands around an arena opened (`ringed`), seats in their
    raked blocks (`seated_in_blocks`) and heights kept in a hall the rake raised (`raked_up`); unraised ones
    otherwise as they are."""
    anchors = raked_up(seated_in_blocks(ringed(seats_in_rows(fractional(anchors))))) if anchors else anchors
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
