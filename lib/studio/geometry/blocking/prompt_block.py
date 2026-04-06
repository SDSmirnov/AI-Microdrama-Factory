"""The ROOM BLOCKING prompt block."""
import math

from lib.core.prompts import MANNEQUIN_LEGEND
from lib.studio.geometry.blocking.background_lines import _projected, background_line, inventory_line, overhead_line
from lib.studio.geometry.blocking.blocking import (
    BLOCKING_OVERRIDES, ROOM_BLOCKING_TITLE, bottom_edge_line, equivalent_focal_mm, frame_band_line, insert_line,
    pitch_down, screen_line, shot_size_line,
)
from lib.studio.geometry.blocking.in_frame import _seen
from lib.studio.geometry.blocking.people_lines import actor_lines, neighbour_line, order_line, side_line, table_line
from lib.studio.geometry.blocking.place_lines import arm_lines, door_lines, prop_lines
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.blocking.sketch_specs import sketch_width
from lib.studio.geometry.rooms.room_sketch import view_lens_m
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES, _VIEW_CAMERA_PHRASES
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA, rooftop_rig


def _framed_scale(b: RoomBlocking) -> str:
    """A side-by-side MS widens to fit the people across a portrait frame: name where its bottom edge falls. One
    person in frame, or one and a shoulder at the edge, is no two-shot (Lincor S1P3 read 'the people side by side'
    over Kerk alone)."""
    if b.scale != 'MS' or _seen(b.camera, b.poses, sorted(set(b.poses) - b.hidden), b.room_m) < 2:
        return b.scale
    c = b.camera
    bottom = c.target[2] - math.dist(c.position, c.target) * math.tan(math.radians(c.vfov) / 2)
    return 'MS-FULL' if bottom <= 0.1 else 'MS-KNEES' if bottom <= 0.5 else 'MS'


def _bottom_edge(b: RoomBlocking) -> str | None:
    """A close shot's bottom edge on its subject's body (the person the camera aims at), from the camera."""
    if b.screen or b.scale not in ('ECU', 'CU', 'MCU') or not b.poses:
        return None
    c = b.camera
    name, pose = min(b.poses.items(), key=lambda kv: math.dist(kv[1].metres(b.room_m), c.target[:2]))
    bottom = c.target[2] - math.dist(c.position, c.target) * math.tan(math.radians(c.vfov) / 2)
    return bottom_edge_line(name, pose.head_z - bottom, b.aspect)


def _pov_line(pov: str) -> str:
    who, what = pov.split(' → ', 1)
    return (f"Point of view: past {who}'s shoulder toward {what}: {who} in the foreground, back or three-quarter back "
            f"to the lens, the face not visible; {what} and what happens there fill the frame beyond them, in focus.")


_VIEW_APART_M = 1.6  # a location view camera this far from the panel's frames another picture


def view_apart_line(b: RoomBlocking, sketch_image: int | None = None) -> str | None:
    """The location reference's camera stands _VIEW_APART_M or more from the panel's: its framing is no guide to this
    panel's (Sniper S2P1: an MS from 1.3 m past the parapet drew a giant on the whole roof; a long corridor's view
    sized the people to its distant door). sketch_image: the blocking sketch's image number, when one is attached."""
    if rig := rooftop_rig(b.suffix, b.location, b.anchors):
        vx, vy, vz = rig[0]
    elif b.suffix in _VIEW_CAMERA:
        vx, vy, vz = view_lens_m(b.suffix, b.anchors, b.room_h)
    else:
        return None
    x, y, z = b.camera.position
    if (apart := math.dist((vx, vy, vz), (x, y, z))) < _VIEW_APART_M:
        return None
    follow = f'IMAGE {sketch_image} (the blocking sketch) and ' if sketch_image else ''
    return (f'The location reference is this place shot from another camera, {apart:.1f} m from this one and '
            f'{f"{vz - z:.1f} m above" if vz >= z else f"{z - vz:.1f} m below"} it: take its materials, surface details, colours, light and objects from it, '
            'never its framing, lens or scale (room depth, door size, perspective); framing, door scale, wall '
            f"proximity and people's size follow {follow}this block's shot size and lens.")


def aerial_line(b: RoomBlocking) -> str | None:
    """The lens hangs over an outdoor place: how high, how steep, and that no sky is in it."""
    if not b.aerial:
        return None
    look = 'straight down' if (down := pitch_down(b.camera)) > 85 else f'{down:.0f}° down'
    return (f'Aerial shot: the lens is {b.camera.position[2]:.0f} m above the ground and looks {look}: the ground fills the '
            'frame, no horizon, no sky; roofs, tree crowns, cars and people are seen from above, people small.')


def blocking_block(b: RoomBlocking, with_sketch: bool = False, colors: dict[str, str] | None = None,
                   image: int = 1, band: bool = True) -> str:
    """image: the sketch's place among the render's images (2 after the background in the mannequin-layer test);
    band: the sketch is sent whole, its frame a band (False: no band note); an open gate's sketch
    spans the render (`blocking.gate_line`, in the panel prompt)."""
    lines = [
        f'{ROOM_BLOCKING_TITLE} — AUTHORITATIVE (positions resolved from the location anchors; {BLOCKING_OVERRIDES}):',
        f"Camera: {b.location}, {_VIEW_CAMERA_PHRASES.get(b.suffix, b.suffix)}; lens ≈ {equivalent_focal_mm(b.camera)} mm full-frame equivalent.",
        (insert_line(b.screen[1], b.screen[0], b.scale, b.insert) if b.insert
         else screen_line(b.screen[1], b.screen[0], b.scale)) if b.screen else shot_size_line(_framed_scale(b)),
        *filter(None, [aerial_line(b), _bottom_edge(b), view_apart_line(b, image if with_sketch else None)]),
        *([_pov_line(b.pov)] if b.pov else []),
        *filter(None, [background_line(b), overhead_line(b)]),
        *door_lines(dict(b.doors), b.anchors, b.suffix in _OUTDOOR_VIEW_SUFFIXES,
                    {i for i, pts in _projected(b, {o['id'] for o in b.anchors.get('objects', []) if o.get('id')}).items()
                     if any(w > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, w in pts)}),
        *filter(None, [b.sun, b.storey, b.gravity]),
        *arm_lines(b),
        *([f'Camera roll: dutch tilt {b.roll:g}°, the horizon and verticals lean as in the sketch; keep the tilt.']
          if b.roll else []),
        *filter(None, [order_line(b), side_line(b), neighbour_line(b), table_line(b)]),
        *actor_lines(b, with_sketch, colors),
        *prop_lines(b),
        *filter(None, [inventory_line(b)]),
        *([f"- {', '.join(b.unplaced)}: not one human figure (a crowd, a giant, airborne) — not in the blocking; the panel text places "
           "them."] if b.unplaced else []),
    ]
    if with_sketch:
        lines.append(f'IMAGE {image} is a 3D blocking sketch of this exact camera: copy its camera position, lens, perspective, '
                     f'furniture layout and each coloured mannequin\'s place, posture and head direction. {MANNEQUIN_LEGEND} '
                     'Grey shapes take the location reference\'s materials.')
        if b.gate:
            lines.append(f'IMAGE {image} spans the whole image you render, from this camera.')
        elif band and sketch_width(b) > 1:
            lines.append(frame_band_line('room', image))
    return '\n'.join(lines)


def has_blocking(panel: dict) -> bool:
    """annotate placed this panel (its visual_disposition is computed): the LLM disposition stages skip it."""
    return any(a.get('pos') for a in panel.get('state', {}).get('actors', []))
