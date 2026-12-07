"""Shared room-dimension helpers.

Used by both the room-view prompt builder (``artist.py``) and the Blender
sketch spec builder (``room_sketch.py``) so both sides resolve the ceiling
height and the view aspect ratio the same way.
"""
import re

from lib.studio.room_models import DEFAULT_HEIGHT_M, classify_object, is_sloped, walkable_floor_m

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
    'View-By-Far-Wall': 'the entrance wall and all mid-room furniture',
    'View-By-Entrance': 'the far wall and all mid-room furniture',
    # Outdoor: four headings from one station; each turns its back on the opposite section.
    'View-Primary': 'everything the description places BEHIND the station',
    'View-Opposite': 'everything the description places AHEAD of the station',
    'View-Ortho-Primary': 'everything the description places on the LEFT of the station',
    'View-Ortho-Opposite': 'everything the description places on the RIGHT of the station',
}


def behind_camera_rule(view_suffix: str) -> str:
    hidden = BEHIND_CAMERA.get(view_suffix)
    return (
        f"BEHIND THE CAMERA, NOT VISIBLE: {hidden}. Never show or require it, "
        "even where a description places it in frame."
    ) if hidden else ''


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
    """Return (ceiling_height_m, source) from anchors or the room description."""
    explicit = anchor_points.get('room_height_m')
    if isinstance(explicit, (int, float)) and ROOM_HEIGHT_RANGE_M[0] <= explicit <= ROOM_HEIGHT_RANGE_M[1]:
        return float(explicit), 'anchor_points.room_height_m'

    for pattern in _CEILING_PATTERNS:
        match = pattern.search(visual_desc or '')
        if match:
            value = float(match.group(1))
            if ROOM_HEIGHT_RANGE_M[0] <= value <= ROOM_HEIGHT_RANGE_M[1]:
                return value, 'visual_desc ceiling phrase'
    return FALLBACK_ROOM_HEIGHT_M, '3.0 m fallback (web viewer constant)'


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


def reaches(obj: dict, height: float) -> bool:
    """Stairs or a landing whose top is within a step's reach (1 m) of this height."""
    top = walkable_floor_m(obj, 1.0)
    return top is not None and abs(top - height) <= 1.0


def entrance_floor_m(anchor_points: dict | None) -> float:
    """Height of the floor the View-From-Entrance camera stands on: the entrance door's sill when it is more than
    LEVEL_M above the room's floor and stairs or a landing reach it (the head of a stair shaft); else 0."""
    sill = door_sill_m(anchor_points)
    return sill if sill > LEVEL_M and any(reaches(o, sill) for o in (anchor_points or {}).get('objects', [])) else 0.0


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
