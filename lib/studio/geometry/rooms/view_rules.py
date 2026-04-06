"""What each room view shows and cannot see, as prompt rules."""
from lib.studio.geometry.render3d.structure import HEADROOM_M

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
    # Optional on-demand 2× zoom views (view_catalog.ZOOM_VIEWS): same hidden side as their parent view.
    'View-Primary-Zoom-2x': 'everything the description places BEHIND the station',
    'View-Opposite-Zoom-2x': 'the far end the description places AHEAD, beyond three quarters of the way',
    'View-Ortho-Primary-Zoom-2x': 'the LEFT side the camera stands on: its facade and edge',
    'View-Ortho-Opposite-Zoom-2x': 'the RIGHT side the camera stands on: its facade and edge',
    'View-Primary-Ortho-Wide-Zoom-2x': 'the LEFT side the camera stands on, and the near end behind it',
    'View-Primary-Opposite-Ortho-Wide-Zoom-2x': 'the RIGHT side the camera stands on, and the far end behind it',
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


def view_rule(view_suffix: str) -> str:
    """What a view's prompts state about its frame: what is behind its camera and, for a room, LEVEL_OPENING."""
    return ' '.join(filter(None, [behind_camera_rule(view_suffix),
                                  LEVEL_OPENING if view_suffix in ROOM_VIEW_SUFFIXES else '']))
