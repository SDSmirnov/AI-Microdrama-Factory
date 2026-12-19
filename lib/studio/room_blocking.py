"""Room and outdoor blocking: panel camera from its view, actor positions → frame side, depth, facing."""
import dataclasses
import functools
import json
import logging
import math
import os
import re
from dataclasses import dataclass

from lib.core.prompts import BELTED_SEATS, MANNEQUIN_LEGEND, NEAR_SIDE
from lib.core.utils import VIEW_CANONICAL, rooftop
from lib.studio import blocking, room_plan, seating, vehicle_geometry, vehicle_templates
from lib.studio.artist.view_catalog import (
    _OUTDOOR_VIEW_SUFFIXES,
    _VIEW_CAMERA_PHRASES,
    ROOFTOP_EDGE_VIEWS,
)
from lib.studio.artist.view_geometry import (
    _VIEW_CAMERA,
    CUT_STATIONS,
    _is_wall_camera,
    _view_hfov,
    _view_rig,
    rooftop_rig,
    view_camera,
)
from lib.studio.blocking import (
    _LEVEL_DEG,
    BLOCKING_OVERRIDES,
    PART_SCALES,
    ROOM_BLOCKING_TITLE,
    Camera,
    basis,
    below_frame_props,
    bottom_edge_line,
    equivalent_focal_mm,
    eyeline,
    facing,
    frame_band_line,
    frame_fovs,
    insert_line,
    insert_prop,
    is_aerial,
    on_frame,
    orientation,
    parse_aspect,
    part_shot,
    placement,
    project,
    scale_frame_m,
    scale_of,
    screen_device,
    screen_line,
    shot_size_line,
    sun_line,
)
from lib.studio.positions import (
    BODY_WORDS,
    HEAD_Z,
    IN_VEHICLE,
    Pose,
    _SITTABLE,
    _footprint,
    _stated_posture,
    _name_ref,
    holder_of,
    location_anchors,
    match_anchor,
    names_person,
    panel_place,
    person_named,
    persons_named,
    prop_holder,
    resolve,
    screen_viewer,
    solid_parts,
    solids,
    terrain,
    worn_by,
)
from lib.studio.ledger import environment_kind, scene_places, stairwell
from lib.studio.qa_gate import EXTRAS
from lib.studio.render3d import shapes
from lib.studio.room_geometry import (
    CAMERA_HEIGHT_M,
    LANDMARK_GAP_M,
    LEVEL_M,
    WALL_INSET_M,
    WALL_NAMES,
    camera_z_scale_m,
    entrance_floor_m,
    nearest_landmark,
    RING_TREAD_M,
    raked_floor_m,
    resolve_room_height_m,
    ring_share,
    tier_of,
    underfoot_m,
    up_a_level,
)
from lib.studio.room_models import (
    FLOOR_STANDING,
    WALKABLE_CATEGORIES,
    WALL_TOL_M,
    animal_size_m,
    classify_object,
    is_ring,
    is_sloped,
    srgb_hex_to_linear,
    tiers,
    walkable_floor_m,
)
from lib.studio.room_sketch import _cut, build_sketch_spec, view_lens_m
from lib.studio.vehicle_geometry import palette, scene_cast

# camera_angle → height on the camera_z ladder (camera_z_scale_m); eye level is CAMERA_HEIGHT_M
_ANGLE_Z = {"Worm's-eye": 0.18, 'Low-angle': 0.3, 'High-angle': 0.8, "Bird's-eye": 0.95}
_WIDE_HFOV_MAX = 70  # a room view's fit-the-wall lens is too wide for a panel frame
_DEPTH_BANDS = (1.5, 4.0)
_ON_WALL_M = 0.8
_NEAR_AXIS_M = 1.5
_MIN_SHORT_FOV = 8.0  # the longest lens a tight shot gets (≈ 170 mm full-frame on the short side)
_WIDER = {'ECU': 'CU', 'CU': 'MCU', 'MCU': 'MS'}  # a tight scale too tight for whom must_show needs
_REACH_M = 1.2  # within it of the subject, someone the frame must hold widens a close shot to take them in
_CUT_PAST_WALL_M = 0.05  # a close shot's camera behind a wall clips this far past the wall's inner face
# Short-side lens per tight scale (≈ 35/45/50/70 mm full-frame); the camera dollies to fit scale_frame_m.
_GROUP_NEAR_M = 1.0  # a group MS keeps its nearest person this far from the lens
_TIGHT_SHORT_FOV = {'MS': 37.0, 'MCU': 30.0, 'CU': 27.0, 'ECU': 19.5}
_TOWARD_VIEW = math.cos(math.radians(60))  # a named camera or a partner counts only within 60° of the view axis
_DIALOGUE_VIEW = -math.cos(math.radians(45))  # a dialogue close shot sees the face within 45° of frontal
_PROFILE = re.compile(r'(?<![\w-])profile(?![\w-])', re.I)  # camera_position asking for a profile keeps it
# Pass 1B names an anchor on most panels; only an explicit rear shot is intent
_REAR = re.compile(r'(?<![\w-])(?:from behind|behind (?:him|her|them)|(?:his|her|their) back|back to (?:the )?(?:camera|lens)|rear (?:shot|view|angle))(?![\w-])', re.I)
_OTS_REACH_M = 1.3  # a partner this close to the subject, on the camera side, frames an over-the-shoulder
_OTS_GAZE_REACH_M = 2.2  # ... and the person the subject looks at, this close (social distance, across a table)
_OTS_SHOULDER_DROP_M = 0.15  # an over-the-shoulder lens stands this far below the partner's eyes
_NAMED_STEP_M = 0.5  # a named camera steps this far off its anchor toward the subject
_NECK_PITCH = 35  # max mannequin head tilt, degrees; the eyes do the rest
_OVERHEAD_M = 3.0  # outdoors, an anchor whose underside is higher is not background
_FEET_Z_M = 0.1  # aim height of a feet insert
# aim height above the floor of a hands insert, by posture: at the waist standing, the lap seated, the mattress lying
_HANDS_Z_M = {'standing': 1.0, 'seated': 0.65, 'kneeling': 0.6, 'crouching': 0.5, 'lying': 0.3}
_SOLID_STEPS = 20  # 0.15 m steps a camera takes out of furniture
_LANDMARK_COS = math.cos(math.radians(40))  # a view keeps a looked-at landmark within 40° of its axis
_GROUP_REACH_M = 3.0  # a medium shot holds together the framed people this close to its subject
_HIDES_M = 0.35  # a nearer framed person within this of the line of sight to another's head hides it
_SEATED_EYE_M = 1.2
_FACING_COS = math.cos(math.radians(30))  # a person or object within 30° of the facing direction is what they face
_FACING_REACH_M = 3.0  # objects farther than this are not what someone faces
_MAX_NAMED_LENS_MM = 100  # a named camera that would need a longer lens is too far for the shot: dolly instead
_SCREEN_BACK_M, _SCREEN_SIDE_M = 0.35, 0.22  # screen insert camera: behind the head, over the right shoulder
_HELD_SCREEN_M = (0.35, 0.4)  # held screen: ahead of the eyes, below them
_WORN_M = (0.12, 0.45)  # a prop carried on the body: ahead of the head's centre, below the eyes (a breast pocket)
_HANGING_M = 2.2  # an underside above this hangs over the heads
_FULL_BODY_M = 2.0  # a standing person with headroom: a wide shot backs off until the nearest one fits the frame
_WIDE_FIT_MAX = 90.0  # Sniper S4P1: 70° lost the hero
_WIDE_MARGIN_DEG = 6.0
_LONG_WIDE_M = 15.0  # Sniper S2P7: 46 m at 33 mm
# What makes a being one the human mannequin cannot stand in for, read from the opening of its ref description
# (what it is, not what it holds: a hovering bowl in a hand is no airborne actor).
_OUTSIZED = re.compile(r'\b(?:colossal|gigantic|towering|titanic|airborne|levitating|hovering|floating in the air)\b'
                       r'|\b(?:[3-9]|[1-9]\d+)(?:[.,]\d+)?\s*(?:[–-]\s*\d+(?:[.,]\d+)?\s*)?m(?:etres|eters)?\s+tall\b', re.I)
_OUTSIZED_HEAD_CHARS = 300
_CROWDS = r'(?:crowd|throng|mob|onlookers|spectators|audience|congregation)\b'
_CROWD_NAME = re.compile(rf'\b{_CROWDS}', re.I)
_CROWD_DESC = re.compile(rf'^\W*(?:an?\s+|the\s+)?(?:[\w-]+\s+){{0,3}}{_CROWDS}', re.I)  # a crowd, not one person in it
# Camera moves tried, cheapest first, when someone blocks a close shot: (orbit about the subject °, raise m).
# Raising (cheaper: it keeps an over-the-shoulder framing) looks over a shoulder; the orbit keeps distance and
# lens and stays within 48° of the view's side.
_UNBLOCK_MOVES = sorted(((a, dz) for a in range(-48, 49, 8) for dz in (0.0, 0.15, 0.3)),
                        key=lambda m: (abs(m[0]) / 8 + m[1] / 0.3, -m[1], m[0] < 0))

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoomBlocking:
    location: str
    suffix: str
    camera: Camera
    poses: dict[str, Pose]
    room_m: tuple[float, float]
    room_h: float
    anchors: dict
    note: str | None   # vehicle blockings explain a replaced camera here; a room camera is computed, never replaced
    aspect: tuple[int, int]
    cut_back: float    # wall views: camera distance behind the section cut, as in the room-view sketches
    ots: str | None = None  # partner framed as the out-of-focus foreground shoulder
    scale: str = 'WS'
    hidden: frozenset = frozenset()  # placed but out of frame in this panel: never drawn
    unplaced: tuple = ()  # outsized beings (colossal, airborne): the panel text places them, not the sketch
    turned: str | None = None  # why the panel's view was replaced by `suffix`
    screen: tuple[str, str] | None = None  # (device, viewer)
    doors: tuple = ()  # ((door id, 'closed' | 'open'), ...) differing from the views
    sun: str = ''
    roll: float = 0.0  # dutch tilt, degrees
    props: tuple = ()  # ((prop, anchor id), ...) lying at an anchor, held by nobody
    low_props: tuple = ()  # props resting below a close shot's bottom edge: not drawn
    cast: tuple = ()  # everyone in the scene: one mannequin colour each for the whole scene
    view_aspect: float = 0.0  # location view PNG width / height
    framed: frozenset = frozenset()  # derived in_frame: whom this camera shows, minus must_hide
    actions: tuple = ()  # ((name, parallel_action), ...) of drawn people who are not the focus
    prop_actions: tuple = ()  # ... and of props in frame that are not the focus (a screen, a vehicle)
    unseen: frozenset = frozenset()  # must_hide: never drawn, a conflict when the camera shows them
    asked: str = ''  # the requested view `turned` left: the panel's stored view is already the turned one
    insert: str = ''  # what `screen` is: '' a screen device, 'prop' an object insert, 'worn' an object on the body
    pov: str = ''  # a point of view past the subject's shoulder: what the lens looks at beyond them
    audience: tuple = ()  # ((x, y, floor, facing), ...) metres: extras in raked seats, the same every panel
    carried: tuple = ()  # ((prop, zone id, label), ...) lost-and-found props on a zone: boxes in the sketch
    gate: bool = False  # open gate: the sketch spans the whole GATE_ASPECT render, unmarked
    storey: str = ''  # storey_line: which storey of a stairwell this is

    def __hash__(self):
        return hash((self.location, self.suffix, self.camera, tuple(self.poses.items()), self.aspect, self.hidden,
                     self.doors, self.gate))

    def colors(self) -> dict[str, str]:
        return {name: color for name, (color, _) in palette(self.cast or self.poses, drawn(self)).items()}


def drawn(b) -> list[str]:
    """Who the sketch draws: the posed, less the hidden."""
    return [n for n in b.poses if n not in b.hidden]


DUTCH_DEG = 10.0


def storey_line(storey: int) -> str:
    """The storey of a stairwell a panel is on (prompts.STOREYS): the flights are every storey's, the plate is not."""
    plate = f'the plate beside the storey door reads {storey}' if storey >= 1 else 'a basement: no plate, bare walls'
    return f'Storey: floor {storey} of the stairwell, its flights the same as every storey\'s; {plate}.'


def view_suffix(location_ref: str) -> str | None:
    return next((s for s in sorted(_VIEW_CAMERA, key=len, reverse=True) if location_ref.endswith(f'-{s}')), None)


def outsized(info: dict | None) -> bool:
    """What one actor's body cannot stand in for: `human_scale: false` on its ref, else a name or a description
    opening that makes it a crowd, colossal, airborne or 3 m and taller."""
    info = info or {}
    if isinstance(info.get('human_scale'), bool):
        return not info['human_scale']
    head = (info.get('visual_desc') or '')[:_OUTSIZED_HEAD_CHARS]
    return bool(_OUTSIZED.search(head) or _CROWD_NAME.search(info.get('name') or '') or _CROWD_DESC.search(head))


def _subject(panel: dict, poses: dict[str, Pose]) -> str | None:
    """The framed actor the primary focus target names, or who holds it unless its position names the secondary
    target ("at Evelin's shoulder"); else the first framed."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = focus.get('primary_target') or '' if isinstance(focus, dict) else str(focus)
    state = panel.get('state') or {}
    framed = [a.get('name') for a in state.get('actors', []) if a.get('in_frame') and a.get('name') in poses]
    if (holder := prop_holder(state, primary)) in framed:
        other = focus.get('secondary_target') if isinstance(focus, dict) else None
        at = next((str(p.get('position') or '') for p in state.get('props') or [] if p.get('name') == primary), '')
        if other in framed and other != holder and names_person(other, at.lower()):
            return other
        return holder
    target = primary.lower()
    return person_named(target, framed) or next((n for n in framed if n.lower() in target or target in n.lower() and target),
                                                framed[0] if framed else None)


def _group(panel: dict, poses: dict[str, Pose], subject: str | None, room_m) -> list[str]:
    """The framed people a medium shot can hold together: within _GROUP_REACH_M of the subject (a crowd 12 m
    behind them is background, not part of the group), or named by camera_position (Sevens S3P5: 'Stanton at the
    marble table, Janet opposite him, the waiter beyond' 4 m off framed the waiter over Stanton's shoulder, Janet's
    chair at the lens)."""
    if subject is None:
        return []
    here = poses[subject].metres(room_m)
    framed = [n for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and (n := a.get('name')) in poses]
    named = _framed_by_camera(panel, set(framed))
    return [n for n in framed if len(named) > 2 and n in named or math.dist(poses[n].metres(room_m), here) <= _GROUP_REACH_M]


def _tight(panel: dict, poses: dict[str, Pose], scale: str, subject: str | None, room_m) -> bool:
    """A shot framed on one subject (a group MS frames the group)."""
    return bool(scale != 'WS' and subject and not (scale == 'MS' and len(_group(panel, poses, subject, room_m)) >= 2))


_POV_STEP_M = 1.0  # an anchor camera_position names this near the subject is where they stand, not what they look at
_POV_BACK_M, _POV_SIDE_M = 0.7, 0.3  # a point-of-view camera: behind the subject's head, beside their shoulder


def _pov(panel: dict, subject: str | None, poses: dict[str, Pose], anchors: dict | None) -> tuple[tuple, str] | None:
    """_look_past, unless someone else the camera is built on stands outside that look: the lens behind one head
    loses them (Amontillado S2P1 'Montresor and Fortunato from behind' framed Montresor alone)."""
    if not (pov := _look_past(panel, subject, poses, anchors)):
        return None
    w, d = anchors['room_m']
    sx, sy = poses[subject].metres((w, d))
    ux, uy = pov[0][0] - sx, pov[0][1] - sy
    look = math.hypot(ux, uy) or 1.0
    for a in panel.get('state', {}).get('actors', []):
        if a.get('in_frame') and (n := a.get('name')) in poses and n != subject:
            ox, oy = poses[n].metres((w, d))
            if (ox - sx) * ux + (oy - sy) * uy < _LANDMARK_COS * look * math.hypot(ox - sx, oy - sy):
                return None
    return pov


def _look_past(panel: dict, subject: str | None, poses: dict[str, Pose], anchors: dict | None) -> tuple[tuple, str] | None:
    """((x, y) metres, what) the lens looks at past the subject: camera_position puts it over the subject's own
    shoulder or behind them toward an anchor (CRAB S3P8 'over Lin's shoulder toward beachfront-surf-zone' was a
    frontal portrait; S4P3 'over Yuan's shoulder through the breach' looked in at Yuan), or the primary target is
    nobody and nothing placed in the panel while the subject looks at a landmark (S4P6: the crab beyond the breach
    Lin watches; the camera looked at Lin and the crab never showed)."""
    if not subject or subject not in poses or not anchors or 'room_m' not in anchors \
            or scale_of(panel) in ('CU', 'ECU'):  # a close shot from behind is the landmark turn (_wants_landmark)
        return None
    w, d = anchors['room_m']
    pose = poses[subject]
    rad = math.radians(pose.facing_deg)
    sx, sy = pose.metres((w, d))
    mark = (pose.landmark[0] * w, pose.landmark[1] * d) if pose.landmark else None
    text = (panel.get('camera_position') or '').lower()
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str(focus.get('primary_target') or '') if isinstance(focus, dict) else ''
    if re.search(rf"\bover\s+(?:the\s+)?{_name_ref(subject)}'s\s+(?:left\s+|right\s+)?shoulders?\b", text) \
            or _REAR.search(text):
        # the anchor the look goes 'toward' first (Sniper S1P4 'from behind crawling across crawling-deck-zone …
        # toward left-party-edge' looked at the zone beside him), then the others in order
        tokens = re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)+', text)
        toward = re.findall(r'\btowards?\s+(?:the\s+)?\[?([a-z0-9]+(?:-[a-z0-9]+)+)', text)
        for token in toward + [t for t in tokens if t not in toward]:
            item = match_anchor(token, anchors, strict=True)
            # ahead of them: an anchor behind them is where the camera stands ('behind her at ceremonial-path')
            if item and math.dist(at := (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d),
                                  (sx, sy)) > _POV_STEP_M and (at[0] - sx) * math.sin(rad) - (at[1] - sy) * math.cos(rad) > 0:
                return at, f"[{item.get('id')}]"
        if mark:
            gaze = next((str(a.get('gaze_target') or '') for a in (panel.get('state') or {}).get('actors') or []
                         if a.get('name') == subject), '')
            what = primary if primary and not names_person(subject, primary.lower()) else gaze or 'what they look at'
            return mark, what
        return None
    state = panel.get('state') or {}
    placed = persons_named(primary, poses)
    props = [p for p in state.get('props') or [] if p.get('name') and p['name'].lower() in primary.lower()]
    if primary and mark and not placed and not props and scale_of(panel) != 'ECU':
        return mark, primary
    return None


def facing_view(panel: dict, suffix: str, poses: dict[str, Pose], base: str, lookup, anchors: dict | None,
                aspect: tuple[int, int] = (9, 16)) -> str:
    """The view of a close shot. A subject looking at a landmark the panel wants in the shot (_wants_landmark) keeps
    it ahead of the lens, behind them: of the views that do (the panel's own, then the usable ones), the one that
    sees the most of the face. Otherwise the
    panel's own view, unless its camera would see the subject's back (within 60°), or, in dialogue (they look at
    someone or a mirror, or an over-the-shoulder is asked) and no profile is asked, their profile (beyond 45° of frontal:
    shot/reverse coverage sees both faces); then the place's existing view looking most straight at their face (a
    tight camera dollies along its axis)."""
    scale, subject = scale_of(panel), _subject(panel, poses)
    w, d = anchors['room_m']
    if screen := _screen(panel, poses):  # the view looking the way the viewer reads; at a worn prop, at their front
        (hx, hy, _), (tx, ty, _) = _head(poses[screen[1]], (w, d)), _screen_point(panel, *screen, poses, anchors)
        if _insert_kind(panel, *screen) in _FRONT_INSERTS:
            rad = math.radians(poses[screen[1]].facing_deg)
            tx, ty = hx - math.sin(rad), hy + math.cos(rad)
        n = math.hypot(tx - hx, ty - hy) or 1.0

        def reads(s: str) -> tuple:
            cx, cy, fdx, fdy = view_camera(s, anchors)
            return -round((fdx * (tx - hx) + fdy * (ty - hy)) / n, 3), s != suffix, math.hypot(cx * w - hx, cy * d - hy)

        return min((suffix, *usable_views(base, suffix, lookup)), key=reads)
    if pov := _pov(panel, subject, poses, anchors):  # the view looking past the subject at what they look at
        sx, sy = poses[subject].metres((w, d))
        ux, uy = pov[0][0] - sx, pov[0][1] - sy
        n = math.hypot(ux, uy) or 1.0

        def ahead(s: str) -> tuple:
            _, _, fdx, fdy = view_camera(s, anchors)
            return -round((fdx * ux + fdy * uy) / n, 3), s != suffix

        best = min((suffix, *usable_views(base, suffix, lookup)), key=ahead)
        if -ahead(best)[0] >= _LANDMARK_COS:
            return best
    if not _tight(panel, poses, scale, subject, (w, d)):
        return suffix
    back = scale_frame_m(scale, aspect) / 2 / math.tan(math.radians(_TIGHT_SHORT_FOV[scale]) / 2)
    if _face_up(up := poses[subject]):
        # shot from above across the body, from the room's side of it (a bed's other side is its wall): past the
        # head the face hangs upside down, from the feet the lens looks up the legs (Shekley S3: the lying CUs filmed
        # the crown, the MSs the soles)
        hx, hy, _ = _head(up, (w, d))
        rad = math.radians(up.axis_deg)

        def across(s: str) -> tuple:
            _, _, fdx, fdy = view_camera(s, anchors)
            return (round(abs(fdx * math.sin(rad) - fdy * math.cos(rad)), 3),
                    fdx * (w / 2 - hx) + fdy * (d / 2 - hy) >= 0, s != suffix)

        return min((suffix, *usable_views(base, suffix, lookup)), key=across)
    rad = math.radians(poses[subject].facing_deg)
    face = (math.sin(rad), -math.cos(rad))
    sx, sy = poses[subject].metres((w, d))

    def along(s: str) -> float:  # 1 = the camera looks the way the subject faces: their back
        _, _, fdx, fdy = view_camera(s, anchors)
        return fdx * face[0] + fdy * face[1]

    def key(s: str) -> tuple:  # straightest at the face, the panel's own view, the camera nearest the dolly's spot
        cx, cy, fdx, fdy = view_camera(s, anchors)
        return round(along(s), 3), s != suffix, math.hypot(cx * w - (sx - fdx * back), cy * d - (sy - fdy * back))

    if (mark := poses[subject].landmark) and _wants_landmark(panel, poses[subject], anchors):
        ux, uy = mark[0] * w - sx, mark[1] * d - sy
        n = math.hypot(ux, uy) or 1.0

        def keeps(s: str) -> bool:
            _, _, fdx, fdy = view_camera(s, anchors)
            return (fdx * ux + fdy * uy) / n >= _LANDMARK_COS

        if views := [s for s in (suffix, *usable_views(base, suffix, lookup)) if keeps(s)]:
            return min(views, key=key)
    gaze = next((str(a.get('gaze_target') or '') for a in panel.get('state', {}).get('actors', [])
                 if a.get('name') == subject), '')
    talk = (gaze_target(subject, poses, (w, d)) or re.search(r'mirror|reflection', gaze, re.I)
            or (panel.get('drama_requirements') or {}).get('composition_style') == 'Over-the-shoulder')
    if along(suffix) <= (_DIALOGUE_VIEW if talk and not _PROFILE.search(panel.get('camera_position') or '')
                         else _TOWARD_VIEW):
        return suffix
    best = min(usable_views(base, suffix, lookup), key=key, default=suffix)
    return best if along(best) < along(suffix) else suffix


def open_view(panel: dict, suffix: str, poses: dict[str, Pose], base: str, lookup, anchors: dict,
              aspect: tuple[int, int] = (9, 16)) -> str:
    """A close shot's view, unless its dolly would see the subject's head only through an opaque part (a phone
    booth's side partition): then the usable view through glass or the open side that sees most of the face. Never
    one that sees their back (within 60°): the view stays and the sketch's section cut strikes the part, as a wall
    (Shekley S2: the face at a booth's phone turned to the glass door behind him filmed the back of his head)."""
    scale, subject = scale_of(panel), _subject(panel, poses)
    room_m = tuple(anchors['room_m'])
    if not subject or not _tight(panel, poses, scale, subject, room_m):
        return suffix
    opaque = solid_parts(anchors, room_m, glass=False)
    head = _head(poses[subject], room_m)
    back = scale_frame_m(scale, aspect) / 2 / math.tan(math.radians(_TIGHT_SHORT_FOV.get(scale, 37.0)) / 2)

    def walled(s: str) -> bool:
        _, _, fdx, fdy = view_camera(s, anchors)
        return _hides((head[0] - fdx * back, head[1] - fdy * back, head[2]), head, opaque)

    if not walled(suffix):
        return suffix
    rad = math.radians(poses[subject].facing_deg)

    def along(s: str) -> float:  # 1: the lens looks the way the subject faces, at their back
        _, _, fdx, fdy = view_camera(s, anchors)
        return fdx * math.sin(rad) - fdy * math.cos(rad)

    if views := [s for s in usable_views(base, suffix, lookup)
                 if s != suffix and not walled(s) and along(s) < _TOWARD_VIEW]:
        return min(views, key=along)
    logger.info(f'    P{panel.get("panel_index")}: {subject} is seen through a wall from every view facing them; '
                f'{suffix} cuts it')
    return suffix


def _wants_landmark(panel: dict, pose: Pose, anchors: dict) -> bool:
    """The shot is about the landmark the subject looks at, not their face: its focus targets name it (or the thing
    they stand on and look along; not a held prop), or camera_position asks for their back from the far side."""
    w, d = anchors['room_m']
    mark = pose.landmark[0] * w, pose.landmark[1] * d
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    actors = [a.get('name') for a in (panel.get('state') or {}).get('actors') or []]
    for text in (focus.get('primary_target'), focus.get('secondary_target')) if isinstance(focus, dict) else ():
        if holder_of(panel.get('state') or {}, str(text or ''), actors):
            continue
        item = match_anchor(str(text or ''), anchors, strict=True)
        if item and (item.get('id') == pose.anchor or math.dist(
                (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d), mark) < 0.5):
            return True
    text = panel.get('camera_position') or ''
    if not _REAR.search(text):
        return False
    sx, sy = pose.metres((w, d))
    for token in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)+', text.lower()):
        if item := match_anchor(token, anchors, strict=True):
            cx, cy = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
            return (sx - cx) * (mark[0] - sx) + (sy - cy) * (mark[1] - sy) > 0
    return False


# an anchor named after these is what the camera looks at, not where it stands ('looking toward [near-facade]')
_LOOKED_AT = re.compile(r'\b(?:toward|towards|facing|looking\s+(?:at|across\s+at|over)|past|beyond)\s+(?:the\s+)?$')


def requested_view(panel: dict, suffix: str, poses: dict[str, Pose], base: str, lookup, anchors: dict) -> str | None:
    """The view camera_position asks for: another usable view of the place it names outright, else of the place's views
    the one looking most straight from the spot it names toward the shot's subject (the play says where the camera
    stands; code picks the view, position and lens): the person whose shoulder it looks over (Shekley S2: over the
    rider's shoulder through the taxi window at the woman at the café), else an anchor. An anchor it looks toward is no
    camera spot (Shekley S2P2: 'View-Ortho-Primary … looking toward the near-cafe-facade' filmed from the facade, at
    her back). None when it names no view nor spot, or a spot at the subject's own."""
    text = (panel.get('camera_position') or '').lower()
    views = (suffix, *usable_views(base, suffix, lookup))
    named = next((s for s in sorted(views, key=len, reverse=True) if f'{base}-{s}'.lower() in text), None)
    if named and named != suffix:  # its own view named is an echo of location_references: the anchors decide
        return named
    if not (subject := _subject(panel, poses)):
        return None
    w, d = anchors['room_m']
    sx, sy = poses[subject].metres((w, d))

    def anchored():
        for m in re.finditer(r'[a-z0-9]+(?:-[a-z0-9]+)+', text):
            if not _LOOKED_AT.search(text[max(0, m.start() - 30):m.start()]) \
                    and (item := match_anchor(m[0], anchors, strict=True)):
                return float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
        return None
    shoulder = next((q.metres((w, d)) for n, q in poses.items() if n != subject and _shoulder_of(n, text)), None)
    if not (spot := shoulder or anchored()):
        return None
    ax, ay = spot
    ux, uy = sx - ax, sy - ay
    if (n := math.hypot(ux, uy)) < _NAMED_STEP_M:
        return None

    def along(s: str) -> tuple:
        # of two views with one heading, the one with the subject ahead of its camera and nearest the spot
        cx, cy, fdx, fdy = view_camera(s, anchors)
        ahead = (sx - cx * w) * fdx + (sy - cy * d) * fdy > 0
        dist = math.hypot(cx * w - ax, cy * d - ay)
        return round((fdx * ux + fdy * uy) / n, 2), ahead, -round(dist, 2), s == suffix

    return max(views, key=along)


# The room views of one heading at different depths: a close shot takes the one nearest its camera
_DEPTH_STATIONS = frozenset({
    'View-From-Entrance', 'View-Center-To-Far', 'View-By-Far-Wall',
    'View-To-Entrance', 'View-Center-To-Entrance', 'View-By-Entrance',
    'View-From-Left-Wall', 'View-Center-To-Right', 'View-From-Right-Wall', 'View-Center-To-Left',
})


_STATION_AHEAD_M = 0.5  # a depth station's lens may stand this far ahead of the panel camera, no farther...
_CLOSE_SCALES = frozenset({'MCU', 'CU', 'ECU'})
_PAST_CUT_M = 1.0  # ...or, in a close shot, up to this far short of the subject: the frame holds only what lies past


def _panel_rig(suffix: str, room_m, room_h: float) -> tuple[float, float]:
    """(hfov, back) of a panel camera on a view: a wall view's lens behind its cut; a Center or By-* station's at its
    spot with its in-room lens, never its reference's set-back one, whose cut would strike the people behind the
    station."""
    return (_view_hfov(suffix, list(room_m)), 0.0) if suffix in CUT_STATIONS else _view_rig(suffix, list(room_m), room_h)


def panel_lens_m(suffix: str, anchors: dict, room_h: float) -> tuple[float, float]:
    """Where a panel camera on this view stands before framing, in metres (as _panel_camera places it)."""
    w, d = anchors['room_m'][:2]
    cx, cy, fdx, fdy = view_camera(suffix, anchors)
    step = WALL_INSET_M - _panel_rig(suffix, (w, d), room_h)[1] if _is_wall_camera(cx, cy) else 0.0
    return cx * w + fdx * step, cy * d + fdy * step


def _snap_depth_station(base: str, suffix: str, cam_pos: tuple[float, float, float],
                        anchors: dict, room_h: float, lookup, subject_xy: tuple[float, float] | None = None) -> str:
    """The room view of this heading whose lens stands nearest the panel camera in depth, along the room or across
    it, so the background's scale matches (a wall view's lens stands behind its removed wall, not at its canonical
    spot): a CU on a lecturer at the blackboard takes By-Far-Wall, an MS Center-To-Far. Never one whose lens stands
    past the panel camera: what this camera frames would be behind it (Cafe: Ann 30% in, snapped to
    Center-To-Far); a close shot's (subject_xy) may stand up to _PAST_CUT_M short of its subject, who is all it
    frames."""
    if suffix not in _DEPTH_STATIONS:
        return suffix
    fx, fy = heading = view_camera(suffix, anchors)[2:]

    def depth(s: str) -> float:
        x, y = panel_lens_m(s, anchors, room_h)
        return (x - cam_pos[0]) * fx + (y - cam_pos[1]) * fy  # how far ahead of the panel camera

    reach = max(_STATION_AHEAD_M, ((subject_xy[0] - cam_pos[0]) * fx + (subject_xy[1] - cam_pos[1]) * fy - _PAST_CUT_M)
                if subject_xy else 0.0)
    ahead = {s: depth(s) for s in usable_views(base, suffix, lookup)
             if s in _DEPTH_STATIONS and view_camera(s, anchors)[2:] == heading}
    return min((s for s, a in ahead.items() if a <= reach), key=lambda s: abs(ahead[s]), default=suffix)


SIDE_VIEWS = ('View-From-Left-Wall', 'View-From-Right-Wall')
ACROSS_VIEWS = (*SIDE_VIEWS, 'View-Center-To-Left', 'View-Center-To-Right')  # looking across the room
_AXIAL_RATIO = 2.0  # a place this many times deeper than wide, entered at an end, is filmed along its length


def axial(base: str, lookup) -> bool:
    """A cabin filmed along its length: a vehicle template (bus, carriage, tram: the entrance is an end) or a place at
    least _AXIAL_RATIO times deeper than wide. Films shoot a carriage or an airliner from one end to the other, so two
    people side by side on one bench keep one view and their sides; a camera on a side wall, across the aisle, is rare
    (Doppelganger S2 cut between the two side walls). A stairwell is filmed across too, through its well."""
    info = lookup(f'{base}-View-From-Entrance') or {}
    if t := vehicle_templates.template(info):
        return t.get('kind', 'vehicle') == 'vehicle'
    w, d = (info.get('anchor_points') or {}).get('room_m') or (1, 1)
    return d >= _AXIAL_RATIO * w


def usable_views(base: str, suffix: str, lookup) -> list[str]:
    """The views of the place a panel may switch to: its ref JSON exists, and in an `axial` cabin it looks along its
    length. Neither QA, PNG nor `needs_regenerate` gates it: the camera comes from the anchors, and the view's PNG is
    (re-)rendered by `room-views`, so a screenplay written while rooms are still being detailed and rendered turns the
    same way (WWIMF: six failed views left every panel on the entrance axis, the mirror close-ups in profile)."""
    family = VIEW_CANONICAL.get(suffix, suffix)
    side = ACROSS_VIEWS if axial(base, lookup) else ()
    if family == 'View-Primary' and rooftop(base):  # its edge views: the aerial frames no panel, old cards no roof
        side = {s for s in _VIEW_CAMERA if s not in ROOFTOP_EDGE_VIEWS}
    return [s for s in _VIEW_CAMERA if VIEW_CANONICAL.get(s, s) == family and s not in side and lookup(f'{base}-{s}')]


def _end_view(panel: dict, poses: dict[str, Pose], base: str, lookup, anchors: dict,
              truth: str = 'View-From-Entrance') -> str:
    """An axial cabin's view for a panel that asked for a side wall: the one along the length seeing the most faces
    of the panel's people, then the nearest to its subject; a rooftop panel's on its aerial View-Primary, an edge
    view by the same rule."""
    w, d = anchors['room_m']
    framed = [p for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and (p := poses.get(a.get('name')))]
    subject = poses.get(_subject(panel, poses) or '')

    def score(s: str) -> tuple:
        cx, cy, fdx, fdy = view_camera(s, anchors)
        faces = sum(math.sin(math.radians(p.facing_deg)) * fdx - math.cos(math.radians(p.facing_deg)) * fdy < 0
                    for p in framed)
        sx, sy = subject.metres((w, d)) if subject else (w / 2, d / 2)
        return -faces, math.hypot(cx * w - sx, cy * d - sy)

    return min(usable_views(base, truth, lookup) or [truth], key=score)


def _stand_off(pos, forward, framed: list[Pose], room_m, hfov: float, vfov: float, inside: bool):
    """A wide shot never starts at someone's shoulder: back off along the view axis until the nearest framed person
    ahead of the lens fits the frame height (a camera named at a person's own spot would put their head in the lens)."""
    x, y, z = pos
    fdx, fdy = forward
    need = _FULL_BODY_M / 2 / math.tan(math.radians(vfov) / 2)
    half = math.tan(math.radians(hfov) / 2)
    ahead = [a for px, py in (p.metres(room_m) for p in framed)
             if (a := (px - x) * fdx + (py - y) * fdy) > -_NAMED_STEP_M - 0.1 and abs((px - x) * fdy - (py - y) * fdx) < max(1.0, a * half)]
    if not ahead or (near := min(ahead)) >= need:
        return pos
    w, d = room_m
    nx, ny = x - fdx * (need - near), y - fdy * (need - near)
    return (min(w - 0.1, max(0.1, nx)), min(d - 0.1, max(0.1, ny)), z) if inside else (nx, ny, z)


def _bearing(origin, point) -> float:
    return math.degrees(math.atan2(point[0] - origin[0], point[1] - origin[1]))


def _fit_wide(camera: Camera, framed: list[Pose], room_m, aspect: tuple[int, int]) -> Camera:
    """Aimed between the intended heads ahead of the lens and widened to hold them; a long lens past _LONG_WIDE_M."""
    pos, axis = camera.position, _bearing(camera.position, camera.target)
    heads = [h for p in framed if abs((_bearing(pos, h := _head(p, room_m, 0.3)) - axis + 180) % 360 - 180) < 90]
    if not heads:
        return camera
    offs = [(_bearing(pos, h) - axis + 180) % 360 - 180 for h in heads]
    lo, hi = min(offs), max(offs)
    hfov = camera.hfov
    if (near := min(math.dist(pos[:2], h[:2]) for h in heads)) > _LONG_WIDE_M:  # a full figure a third of the height
        tall = math.degrees(2 * math.atan(_FULL_BODY_M * 1.5 / 2 / near * aspect[0] / aspect[1]))
        hfov = min(hfov, max(tall, frame_fovs(_MIN_SHORT_FOV, aspect, 'short')[0]))
    elif max(-lo, hi) <= hfov / 2 - _WIDE_MARGIN_DEG:
        return camera
    hfov = min(_WIDE_FIT_MAX, max(hfov, hi - lo + 2 * _WIDE_MARGIN_DEG))
    a = math.radians(axis + (lo + hi) / 2)
    reach = math.dist(pos[:2], camera.target[:2])
    # their heads' mean elevation at the target's reach: their height at 10 m looked 51° up past duelists on a wire
    # 15–35 m off (Sevens.07 S5P10)
    tz = pos[2] + sum((h[2] - pos[2]) / max(0.1, math.dist(pos[:2], h[:2])) for h in heads) / len(heads) * reach
    return Camera(pos, (pos[0] + math.sin(a) * reach, pos[1] + math.cos(a) * reach, tz if near > _LONG_WIDE_M
                        else camera.target[2]), *frame_fovs(hfov, aspect, 'h'))


_BODY_TOP = {'standing': 1.75, 'seated': 1.35, 'kneeling': 1.15, 'crouching': 1.05, 'lying': 0.7}


def _inside_body(point, pose: Pose, room_m) -> bool:
    """Point within a mannequin: 0.3 m around the hip axis, or along a lying body (it extends behind the head)."""
    if not 0 <= point[2] - pose.floor_m <= _BODY_TOP[pose.posture]:
        return False
    hx, hy = pose.metres(room_m)
    if pose.posture == 'lying':
        rad = math.radians(pose.axis_deg)
        fx, fy = math.sin(rad), -math.cos(rad)
        t = min(1.6, max(0.0, -((point[0] - hx) * fx + (point[1] - hy) * fy)))
        hx, hy = hx - fx * t, hy - fy * t
    return math.hypot(point[0] - hx, point[1] - hy) < 0.3


def _clear_view(x: float, y: float, z: float, forward: tuple[float, float], poses: dict[str, Pose], room_m,
                skip: str | None, inside: bool, anchors: dict | None = None,
                target: tuple[float, float, float] | None = None) -> tuple[float, float, float]:
    """Step past anyone in the first half-metre of the lens, back off out of any body, then clear of furniture
    (_free_lens) looking at target (3 m along the axis when unknown).

    inside: the camera stands in the room, so it stays there (only wall views have a section cut)."""
    w, d = room_m
    fdx, fdy = forward
    keep = (lambda px, py: (min(w - 0.1, max(0.1, px)), min(d - 0.1, max(0.1, py)))) if inside else (lambda px, py: (px, py))
    for name, other in poses.items():
        ox, oy = other.metres(room_m)
        ahead, side = (ox - x) * fdx + (oy - y) * fdy, (ox - x) * fdy - (oy - y) * fdx
        if name != skip and 0 < ahead < 0.5 and abs(side) < 0.35:
            shift = 0.4 if side <= 0 else -0.4
            x, y = keep(x + fdy * shift, y - fdx * shift)
    for _ in range(10):
        if not any(_inside_body((x, y, z), other, room_m) for other in poses.values()):
            break
        nx, ny = keep(x - fdx * 0.15, y - fdy * 0.15)
        if (nx, ny) == (x, y):  # against the wall: stop rather than leave the room
            break
        x, y = nx, ny
    if not anchors:
        return x, y, z
    aim = target or (x + fdx * 3, y + fdy * 3, z)
    return _free_lens((x, y, z), aim, poses, room_m, anchors, keep)


_LOW_TOP_M = 1.3  # furniture this low a lens may rise over (a table, a counter, a bed)
_OVER_TOP_M = 0.35  # how far over its top


def _lens_hits(pos, target, parts: list) -> list[str]:
    """Ids of the parts in the lens's own space, as the sketch strikes them (shapes.blocks_lens)."""
    d = [t - p for p, t in zip(pos, target)]
    n = math.hypot(*d)
    reach = min(shapes.LENS_CLEAR_M, max(0.0, n - shapes.SUBJECT_GAP_M)) / n if n > 1e-9 else 0.0
    end = tuple(p + c * reach for p, c in zip(pos, d))
    return [oid for oid, lo, hi in parts if _segment_hits(pos, end, lo, hi, 0.02)]


_HOLDS_M = 0.3  # a part this close around the target holds it (the bed a man lies on): it never hides him


def _hollows(parts: list, point) -> set[str]:
    """Ids of the hollow shapes (a booth: several parts) whose parts' bounds hold the point: the sketch strikes their
    walls between a lens and who stands inside (shapes.walls_in)."""
    bounds = {}
    for oid, lo, hi in parts:
        n, blo, bhi = bounds.get(oid, (0, lo, hi))
        bounds[oid] = n + 1, tuple(map(min, blo, lo)), tuple(map(max, bhi, hi))
    return {oid for oid, (n, lo, hi) in bounds.items() if n > 1 and all(lo[i] <= point[i] <= hi[i] for i in range(3))}


def _hides(pos, target, opaque: list) -> bool:
    """An opaque part across the line to the target, other than one holding it (glass is seen through)."""
    d = [t - p for p, t in zip(pos, target)]
    n = math.hypot(*d)
    end = tuple(p + c * max(0.0, 1 - shapes.SUBJECT_GAP_M / n) for p, c in zip(pos, d)) if n > 1e-9 else tuple(pos)
    return any(_segment_hits(pos, end, lo, hi, 0.0) for _, lo, hi in opaque
               if not all(lo[i] - _HOLDS_M <= target[i] <= hi[i] + _HOLDS_M for i in range(3)))


def _free_lens(pos, target, poses: dict[str, Pose], room_m, anchors: dict, keep=None) -> tuple[float, float, float]:
    """A lens standing in furniture, or with furniture across its first LENS_CLEAR_M, takes the nearest clear spot:
    along its axis (forward first, never into a person), over low furniture, then around the target as _unblock;
    clear means outside every part and body, nothing struck and no opaque part hiding the target. Else it stays,
    logged: the sketch strikes what it stands in (a bed at the head of a lying man, a booth's back panel)."""
    parts = solid_parts(anchors, room_m)
    if not (hit := set(_lens_hits(pos, target, parts)) - _hollows(parts, target)):
        return pos
    opaque = solid_parts(anchors, room_m, glass=False)
    keep = keep or (lambda px, py: (px, py))
    x, y, z = pos
    n = math.hypot(target[0] - x, target[1] - y) or 1.0
    ux, uy = (target[0] - x) / n, (target[1] - y) / n

    def clear(c) -> bool:
        return (not any(_inside_body(c, p, room_m) for p in poses.values())
                and not any(all(lo[i] - 0.1 <= c[i] <= hi[i] + 0.1 for i in range(3)) for _, lo, hi in parts)
                and not _lens_hits(c, target, parts) and not _hides(c, target, opaque))

    along = [(*keep(x + sign * ux * 0.15 * k, y + sign * uy * 0.15 * k), z)
             for sign in (1, -1) for k in range(1, _SOLID_STEPS + 1)]
    over = [(x, y, top + _OVER_TOP_M) for top in sorted({hi[2] for oid, lo, hi in parts if oid in hit})
            if top < _LOW_TOP_M]
    rx, ry = x - target[0], y - target[1]
    around = [(*keep(target[0] + rx * math.cos(a) - ry * math.sin(a), target[1] + rx * math.sin(a) + ry * math.cos(a)),
               z + dz) for a, dz in ((math.radians(deg), dz) for deg, dz in _UNBLOCK_MOVES)]
    if moved := next((c for c in (*along, *over, *around) if clear(c)), None):
        return moved
    logger.warning(f'    ⚠️  camera at ({x:.1f}, {y:.1f}) stands in {", ".join(sorted(set(hit)))}; the sketch strikes it')
    return pos


@functools.lru_cache(maxsize=512)
def _parts(pose: Pose, room_m: tuple[float, float]) -> tuple:
    """The mannequin's occlusion proxy for this pose as (AABB low, AABB high, triangles) per part: the sketch's head on
    a solid box body, so a lens never threads the gap between a drawn arm and torso. The head is built level; a gaze
    pitch moves it by a few centimetres."""
    with shapes._collect() as meshes:
        shapes.build_mannequin(_mannequin('x', pose, {}, room_m), proxy=True)
    return tuple((tuple(map(min, zip(*m.verts))), tuple(map(max, zip(*m.verts))),
                  tuple((m.verts[f[0]], m.verts[f[i]], m.verts[f[i + 1]]) for f in m.faces for i in range(1, len(f) - 1)))
                 for m in meshes)


def _segment_crosses(p0, p1, tri) -> bool:
    """Möller–Trumbore, limited to the segment p0→p1."""
    d = [b - a for a, b in zip(p0, p1)]
    e1 = [b - a for a, b in zip(tri[0], tri[1])]
    e2 = [b - a for a, b in zip(tri[0], tri[2])]
    h = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
    det = sum(a * b for a, b in zip(e1, h))
    if abs(det) < 1e-12:
        return False
    s = [a - b for a, b in zip(p0, tri[0])]
    u = sum(a * b for a, b in zip(s, h)) / det
    if not 0.0 <= u <= 1.0:
        return False
    q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0])
    v = sum(a * b for a, b in zip(d, q)) / det
    return v >= 0.0 and u + v <= 1.0 and 0.0 <= sum(a * b for a, b in zip(e2, q)) / det <= 1.0


def _segment_hits(p0, p1, lo, hi, margin: float) -> bool:
    """Slab test: does the segment p0→p1 cross the box grown by margin."""
    t0, t1 = 0.0, 1.0
    for a, b, l, h in zip(p0, p1, lo, hi):
        l, h, d = l - margin, h + margin, b - a
        if abs(d) < 1e-9:
            if not l <= a <= h:
                return False
            continue
        ta, tb = sorted(((l - a) / d, (h - a) / d))
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 > t1:
            return False
    return True


def _inside_part(point, pose: Pose, room_m, margin: float = 0.1) -> bool:
    return any(all(l - margin <= c <= h + margin for c, l, h in zip(point, lo, hi))
               for lo, hi, _ in _parts(pose, tuple(room_m)))


# a single's sightline passes no nearer another head, unless that head is this near the subject's (an embrace): over
# the partner's crown on a couch, it filled the bottom third of a CU and an ECU's mouth (Shekley S8P3, S8P10)
_HEAD_CLEAR_M = 0.3


def _near_line(point, a, b) -> float:
    ab = [q - p for p, q in zip(a, b)]
    t = max(0.0, min(1.0, sum((c - p) * d for c, p, d in zip(point, a, ab)) / (sum(d * d for d in ab) or 1.0)))
    return math.dist(point, [p + d * t for p, d in zip(a, ab)])


def _blocked_by(pos, target, poses: dict[str, Pose], room_m, subject: str, clear: float = 0.0) -> list[str]:
    """Who stands between the lens and the subject's head: the segment crosses one of their sketch triangles (part
    boxes only pick which parts to test), or passes within `clear` of their head. Over a shoulder and beside a head is
    clear, as in an over-the-shoulder."""
    return [name for name, pose in poses.items() if name != subject
            and not (subject in poses and _linked(pose, poses[subject], name, subject)) and (any(
                _segment_hits(pos, target, lo, hi, 0.0) and any(_segment_crosses(pos, target, t) for t in tris)
                for lo, hi, tris in _parts(pose, tuple(room_m)))
                or clear and math.dist(head := _head(pose, room_m), target) > clear
                and _near_line(head, pos, target) < clear)]


def _unblock(pos, target, poses: dict[str, Pose], room_m, room_h: float, subject: str,
             clear: float = 0.0) -> tuple[float, float, float]:
    """The cheapest camera move (_UNBLOCK_MOVES) that gives a clear line to the subject's head from outside every
    body, else the original position (logged: the sketch will show the blocker)."""
    if not (blockers := _blocked_by(pos, target, poses, room_m, subject, clear)):
        return pos
    w, d = room_m
    rx, ry = pos[0] - target[0], pos[1] - target[1]
    for deg, dz in _UNBLOCK_MOVES:
        a = math.radians(deg)
        cand = (min(w - 0.1, max(0.1, target[0] + rx * math.cos(a) - ry * math.sin(a))),
                min(d - 0.1, max(0.1, target[1] + rx * math.sin(a) + ry * math.cos(a))),
                min(room_h - 0.3, pos[2] + dz))
        if not any(_inside_body(cand, p, room_m) or _inside_part(cand, p, room_m) for p in poses.values()) \
                and not _blocked_by(cand, target, poses, room_m, subject, clear):
            return cand
    logger.warning(f'    ⚠️  {", ".join(blockers)} blocks every camera on {subject}; the sketch will show it')
    return pos


_HEADROOM_M = 0.27  # frame top over the eyes: head top + air (Sniper S4P4 cut the head)


def _part_z(part: str, pose: Pose) -> float:
    """Height above the floor a body-part insert aims at."""
    return _FEET_Z_M if part == 'FEET' else _HANDS_Z_M[pose.posture]


def _aim_drop(panel: dict, pose: Pose, scale: str, aspect: tuple[int, int]) -> float:
    """How far below the eyes a tight shot aims; a landscape MCU or MS keeps _HEADROOM_M over them; a lying chest is
    level with the head."""
    if part := part_shot(panel):
        return pose.head_z - pose.floor_m - _part_z(part, pose)
    if pose.posture == 'lying':
        return 0.0
    if orientation(aspect) == 'landscape' and scale in ('MCU', 'MS'):
        return max(0.0, scale_frame_m(scale, aspect) / 2 - _HEADROOM_M)
    return 0.25 if scale == 'MS' else 0.0


def _head(pose: Pose, room_m, drop: float = 0.0) -> tuple[float, float, float]:
    x, y = pose.metres(room_m)
    return x, y, pose.head_z - drop


def _toward(origin, target, forward, min_dist: float = 0.5) -> bool:
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    n = math.hypot(dx, dy)
    return n > min_dist and (dx * forward[0] + dy * forward[1]) / n >= _TOWARD_VIEW


def _named_camera(panel: dict, anchors: dict, room_m, target, forward,
                  z: float = CAMERA_HEIGHT_M, floor: float | None = None) -> tuple[float, float, float] | None:
    """camera_position naming an anchor ('inside taxi at street-curb') that looks at the target along the view, at
    height z (camera_angle's, over the station's `floor`: moved, over the floor under its own spot; absolute when no
    floor is given, a close shot's from the subject's eyes) unless seated: in
    a vehicle, or 'sitting' before that anchor ('sitting at bar-counter'; not 'near entrance-doors, Ann seated on the
    stand-seats': the people are), on the floor under it. Stands round an arena: their front row behind the target,
    not the ring's centre (Sevens.07 S6P2: 'at gladiatorials-arena-stands' put the lens 5 m up over the Swordsman's
    head, the station's rows' height at the middle of the sand)."""
    text = panel.get('camera_position') or ''
    for token in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)+', text.lower()) or [text]:
        item = match_anchor(token, anchors, strict=True)
        if not item:
            continue
        ax, ay = float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]
        if is_ring(item):
            ax, ay = _front_row(item, target, forward, room_m)
        if not _toward((ax, ay), target, forward):
            return None
        dx, dy = target[0] - ax, target[1] - ay
        n = math.hypot(dx, dy)
        step = min(_NAMED_STEP_M, n / 3)  # off a wall or furniture face, toward the subject
        before = text if token == text else text[:text.lower().find(token)]
        seated = IN_VEHICLE.search(text) or re.search(r'\b(?:seated|sitting)\b', before, re.I)
        x, y = ax + dx / n * step, ay + dy / n * step
        return x, y, _SEATED_EYE_M + raked_floor_m(anchors, x, y) if seated else \
            z if floor is None else z - floor + raked_floor_m(anchors, x, y)
    return None


def _front_row(ring: dict, target, forward, room_m) -> tuple[float, float]:
    """The middle of a ring's first row straight back from the target along the view."""
    x, y = target[:2]
    for _ in range(round(max(room_m) / 0.25)):
        if (share := ring_share(ring, x, y, room_m)) is not None and share > 0:
            break
        x, y = x - forward[0] * 0.25, y - forward[1] * 0.25
    return x - forward[0] * RING_TREAD_M / 2, y - forward[1] * RING_TREAD_M / 2


def _ots_partner(subject: str, poses: dict[str, Pose], room_m, forward, deep: frozenset = frozenset()) -> str | None:
    """The nearest other person within reach of the subject (farther for the one they look at, as across a
    table; any distance for a deep-focus partner) and on the camera side of them."""
    sx, sy, _ = _head(poses[subject], room_m)
    partner = gaze_target(subject, poses, room_m)
    near = [(math.dist(_head(p, room_m)[:2], (sx, sy)), n) for n, p in poses.items()
            if n != subject and not _linked(p, poses[subject], n, subject)]
    near = [(dist, n) for dist, n in near
            if (n in deep or dist < (_OTS_GAZE_REACH_M if n == partner else _OTS_REACH_M))
            and _toward(_head(poses[n], room_m), (sx, sy), forward, min_dist=0.05)]
    return min(near)[1] if near else None


def _screen(panel: dict, poses: dict[str, Pose]) -> tuple[str, str] | None:
    """(device, viewer) of an insert: a screen device, or a prop the close shot's primary target names. The viewer is
    the framed person who carries, holds or looks at it, else the subject."""
    if not (device := screen_device(panel) or insert_prop(panel)):
        return None
    framed = [a['name'] for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and a.get('name') in poses]
    state = panel.get('state') or {}
    viewer = next((w for w in [worn_by(state, device)] if w in framed), None) or screen_viewer(state, device, framed) \
        or _subject(panel, poses)
    return (device, viewer) if viewer else None


_ON_BODY = re.compile(rf"\b(?:his|her|their|[\w-]+'s)\s+(?:[\w-]+\s+){{0,3}}?(?:{BODY_WORDS})\b", re.I)


def _insert_kind(panel: dict, device: str, viewer: str) -> str:
    """'worn' a prop (a radio with a screen too) carried on the viewer's body — a pocket, pouch, vest —, '' a
    screen, 'held' an object up in the viewer's hands (filmed from in front: from behind, a CU on the bouquet in the
    Bride's hand showed her back), 'prop' an object resting on a surface (over the shoulder onto it: CRAB S2P2, the
    checklist on the desk under Chen's hand)."""
    state = panel.get('state') or {}
    item = next((p for p in state.get('props') or [] if p.get('name') == device), None)
    text = str((item or {}).get('position') or '')
    if worn_by(state, device) == viewer or (_ON_BODY.search(text) and not prop_holder(state, device)
                                            and not re.search(r"\b(?:hands?|fists?|grip|fingers|palms?)\b", text, re.I)):
        return 'worn'
    if screen_device(panel):
        return ''
    return 'held' if prop_holder(state, device) == viewer and not _RESTING.search(text) else 'prop'


_FRONT_INSERTS = ('worn', 'held')  # filmed from in front of the person carrying the object


def _prop_anchor(state: dict, prop: str, anchors: dict) -> dict | None:
    """The first [anchor] the prop's state position rests on or at."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    for token in re.findall(r'\[([a-z0-9-]+)\]', str((item or {}).get('position') or '')):
        if found := match_anchor(token, anchors, strict=True):
            return found
    return None


def _screen_point(panel: dict, device: str, viewer: str, poses: dict[str, Pose], anchors: dict) -> tuple:
    """A prop on the viewer's body: on their chest. Else an anchor the device names within reach of the viewer, else
    held in front of their eyes — at the height of the [anchor] its state rests on when that has one."""
    room_m, pose = tuple(anchors['room_m']), poses[viewer]
    hx, hy, hz = _head(pose, room_m)
    rad = math.radians(pose.facing_deg)
    state = panel.get('state') or {}
    if (kind := _insert_kind(panel, device, viewer)) in _FRONT_INSERTS:
        ahead, below = _WORN_M if kind == 'worn' else (0.3, _HELD_SCREEN_M[1])
        return hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead, hz - below
    if not holder_of(state, device, [viewer]) and (item := match_anchor(device, anchors, strict=True)):
        x, y = float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]
        if math.dist((x, y), (hx, hy)) <= _FACING_REACH_M:
            z = float(item.get('z') or 0.0) * resolve_room_height_m(anchors)[0]
            return x, y, z if z > 0 else hz - _HELD_SCREEN_M[1]
    ahead, below = _HELD_SCREEN_M
    rest = _prop_anchor(state, device, anchors)
    top = float((rest or {}).get('height_m') or 0.0)
    if rest and screen_device(panel) and not holder_of(state, device, [viewer]):
        # a monitor standing on a desk in front of them: at the desk's depth, its centre above the desktop (CRAB S2P7)
        x, y = float(rest.get('x', 0.5)) * room_m[0], float(rest.get('y', 0.5)) * room_m[1]
        along = (x - hx) * math.sin(rad) - (y - hy) * math.cos(rad)
        if 0 < along <= _FACING_REACH_M:
            ahead = min(max(along, 0.45), 1.2)
            return (hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead,
                    max(top + 0.3, hz - 0.15) if 0.3 < top < hz else hz - 0.15)
    if screen_device(panel):
        top = 0.0
    # a prop lying on a desk or table: its top (CRAB S2P2: the checklist on the workstation desk)
    return hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead, top if 0.3 < top < hz - 0.1 else hz - below


def _screen_camera(panel: dict, device: str, viewer: str, poses: dict[str, Pose], room_m, room_h: float,
                   aspect: tuple[int, int], anchors: dict) -> Camera:
    """Over the viewer's right shoulder onto the screen or prop; a prop on the body from in front of them, a little
    above it, looking down at it."""
    hx, hy, hz = _head(poses[viewer], room_m)
    target = _screen_point(panel, device, viewer, poses, anchors)
    kind = _insert_kind(panel, device, viewer)
    # a screen fills a close-up; a hand-sized object (a radio, a checklist) needs the next tighter frame
    width = scale_frame_m(scale_of(panel), aspect) * 1.4 if not kind else \
        scale_frame_m('ECU', aspect) * (1.4 if scale_of(panel) == 'CU' else 0.8)
    if kind in _FRONT_INSERTS:
        rad = math.radians(poses[viewer].facing_deg)
        ux, uy = math.sin(rad), -math.cos(rad)
        back = max(0.35, width / 2 / math.tan(math.radians(_TIGHT_SHORT_FOV['CU']) / 2))
        pos = (min(room_m[0] - 0.1, max(0.1, target[0] + ux * back)),
               min(room_m[1] - 0.1, max(0.1, target[1] + uy * back)), target[2] + 0.25)
    else:
        n = math.hypot(target[0] - hx, target[1] - hy) or 1.0
        ux, uy = (target[0] - hx) / n, (target[1] - hy) / n
        pos = (min(room_m[0] - 0.1, max(0.1, hx - ux * _SCREEN_BACK_M + uy * _SCREEN_SIDE_M)),
               min(room_m[1] - 0.1, max(0.1, hy - uy * _SCREEN_BACK_M - ux * _SCREEN_SIDE_M)), hz + 0.08)
    pos = _unblock(pos, target, poses, room_m, room_h, viewer)
    fit = math.degrees(2 * math.atan(width / 2 / max(0.2, math.dist(pos, target))))
    return Camera(pos, target, *frame_fovs(max(8.0, fit), aspect, 'short'))


def _focus_depth(panel: dict) -> str:
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    return str(focus.get('focus_depth') or '') if isinstance(focus, dict) else ''


def _deep_partners(panel: dict, poses: dict[str, Pose], subject: str) -> frozenset:
    """In-frame people a close shot keeps as its foreground plane however far from the subject: named in its focus
    targets or as the shoulder camera_position looks over ('over Stenton's shoulder through the taxi window'), or
    everyone in frame when the focus is deep ("the Groom frozen small at the threshold")."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    focus = focus if isinstance(focus, dict) else {}
    named = ' '.join(str(focus.get(k) or '') for k in ('primary_target', 'secondary_target')).lower()
    camera = (panel.get('camera_position') or '').lower()
    return frozenset(n for a in panel.get('state', {}).get('actors', []) if a.get('in_frame')
                     and (n := a.get('name')) in poses and n != subject
                     and (focus.get('focus_depth') == 'Deep' or names_person(n, named) or _shoulder_of(n, camera)))


def _shoulder_of(name: str, camera: str) -> bool:
    """camera_position looks over this person's shoulder."""
    return bool(re.search(rf"\b(?:over|past|behind)\s+(?:the\s+)?{_name_ref(name)}['’]?s?\s+(?:\w+\s+)?shoulder", camera))


def _line_side(a: str, b: str, poses: dict[str, Pose], room_m) -> tuple[float, float]:
    """Unit normal of the line of action between two people, toward the entrance camera's side (anchor point
    (0.5, 0): the master side, the same room point for every shot). The pair is ordered by name, so a shot and
    its reverse stand on one side of the line and neither crosses it."""
    (ax, ay), (bx, by) = (poses[name].metres(room_m) for name in sorted((a, b)))
    lx, ly = bx - ax, by - ay
    n = math.hypot(lx, ly) or 1.0
    nx, ny = -ly / n, lx / n  # left of a→b
    side = nx * (room_m[0] / 2 - ax) + ny * (0 - ay)
    return (nx, ny) if side >= 0 else (-nx, -ny)


_AXIS_GAP = 0.05  # two heads closer than this share of the frame width have no left-right order to keep


def _axis_flipped(camera: Camera, a: str, b: str, poses: dict[str, Pose], room_m) -> bool:
    """The camera shows the pair in the order a camera on the other side of their line would: it crossed the
    180° line every shot of the scene keeps to the entrance camera's side (_line_side), as over-the-shoulders do.
    CRAB S2P4/P5 cut from the left-wall to the right-wall camera and swapped Chen and Guo across the frame."""
    heads = {n: _head(poses[n], room_m, 0.3) for n in (a, b)}
    seen = {n: project(camera, h) for n, h in heads.items()}
    if any(z <= 0 for _, _, z in seen.values()) or abs(seen[a][0] - seen[b][0]) < _AXIS_GAP:
        return False
    nx, ny = _line_side(a, b, poses, room_m)
    mid = tuple(sum(c) / 2 for c in zip(heads[a], heads[b]))
    span = max(2.0, math.dist(heads[a][:2], heads[b][:2]) * 2)
    master = Camera((mid[0] + nx * span, mid[1] + ny * span, mid[2]), mid, 60.0, 40.0)
    ref = {n: project(master, h)[0] for n, h in heads.items()}
    return (seen[a][0] < seen[b][0]) != (ref[a] < ref[b])


_LINE_REACH_M = 4.0  # a single of someone looking at a partner this close keeps their 180° line
_LINE_SLACK_M = 0.1  # a camera this near the line stands on it: either side keeps the frame sides
_AXIS_SLACK_DEG = 20  # a single this near the eyeline (a reverse over the partner's head) has no side


def _off_side(camera: Camera, a: str, b: str, poses: dict[str, Pose], room_m) -> bool:
    """The camera stands across the a–b line from the master side (_line_side): a single that crossed the 180° line,
    which _axis_flipped cannot see when one of the pair is behind the lens. A camera within _AXIS_SLACK_DEG of a's
    eyeline to b sees a look almost into the lens, with no frame side to keep: the reverse over b's head (Learning
    S3P6: the left-wall CU of Father 13° off his line to Martin was turned to a profile from the entrance)."""
    nx, ny = _line_side(a, b, poses, room_m)
    (ax, ay), (bx, by) = poses[a].metres(room_m), poses[b].metres(room_m)
    cx, cy = camera.position[0] - ax, camera.position[1] - ay
    off_axis = abs(math.degrees(math.atan2(cx * (by - ay) - cy * (bx - ax), cx * (bx - ax) + cy * (by - ay))))
    return cx * nx + cy * ny < -_LINE_SLACK_M and off_axis > _AXIS_SLACK_DEG


def _faces(camera: Camera, poses: dict[str, Pose], names, room_m) -> int:
    """How many of them turn their face toward the lens (within 90°)."""
    count = 0
    for n in names:
        x, y = poses[n].metres(room_m)
        rad = math.radians(poses[n].facing_deg)
        count += (camera.position[0] - x) * math.sin(rad) - (camera.position[1] - y) * math.cos(rad) > 0
    return count


_OVER_SOLID_M = 0.2
_OVER_SOLID_PITCH = math.tan(math.radians(40))
_OVER_SOLID_TOP_M = 2.5  # a lens held over a solid reaches this high; a taller one (a lamppost) the cut takes


def _solid_span(p0, p1, box) -> tuple[float, float] | None:
    _, ox, oy, hx, hy, _ = box
    t0, t1 = 0.0, 1.0
    for a, d, lo, hi in ((p0[0], p1[0] - p0[0], ox - hx, ox + hx), (p0[1], p1[1] - p0[1], oy - hy, oy + hy)):
        if abs(d) < 1e-9:
            if not lo <= a <= hi:
                return None
            continue
        ta, tb = sorted(((lo - a) / d, (hi - a) / d))
        t0, t1 = max(t0, ta), min(t1, tb)
    return (t0, t1) if t0 < t1 else None


def _over_look(head, u, z: float, target, vfov: float, blocks: list) -> tuple[float, float, float]:
    """(x, y offset of a point-of-view lens from the subject's head, its height). A low solid crossing the look
    between the subject and what lies past them (Sniper S1P1: at a prone man's eye 0.75 m behind a 1 m parapet, the
    frame was all brick) raises the lens _OVER_SOLID_M over it, as _over_solids lifts a camera over one hiding the
    head; a solid between the lens and the head is _over_solids' own. A lens above the head backs off until the head
    is in the frame's lower part, straight back or, when a solid stands there, along its face (S1P4: backed off over
    the parapet he lay against, the lens hung 3 m out over the street)."""
    for box in blocks:
        if (span := _solid_span(head, target, box)) and min(z + (target[2] - z) * t for t in span) < box[5]:
            z = box[5] + _OVER_SOLID_M
    away = (-u[0], -u[1])
    back = max(_POV_BACK_M, (z - head[2]) / math.tan(math.radians(vfov) * 0.4)) if z > head[2] else _POV_BACK_M
    if back > _POV_BACK_M:
        for v in (away, (away[0], 0.0), (0.0, away[1])):
            if (n := math.hypot(*v)) > 0.5 and not any(
                    (span := _solid_span(head, (head[0] + v[0] / n * back, head[1] + v[1] / n * back), box))
                    and span[0] > 0 for box in blocks):
                return v[0] / n * back, v[1] / n * back, z
    return away[0] * _POV_BACK_M, away[1] * _POV_BACK_M, z


def _keep_head(pos, head, target, vfov: float) -> tuple:
    """The look's target lowered until the head, under a lens risen above it, sits in the frame's lower part rather
    than under its bottom edge (S1P4: a high angle over a prone man aimed past him at the deck, his head out of frame)."""
    run = math.dist(pos[:2], target[:2]) or 1.0
    below = math.atan2(pos[2] - head[2], max(math.dist(pos[:2], head[:2]), 0.05))
    pitch = math.atan2(pos[2] - target[2], run)
    if (need := below - 0.4 * math.radians(vfov)) > pitch:
        return (target[0], target[1], pos[2] - run * math.tan(min(need, math.radians(80))))
    return target


_HEAD_MARGIN = 0.06  # of the frame height kept over a framed crown


def _hold_heads(camera: Camera, low, crowns: list, aspect: tuple[int, int]) -> Camera:
    """The camera tilted up, then widened, until every crown across the frame sits under its top edge with the
    lowest head `low` still in: an MS aimed between a lying patient and the anaesthetist standing at the gurney cut
    his head, half a frame over the top (Learning S7P2/P4)."""
    pos, (tx, ty, _) = camera.position, camera.target
    run = math.dist(pos[:2], camera.target[:2]) or 1.0

    def rise(p) -> float:
        return math.atan2(p[2] - pos[2], max(math.dist(pos[:2], p[:2]), 0.05))

    across = [c for c in crowns if (pr := project(camera, c))[2] > 0 and 0 <= pr[0] <= 1]
    half, pitch = math.radians(camera.vfov) / 2, rise(camera.target)
    if not across or (top := max(map(rise, across))) <= pitch + half * (1 - 2 * _HEAD_MARGIN):
        return camera
    bottom = rise(low)
    half = max(half, (top - bottom) / 2 / (1 - 2 * _HEAD_MARGIN))
    pitch = min(top - half * (1 - 2 * _HEAD_MARGIN), bottom + half * (1 - 2 * _HEAD_MARGIN))
    vfov = math.degrees(2 * half)
    hfov = math.degrees(2 * math.atan(math.tan(half) * aspect[0] / aspect[1]))
    return Camera(pos, (tx, ty, pos[2] + math.tan(pitch) * run), hfov, vfov)


def _wall_cut(camera: Camera, room_m) -> float:
    """The section cut of a camera outside the room: where its axis enters the room, plus _CUT_PAST_WALL_M; 0 inside.
    Measured along the final axis: a wide shot backed out square through a wall, then re-aimed at the people
    (_fit_wide), meets that wall farther off, and a cut at its distance behind the wall left the wardrobe against it
    filling the frame (Learning S1P1)."""
    (x, y, _), (tx, ty, _) = camera.position, camera.target
    w, d = room_m
    if 0 <= x <= w and 0 <= y <= d:
        return 0.0
    n = math.hypot(tx - x, ty - y) or 1.0
    enter = 0.0
    for p, u, hi in ((x, (tx - x) / n, w), (y, (ty - y) / n, d)):
        if not 0 <= p <= hi:
            if abs(u) < 1e-9 or (hi - p if p > hi else -p) / u < 0:
                return max(-x, x - w, -y, y - d) + _CUT_PAST_WALL_M  # aimed along or away from the room
            enter = max(enter, (hi - p if p > hi else -p) / u)
    return enter + _CUT_PAST_WALL_M


def _struck(camera: Camera, box, cut: float) -> bool:
    """The section cut hides this solid whole: its centre lies before the cut along the lens axis (room_sketch._cut)."""
    (x, y, _), (tx, ty, _) = camera.position, camera.target
    n = math.hypot(tx - x, ty - y) or 1.0
    return cut > 0 and ((box[1] - x) * (tx - x) + (box[2] - y) * (ty - y)) / n < cut


def _over_solids(shot: tuple, head, blocks: list, struck: frozenset = frozenset()) -> tuple:
    """Over a low solid hiding the head (Sniper S2P4's parapet): the camera rises over it, or the sketch cuts it
    (too steep a rise, or one over _OVER_SOLID_TOP_M). The walls of a booth the head is in are struck (`struck`): over
    them the lens saw the roof. A
    solid the section cut already strikes stays under an eye-level lens (Learning S1P1: lifted to 2.15 m over the
    wardrobe a camera behind the wall stood in)."""
    camera, note, cut, ots = shot
    pos, dist = camera.position, math.dist(camera.position, head)
    for box in blocks:
        span = _solid_span(pos, head, box)
        if not span or span[0] <= 0.0 or span[1] >= 1.0 or box[0] in struck or _struck(camera, box, cut):
            continue
        height = box[5]
        if min(pos[2] + (head[2] - pos[2]) * t for t in span) >= height:
            continue
        z = height + _OVER_SOLID_M
        if z <= _OVER_SOLID_TOP_M and z - head[2] <= math.dist(pos[:2], head[:2]) * _OVER_SOLID_PITCH:
            pos = (pos[0], pos[1], z)
            camera = Camera(pos, camera.target, camera.hfov, camera.vfov)
        else:
            cut = max(cut, span[1] * dist + _CUT_PAST_WALL_M)
    return camera, note, cut, ots


def panel_camera(panel: dict, suffix: str, poses: dict[str, Pose], room_m, room_h: float,
                 aspect: tuple[int, int], anchors: dict | None = None) -> tuple[Camera, str | None, float, str | None]:
    shot = _panel_camera(panel, suffix, poses, room_m, room_h, aspect, anchors)
    subject = _subject(panel, poses)
    if not anchors or subject not in poses or is_aerial(panel):
        return shot
    if scale_of(panel) not in ('ECU', 'CU', 'MCU') and not shot[3]:
        framed = [poses[a['name']] for a in panel.get('state', {}).get('actors', [])
                  if a.get('in_frame') and a.get('name') in poses]
        low = min((_head(p, room_m, 0.3) for p in framed), key=lambda h: h[2], default=shot[0].target)
        crowns = [(*p.metres(room_m), p.head_z + _CROWN_ABOVE_EYE_M) for p in framed]
        shot = (_hold_heads(shot[0], low, crowns, aspect), *shot[1:])
    # a booth's glass front is seen through, its other walls struck: not climbed (Shekley S2P3 rose over its roof)
    head = _head(poses[subject], room_m)
    return _over_solids(shot, head, solids(anchors, room_m, glass=False),
                        frozenset(_hollows(solid_parts(anchors, room_m), head)))


def _panel_camera(panel: dict, suffix: str, poses: dict[str, Pose], room_m, room_h: float,
                  aspect: tuple[int, int], anchors: dict | None = None) -> tuple[Camera, str | None, float, str | None]:
    """(camera, None, wall-cut distance — 0 unless the view camera stands behind a wall, OTS partner). The camera is
    computed from the view, the intent and camera_position; the panel's camera_x/y/z are this function's output
    (annotate), never its input. Height comes from camera_angle (_ANGLE_Z)."""
    w, d = room_m
    cx, cy, fdx, fdy = view_camera(suffix, anchors)
    hfov, back = _panel_rig(suffix, room_m, room_h)
    step = WALL_INSET_M - back if _is_wall_camera(cx, cy) else 0.0
    x, y = cx * w + fdx * step, cy * d + fdy * step
    note, cut = None, back if step else 0.0
    scale, subject = scale_of(panel), _subject(panel, poses)
    tight = _tight(panel, poses, scale, subject, room_m)
    angle = (panel.get('drama_requirements') or {}).get('camera_angle')
    z = _ANGLE_Z[angle] * camera_z_scale_m(room_h) if angle in _ANGLE_Z else CAMERA_HEIGHT_M
    sill = entrance_floor_m(anchors) if suffix == 'View-From-Entrance' else 0.0  # the entrance is a level up
    z += (floor := sill or raked_floor_m(anchors, x, y))  # elsewhere the lens stands on the raked rows under it
    pos, ots = (x, y, z), None
    framed_poses = [poses[a['name']] for a in panel.get('state', {}).get('actors', [])
                    if a.get('in_frame') and a.get('name') in poses]
    if tight:
        aim = _head(poses[subject], room_m, _aim_drop(panel, poses[subject], scale, aspect))
    else:
        heads = [_head(p, room_m, 0.3) for p in framed_poses] or [(x + fdx, y + fdy, z)]
        aim = tuple(sum(c) / len(heads) for c in zip(*heads))
    group_width = None
    if not tight and scale == 'MS' and len(group := [poses[n] for n in _group(panel, poses, subject, room_m)]) >= 2:
        # the group, not the background people farther off
        heads = [_head(p, room_m, 0.3) for p in group]
        aim = tuple(sum(c) / len(heads) for c in zip(*heads))
        spread = [p.metres(room_m)[0] * fdy - p.metres(room_m)[1] * fdx for p in group]  # along the view's right
        group_width = max(spread) - min(spread) + 1.2
    if anchors and (screen := _screen(panel, poses)):
        worn = _insert_kind(panel, *screen) in _FRONT_INSERTS  # filmed from the front: no shoulder in the foreground
        return _screen_camera(panel, *screen, poses, room_m, room_h, aspect, anchors), None, 0.0, \
            None if worn else screen[1]
    if anchors and (pov := _pov(panel, subject, poses, anchors)):
        # behind the subject's head beside the shoulder, looking past them at what they look at
        hx, hy, hz = _head(poses[subject], room_m)
        ux, uy = pov[0][0] - hx, pov[0][1] - hy
        n = math.hypot(ux, uy) or 1.0
        ux, uy = ux / n, uy / n
        if ux * fdx + uy * fdy >= _LANDMARK_COS:  # the view looks that way (facing_view turned it)
            # a high angle rises from the subject's own eye, as a close shot's does (S1P4: 'High-angle' over a prone
            # man stood the lens on the deck at 0.25 m); a low one keeps it under the head
            lift = z - CAMERA_HEIGHT_M
            cz = (hz - 0.1 + lift if lift > 0 else min(z, hz - 0.1)) if angle in _ANGLE_Z else hz + 0.05
            reach = min(n, 8.0)
            target = (hx + ux * reach, hy + uy * reach, max(0.3, hz - 0.2))
            fovs = frame_fovs(_TIGHT_SHORT_FOV['MS'], aspect, 'short')
            bx, by, cz = _over_look((hx, hy, hz), (ux, uy), cz, target, fovs[1], solids(anchors, room_m, glass=False))
            pos = (min(w - 0.1, max(0.1, hx + bx - uy * _POV_SIDE_M)),
                   min(d - 0.1, max(0.1, hy + by + ux * _POV_SIDE_M)), cz)
            return Camera(pos, _keep_head(pos, (hx, hy, hz), target, fovs[1]), *fovs), None, 0.0, None
    framed_names = {a.get('name') for a in panel.get('state', {}).get('actors', []) if a.get('in_frame')}
    # 'at cobblestone-roadway, over Fortunato's shoulder': the shoulder is the camera, not the anchor (Amontillado S1P9)
    shoulder = tight and any(re.search(rf"\bover\s+(?:the\s+)?{_name_ref(n)}'s\s+(?:left\s+|right\s+)?shoulders?\b",
                                       (panel.get('camera_position') or '').lower())
                             for n in framed_names - {subject} if n in poses)
    # a close shot's height from the subject's own eye, camera_angle as its offset from eye level on the same ladder
    # (a seated or raised subject gets the same tilt); lying, from above. A named camera at standing height looked
    # 50° down at a girl lying on the sand for an 'Eye-level' CU (Learning S4P4)
    lift = _ANGLE_Z[angle] * camera_z_scale_m(room_h) - CAMERA_HEIGHT_M if angle in _ANGLE_Z else 0.0
    from_above = tight and (part_shot(panel) or poses[subject].posture == 'lying' and not poses[subject].carried_by)
    close_z = aim[2] + (0.6 if from_above else lift) if tight else z
    named = _named_camera(panel, anchors, room_m, aim, (fdx, fdy), close_z, None if tight else floor) \
        if anchors and not shoulder else None
    if named:
        # the story's camera: stand where camera_position says, aim at the subject, lens from the framing and distance
        width = scale_frame_m(scale, aspect) if tight else group_width
        out = 0.0
        if width is None:  # a wide shot named at someone's own spot backs off until they fit, behind a wall if it
            # must, cut as the close shots below (Amontillado S7P1: stopped by the far wall, a torso from 0.6 m)
            named = _stand_off(named, (fdx, fdy), framed_poses, room_m,
                               *frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h'), inside=False)
            out = max(-named[0], named[0] - w, -named[1], named[1] - d, 0.0)
        pos = _clear_view(*named, (fdx, fdy), poses, room_m, subject, inside=not out, anchors=anchors, target=aim)
        if tight:
            pos = _unblock(pos, aim, poses, room_m, room_h, subject, _HEAD_CLEAR_M)
        if width is None:
            camera = _fit_wide(Camera(pos, aim, *frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h')),
                               framed_poses, room_m, aspect)
            return camera, None, _wall_cut(camera, room_m), None
        fov = math.degrees(2 * math.atan(width / 2 / max(0.3, math.dist(pos, aim))))
        camera = Camera(pos, aim, *frame_fovs(fov, aspect, 'short'))
        # no wider than the scale's own lens, as the dolly below: nearer, a close-up distorts the face (Lincor S1P6:
        # 0.35 m from Yason, 113°)
        if fov <= _TIGHT_SHORT_FOV[scale if tight else 'MS'] and equivalent_focal_mm(camera) <= _MAX_NAMED_LENS_MM:
            return camera, None, 0.0, None
    deep = _deep_partners(panel, poses, subject) if tight else frozenset()
    in_frame = {n: p for n, p in poses.items() if n in framed_names}
    if tight and scale != 'ECU' and (ots := _ots_partner(subject, in_frame, room_m, (fdx, fdy), deep)):
        # dialogue coverage: behind the partner's shoulder, looking at the subject (a deep-focus partner far off:
        # their shoulder is the foreground plane)
        px, py, pz = _head(poses[ots], room_m)
        sx, sy, _ = aim
        n = math.hypot(sx - px, sy - py)
        ux, uy = (sx - px) / n, (sy - py) / n
        ox, oy = _line_side(subject, ots, poses, room_m)
        rad = math.radians(poses[ots].facing_deg)
        # a partner facing the lens: their face, not a shoulder, so nearer the centre
        side = 0.15 if math.cos(rad) * uy - math.sin(rad) * ux > 0.5 else 0.25
        # no lower than a taller partner's shoulder: below it the lens looks through their torso
        pos = (min(w - 0.1, max(0.1, px - ux * 0.55 + ox * side)), min(d - 0.1, max(0.1, py - uy * 0.55 + oy * side)),
               min(pz, max(aim[2] + 0.1, pz - _OTS_SHOULDER_DROP_M)))
        pos = _unblock(pos, aim, poses, room_m, room_h, subject)
        if anchors:  # a seated partner's chair back at the lens (the sketch struck it)
            pos = _free_lens(pos, aim, poses, room_m, anchors,
                             lambda px, py: (min(w - 0.1, max(0.1, px)), min(d - 0.1, max(0.1, py))))
        short = _TIGHT_SHORT_FOV[scale]
        fit = math.degrees(2 * math.atan(scale_frame_m(scale, aspect) * 1.4 / 2 / math.dist(pos, aim)))
        if ots in deep and n > _OTS_GAZE_REACH_M and _focus_depth(panel) == 'Deep':
            fit = short * 1.4  # deep focus: the lens of the scale, the far subject small behind the shoulder
        # otherwise a long lens keeps the scale: a CU over a shoulder 4 m off is still a close-up (S2P5 rendered the
        # Groom full height with the scale's 35 mm and failed QA as 'wrong shot scale')
        hfov, vfov = frame_fovs(max(_MIN_SHORT_FOV, min(short * 1.4, fit)), aspect, 'short')  # room for the shoulder
        camera = Camera(pos, aim, hfov, vfov)
        if _seen(camera, poses, [ots], room_m) or _edge_of_frame(camera, poses[ots], room_m):
            return camera, None, 0.0, ots
        logger.info(f'    {ots}: the over-the-shoulder camera on {subject} loses their shoulder; framing {subject} alone')
    if group_width:
        # a group MS frames the people, not the whole room: dolly in until they fill the frame width
        short = _TIGHT_SHORT_FOV['MS']
        tan = math.tan(math.radians(frame_fovs(short, aspect, 'short')[0]) / 2)
        # wide enough for the group across, and _GROUP_NEAR_M clear of the front one: a group along the view axis
        # stood the lens 0.4 m from Gang-Boy (Learning S2P6)
        front = max((aim[0] - h[0]) * fdx + (aim[1] - h[1]) * fdy for h in heads)
        back = max(group_width / 2 / tan, front + _GROUP_NEAR_M)
        # outdoors, past the place's edge it keeps its distance on the open ground there: clamped inside, the Park
        # group stood 1.2 m off with the MS lens and lost Gang-Boy and the Gang off both edges (Learning S2P4).
        # A room's wall holds it inside: a neighbour the frame cuts is described as cut
        bx, by = aim[0] - fdx * back, aim[1] - fdy * back
        out = max(-bx, bx - w, -by, by - d, 0.0) if suffix in _OUTDOOR_VIEW_SUFFIXES else 0.0
        start = (bx, by) if out else (min(w - 0.1, max(0.1, bx)), min(d - 0.1, max(0.1, by)))
        # at the group's eyes, camera_angle as the close shots' offset: a standing eye over a seated family looked
        # down 22° at an 'Eye-level' MS (Learning S1P2)
        cz = min(room_h - 0.2, max(0.15, sum(h[2] for h in heads) / len(heads) + 0.3 + lift))
        pos = _clear_view(*start, cz, (fdx, fdy), poses, room_m, None, inside=not out, anchors=anchors, target=aim)
        camera = Camera(pos, aim, *frame_fovs(short, aspect, 'short'))
        # outdoors, a solid that pushed it nearer widens the lens to hold them
        return (_fit_wide(camera, group, room_m, aspect) if out else camera), note, 0.0, None
    if tight:
        # dolly in along the view axis: the view decides the side, the scale decides the distance
        pose = poses[subject]
        sx, sy = pose.metres(room_m)
        target = (sx, sy, pose.head_z - _aim_drop(panel, pose, scale, aspect))
        short = _TIGHT_SHORT_FOV[scale]
        back = scale_frame_m(scale, aspect) / 2 / math.tan(math.radians(short) / 2)
        # a face to the sky from 45° above, over a nightstand at the bed's head (Shekley S3P4)
        cz = min(room_h - 0.2, max(close_z, target[2] + back)) if _face_up(pose) else close_z
        bx, by = sx - fdx * back, sy - fdy * back
        # a subject at a wall or in a doorway: the camera keeps its distance behind the wall, which a section cut
        # removes, as in the wall views; clamped inside it stood 0.1 m from the face (S2P5)
        out = max(-bx, bx - w, -by, by - d, 0.0)  # how far behind the wall's inner face
        start = (bx, by) if out else (min(w - 0.1, max(0.1, bx)), min(d - 0.1, max(0.1, by)))
        pos = _clear_view(*start, cz, (fdx, fdy), poses, room_m, subject, inside=not out, anchors=anchors,
                          target=target)
        pos = _unblock(pos, target, poses, room_m, room_h, subject, _HEAD_CLEAR_M)
        # clip just past the wall, never into the subject; _unblock may have moved the camera back inside
        cut = _wall_cut(Camera(pos, target, 0.0, 0.0), room_m)
        # the lens fits the scale at the distance the camera ended at: stepped back past someone in front, the
        # scale's own lens framed an ECU as a CU (WWIMF S1P7, failed QA as 'CU instead of ECU')
        fit = math.degrees(2 * math.atan(scale_frame_m(scale, aspect) / 2 / max(0.2, math.dist(pos, target))))
        hfov, vfov = frame_fovs(max(_MIN_SHORT_FOV, min(short, fit)), aspect, 'short')
    else:
        inside = 0 <= x <= w and 0 <= y <= d
        hfov, vfov = frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h')
        pos = _stand_off((x, y, z), (fdx, fdy), framed_poses, room_m, hfov, vfov, inside)
        pos = _clear_view(*pos, (fdx, fdy), poses, room_m, None, inside=inside, anchors=anchors)
        target = aim if sill else (pos[0] + fdx * 10, pos[1] + fdy * 10, z)  # from a level up: down at the people
        return _fit_wide(Camera(pos, target, hfov, vfov), framed_poses, room_m, aspect), note, cut, None
    return Camera(pos, target, hfov, vfov), note, cut, None


_DOOR_SHUT = re.compile(r'\b(?:closed|shut|sealed|slammed|locked|latched|bolted|barred)\b', re.I)
_DOOR_OPEN = re.compile(r'\b(?:open|opened|ajar|wide|flung|swung (?:open|in|out|back))\b', re.I)


def door_states(panel: dict, anchors: dict) -> dict[str, str]:
    """{door id: 'closed' | 'open'} where a prop's position puts a door other than its `leaf_state`. The prop names
    the door by [id] in its position or by its own name ('Double-Doors' → inner-double-doors)."""
    doors = [o for o in anchors.get('objects') or [] if (o.get('opens') or '') != 'none'
             and classify_object(o) in ('door', 'gate')]
    states = {}
    for prop in (panel.get('state') or {}).get('props') or []:
        text = prop.get('position') or ''
        name = re.sub(r'[^a-z0-9]+', '-', (prop.get('name') or '').lower()).strip('-')
        shut, opened = bool(_DOOR_SHUT.search(text)), bool(_DOOR_OPEN.search(text))
        if shut == opened:
            continue
        for door in doors:
            shown = 'closed' if (door.get('leaf_state') or 'closed') == 'closed' else 'open'
            named = name and f"-{door['id']}".endswith(f'-{name}') or f"[{door['id']}]" in text
            if named and shown != (state := 'closed' if shut else 'open'):
                states[door['id']] = state
    return states


def with_doors(anchors: dict, states: dict[str, str]) -> dict:
    """The anchors with these doors' leaves in the panel's state."""
    if not states:
        return anchors
    return {**anchors, 'objects': [{**o, 'leaf_state': states[o['id']]} if o.get('id') in states else o
                                   for o in anchors.get('objects') or []]}


# parked, abandoned, wrecked: a car or bike left at a place (lost_found carries it on)
_RESTING = re.compile(r'\b(?:lies|lying|rests?|resting|scattered|spread|fallen|dropped|heaped|pooled|flat on|parked|'
                      r'abandoned|wrecked|overturned|crashed|on(?:to)? \[)',
                      re.I)
# its own line has it in motion: idling while it rolls past an anchor is not parked at it (Shekley S2P2: the taxi the
# hero rode stood at the cafe facade in lost and found)
_MOVING = re.compile(r'\b(?:rolls|rolling|drives|driving|cruises|cruising|crawls|crawling|speeds|speeding|moving|'
                     r'passes|passing|in motion)\b', re.I)


def resting_props(state: dict, anchors: dict) -> tuple:
    """Props lying at an anchor (its zone first): renders drop what the panel text forgets, so the block names them.
    The resting verb may be in the position or the parallel_action ('parked stationary on the gravel'); a position or
    prop_change that moves it says it is not resting."""
    out, zones = [], {z.get('id') for z in anchors.get('zones', [])}
    for prop in state.get('props') or []:
        name, text = prop.get('name'), prop.get('position') or ''
        verbs = f"{text} {prop.get('parallel_action') or ''}"
        # the verb, not an anchor id: '[fallen-green-dress-zone]' is no 'fallen'
        if not name or not _RESTING.search(re.sub(r'\[[a-z0-9-]+\]', '[', verbs)) \
                or _MOVING.search(f"{text} {prop.get('prop_change') or ''}") or prop_holder(state, name) \
                or prop_holder(state, name, 'prop_change'):
            continue
        ids = re.findall(r'\[([a-z0-9-]+)\]', text)
        if item := next((match_anchor(i, anchors, strict=True) for i in sorted(ids, key=lambda i: i not in zones)), None):
            out.append((name, item['id']))
    return tuple(out)


def _floor_point(b: 'RoomBlocking', anchor: str) -> tuple[float, float, float]:
    w, d = b.room_m
    item = next(o for o in [*b.anchors.get('objects', []), *b.anchors.get('zones', [])] if o.get('id') == anchor)
    return float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d, 0.0


def _far(b: 'RoomBlocking', anchor: str, point: tuple | None = None) -> bool:
    """A close shot cannot show what rests past _DEPTH_BANDS' far edge from its lens (Amontillado S4P7/P8: the bottle
    15 m back in a CU's bokeh, referenced, was drawn at Montresor's face)."""
    return b.scale in ('CU', 'ECU', 'MCU') and math.dist(b.camera.position,
                                                         point or _floor_point(b, anchor)) > _DEPTH_BANDS[1]


CARRIED = 'lost_and_found'  # marks a state prop or actor lost_found.dress put into the panel
PINNED = 'pinned'  # an actor's fixed spot from lost_found.dress: {x, y, facing_deg, face_down}
SPOT = 'spot'  # a carried prop's sketch spot from lost_found.dress, {x, y, yaw}: one for all its panels
_CLEAR_M = {'lying': 1.1}  # a person's clearance from a carried thing's box; a lying body is long
_CLEAR_UPRIGHT_M = 0.5
_SPOT_STEP_M, _SPOT_REACH_M, _SPOT_BEARINGS = 0.5, 15.0, 16


def carried_label(name: str, lookup) -> str:
    """A carried thing's sketch label: the sketch sizes it by kind (a Vehicle ref: a car's box)."""
    return name.replace('-', ' ') + (' vehicle' if (lookup(name) or {}).get('type') == 'Vehicle' else '')


def _carried(panel: dict, anchors: dict, lookup) -> tuple:
    """((prop, zone, label, spot | None), ...): the lost-and-found props lying on a zone. One on furniture would sit
    inside its box: the block's line alone places it."""
    zones = {z.get('id') for z in anchors.get('zones', [])}
    marked = {p['name']: p.get(SPOT) for p in (panel.get('state') or {}).get('props') or [] if p.get(CARRIED)}
    return tuple((n, a, carried_label(n, lookup), marked[n])
                 for n, a in resting_props(panel.get('state') or {}, anchors) if n in marked and a in zones)


def carried_box(label: str) -> tuple[float, float] | None:
    """(width, depth) in metres the sketch gives a thing of this label; None when it draws none (a bottle)."""
    probe = {'id': 'probe', 'label': label, 'x': 0.5, 'y': 0.5, 'z': 0.0, 'width_x': 0, 'depth_y': 0}
    objects = build_sketch_spec({'room_m': [100, 100], 'objects': [probe], 'zones': []}, [], {})['objects']
    return tuple(objects[0]['size_m'][:2]) if objects else None


def clear_spot(anchors: dict, zone: str, label: str, crowds: list[dict[str, Pose]]) -> dict | None:
    """{x, y, yaw} nearest the zone where the thing's box, unturned or turned 90°, clears everyone the crowds place
    (each of the panels it lies in: one spot, or it would jump between shots) and fits the place. Sniper S4P4: the
    armoured car carried to the barber corner was drawn over the body and the man kneeling at it. None: no box, or no
    room for one."""
    if not (box := carried_box(label)) or not (item := next((z for z in anchors.get('zones', []) if z.get('id') == zone),
                                                             None)):
        return None
    w, d = anchors['room_m']
    zx, zy = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    people = [(p.x * w, p.y * d, _CLEAR_M.get(p.posture, _CLEAR_UPRIGHT_M)) for poses in crowds for p in poses.values()]
    for step in range(int(_SPOT_REACH_M / _SPOT_STEP_M) + 1):
        r = step * _SPOT_STEP_M
        for k in range(_SPOT_BEARINGS if r else 1):
            cx, cy = zx + r * math.cos(2 * math.pi * k / _SPOT_BEARINGS), zy + r * math.sin(2 * math.pi * k / _SPOT_BEARINGS)
            for yaw, (hw, hd) in ((0, (box[0] / 2, box[1] / 2)), (90, (box[1] / 2, box[0] / 2))):
                if (hw <= cx <= w - hw and hd <= cy <= d - hd and all(
                        math.hypot(max(abs(px - cx) - hw, 0), max(abs(py - cy) - hd, 0)) > reach for px, py, reach in people)):
                    return {'x': round(cx / w, 4), 'y': round(cy / d, 4), 'yaw': yaw}
    return None


def prop_seen(b: 'RoomBlocking', anchor: str, spot: dict | None = None) -> float | None:
    """The frame u of a prop lying at this anchor (or its carried spot), or None when the shot cannot show it."""
    point = (spot['x'] * b.room_m[0], spot['y'] * b.room_m[1], 0.0) if spot else _floor_point(b, anchor)
    u, v, z = project(b.camera, point)
    return u if z > 0 and 0 <= u <= 1 and 0 <= v <= 1 and not _far(b, anchor, point) else None


def landmark_clause(b: 'RoomBlocking', x_m: float, y_m: float, anchor: str | None = None) -> str:
    """Outdoors, the visible landmark a spot is told by (a zone is open ground): ', 3 m from [barber-pole]'."""
    if b.suffix not in _OUTDOOR_VIEW_SUFFIXES or not (near := nearest_landmark(b.anchors, x_m, y_m, b.room_m)):
        return ''
    mark, gap = near
    return '' if mark == anchor or gap > LANDMARK_GAP_M else f', by [{mark}]' if gap < 1 else f', {gap:.0f} m from [{mark}]'


def _anchor_m(b: 'RoomBlocking', anchor: str) -> tuple[float, float] | None:
    a = next((a for k in ('objects', 'zones') for a in b.anchors.get(k, []) if a.get('id') == anchor), None)
    return (float(a.get('x', 0.5)) * b.room_m[0], float(a.get('y', 0.5)) * b.room_m[1]) if a else None


def prop_lines(b: 'RoomBlocking') -> list[str]:
    lines, acts, spots = [], dict(b.prop_actions), {n: s for n, _, _, s in b.carried if s}
    for name, anchor in b.props:
        if name in b.low_props:  # dropped from the refs too: one instruction, not both
            continue
        if (u := prop_seen(b, anchor, spots.get(name))) is not None:
            doing = f'; meanwhile: {act}' if (act := acts.pop(name, None)) else ''
            at = f"by [{anchor}], clear of everyone there" if name in spots else f"at [{anchor}]"
            spot = (spots[name]['x'] * b.room_m[0], spots[name]['y'] * b.room_m[1]) if name in spots else _anchor_m(b, anchor)
            at += landmark_clause(b, *spot, anchor) if spot else ''
            lines.append(f"- {name}: lies {at}, {'frame-left' if u < 0.5 else 'frame-right'}, in frame: "
                         f"draw it{doing}.")
    return lines + [f"- {name}: rests below this {b.scale}'s bottom edge: do not draw it, and do not raise it into the "
                    "frame." for name in b.low_props] + [f'- {name}, in frame, meanwhile: {act}.' for name, act in acts.items()] \
        + car_lines(b)


def riders_car(b: 'RoomBlocking') -> tuple[str, str, str] | None:
    """(name, 'inside', the window the lens looks out of) when the camera stands in the riders' car (riders: a
    carried entry with no zone), (name, 'seen', line) when the shot shows it, else None."""
    for name, zone, label, spot in b.carried:
        if zone or not spot:
            continue
        x, y = spot['x'] * b.room_m[0], spot['y'] * b.room_m[1]
        ahead = math.radians(spot['yaw'])  # facing convention: 0 toward y=0, 180 toward y=d
        hx, hy = math.sin(ahead), -math.cos(ahead)
        (cx, cy, _), (tx, ty, _) = b.camera.position, b.camera.target
        width, length = carried_box(label) or (1.8, 4.5)
        if abs((cx - x) * hy - (cy - y) * hx) < width / 2 and abs((cx - x) * hx + (cy - y) * hy) < length / 2:
            along, across = (tx - cx) * hx + (ty - cy) * hy, (tx - cx) * hy - (ty - cy) * hx  # forward, car's right
            return name, 'inside', ('windshield' if along > 0 else 'rear window') if abs(along) > abs(across) \
                else f"{'right' if across > 0 else 'left'}-side window"
        if (u := prop_seen(b, '', spot)) is not None:
            nose = project(b.camera, (x + 2 * hx, y + 2 * hy, 0.0))[0]
            return name, 'seen', (f"the car in the roadway{landmark_clause(b, x, y)}, "
                                  f"{'frame-left' if u < 0.5 else 'frame-right'}, its front toward "
                                  f"{'frame-left' if nose < u else 'frame-right'}")
    return None


def car_lines(b: 'RoomBlocking') -> list[str]:
    """Where the riders' car stands in frame and which way its front points, or the window a lens inside it looks
    out of."""
    if not (car := riders_car(b)):
        return []
    name, how, where = car
    if how == 'inside':
        return [f'- Camera inside {name.removesuffix("-Exterior")}, looking out through its {where}: its frame and the '
                'car body edge the foreground, out of focus; the street beyond is in focus.']
    return [f'- {name}: {where}; draw it, its riders seen through its glass.']


_EXTERIOR_DOOR = re.compile(
    r'\b(?:exterior|street|outdoors?|outside|garden|yard|courtyard|balcony|terrace|patio|porch|lawn|deck)\b', re.I
)


def _open_door_void_clause(door_id: str, anchors: dict | None, outdoor: bool) -> str:
    """Guard an open interior-building boundary door against leaking exterior sky or opposite-wall windows."""
    if outdoor or not anchors or not anchors.get('room_m'):
        return ''
    w, d = float(anchors['room_m'][0]), float(anchors['room_m'][1])
    obj = next((o for o in anchors.get('objects') or [] if o.get('id') == door_id), None)
    if not obj:
        return ''
    x, y = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    if min(x, w - x, y, d - y) > WALL_TOL_M:
        return ''  # interior partition doorway shows the rest of the same room
    blob = ' '.join(str(obj.get(k) or '') for k in ('id', 'label', 'notes', 'description'))
    if _EXTERIOR_DOOR.search(blob):
        return ''
    return (': solid opaque door leaf matching its closed material (never glass unless stated); through the open '
            'doorway show ONLY a dim enclosed interior hallway/vestibule wall — NEVER exterior sky, city buildings, '
            "or the opposite wall's windows")


def door_lines(states: dict[str, str], anchors: dict | None = None, outdoor: bool = False,
               visible_ids: set[str] | None = None) -> list[str]:
    lines = [
        f"Door [{door}] is {state} in this shot; the location reference shows it "
        f"{'open' if state == 'closed' else 'closed'} — draw it {state}"
        + (': every leaf shut flush in its frame, no light or view through the doorway'
           if state == 'closed' else _open_door_void_clause(door, anchors, outdoor)) + '.'
        for door, state in states.items()
    ]
    if anchors and not outdoor and visible_ids:
        for o in anchors.get('objects') or []:
            oid = o.get('id') or ''
            if (oid in visible_ids and oid not in states and classify_object(o) == 'door'
                    and ((o.get('opens') or '') == 'none' or (o.get('leaf_state') or 'closed') != 'closed')):
                if guard := _open_door_void_clause(oid, anchors, outdoor):
                    lines.append(f"Open doorway [{oid}]{guard}.")
    return lines


def view_sun_line(anchors: dict | None, suffix: str | None, light: str, medium: str = 'air') -> str:
    """sun_line for an outdoor view's own camera."""
    if suffix not in _OUTDOOR_VIEW_SUFFIXES:
        return ''
    _, _, fdx, fdy = view_camera(suffix, anchors)
    return sun_line((fdx, fdy), light, (anchors or {}).get('sun'), medium)


def _light(panel: dict, scene: dict | None) -> str:
    return f"{(scene or {}).get('lighting_master') or ''} {panel.get('lights_and_camera') or ''}"


LANE_M = 1.8  # a car's centre off the street's middle, in the lane on its anchor's side


def street_place(scene: dict | None, lookup) -> str | None:
    """The outdoor place an area scene's vehicle stands or drives in (a crosscut's places are apart); a single scene's
    own street, for a car its text seats someone in (scene_vehicle)."""
    if environment_kind(scene) not in ('area', 'single'):
        return None
    return next((p for p in scene_places(scene) if (lookup(f'{p}-View-Primary') or {}).get('type') == 'Outdoor'
                 and location_anchors(f'{p}-View-Primary', lookup)), None)


def car_spot(panel: dict, anchors: dict, side: str) -> tuple[float, float, float] | None:
    """(x, y in metres, heading along y: ±1) of the car in the street: abreast of the anchor its riders' placement
    names, in the lane on that anchor's side, driving with the traffic its drive side keeps to (a left-hand drive
    car keeps right). A street runs along y (View-Primary looks down it)."""
    actors = (panel.get('state') or {}).get('actors') or []
    by = lambda riders: next((o for a in actors if riders == (a.get('vehicle_position') in vehicle_geometry.SEATS)
                              and (o := match_anchor((a.get('placement') or {}).get('anchor') or '', anchors,
                                                     strict=True))), None)
    spot = by(True) or by(False)  # else abreast of the people on foot it stops by (Sevens.07 S5P6: the driver placed nowhere)
    if not spot:
        return None
    w, d = anchors['room_m'][:2]
    lane = 1 if float(spot.get('x', 0.5)) >= 0.5 else -1
    return w / 2 + lane * LANE_M, float(spot.get('y', 0.5)) * d, lane if side == 'lhd' else -lane


RIDER_FLOOR_M = 0.2  # a car seat over a chair's: the cabin floor ~0.35 m off the road, its cushion 0.3 m over that


def scene_vehicle(scene: dict | None, lookup, panel: dict | None = None) -> str | None:
    """The scene place that is a vehicle with interior views, else one a panel actor sits in by the text ('seated
    behind the wheel of the cab': Sevens.07 S5P6 sat the driver on the kerb, the cab not among the scene's places)."""
    said = [w.capitalize() for a in ((panel or {}).get('state') or {}).get('actors') or []
            if _stated_posture(f"{a.get('pose') or ''} {a.get('position') or ''}") == 'seated'
            for w in re.findall(r'\b(?:in|of|inside) (?:the|a|his|her|their) ([a-z]+)\b', (a.get('position') or '').lower())]
    return next((p for p in (*scene_places(scene), *said) if lookup(f'{p}{vehicle_geometry.INTERIOR_SUFFIXES[0]}')),
                None)


def _looked_out(actor: dict, others: dict[str, Pose], anchors: dict) -> tuple[float, float] | None:
    """(x, y) metres of whom or what a rider looks at outside: a placed person their gaze or head direction names,
    else an anchor it names."""
    text = f"{actor.get('gaze_target') or ''} {actor.get('head_direction') or ''}".lower()
    if who := next((q for n, q in others.items() if names_person(n, text)), None):
        return who.metres(anchors['room_m'])
    if item := next((o for i in re.findall(r'\[?([a-z0-9]+(?:-[a-z0-9]+)+)\]?', text)
                     if (o := match_anchor(i, anchors, strict=True))), None):
        return float(item.get('x', 0.5)) * anchors['room_m'][0], float(item.get('y', 0.5)) * anchors['room_m'][1]
    return None


_CAR_CLEAR_M, _CAR_STEP_M = 3.0, 0.25  # a wide street lens keeps this far off the riders' car, backing off by steps
_OFF_CAR_EDGE = 0.1  # the subject's head keeps this share of the frame width off its sides
_WIDE_STREET = ('EWS', 'WS', 'MWS')  # the scales whose lens keeps _CAR_CLEAR_M off the car
# a closer street lens stands in the car only to look out of it (over a rider's shoulder, out of the window); one
# aimed into it keeps this far off its body (Sevens S2P8: an MS from the cab's trunk at its riders)
_CAR_SKIN_M = 0.3


def _off_car(shot: tuple, spot: dict, label: str, room_m, poses: dict[str, Pose], subject: str | None,
             margin: float = _CAR_CLEAR_M) -> tuple:
    """A street shot whose lens stands within `margin` of the riders' car (a wide one _CAR_CLEAR_M; a closer one
    _CAR_SKIN_M, unless it looks out of the car) backs off along its axis until clear, inside the place, stepping aside when a
    rider would cover the subject's head: the car is seen in the street, not through (Sevens S1P3: 0.9 m off its flank
    at 'the cab crawls past the terrace', the driver filled the frame; S1P5: straight back put Janet behind the
    driver's head). Else it stays."""
    camera = shot[0]
    w, d = room_m
    x, y = spot['x'] * w, spot['y'] * d
    width, length = carried_box(label) or (1.8, 4.5)
    half_x, half_y = (width, length) if round(spot['yaw']) % 180 == 0 else (length, width)
    tx, ty, _ = camera.target
    if margin == _CAR_SKIN_M and (abs(tx - x) > half_x / 2 or abs(ty - y) > half_y / 2):
        return shot  # a close lens in the car looking out of it: over a rider's shoulder, out of the window
    half_x, half_y = half_x / 2 + margin, half_y / 2 + margin
    cx, cy, cz = camera.position
    fx, fy = camera.target[0] - cx, camera.target[1] - cy
    n = math.hypot(fx, fy) or 1.0
    fx, fy = fx / n, fy / n
    head = _head(poses[subject], room_m) if subject in poses else None

    def clear(px, py) -> bool:
        lens = dataclasses.replace(camera, position=(px, py, cz))
        return 0.1 <= px <= w - 0.1 and 0.1 <= py <= d - 0.1 and (abs(px - x) > half_x or abs(py - y) > half_y) \
            and not (head and (_blocked_by(lens.position, head, poses, room_m, subject)
                               or not _OFF_CAR_EDGE <= project(lens, head)[0] <= 1 - _OFF_CAR_EDGE))

    if abs(cx - x) > half_x or abs(cy - y) > half_y:
        return shot
    for k in range(1, int(2 * max(w, d) / _CAR_STEP_M)):
        back = k * _CAR_STEP_M
        for side in (0.0, *(s * j * _CAR_STEP_M for j in range(1, 9) for s in (1, -1))):
            px, py = cx - fx * back - fy * side, cy - fy * back + fx * side
            if clear(px, py):
                logger.info(f"    street camera backed {back:.2f} m, {side:+.2f} m aside, off the riders' car")
                return (dataclasses.replace(camera, position=(px, py, cz)), *shot[1:])
    return shot


def riders(panel: dict, scene: dict | None, lookup, base: str, anchors: dict,
           others: dict[str, Pose] | None = None) -> tuple[dict[str, Pose], tuple]:
    """In the street of an area scene with a car: ({name: Pose} of each person seated in it, its sketch box as a
    carried entry), the car at car_spot, its seats where the cabin puts them. A rider is seen through the glass; a rear
    one turns to whom or what they look at out there (others: the street's people)."""
    others = others or {}
    if not (car := scene_vehicle(scene, lookup, panel)) or street_place(scene, lookup) != base \
            or not (found := vehicle_geometry.cabin(car, lookup)):
        return {}, ()
    body_key, side = found
    if not (spot := car_spot(panel, anchors, side)):
        return {}, ()
    body = vehicle_geometry.BODIES[body_key]
    x, y, h = spot
    w, d = anchors['room_m'][:2]
    middle = (body.dash_y + body.hood_len + body.rear_wall_y - body.trunk_len) / 2  # of the box, bumper to bumper
    facing = 180.0 if h > 0 else 0.0
    seated = {}
    for a in (panel.get('state') or {}).get('actors') or []:
        seat = a.get('vehicle_position')
        if seat not in vehicle_geometry.SEATS and _stated_posture(f"{a.get('pose') or ''} {a.get('position') or ''}") \
                == 'seated':  # 'seated behind the wheel of the cab' left 'none' sat on the kerb (Sevens.07 S5P6)
            seat = vehicle_geometry.infer_seat(a.get('position'), side)
        if seat in vehicle_geometry.SEATS and vehicle_geometry.has_seat(body, seat):
            sx, sy = vehicle_geometry.seat_xy(seat, body, side)
            rx, ry = x + sx * h, y + (sy - middle) * h
            seen = None if seat in BELTED_SEATS else _looked_out(a, others, anchors)  # prompts.CAR_SEATED
            seated[a['name']] = Pose(rx / w, ry / d, facing if not seen else
                                     math.degrees(math.atan2(seen[0] - rx, ry - seen[1])) % 360,
                                     'seated', None, 'vehicle', floor_m=RIDER_FLOOR_M,
                                     rides=f"in {car}'s {vehicle_geometry.seat_label(seat, side)}, seen through its glass")
    box = (f'{car}-Exterior', '', f"{car.replace('-', ' ')} vehicle", {'x': x / w, 'y': y / d, 'yaw': facing})
    return seated, (box,)


def with_street(b, panel: dict, scene: dict | None, lookup):
    """A car blocking given the street its camera looks out at in an area scene (vehicle_geometry.Street): the car's
    forward and right turned into the street's, the camera axis cast from the car to the edge of the place."""
    if not (place := street_place(scene, lookup)) or not (anchors := location_anchors(f'{place}-View-Primary', lookup)) \
            or not (spot := car_spot(panel, anchors, b.side)):
        return b
    (fx, fy, fz), _, _ = basis(b.camera)
    if fz < -0.7:  # top-down on a lap: no window in frame
        return b
    x, y, h = spot
    dx, dy = fx * h, fy * h  # car right (+x) is the street's +x when heading +y
    n = math.hypot(dx, dy) or 1.0
    dx, dy = dx / n, dy / n
    w, d = anchors['room_m'][:2]
    t = min(e for e in ((w - x) / dx if dx > 0 else -x / dx if dx < 0 else math.inf,
                        (d - y) / dy if dy > 0 else -y / dy if dy < 0 else math.inf))
    seen = tuple(dict.fromkeys(i for _, i in sorted(_crossed(anchors, (x, y), (x + t * dx, y + t * dy), w, d,
                                                             standing_only=False))))

    def along(suffix):  # a view's heading is a unit vector in metres
        _, _, vx, vy = view_camera(suffix, anchors)
        return vx * dx + vy * dy
    view = max(usable_views(place, 'View-Primary', lookup), key=along)
    return dataclasses.replace(b, street=vehicle_geometry.Street(place, f'{place}-{view}', seen[:4]))


def panel_view(panel: dict, scene: dict | None, lookup) -> str:
    """The panel's view ref: its first location_references, else the scene's location; a bare place name (Pass 1B
    writes no view since the camera is code's) gives its truth view. A vehicle panel of an area scene that frames
    no one in the car (a rider's look out at the café) is the street's."""
    ref = panel_place(panel, scene)
    if (car := vehicle_geometry.vehicle_base(panel, scene, lookup)) and vehicle_geometry.cabin(car, lookup) \
            and (street := street_place(scene, lookup)) and not vehicle_geometry.panel_blocking(panel, scene, lookup):
        ref = street
    if view_suffix(ref):
        return ref
    return next((v for s in ('View-From-Entrance', 'View-Primary') if lookup(v := f'{ref}-{s}')), ref)


def place_block(panel: dict, scene: dict | None, lookup) -> str:
    """Door and sun lines for a panel without room blocking."""
    ref = panel_view(panel, scene, lookup)
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return ''
    return '\n'.join(filter(None, [*door_lines(door_states(panel, anchors), anchors, suffix in _OUTDOOR_VIEW_SUFFIXES),
                                   view_sun_line(anchors, suffix, _light(panel, scene), terrain(ref, lookup)[1])]))


def _intent(panel: dict) -> tuple[frozenset, frozenset]:
    """(whom the camera is built on, whom it keeps unseen): the people the primary and secondary focus targets name or
    whose prop they name, plus must_show; without must_show (an older Pass 1A answer or metadata), or when that names
    nobody (a close shot on a prop nobody holds), the authored in_frame flags. must_hide wins over all."""
    state = panel.get('state') or {}
    names = {a['name'] for a in state.get('actors') or [] if a.get('name')}
    hide = frozenset(state.get('must_hide') or ()) & names
    show = set(state['must_show']) if 'must_show' in state else {
        a['name'] for a in state.get('actors') or [] if a.get('in_frame') and a.get('name')}
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    props = {str(p.get('name') or '').lower() for p in state.get('props') or []}
    for target in (focus.get('primary_target'), focus.get('secondary_target')) if isinstance(focus, dict) else ():
        text = str(target or '')
        # a prop's name names nobody: 'Martin-Descartes-Essay' on the tutor's screen is no shot of Martin (Learning S1P3)
        show |= {n for n in [prop_holder(state, text)] if n} | set(() if text.lower() in props else persons_named(text, names))
    show |= _framed_by_camera(panel, names)
    # Doppelganger S1P2: a CU on the tablet lying on the table, must_show []: no camera, nobody placed
    show = (show & names) or {a['name'] for a in state.get('actors') or [] if a.get('in_frame') and a.get('name')}
    return frozenset(show & names) - hide, hide


_OFF_FRAME = re.compile(r"\W*(?:[\w'’]+\W+){0,2}?(?:out of (?:the )?(?:frame|shot)|off[- ]?(?:screen|frame)|unseen"
                        r"|not (?:visible|seen|shown|in (?:the )?frame))", re.I)


def _framed_by_camera(panel: dict, names: set[str]) -> set[str]:
    """People Pass 1B's camera_position puts in the frame: named, not as its POV nor 'out of frame' (Sevens S3P5:
    'Stanton at the marble table, Janet opposite him, the waiter beyond' — Pass 1A left Janet out, and the camera
    stood in her chair and showed him alone at the table)."""
    text = panel.get('camera_position') or ''
    return {n for n in persons_named(text, names) if not _pov_of(n, text.lower())
            and not any(_OFF_FRAME.match(text, m.end()) for m in re.finditer(_name_ref(n), text, re.I))}


def _camera_input(panel: dict, show: frozenset) -> dict:
    """The panel with in_frame = the camera's input set: _subject, _group, the over-the-shoulder and the wide-shot fit
    choose from these people only."""
    actors = panel.get('state', {}).get('actors', [])
    return {**panel, 'state': {**panel.get('state', {}),
                               'actors': [{**a, 'in_frame': a.get('name') in show} for a in actors]}}


def _derived_framing(panel: dict, shot: tuple, poses: dict[str, Pose], room_m, show: frozenset,
                     hide: frozenset) -> frozenset:
    """Who is in frame: the intended people the camera shows (all of them when it shows none: then the view is
    wrong, not the intent) and anyone else it shows by head, chest or a body at the frame edge — not the
    over-the-shoulder partner nor whom camera_position names (a POV) — never a must_hide person. An aerial shot is
    rendered from its text camera: its intent stands."""
    intent = show & set(poses)
    if is_aerial(panel):
        return intent
    shown = {n for n in poses if _shown(shot, poses, [n], room_m)}
    text = (panel.get('camera_position') or '').lower()
    return frozenset(((intent & shown) or intent)  # anyone else only uncovered: not the couple behind his back (S5P2)
                     | {n for n in shown - intent if n != shot[3] and not _pov_of(n, text)
                        and _visible(shot, poses, [n], room_m)}) - hide


def _pov_of(name: str, text: str) -> bool:
    """camera_position puts the lens in this person's eyes ("Karlos's POV", "POV of Karlos", "through Karlos's
    eyes"). A bare mention lists who the frame holds: Pass 2's 'the writing-desk with American-Boy seated at it and
    Karlos beside him' took Karlos and English-Girl out of a WS they stood in (Pari S6P1)."""
    who = _name_ref(name)
    return bool(re.search(rf"{who}['’]s?\s+(?:pov|point\s+of\s+view|viewpoint|eyes?)\b"
                          rf"|\b(?:pov|point\s+of\s+view)\s+(?:of|from)\s+(?:the\s+)?{who}", text))


def panel_blocking(panel: dict, scene: dict | None, lookup, aspect: str = '9:16') -> RoomBlocking | None:
    """None outside anchored rooms/outdoor locations or when no intended actor resolves. The camera is built on the
    intent (_intent); who is drawn is derived from it (_derived_framing)."""
    show, hide = _intent(panel)
    panel = _camera_input(panel, show)
    ref = panel_view(panel, scene, lookup)
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return None
    anchors = with_doors(anchors, doors := door_states(panel, anchors))
    actors = panel.get('state', {}).get('actors', [])
    poses = resolve(panel, anchors) | {  # a body lies where it fell (lost_found.dress), not beside whom the text names
        a['name']: Pose(p['x'], p['y'], p['facing_deg'], 'lying', None, 'pinned', face_down=p.get('face_down', False))
        for a in panel.get('state', {}).get('actors', []) if (p := a.get(PINNED))}
    unplaced = tuple(a['name'] for a in actors if a.get('name') in poses
                     and outsized(lookup(a.get('visual_ref') or '') or lookup(a['name'])))
    poses = {n: p for n, p in poses.items() if n not in unplaced}
    base = ref.rsplit(f'-{suffix}', 1)[0]
    seated, car = riders(panel, scene, lookup, base, anchors, poses)
    poses |= seated
    if not any(a.get('in_frame') and a.get('name') in poses for a in actors):
        return None
    room_m = tuple(anchors['room_m'])
    room_h, _ = resolve_room_height_m(anchors)
    ratio = parse_aspect(aspect)
    if suffix in SIDE_VIEWS and axial(base, lookup):
        suffix = _end_view(panel, poses, base, lookup, anchors)
    elif suffix in _OUTDOOR_VIEW_SUFFIXES - ROOFTOP_EDGE_VIEWS.keys() and rooftop(base):  # aerial or a street view
        suffix = _end_view(panel, poses, base, lookup, anchors, 'View-Primary')
    own = suffix = requested_view(panel, suffix, poses, base, lookup, anchors) or suffix
    framed = [a['name'] for a in actors if a.get('in_frame') and a.get('name') in poses]
    must = [n for n in dict.fromkeys([*((panel.get('state') or {}).get('must_show') or []),
                                      *sorted(_framed_by_camera(panel, set(poses)))]) if n in framed]
    faced = facing_view(panel, suffix, poses, base, lookup, anchors, ratio)
    suffix = open_view(panel, faced, poses, base, lookup, anchors, ratio)
    shot = panel_camera(panel, suffix, poses, room_m, room_h, ratio, anchors)
    screen = _screen(panel, poses)
    if suffix != own and not screen:
        # the face, unless that loses someone else the panel's own view shows; a close shot only a must_show person
        kept = shot, panel_camera(panel, own, poses, room_m, room_h, ratio, anchors)
        names = must if scale_of(panel) in ('CU', 'ECU') else framed
        if _shown(kept[0], poses, names, room_m) < _shown(kept[1], poses, names, room_m):
            suffix, shot = own, kept[1]
    who = _subject(panel, poses)
    pov = _pov(panel, who, poses, anchors) if not screen else None
    turned = (None if suffix == own else f"sees {who} only through a wall" if suffix != faced
              else f"does not look past {who} at {pov[1]}" if pov
              else f"does not see {screen[0]} on {screen[1]}'s body"
              if screen and _insert_kind(panel, *screen) == 'worn'
              else f"does not see {screen[0]} in {screen[1]}'s hands"
              if screen and _insert_kind(panel, *screen) == 'held'
              else f"does not look the way {screen[1]} reads {screen[0]}" if screen
              else f"does not keep what {who} looks at behind them"
              if poses[who].landmark and _wants_landmark(panel, poses[who], anchors) else f"does not see {who}'s face")
    focus = _focus_person(panel, poses)
    lost = focus in framed and _seen(shot[0], poses, framed, room_m) and not _shown(shot, poses, [focus], room_m)
    # Learning S3P1: the lecturer, must_show, behind a View-Center-To-Entrance camera that saw only Martin's back; a
    # close shot widens its scale to hold them instead (_WIDER)
    dropped = [n for n in must if not _shown(shot, poses, [n], room_m)] if scale_of(panel) not in _WIDER else []
    if not screen and (lost or dropped or not _seen(shot[0], poses, framed, room_m)):
        # shown uncovered: a view behind the Netman 'framed' the Swordsman and the couple his back hid (Sevens S5P2)
        seeing = [(_visible(c, poses, must, room_m), n - _hidden(c[0], poses, framed, room_m, c[3]), s, c)
                  for s in usable_views(base, suffix, lookup) if s != suffix
                  and (n := _seen((c := panel_camera(panel, s, poses, room_m, room_h, ratio, anchors))[0],
                                  poses, framed, room_m)) and not (lost and not _shown(c, poses, [focus], room_m))
                  and not (dropped and _visible(c, poses, must, room_m) <= len(must) - len(dropped))]
        _, _, fdx, fdy = view_camera(suffix, anchors)
        if seeing:  # most must_show, then most people seen; a group's faces (Pari S2P3: a view of four backs); the same
            # heading first, so the frame keeps its direction (one person from behind may be the shot); then faces
            faces = lambda c: _faces(c[0], poses, framed, room_m)
            *_, suffix, shot = min(seeing, key=lambda t: (-t[0], -t[1], -faces(t[3]) if len(framed) > 1 else 0,
                                                          view_camera(t[2], anchors)[2:] != (fdx, fdy), -faces(t[3])))
            turned = (f"does not frame {focus}" if lost else f"does not frame {', '.join(dropped)}" if dropped
                      else "has nobody in frame (everyone is behind its camera)")
        elif not lost:
            logger.warning(f"    ⚠️  {base}: no view frames {', '.join(framed)}; the panel shows none of them")
    elif len(framed) >= 2 and not _tight(panel, poses, scale_of(panel), _subject(panel, poses), room_m) \
            and (covered := _hidden(shot[0], poses, framed, room_m, shot[3])):
        # a group shot down the line between them: one body covers another. The view that shows the most of them
        # uncovered, then the one on the entrance camera's side of their line (as over-the-shoulders keep it)
        mid, side = _pair_side(framed, poses, room_m)

        def clear(c) -> int:
            return _seen(c[0], poses, framed, room_m) - _hidden(c[0], poses, framed, room_m, c[3])

        best = min(((s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                    for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]),
                   key=lambda t: (-clear(t[1]), -sum((p - m) * n for p, m, n in zip(t[1][0].position, mid, side))),
                   default=None)
        if best and clear(best[1]) > clear(shot):
            suffix, shot = best
            turned = f"hides {covered} of {', '.join(framed)} behind another"
    pair = sorted(n for n in framed if _shown(shot, poses, [n], room_m))
    talking = len(pair) == 2 and (gaze_target(pair[0], poses, room_m) == pair[1]
                                  or gaze_target(pair[1], poses, room_m) == pair[0])
    if talking and not screen and not shot[3] and not _pov(panel, who, poses, anchors) \
            and _axis_flipped(shot[0], *pair, poses, room_m):
        _, _, fdx, fdy = view_camera(suffix, anchors)
        kept = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                if not c[3] and _shown(c, poses, pair, room_m) >= 2 and not _axis_flipped(c[0], *pair, poses, room_m)
                and abs(project(c[0], _head(poses[pair[0]], room_m, 0.3))[0]
                        - project(c[0], _head(poses[pair[1]], room_m, 0.3))[0]) >= _AXIS_GAP  # one not behind the other
                and _faces(c[0], poses, pair, room_m) >= _faces(shot[0], poses, pair, room_m)]
        if kept:  # the nearest heading on the master side of the line
            suffix, shot = max(kept, key=lambda t: sum(p * q for p, q in zip(view_camera(t[0], anchors)[2:], (fdx, fdy))))
            turned = f"crosses the line between {pair[0]} and {pair[1]}"
        else:
            logger.info(f"    {base}: the camera crosses the line between {pair[0]} and {pair[1]}; no view keeps it")
    partner = gaze_target(who, poses, room_m) if who in poses else None
    if partner and not screen and shot[3] in (None, partner) and (shot[3] or not _seen(shot[0], poses, [partner], room_m)) \
            and _tight(panel, poses, scale_of(panel), who, room_m) and not _pov(panel, who, poses, anchors) \
            and _off_side(shot[0], who, partner, poses, room_m) \
            and math.dist(poses[who].metres(room_m), poses[partner].metres(room_m)) <= _LINE_REACH_M:
        # a single of a speaker whose partner is off-frame: shot and reverse on the master side, as two-shots keep it
        _, _, fdx, fdy = view_camera(suffix, anchors)
        kept = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                if c[3] in (None, partner) and not _off_side(c[0], who, partner, poses, room_m)
                and _shown(c, poses, [who], room_m) and _faces(c[0], poses, [who], room_m)
                and _shown(c, poses, framed, room_m) >= _shown(shot, poses, framed, room_m)]
        if kept:  # the nearest heading on the master side that still sees the face
            suffix, shot = max(kept, key=lambda t: sum(p * q for p, q in zip(view_camera(t[0], anchors)[2:], (fdx, fdy))))
            turned = f"crosses the line between {who} and {partner}"
        else:
            logger.debug(f"    {base}: the single of {who} crosses the line to {partner}; no view keeps it and the face")
    if seen := sorted(n for n in hide & set(poses) if _shown(shot, poses, [n], room_m)):
        # a reveal: the view that keeps every must_hide person out and shows the most of the intended
        clear_of = [(s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                    for c in [panel_camera(panel, s, poses, room_m, room_h, ratio, anchors)]
                    if not any(_shown(c, poses, [n], room_m) for n in hide & set(poses))
                    and _shown(c, poses, framed, room_m) >= _shown(shot, poses, framed, room_m)]
        if clear_of:
            suffix, shot = max(clear_of, key=lambda t: _shown(t[1], poses, framed, room_m))
            turned = f"shows {', '.join(seen)}, whom the story keeps unseen"
    drawn = _derived_framing(panel, shot, poses, room_m, show, hide)
    # someone the frame must hold within arm's reach of the subject (a hug, a kiss): a wider scale, not a frame
    # without them (Learning S3P8: an ECU of Martin in his father's hug left the father out). One farther off stays
    # out, a conflict as before: an ECU does not become a room. must_show, else the authored flags: every run alike
    who = _subject(panel, poses)
    near = {n for n in show & set(poses) if who in poses
            and math.dist(poses[n].metres(room_m), poses[who].metres(room_m)) <= _REACH_M}
    if near - drawn and scale_of(panel) in _WIDER and not screen:
        wide, scale = panel, scale_of(panel)
        while scale in _WIDER:
            scale = _WIDER[scale]
            wide = {**wide, 'scale': scale, 'drama_requirements': {**(wide.get('drama_requirements') or {}),
                                                                   'shot_scale': scale}}
            trial = panel_camera(wide, suffix, poses, room_m, room_h, ratio, anchors)
            # never at the cost of the subject: a two-shot past Stenton's back hid Zhanet's face (Shekley S8P3)
            if not near - (seen := _derived_framing(wide, trial, poses, room_m, show, hide)) \
                    and not _blocked_by(trial[0].position, _head(poses[who], room_m), poses, room_m, who):
                panel, shot, drawn = wide, trial, seen
                break
    if car:
        shot = _off_car(shot, car[0][3], car[0][2], room_m, poses, _subject(panel, poses),
                        _CAR_CLEAR_M if scale_of(panel) in _WIDE_STREET else _CAR_SKIN_M)
    camera, note, cut, ots = shot
    snapped = _snap_depth_station(base, suffix, camera.position, anchors, room_h, lookup,
                                  poses[who].metres(room_m) if who in poses and scale_of(panel) in _CLOSE_SCALES
                                  else None)
    if snapped != suffix:
        if turned is None:
            turned = f'camera dollied to y={camera.position[1]:.1f}m, matching depth station {snapped}'
        suffix = snapped
    forward = camera.target[0] - camera.position[0], camera.target[1] - camera.position[1]
    sun = sun_line(forward, _light(panel, scene), anchors.get('sun'), terrain(ref, lookup)[1]) \
        if suffix in _OUTDOOR_VIEW_SUFFIXES else ''
    return RoomBlocking(base, suffix, camera, poses, room_m, room_h, anchors, note, ratio, cut, ots,
                        part_shot(panel) or scale_of(panel),
                        frozenset(poses) - drawn - {ots}, unplaced, turned if suffix != own else None, screen, tuple(doors.items()), sun,
                        DUTCH_DEG if (panel.get('drama_requirements') or {}).get('camera_angle') == 'Dutch-angle' else 0.0,
                        resting_props(panel.get('state', {}), anchors), tuple(below_frame_props(panel)),
                        tuple(sorted({*scene_cast(panel, scene), *poses})),
                        framed=drawn, unseen=hide, asked=own, insert=_insert_kind(panel, *screen) if screen else '',
                        pov=f"{who} → {pov[1]}" if pov and _pov_camera(shot[0], poses[who], pov, room_m) else '',
                        carried=_carried(panel, anchors, lookup) + car,
                        audience=tuple(seating.audience(anchors, room_m, ((scene or {}).get('background_activity') or {})
                                                        .get('density', ''), [q.metres(room_m) for q in poses.values()])),
                        storey=storey_line(s) if isinstance(s := panel.get('state', {}).get('storey'), int)
                        and stairwell(ref, lookup) else '',
                        **_parallel_actions(panel, camera, poses, drawn, anchors, room_h))


def _parallel_actions(panel: dict, camera: Camera, poses: dict[str, Pose], drawn: frozenset, anchors: dict,
                      room_h: float) -> dict:
    """RoomBlocking actions and prop_actions: (name, parallel_action) for each drawn person who is not the focus,
    and each prop with one (a screen, a vehicle) that is not the focus and is in frame: held by someone drawn, or
    resting at or named after an anchor on the frame. Without it an entity the camera catches has no action."""
    state = panel.get('state') or {}
    focus = _focus_person(panel, poses)
    focus_prop = str(((panel.get('drama_requirements') or {}).get('focus_priority') or {}).get('primary_target') or '')
    w, d = anchors['room_m']
    resting = dict(resting_props(state, anchors))

    def in_frame(prop: str) -> bool:
        if prop_holder(state, prop) in drawn:
            return True
        item = match_anchor(resting.get(prop) or prop, anchors, strict=True)
        u, v, z = project(camera, (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d,
                                   float(item.get('z') or 0.0) * room_h)) if item else (-1, -1, -1)
        return z > 0 and 0 <= u <= 1 and 0 <= v <= 1

    people = [(a['name'], act) for a in state.get('actors') or [] if a.get('name') in drawn and a['name'] != focus
              and (act := (a.get('parallel_action') or '').strip())]
    things = [(p['name'], act) for p in state.get('props') or [] if p.get('name') and p['name'] != focus_prop
              and (act := (p.get('parallel_action') or '').strip()) and in_frame(p['name'])]
    return {'actions': tuple(people), 'prop_actions': tuple(things)}


def _hidden(camera: Camera, poses: dict[str, Pose], names: list[str], room_m, ots: str | None = None) -> int:
    """How many of these people have their head covered by another of them (the over-the-shoulder partner is
    meant to be in front and covers nobody, and is not counted)."""
    framed = {n: poses[n] for n in names if n != ots}
    return sum(bool(_blocked_by(camera.position, _head(p, room_m), framed, room_m, n)) for n, p in framed.items())


def _shown(shot: tuple, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """People a panel_camera shot shows at all: head or chest on frame, or a body at its edge (a shoulder)."""
    cam = shot[0]
    return sum(n == shot[3] or bool(_seen(cam, poses, [n], room_m) or _edge_of_frame(cam, poses[n], room_m))
               for n in names)


def _visible(shot: tuple, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """People a shot shows (_shown) whose head nobody covers: the over-the-shoulder partner counts as shown."""
    return sum(n == shot[3] or bool(_shown(shot, poses, [n], room_m)
                                    and not _blocked_by(shot[0].position, _head(poses[n], room_m), poses, room_m, n))
               for n in names)


def _pair_side(names: list[str], poses: dict[str, Pose], room_m) -> tuple[tuple, tuple]:
    """Midpoint of the first two people (by name) and the unit normal of their line toward the master side."""
    a, b = sorted(names)[:2]
    (ax, ay), (bx, by) = poses[a].metres(room_m), poses[b].metres(room_m)
    nx, ny = _line_side(a, b, poses, room_m)
    return ((ax + bx) / 2, (ay + by) / 2, 0.0), (nx, ny, 0.0)


def _seen(camera: Camera, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """How many of these people have their head or chest on the frame."""
    def on_frame(pose: Pose) -> bool:
        x, y = pose.metres(room_m)
        return any(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, z in
                   (project(camera, (x, y, pose.head_z - drop)) for drop in (0.0, 0.45)))
    return sum(on_frame(poses[n]) for n in names)


_EDGE_MIN_AREA = 0.01  # share of the frame a partly visible mannequin must cover to be worth a line


def _edge_of_frame(cam: Camera, pose: Pose, room_m) -> str | None:
    """Frame side where the sketch shows part of this mannequin (head and chest may both be off frame), else None.
    A box face can cross the frame with every corner outside it, so each triangle counts by its projected
    footprint clipped to the frame, not by its vertices."""
    area = moment = 0.0
    for _, _, tris in _parts(pose, tuple(room_m)):
        for tri in tris:
            pts = [project(cam, v) for v in tri]
            if any(z <= 0.05 for _, _, z in pts):
                continue
            x0, x1 = max(0.0, min(p[0] for p in pts)), min(1.0, max(p[0] for p in pts))
            y0, y1 = max(0.0, min(p[1] for p in pts)), min(1.0, max(p[1] for p in pts))
            if x1 > x0 and y1 > y0:
                a = (x1 - x0) * (y1 - y0) / 2  # a triangle covers about half its box
                area, moment = area + a, moment + a * (x0 + x1) / 2
    if area < _EDGE_MIN_AREA:
        return None
    return 'frame-left' if moment / area < 0.5 else 'frame-right'


def _framing(b: RoomBlocking, pose: Pose) -> tuple[str, bool, bool, tuple]:
    """(placement text, visible, head on frame, head point) of one person in the panel camera."""
    sx, sy = pose.metres(b.room_m)
    feet = b.scale in PART_SCALES  # framed by the part, not the head
    head_z = pose.floor_m + _part_z(b.scale, pose) if feet else pose.head_z
    head, chest = (sx, sy, head_z), (sx, sy, head_z if feet else max(0.3, head_z - 0.45))
    return *placement(b.camera, head, chest, _DEPTH_BANDS), head


def _face_up(pose: Pose) -> bool:
    """Lying on the back, looking at nobody: the face is to the sky, the facing is the head end."""
    return pose.posture == 'lying' and pose.body_deg is not None and not pose.looks_at and not pose.face_down


def _turn(b: RoomBlocking, pose: Pose, head: tuple) -> str:
    if _face_up(pose):
        return 'face up, seen from above'
    rad = math.radians(pose.facing_deg)
    return facing(b.camera, head, (math.sin(rad), -math.cos(rad)))


def frame_facings(panel: dict, b: RoomBlocking) -> dict[str, str]:
    """Name → how each drawn face turns in this camera ('in profile, facing frame-left'), as its block line says."""
    return {name: _turn(b, pose, head) for name, pose in b.poses.items()
            if name not in b.hidden and b.scale not in PART_SCALES and not pose.face_down
            for _, visible, head_on, head in [_framing(b, pose)] if visible and head_on}


# nearer the lens than this share of the subject's depth: foreground, out of focus. The Director at 0.69 of the
# Manager's depth, behind the table's near edge, read 'foreground edge, back or shoulder' and was drawn at the near
# long side facing him, not at the table's head (Doppelganger S1P6)
_NEAR_SHARE = 0.5
_SAME_DEPTH = 0.85  # this share of the subject's depth or more: 'as far as' the subject


def _edge_text(b: RoomBlocking, name: str, head: tuple, edge: str) -> str:
    """Someone the frame edge cuts: the over-the-shoulder partner and a passer-by near the lens are foreground; a
    neighbour as far as the subject is cut at the subject's size (Lincor S1P3: 'foreground edge, out of focus' drew
    Meta, seated beside Kerk, twice his size in front of him, and the judge passed it)."""
    if name == b.ots:
        return f'over-the-shoulder foreground at {edge}: part of the back or shoulder, out of focus'
    depth = project(b.camera, head)[2]
    # the subject is whom the frame shows by the head, never the cut person: the Director, 1 cm nearer the aim
    # point than the Manager, was measured against himself (Doppelganger S1P6)
    framed = {n: p for n, p in b.poses.items() if n != name and n not in b.hidden and all(_framing(b, p)[1:3])}
    near = min(framed, key=lambda n: math.dist(framed[n].metres(b.room_m), b.camera.target[:2]), default=None)
    ref = near and project(b.camera, _head(framed[near], b.room_m))[2]
    if not near or depth < _NEAR_SHARE * ref:
        return f'foreground edge at {edge}, {depth:.1f} m from the lens: part of the back or shoulder, out of focus'
    how = (f'as far as {near}: drawn at {near}\'s size, no larger and no nearer' if depth >= _SAME_DEPTH * ref else
           f'{ref - depth:.1f} m nearer than {near}: a little larger than {near}, no nearer')
    return (f'cut by the {edge} edge, {depth:.1f} m from the lens, {how}; only the side toward the frame centre, a '
            f'shoulder and arm, is in frame')


_STACK_U = 0.12  # heads this near across the frame ...
_STACK_DEPTH_M = 0.6  # ... and this much deeper: one stands behind the other


def _in_front_of(b: RoomBlocking, name: str, head: tuple) -> str | None:
    """Whom this person stands right behind in the frame: Yason 1.6 m behind Meta read 'frame-center' to her
    'frame-left' (0.39 to 0.29 across), and the render moved her to the next chair (Lincor S1P9)."""
    u, _, z = project(b.camera, head)
    near = [(abs(u - v), other) for other, pose in b.poses.items() if other != name and other not in b.hidden
            for v, w, d in [project(b.camera, _head(pose, b.room_m))]
            if d > 0 and 0 <= v <= 1 and 0 <= w <= 1 and z - d >= _STACK_DEPTH_M and abs(u - v) <= _STACK_U]
    return min(near)[1] if near else None


_LINTEL_LONG_ROOM_M = 6.0
_LINTEL_MIN_DEPTH_M = 3.8
_LINTEL_REACH_M = 2.2
_LINTEL_CATEGORIES = ('door', 'window', 'shelf', 'cabinet', 'column', 'panel')
_CROWN_ABOVE_EYE_M = 0.12


def _lintel_scale_clause(b: RoomBlocking, name: str, pose: Pose, head: tuple,
                         spec_objs: list[dict]) -> str:
    """Projective vertical & floor-contact lock for distant actors in long rooms/corridors (Doppelganger corridor):
    stops T2I from planting feet mid-corridor while sizing the head to a distant door, or towering over a 2.1m lintel."""
    if b.suffix in _OUTDOOR_VIEW_SUFFIXES or b.scale in ('ECU', 'CU', 'MCU', *PART_SCALES):
        return ''
    _, _, depth = project(b.camera, head)
    if max(b.room_m) < _LINTEL_LONG_ROOM_M or depth < _LINTEL_MIN_DEPTH_M:
        return ''
    px, py = pose.metres(b.room_m)
    crown_z = pose.head_z + _CROWN_ABOVE_EYE_M
    candidates = []
    for o in spec_objs:
        cat = o.get('category')
        (cx, cy, cz), (sx, sy, sz) = o['center_m'], o['size_m']
        top_z, base_z = cz + sz / 2, cz - sz / 2
        if (cat not in _LINTEL_CATEGORIES or top_z - pose.floor_m < 1.5
                or (sx >= 0.9 * b.room_m[0] and sy >= 0.9 * b.room_m[1])):
            continue
        gap = math.hypot(max(0.0, abs(px - cx) - sx / 2), max(0.0, abs(py - cy) - sy / 2))
        if gap <= _LINTEL_REACH_M and project(b.camera, (cx, cy, min(top_z, b.room_h - 0.05)))[2] > 0:
            candidates.append((_LINTEL_CATEGORIES.index(cat), gap, o['id'], base_z, top_z))
    parts = []
    if candidates:
        _, _, oid, base_z, top_z = min(candidates)
        diff = top_z - crown_z
        foot_ref = (f"at [{oid}]'s base/threshold" if base_z <= pose.floor_m + 0.15
                    else f"on the floor directly below [{oid}] (sill {base_z:.1f} m)")
        head_ref = (f"top of head {diff:.2f} m BELOW [{oid}]'s {top_z:.1f} m top lintel ([{oid}] frame rises above them)"
                    if diff >= 0.08 else f"top of head level with [{oid}]'s {top_z:.1f} m top edge")
        parts.append(f"perspective scale lock: feet planted {foot_ref} at {depth:.1f} m depth (never mid-room), {head_ref}")
    fg = [
        (d, other) for other, op in b.poses.items()
        if other != name and other not in b.hidden and op.posture == pose.posture
        for u, v, d in [project(b.camera, _head(op, b.room_m))]
        if d > 0.4 and 0 <= u <= 1 and 0 <= v <= 1 and d <= 0.65 * depth
    ]
    if fg:
        fg_d, fg_name = min(fg)
        parts.append(f"apparent screen height ~{fg_d / depth:.2f}x {fg_name}'s")
    return '; ' + '; '.join(parts) if parts else ''


def actor_lines(b: RoomBlocking, with_sketch: bool = False, colors: dict[str, str] | None = None) -> list[str]:
    spec_objs = build_sketch_spec(b.anchors, [], {})['objects'] if max(b.room_m) >= _LINTEL_LONG_ROOM_M else []
    lines = []
    for name, pose in b.poses.items():
        feet = b.scale in PART_SCALES
        text, visible, head_on, head = _framing(b, pose)
        where = (f"{_stance(pose)}{f', at [{pose.anchor}]' if pose.anchor else ''}"
                 f"{landmark_clause(b, *pose.metres(b.room_m), pose.anchor)}")
        if name in b.hidden:
            lines.append(f'- {name} ({where}): out of frame in this shot — do not draw this person.')
            continue
        edge = None if visible else _edge_of_frame(b.camera, pose, b.room_m)
        tag = f' [{colors[name]} mannequin]' if with_sketch and (visible or edge) and colors and name in colors else ''
        act = dict(b.actions).get(name)
        if edge:  # head and chest off frame, body in it: the near shoulder of an over-the-shoulder, or a passer-by
            doing = f'; only what the part in frame shows of: {act}' if act else ''
            lines.append(f'- {name}{tag} ({where}): {_edge_text(b, name, head, edge)}; the face is not visible{doing}.')
            continue
        if not visible:
            lines.append(f'- {name} ({where}): {text} — do not draw this person.')
            continue
        if feet:
            lines.append(f'- {name}{tag} ({where}): {text}; only '
                         + ('the feet and shoes.' if b.scale == 'FEET' else 'the hands and what they touch; no face.'))
            continue
        turn = '; face down, the face not visible' if pose.face_down else f'; {_turn(b, pose, head)}' if head_on else ''
        if head_on and (front := _in_front_of(b, name, head)):  # on the frame side of whom they stand behind
            text = _framing(b, b.poses[front])[0].split(',')[0] + text[text.index(','):]
            turn += f'; directly behind {front}, deeper in the frame: in line with {front}, not beside them'
        if head_on and not pose.face_down and (other := gaze_target(name, b.poses, b.room_m)):
            turn += f'; {eyeline(b.camera, head, _head(b.poses[other], b.room_m), head_pitch(name, b.poses, b.room_m), other)}'
        if name == b.ots:  # a deep-focus partner walking out toward the lens shows the face (WWIMF S2P4 drew his back)
            seen = 'face' if 'toward the camera' in _turn(b, pose, head) else 'back'
            turn += f'; over-the-shoulder foreground: their {seen} and shoulder, out of focus'
        turn += _lintel_scale_clause(b, name, pose, head, spec_objs)
        if act:
            turn += f'; meanwhile: {act}'
        lines.append(f'- {name}{tag} ({where}): {text}{turn}.')
    return lines


_SEAT_Z_M = 0.45  # seat height a chair is seen at
_SEAT_TAKEN_M = 0.45  # a seated person this near a chair's centre sits in it


def _frame_side(u: float) -> str:
    return ('at the frame-left edge' if u < 0.08 else 'frame-left' if u < 1 / 3 else 'frame-center' if u < 2 / 3
            else 'frame-right' if u < 0.92 else 'at the frame-right edge')


# objects standing in a frame, listed one by one: stairs, platforms, curbs and sidewalks are ground, not objects
_INVENTORIED = FLOOR_STANDING - WALKABLE_CATEGORIES


_CLEAR_BEFORE_M = 0.8  # the line the sketch clears stops this short of the nearest framed person: their own chair stays


def lens_clear_m(b: RoomBlocking) -> float:
    """How far along its line the sketch strikes furniture (shapes.blocks_lens): up to _CLEAR_BEFORE_M short of the
    nearest person the frame shows, never less than the lens's own space (Learning S10P2: the therapist's monitor,
    0.7 m from a right-wall camera, stood between Martin and the therapist in the middle of their two-shot)."""
    people = [p for n, pose in b.poses.items() if n not in b.hidden
              for p in [project(b.camera, (*pose.metres(b.room_m), pose.head_z))] if p[2] > 0 and 0 <= p[0] <= 1]
    return max(shapes.LENS_CLEAR_M, min((z for *_, z in people), default=0.0) - _CLEAR_BEFORE_M)


def _inventory(b: RoomBlocking) -> list[tuple[float, float, str, bool]]:
    """(frame u, metres from the lens, anchor id, empty chair) of each standing object on the frame, one per seat of
    a chair row, by its seat or top, not a footprint corner: a corner named a chair the frame does not show, and the
    render sat Meta in it (Lincor S1P9)."""
    if b.screen or b.scale in PART_SCALES:
        return []
    seated = [p.metres(b.room_m) for p in b.poses.values() if p.posture == 'seated']
    found, clear = [], lens_clear_m(b)
    for o in build_sketch_spec(b.anchors, [], {})['objects']:
        (cx, cy, _), (sx, sy, sz) = o['center_m'], o['size_m']
        if (o['category'] not in _INVENTORIED or sx >= 0.9 * b.room_m[0] and sy >= 0.9 * b.room_m[1]
                or shapes.blocks_lens(o, b.camera.position, b.camera.target, reach=clear)):  # struck from the sketch
            continue
        seen = [(u, z) for pz in (min(_SEAT_Z_M, sz), sz) for u, v, z in [project(b.camera, (cx, cy, pz))]
                if z > 0 and 0 <= u <= 1 and 0 <= v <= 1]
        if seen:
            empty = o['category'] == 'chair' and all(math.dist((cx, cy), q) > _SEAT_TAKEN_M for q in seated)
            found.append((sum(u for u, _ in seen) / len(seen), sum(z for _, z in seen) / len(seen), o['id'], empty))
    return sorted(found)


def off_frame_fixtures(panel: dict, b: RoomBlocking) -> list[str]:
    """Furniture and openings the panel's text names that this camera does not see. The video model builds what the
    motion names: an off-frame door got a doorway in the wall by the bed, an off-frame window melted the wall with
    the poster into glass (Learning S1P5/P6)."""
    text = ' '.join(str(panel.get(k) or '') for k in ('motion_prompt', 'visual_start', 'visual_end'))
    held = {p.anchor for p in b.poses.values()}  # what someone sits or lies on runs on below a close frame's edge
    named = {o['id'] for o in b.anchors.get('objects', []) if o.get('id') and o['id'] not in held
             and re.search(rf'(?<![\w-]){re.escape(o["id"])}(?![\w-])', text)}
    if not named or b.screen:
        return []
    seen = {i for i, seen in _projected(b, named).items()
            if any(w > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, w in seen)}
    return sorted(named - seen)


def _projected(b: RoomBlocking, ids: set[str]) -> dict[str, list[tuple]]:
    """Anchor id → its box's corners, edge midpoints and centre through the panel camera, (u, v, depth) each."""
    out = {}
    for o in build_sketch_spec(b.anchors, [], {})['objects']:
        if o['id'] not in ids:
            continue
        (cx, cy, cz), (sx, sy, sz) = o['center_m'], o['size_m']
        a = math.radians(o.get('yaw_degrees') or 0)
        ux, uy = math.cos(a) * sx / 2, math.sin(a) * sx / 2
        vx, vy = -math.sin(a) * sy / 2, math.cos(a) * sy / 2
        out[o['id']] = [project(b.camera, (cx + i * ux + j * vx, cy + i * uy + j * vy, z))
                        for i in (-1, 0, 1) for j in (-1, 0, 1) for z in (cz - sz / 2, cz, cz + sz / 2)]
    return out


_BG_LINE = re.compile(r'^BG:.*\n?', re.M)


def stale_background(text: str, b: RoomBlocking) -> str:
    """The text without a BG: line naming an anchor wholly behind the camera: Pass 2 wrote it for a view code turned
    away from, and the render drew that background, the shot from the other side and whom it should show gone (Learning
    S3P6: a To-Entrance CU turned From-Entrance kept 'entrance-door, built-in-oak-bookshelf' and lost Mother). The
    block's 'Background behind the subject' stands."""
    def keep(m: re.Match) -> str:
        ids = {o['id'] for o in b.anchors.get('objects', []) if o.get('id')
               and re.search(rf'(?<![\w-]){re.escape(o["id"])}(?![\w-])', m[0])}
        behind = sorted(i for i, seen in _projected(b, ids).items() if all(w <= 0 for _, _, w in seen))
        return '' if behind else m[0]
    return _BG_LINE.sub(keep, text).rstrip('\n')


def inventory_line(b: RoomBlocking) -> str | None:
    """Every person and standing object this frame holds: the location reference shows them, a crop drops or moves
    them, and a seat a character left reads as a continuity break when it vanishes (Lincor S1P6 lost Yason's empty
    chair at the frame edge). The panel QA judge fails a frame that adds, drops or moves one."""
    items = _inventory(b)
    if not items:
        return None
    people = len(b.framed - b.hidden) if b.framed else 0
    who = (f"{people} {'person' if people == 1 else 'people'} (the lines below)" if people else 'nobody') + \
        f' besides {EXTRAS}'
    things = '; '.join(f"[{i}] {_frame_side(u)}, {z:.1f} m{', empty' if empty else ''}" for u, z, i, empty in items)
    return (f'Frame inventory: {who}, and these standing objects, left to right, one entry each (a row of seats seat '
            f'by seat): {things}. Draw each one where it stands, nobody in an empty seat; add no other seat.')


_AT_TABLE_M = 0.8  # a seated person this near a table's edge sits at it
_TABLES = frozenset({'table', 'counter'})


def _table_place(b: RoomBlocking, o: dict, point: tuple[float, float]) -> tuple[str, tuple] | None:
    """('end' | 'side', (local axis, sign)) of the table edge a seated person sits at, or None when not at it."""
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    a = math.radians(o.get('yaw_degrees') or 0)
    dx, dy = point[0] - cx, point[1] - cy
    lx, ly = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
    if max(abs(lx) - sx / 2, abs(ly) - sy / 2) > _AT_TABLE_M:
        return None
    on_x = abs(lx) / sx > abs(ly) / sy  # nearer an edge across local x than across local y
    return ('end' if on_x == (sx >= sy) else 'side'), (on_x, 1 if (lx if on_x else ly) > 0 else -1)


def _edge_point(o: dict, key: tuple, z: float) -> tuple[float, float, float]:
    (cx, cy, _), (sx, sy, _), a = o['center_m'], o['size_m'], math.radians(o.get('yaw_degrees') or 0)
    on_x, sign = key
    half = sign * (sx if on_x else sy) / 2
    ux, uy = (math.cos(a), math.sin(a)) if on_x else (-math.sin(a), math.cos(a))
    return cx + half * ux, cy + half * uy, z


def _cam_side(cam: Camera, point, centre) -> str:
    """Where a point lies from the table centre in this frame: left or right across it, near or far in depth."""
    (x, z), (tx, tz) = _cam_xz(cam, point), _cam_xz(cam, centre)
    return ('frame-right' if x > tx else 'frame-left') if abs(x - tx) >= abs(z - tz) else ('far' if z > tz else 'near')


_TABLE_RELATION = {
    ('end', 'side'): 'at right angles across a corner, not facing each other across it',
    ('side', 'side'): 'facing each other across its width',
    ('end', 'end'): 'facing each other down its length',
}


def table_line(b: RoomBlocking) -> str | None:
    """How the table two drawn people sit at lies in frame and which edge each sits at: the sketch's corner seating
    read as two men facing across the width, and the render sat General-Director in Chief-Accountant's place
    (Doppelganger S1P5). The table's centre may be off the frame, so the frame inventory need not list it."""
    seated = {n: p.metres(b.room_m) for n, p in b.poses.items() if p.posture == 'seated' and n not in b.hidden}
    for o in build_sketch_spec(b.anchors, [], {})['objects'] if len(seated) > 1 else ():
        at = {n: place for n, q in seated.items() if o['category'] in _TABLES and (place := _table_place(b, o, q))}
        if len(at) < 2:
            continue
        (cx, cy, cz), (sx, sy, sz) = o['center_m'], o['size_m']
        top, long_key = cz + sz / 2, (sx >= sy, 1)
        run = _cam_side(b.camera, _edge_point(o, long_key, top), (cx, cy, top))
        runs = 'across the frame, frame-left to frame-right' if run.startswith('frame') else 'away from the lens, into depth'
        where = [f"{n} at its {_cam_side(b.camera, _edge_point(o, key, top), (cx, cy, top))} "
                 f"{'end' if edge == 'end' else 'long side'}" for n, (edge, key) in at.items()]
        relation = ''
        if len(at) == 2:
            (e1, k1), (e2, k2) = at.values()
            relation = ('side by side along one edge' if k1 == k2 else
                        _TABLE_RELATION[tuple(sorted((e1, e2)))] if e1 != e2 or k1[1] != k2[1] else '')
        return (f"Table: [{o['id']}] runs {runs}; {', '.join(where)}" + (f" — {relation}" if relation else '') +
                '. Seat each person at that edge, as in the sketch.')
    return None


def order_line(b: RoomBlocking) -> str | None:
    """The faces in frame, left to right: two people in one third both read 'frame-right', and an image model
    then picks their order itself (S1P8: Groom and Evelin swapped)."""
    heads = []
    for name, pose in b.poses.items():
        if name in b.hidden or b.scale in PART_SCALES:
            continue
        sx, sy = pose.metres(b.room_m)
        if (p := project(b.camera, (sx, sy, pose.head_z)))[2] > 0 and 0 <= p[0] <= 1 and 0 <= p[1] <= 1:
            heads.append((p[0], name))
    return f"Left to right in frame: {', '.join(n for _, n in sorted(heads))}." if len(heads) > 1 else None


_SIDE_BY_SIDE_M = 1.2  # two people this near, each to the other's side, are side by side


def _side(pose: Pose, other: Pose, room_m) -> int:
    """-1/+1: `other` is on pose's own left/right, more beside than ahead or behind; 0 otherwise."""
    face = math.sin(math.radians(pose.facing_deg)), -math.cos(math.radians(pose.facing_deg))
    (ax, ay), (bx, by) = pose.metres(room_m), other.metres(room_m)
    v = bx - ax, by - ay
    if math.hypot(*v) > _SIDE_BY_SIDE_M:
        return 0
    right = seating.right_of(face)
    lateral, ahead = right[0] * v[0] + right[1] * v[1], face[0] * v[0] + face[1] * v[1]
    return (lateral > 0) - (lateral < 0) if abs(lateral) > abs(ahead) else 0


def side_line(b: RoomBlocking) -> str | None:
    """Who sits or stands on whose left, from the resolved places: the render, its QA and the hands the panel text
    names agree on one side (prompts.NEAR_SIDE; Learning S7: an arm around her back from the wrong side)."""
    people = [(n, p) for n, p in b.poses.items() if n not in b.hidden and p.posture != 'lying']
    pairs = []
    for i, (a, pa) in enumerate(people):
        for c, pc in people[i + 1:]:
            if (ab := _side(pa, pc, b.room_m)) and (ba := _side(pc, pa, b.room_m)) and ab != ba:
                word = {-1: 'left', 1: 'right'}
                pairs.append(f"{c} is on {a}'s {word[ab]}, {a} on {c}'s {word[ba]}")
    return f"Side by side: {'; '.join(pairs)}. {NEAR_SIDE}" if pairs else None


def _crossed(anchors: dict, start, end, w: float, d: float, standing_only: bool = True) -> list[tuple[float, str]]:
    """(distance, id) of the objects whose footprint the segment start→end passes through, none spanning the whole
    place. standing_only: stairs and furniture only (not walls, floors, fixtures or openings)."""
    found = []
    for o in anchors.get('objects', []):
        fw, fd = float(o.get('width_x') or 0), float(o.get('depth_y') or 0)
        if (fw >= 0.9 and fd >= 0.9) or standing_only and not (
                classify_object(o) in FLOOR_STANDING - {'door'} or walkable_floor_m(o) is not None):
            continue
        ox, oy = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        lo, hi = (ox - fw * w / 2, oy - fd * d / 2, -1.0), (ox + fw * w / 2, oy + fd * d / 2, 1.0)
        if _segment_hits((*start, 0.0), (*end, 0.0), lo, hi, 0.0):
            found.append((math.hypot(ox - start[0], oy - start[1]), o.get('id') or o.get('label', '')))
    return found


def _stance(pose: Pose) -> str:
    return f"carried in {pose.carried_by}'s arms" if pose.carried_by else f'seated {pose.rides}' if pose.rides \
        else pose.posture


def _linked(a: Pose, b: Pose, a_name: str, b_name: str) -> bool:
    """One carries the other: one body, never a blocker or an over-the-shoulder for each other."""
    return a.carried_by == b_name or b.carried_by == a_name


def _outdoor_background(b: RoomBlocking, end: tuple[float, float]) -> str | None:
    """Anchors the axis crosses past its target to the edge of the place, minus underfoot and overhead ones: the
    nearest three and the farthest."""
    w, d = b.room_m
    (tx, ty, _), objects = b.camera.target, {o.get('id'): o for o in b.anchors.get('objects', [])}

    def out_of_line(o: dict) -> bool:
        ox, oy = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        under = abs(tx - ox) <= float(o.get('width_x') or 0) * w / 2 and abs(ty - oy) <= float(o.get('depth_y') or 0) * d / 2 \
            and o.get('level') != 'ground'
        z, h = o.get('z'), o.get('height_m')
        overhead = (classify_object(o) not in FLOOR_STANDING and isinstance(z, (int, float)) and isinstance(h, (int, float))
                    and z * b.room_h - h / 2 > _OVERHEAD_M and o.get('level') != 'ground')
        return under or overhead

    listed = {i for *_, i, _ in _inventory(b)}
    behind = [i for _, i in sorted(_crossed(b.anchors, (tx, ty), end, w, d, standing_only=False))
              if i not in listed and not (i in objects and out_of_line(objects[i]))]
    if not behind:
        return None
    shown = [*behind[:3], *behind[-1:]] if len(behind) > 3 else behind
    level = b.anchors.get('station_level_m') or 0.0
    below = level and b.camera.position[2] > -level / 2
    return "Background behind the subject: " + ', then '.join(
        f'[{i}]' + (f', below, {level:.0f} m down' if below and objects.get(i, {}).get('level') == 'ground' else '')
        for i in shown) + '.'


def background_line(b: RoomBlocking) -> str | None:
    """Rooms: the wall the camera axis meets past its target and the anchors on it near that point. Outdoors:
    _outdoor_background."""
    family = VIEW_CANONICAL.get(b.suffix, b.suffix)
    if family not in ('View-From-Entrance', 'View-Primary'):
        return None
    (cx, cy, _), (tx, ty, _) = b.camera.position, b.camera.target
    dx, dy = tx - cx, ty - cy
    w, d = b.room_m
    hits = {wall: t for wall, t in (('x0', -tx / dx if dx < 0 else None), ('x1', (w - tx) / dx if dx > 0 else None),
                                    ('y0', -ty / dy if dy < 0 else None), ('y1', (d - ty) / dy if dy > 0 else None))
            if t is not None}
    if not hits:
        return None
    wall = min(hits, key=hits.get)
    t = max(hits[wall], 0.0)
    hx, hy = tx + t * dx, ty + t * dy
    if family == 'View-Primary':
        return _outdoor_background(b, (hx, hy))

    def gaps(o):
        ox, oy = o.get('x', 0.5) * w, o.get('y', 0.5) * d
        to_wall = {'x0': ox, 'x1': w - ox, 'y0': oy, 'y1': d - oy}[wall]
        return to_wall, math.hypot(ox - hx, oy - hy)

    listed = {i for *_, i, _ in _inventory(b)}  # the inventory line places them: one line per object
    near = sorted((g[1], i) for o in b.anchors.get('objects', []) if (i := o.get('id') or o.get('label', '')) not in listed
                  and (g := gaps(o))[0] <= _ON_WALL_M and g[1] <= _NEAR_AXIS_M)
    objects = f" — on it near the camera axis: {', '.join(f'[{i}]' for _, i in near[:3])}" if near else ''
    between = [f'[{i}]' for _, i in sorted(_crossed(b.anchors, (tx, ty), (hx, hy), w, d)) if i not in listed][:2]
    far = f'the {WALL_NAMES[wall]}, {math.hypot(hx - tx, hy - ty):.0f} m behind the subject'
    return f"Background behind the subject: {', then '.join([*between, far])}{objects}."


def overhead_line(b: RoomBlocking) -> str | None:
    """Rooms: ceiling height and hanging objects in or out of frame; image models pull a chandelier down to the heads."""
    if VIEW_CANONICAL.get(b.suffix, b.suffix) != 'View-From-Entrance':
        return None

    def in_frame(points) -> bool:
        return any(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, z in (project(b.camera, p) for p in points))

    shown, out = [], []
    for o in build_sketch_spec(b.anchors, [], {})['objects']:
        (x, y, z), low = o['center_m'], o['center_m'][2] - o['size_m'][2] / 2
        if low > _HANGING_M and not (o['size_m'][0] >= 0.9 * b.room_m[0] and o['size_m'][1] >= 0.9 * b.room_m[1]):
            (shown if in_frame([(x, y, z), (x, y, low)]) else out).append((o['id'], low))
    if not shown and not out:
        return None
    parts = [f'ceiling {b.room_h:g} m high, heads at about 1.7 m',
             *([f"in frame, far above the heads: {', '.join(f'[{i}] (underside {low:.1f} m)' for i, low in shown)}"]
               if shown else []),
             *([f"outside this frame, do not draw: {', '.join(f'[{i}]' for i, _ in out)}"] if out else [])]
    return f"Overhead: {'; '.join(parts)}."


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


def _pov_camera(camera: Camera, pose: Pose, pov: tuple, room_m) -> bool:
    """The camera stands behind the subject, looking toward the point of view."""
    hx, hy = pose.metres(room_m)
    fx, fy = camera.target[0] - camera.position[0], camera.target[1] - camera.position[1]
    return (hx - camera.position[0]) * fx + (hy - camera.position[1]) * fy > 0 and \
        (pov[0][0] - hx) * fx + (pov[0][1] - hy) * fy > 0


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
            f'{vz - z:+.1f} m above it: take its materials, surface details, colours, light and objects from it, '
            'never its framing, lens or scale (room depth, door size, perspective); framing, door scale, wall '
            f"proximity and people's size follow {follow}this block's shot size and lens.")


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
        *filter(None, [_bottom_edge(b), view_apart_line(b, image if with_sketch else None)]),
        *([_pov_line(b.pov)] if b.pov else []),
        *filter(None, [background_line(b), overhead_line(b)]),
        *door_lines(dict(b.doors), b.anchors, b.suffix in _OUTDOOR_VIEW_SUFFIXES,
                    {i for i, pts in _projected(b, {o['id'] for o in b.anchors.get('objects', []) if o.get('id')}).items()
                     if any(w > 0 and 0 <= u <= 1 and 0 <= v <= 1 for u, v, w in pts)}),
        *filter(None, [b.sun, b.storey]),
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


def world_disposition(b: RoomBlocking, actors: list[dict]) -> str:
    """Where everyone is, independent of the camera: one sentence per placed actor naming their [anchor], whom or
    what they face and the nearest other person. Frame sides, depth and visibility are camera facts: blocking_block."""
    w, d = b.room_m
    spots = {n: p.metres(b.room_m) for n, p in b.poses.items()}
    objects = [(o['id'], float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d)
               for o in b.anchors.get('objects', []) if o.get('id')]
    places = objects + [(z['id'], float(z.get('x', 0.5)) * w, float(z.get('y', 0.5)) * d)
                        for z in b.anchors.get('zones', []) if z.get('id')]
    sentences = []
    for actor in actors:
        name = actor.get('name')
        pose = b.poses.get(name)
        if not pose:
            continue
        x, y = spots[name]
        rad = math.radians(pose.facing_deg)
        fx, fy = math.sin(rad), -math.cos(rad)

        def ahead(items):
            """Nearest item within the facing cone, as (distance, label)."""
            hits = [(dist, label) for label, px, py in items
                    if (dist := math.hypot(px - x, py - y)) > 0.1 and ((px - x) * fx + (py - y) * fy) / dist >= _FACING_COS]
            return min(hits, default=None)

        others = [(n, *spots[n]) for n in spots if n != name]
        if pose.anchor:
            where = f' at [{pose.anchor}]'
        else:
            near = min(((math.hypot(px - x, py - y), i) for i, px, py in places), default=None)
            where = f' near [{near[1]}]' if near else ''
        clauses = [f'{name} {_stance(pose)}{where}{landmark_clause(b, x, y, pose.anchor)}']
        gazed = gaze_target(name, b.poses, b.room_m) if pose.looks_at is not None else None
        person = next(((math.hypot(px - x, py - y), n) for n, px, py in others if n == gazed), None) or (
            None if pose.looks_at == '' else ahead(others))  # whom they look at; a stated gaze at no one: no one
        thing = None if person else ahead([o for o in objects if o[0] != pose.anchor])
        if not person and pose.landmark:  # the landmark their gaze names, however far ('Evelin' into the mirror)
            lx, ly = pose.landmark[0] * w, pose.landmark[1] * d
            mark = min(((math.hypot(px - lx, py - ly), i) for i, px, py in objects), default=None)
            thing = (0.0, mark[1]) if mark and mark[0] < 0.5 else thing
        if person:
            clauses.append(f'facing {person[1]}')
        elif thing and thing[0] <= _FACING_REACH_M:
            clauses.append(f'facing [{thing[1]}]')
        nearest = min(((math.hypot(px - x, py - y), n) for n, px, py in others), default=None)
        if nearest:
            clauses.append(f'{nearest[0]:.1f} m ' + ('away' if person and person[1] == nearest[1] else f'from {nearest[1]}'))
        sentences.append(', '.join(clauses) + ('' if actor.get('in_frame') else ' (out of frame)') + '.')
    return ' '.join(sentences)


def has_blocking(panel: dict) -> bool:
    """annotate placed this panel (its visual_disposition is computed): the LLM disposition stages skip it."""
    return any(a.get('pos') for a in panel.get('state', {}).get('actors', []))


def gaze_target(name: str, poses: dict, room_m) -> str | None:
    """The person this actor looks at: the one positions.resolve turned them toward (not someone standing in
    between); a landmark gaze is nobody. Unresolved poses: the nearest person on their bearing (within 3°)."""
    pose = poses[name]
    if pose.looks_at is not None:
        return pose.looks_at if pose.looks_at in poses else None
    x, y = pose.metres(room_m)
    rad = math.radians(pose.facing_deg)
    fx, fy = math.sin(rad), -math.cos(rad)  # anchor facing: 0 = toward the entrance (−y), 90 = toward +x
    hits = []
    for other, p in poses.items():
        ox, oy = p.metres(room_m)
        dist = math.hypot(ox - x, oy - y)
        if other != name and dist > 0.1 and (fx * (ox - x) + fy * (oy - y)) / dist > math.cos(math.radians(3)):
            hits.append((dist, other))
    return min(hits)[1] if hits else None


_PAST_LENS_M = 0.5  # nearer along the lens axis: beside or behind the camera
_MOVED_M = 0.5  # a smaller shift to the next panel's spot is a step in place, not a walk
_DEEPER_M = 1.0  # depth change that reads as into the background or the foreground
_ENTER = {'past': 'the {} foreground, past the camera', 'deeper': 'off-screen {}, deeper in the background',
          'nearer': 'off-screen {}, in the foreground', 'level': 'off-screen {}'}
_EXIT = {'past': 'past the camera on the {}', 'deeper': 'deeper into the background and off-screen {}',
         'nearer': 'toward the {} foreground and off-screen', 'level': 'off-screen {}'}


def _cam_xz(cam: Camera, point) -> tuple[float, float]:
    """Camera-space right and depth: sides from x, so a point behind the lens keeps its side."""
    f, r, _ = basis(cam)
    d = [p - c for p, c in zip(point, cam.position)]
    return sum(a * b for a, b in zip(d, r)), sum(a * b for a, b in zip(d, f))


def _off_frame(cam: Camera, point, inside) -> tuple[str, str]:
    """(depth kind, side) of an off-frame point, depth against an in-frame one."""
    x, z = _cam_xz(cam, point)
    side = 'right' if x > 0 else 'left'
    if z < _PAST_LENS_M:
        return 'past', side
    dz = z - _cam_xz(cam, inside)[1]
    return ('deeper' if dz > _DEEPER_M else 'nearer' if dz < -_DEEPER_M else 'level'), side


def _frame_third(cam: Camera, point) -> str:
    u = project(cam, point)[0]
    return 'the left of the frame' if u < 1 / 3 else 'the right of the frame' if u > 2 / 3 else 'the center of the frame'


def screen_directions(panel: dict, b: RoomBlocking, nxt: 'RoomBlocking | None') -> list[str]:
    """For the video model, which sees only the first frame: where each walk to the actor's spot in the next panel
    crosses the frame edge, and where a look at something off-frame goes, as screen side and depth."""
    lines = []
    for name, pose in b.poses.items():
        if nxt and (end := nxt.poses.get(name)) and math.dist(pose.metres(b.room_m), end.metres(b.room_m)) > _MOVED_M:
            a, e = _head(pose, b.room_m), _head(end, b.room_m)
            path = [tuple(p + (q - p) * i / 10 for p, q in zip(a, e)) for i in range(11)]
            # head or chest: a camera tilted down to seated people cut a standing walker's head off the top, and
            # Yason's walk into S1P6 got no entrance line (Lincor)
            seen = [i for i, (x, y, z) in enumerate(path)
                    if on_frame(project(b.camera, (x, y, z))) or on_frame(project(b.camera, (x, y, max(0.3, z - 0.45))))]
            if seen and seen[0]:
                kind, side = _off_frame(b.camera, a, path[seen[0]])
                lines.append(f'{name} enters from {_ENTER[kind].format(side)} and moves toward '
                             f'{_frame_third(b.camera, path[seen[-1]])}.')
            if seen and seen[-1] < 10:
                kind, side = _off_frame(b.camera, e, path[seen[-1]])
                lines.append(f'{name} walks out of frame {_EXIT[kind].format(side)}; the camera holds and does not follow.')
        _, _, head_on, head = _framing(b, pose)
        other = gaze_target(name, b.poses, b.room_m)
        target = (_head(b.poses[other], b.room_m) if other else
                  (pose.landmark[0] * b.room_m[0], pose.landmark[1] * b.room_m[1], head[2]) if pose.landmark else None)
        if name in b.hidden or not head_on or target is None or on_frame(project(b.camera, target)):
            continue
        x, depth = _cam_xz(b.camera, target)
        side, pitch = 'right' if x > 0 else 'left', head_pitch(name, b.poses, b.room_m)
        lines.append(f'{name} looks toward the {side} foreground, just past the camera.' if depth < _PAST_LENS_M else
                     f'{name} looks down and off-screen to the lower {side}.' if pitch < -_LEVEL_DEG else
                     f'{name} looks up and off-screen to the upper {side}.' if pitch > _LEVEL_DEG else
                     f'{name} looks off-screen to the {side}.')
    return lines


VIDEO_EXTRA_TURN_REFS_ENV = 'VIDEO_EXTRA_TURN_REFS'
MAX_EXTRA_TURN_REFS = 2
_TURN_COS_THRESHOLD = 0.78  # ~38° off the starting view axis counts as a turn toward another wall
_THRESHOLD_WALL_M = 2.2     # approaching within this of entrance/far wall unlocks View-By-*

_CAM_DYNAMIC_RE = re.compile(
    r'\b(?:pans?|panning|tracks?|tracking|trucks?|trucking|follows?|following|orbits?|orbiting|arcs?|arcing|'
    r'whip[- ]?pans?|pivots?|swings?|dolly[- ]?out|dollies\s+out|pulls?\s+back|widens?|reveals?|revealing)\b',
    re.I,
)
_CAM_PULLBACK_RE = re.compile(r'\b(?:dolly[- ]?out|dollies\s+out|pulls?\s+back|zooms?\s+out|widens?)\b', re.I)
_PAN_RIGHT_RE = re.compile(r'\b(?:(?:pan|pans|panning|truck|trucks|trucking|turn|turns|turning|orbit|arc)\s+(?:to\s+(?:the\s+)?)?right|toward\s+frame-right|clockwise)\b', re.I)
_PAN_LEFT_RE = re.compile(r'\b(?:(?:pan|pans|panning|truck|trucks|trucking|turn|turns|turning|orbit|arc)\s+(?:to\s+(?:the\s+)?)?left|toward\s+frame-left|counter-?clockwise)\b', re.I)
_LOCOMOTION_RE = re.compile(
    r'\b(?:walks?|walking|steps?|stepping|strides?|striding|runs?|running|rushes?|rushing|dashes?|dashing|'
    r'crosses?|crossing|moves?|moving|heads?|heading|exits?|exiting|leaves?|leaving|approaches?|approaching|'
    r'reaches?|reaching|goes|going|retreats?|retreating|advances?|advancing|storms?|storming|slips?|slipping|'
    r'backs?|backing)\b',
    re.I,
)
_EXIT_VERB_RE = re.compile(
    r'\b(?:exits?|exiting|leaves?(?:\s+the\s+\w+)?|leaving|walks?\s+out|steps?\s+out|heads?\s+out|'
    r'storms?\s+out|rushes?\s+out|runs?\s+out|slips?\s+out|goes\s+out|out\s+(?:the|through)\s+door\w*)\b',
    re.I,
)
_TARGET_PREP_RE = re.compile(
    r'\b(?:to|toward|towards|into|onto|through|out(?:\s+through|\s+of)?|past|across|along|'
    r'reach(?:es|ing)?|approaches?|approaching|exit(?:s|ing)?(?:\s+through|\s+via)?|'
    r'leaves?(?:\s+through|\s+via)?|heads?\s+(?:for|to|toward|towards)|'
    r'walks?\s+(?:to|toward|towards|through|out)|turns?\s+(?:to|toward|towards)|'
    r'pivots?\s+(?:to|toward|towards)|faces?|facing)\s+(?:the\s+)?\[?([a-z0-9]+(?:-[a-z0-9]+)+)\]?',
    re.I,
)

_VIEW_FACING_PHRASE: dict[str, str] = {
    'View-From-Entrance':      'the far wall',
    'View-Center-To-Far':      'the far half of the room',
    'View-By-Far-Wall':        'the far wall, framed whole',
    'View-To-Entrance':        'the entrance wall',
    'View-Center-To-Entrance': 'the entrance half of the room',
    'View-By-Entrance':        'the entrance doorway, framed whole',
    'View-From-Left-Wall':     "the room's right wall",
    'View-From-Right-Wall':    "the room's left wall",
    'View-Center-To-Right':    'the right half of the room',
    'View-Center-To-Left':     'the left half of the room',
    'View-Primary':            'the primary ahead direction',
    'View-Opposite':           'the reverse direction',
    'View-Ortho-Primary':      'the right side of the location',
    'View-Ortho-Opposite':     'the left side of the location',
    'View-Primary-Ortho-Wide': 'a long run of the right side of the location, at a three-quarter angle',
    'View-Primary-Opposite-Ortho-Wide': 'a long run of the left side of the location, at a three-quarter angle',
}


def video_extra_turn_refs_enabled() -> bool:
    """True when VIDEO_EXTRA_TURN_REFS enables extra turn/trajectory location views for video generation."""
    return (os.getenv(VIDEO_EXTRA_TURN_REFS_ENV, '') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def _human_anchor_name(item: dict | None) -> str:
    if not item:
        return ''
    raw = str(item.get('id') or item.get('label') or '').strip()
    clean = re.sub(r'[-_]+', ' ', re.sub(r'\[|\]', '', raw)).strip().lower()
    for suffix in (' zone', ' spot', ' area', ' position'):
        if clean.endswith(suffix) and len(clean) > len(suffix) + 2:
            clean = clean[:-len(suffix)].strip()
    return f'the {clean}' if clean and not clean.startswith('the ') else clean


def _cam_horiz_basis(b: RoomBlocking) -> tuple[tuple[float, float], tuple[float, float]]:
    """Unit 2D (forward, right) of the panel's starting camera in world XY."""
    (cx, cy, _), (tx, ty, _) = b.camera.position, b.camera.target
    fx, fy = tx - cx, ty - cy
    n = math.hypot(fx, fy)
    if n < 1e-5:
        _, _, fx, fy = view_camera(b.suffix, b.anchors)
        n = math.hypot(fx, fy) or 1.0
    fx, fy = fx / n, fy / n
    return (fx, fy), (fy, -fx)


def _describe_turn_reveal(
    b: RoomBlocking,
    target_suffix: str,
    *,
    landmark: str = '',
    cam_dynamic: bool = False,
    via_side: str = '',
) -> str:
    """Human-readable spatial & temporal reveal label for an adjacent location view <IMAGE_N>."""
    w, d = b.room_m
    (cfx, cfy), (crx, cry) = _cam_horiz_basis(b)
    vcx, vcy, vfx, vfy = view_camera(target_suffix, b.anchors)
    vn = math.hypot(vfx, vfy) or 1.0
    tfx, tfy = vfx / vn, vfy / vn
    dot = max(-1.0, min(1.0, cfx * tfx + cfy * tfy))
    side_dot = crx * tfx + cry * tfy
    deg = round(math.degrees(math.acos(dot)))
    side = 'frame-right' if side_dot >= 0 else 'frame-left'

    if target_suffix in ROOFTOP_EDGE_VIEWS:
        edge, way, _ = ROOFTOP_EDGE_VIEWS[target_suffix]
        facing = (f"looking out over the {edge.lower()} edge" if way == 'Out'
                  else f"looking back onto the roof across the {edge.lower()} edge")
    else:
        facing = _VIEW_FACING_PHRASE.get(target_suffix, target_suffix.replace('-', ' ').lower())
    if landmark and landmark not in facing:
        facing = f'{facing} and {landmark}'

    is_close = target_suffix.startswith('View-By-')
    if 35 <= deg <= 145:
        ang = '90°' if 68 <= deg <= 112 else f'{deg}°'
        if is_close:
            return (f"{ang} turn toward {side}, close threshold view ({facing}) — "
                    f"off-screen {side} at 0s, reveals close wall/doorway detail as the subject approaches it")
        how = (f"revealed progressively from {side} as the camera turns/tracks"
               if cam_dynamic else f"off-screen {side} continuation along the subject's trajectory")
        return f"{ang} turn toward {side} (facing {facing}) — off-screen at 0s, {how}"

    if deg > 145:
        via = f' via {via_side}' if via_side else ''
        if is_close:
            return (f"180° reverse angle{via}, close threshold view ({facing}) behind <IMAGE_0>'s lens — "
                    "off-screen at 0s, reveals close exit/wall detail as the action reaches it")
        how = ("revealed only as the shot turns around or cuts to the reverse angle"
               if cam_dynamic else "reverse-angle space behind <IMAGE_0>'s lens along the subject's exit path")
        return f"180° reverse angle{via} (facing {facing}) — behind the camera at 0s, {how}"

    cam_shift = (vcx * w - b.camera.position[0]) * tfx + (vcy * d - b.camera.position[1]) * tfy
    if cam_shift > 0.3 or is_close:
        return (f"ahead along the same sightline, closer to {facing} — "
                "reveals close foreground/threshold detail as the subject or camera advances")
    return (f"wider pullback view along the same sightline ({facing}) — "
            "reveals surrounding room geometry beyond <IMAGE_0>'s edges as the camera pulls back")


def _nearest_exit_door(anchors: dict, start_xy: tuple[float, float], room_m: tuple[float, float],
                       hint_text: str = '') -> dict | None:
    doors = [o for o in (anchors.get('objects') or []) if classify_object(o) in ('door', 'gate')]
    if not doors:
        return None
    w, d = room_m
    low_hint = (hint_text or '').lower()
    for o in doors:
        oid = str(o.get('id') or '').lower()
        if oid and (oid in low_hint or oid.replace('-', ' ') in low_hint):
            return o
    return min(
        doors,
        key=lambda o: (
            min(float(o.get('x', 0.5)) * w, w - float(o.get('x', 0.5)) * w,
                float(o.get('y', 0.5)) * d, d - float(o.get('y', 0.5)) * d) > 0.35,
            math.dist(start_xy, (float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d)),
        ),
    )


def _actor_motion_text(panel: dict, name: str, solo: bool) -> str:
    state = panel.get('state') or {}
    own = next((str(a.get('motion_action') or '') for a in (state.get('actors') or []) if a.get('name') == name), '')
    parts = [own] if own else []
    shots = [s for s in (panel.get('shots') or []) if isinstance(s, dict)]
    blobs = [
        str(panel.get('motion_action') or ''),
        str(panel.get('motion_prompt') or ''),
        *(' '.join(str(s.get(k) or '') for k in ('description', 'action', 'motion')) for s in shots),
    ]
    for blob in blobs:
        for clause in re.split(r'[.\n;]+', blob):
            if solo or names_person(name, clause.lower()):
                parts.append(clause)
    return ' '.join(parts)


def _select_views_for_event(
    b: RoomBlocking,
    usable: list[str],
    origin_xy: tuple[float, float],
    dest_xy: tuple[float, float],
    *,
    is_door: bool = False,
    is_pullback: bool = False,
) -> list[str]:
    """Ordered adjacent view suffixes (excluding `b.suffix`) matching a turn, trajectory or pullback event."""
    w, d = b.room_m
    sv_cx, sv_cy, sv_fdx, sv_fdy = view_camera(b.suffix, b.anchors)
    others = [s for s in usable if s != b.suffix]
    if not others:
        return []

    if is_pullback:
        pull = [
            s for s in others
            if view_camera(s, b.anchors)[2:] == (sv_fdx, sv_fdy)
            and ((sv_cx - view_camera(s, b.anchors)[0]) * w * sv_fdx
                 + (sv_cy - view_camera(s, b.anchors)[1]) * d * sv_fdy) > 0.8
        ]
        if pull:
            pull.sort(key=lambda s: s not in ('View-From-Entrance', 'View-To-Entrance', 'View-Primary', 'View-Opposite'))
            return pull[:1]

    vx, vy = dest_xy[0] - origin_xy[0], dest_xy[1] - origin_xy[1]
    vmag = math.hypot(vx, vy)
    if vmag < 0.35:
        vx, vy = dest_xy[0] - b.camera.position[0], dest_xy[1] - b.camera.position[1]
        vmag = math.hypot(vx, vy)
    if vmag < 1e-4:
        return []
    hx, hy = vx / vmag, vy / vmag

    family = VIEW_CANONICAL.get(b.suffix, b.suffix)
    picked: list[str] = []

    if family == 'View-From-Entrance':
        # Evaluate which room axes the trajectory approaches, strongest alignment first.
        axes = []
        if hy <= -0.52:
            axes.append((-hy, 'entrance'))
        if hy >= 0.52:
            axes.append((hy, 'far'))
        if hx >= 0.52:
            axes.append((hx, 'right'))
        if hx <= -0.52:
            axes.append((-hx, 'left'))
        axes.sort(reverse=True)

        near_thresh_m = min(_THRESHOLD_WALL_M, 0.30 * d)
        for _, wall in axes:
            if wall == 'entrance':
                # 1. Wide architectural turn/reverse bridge first (shows corner junction + whole entrance wall)
                if sv_fdy >= 0:  # turning onto -Y from From-Left-Wall, From-Right-Wall, or From-Entrance
                    for cand in ('View-To-Entrance', 'View-Center-To-Entrance'):
                        if cand in others and cand not in picked:
                            picked.append(cand)
                            break
                elif b.suffix == 'View-To-Entrance' and dest_xy[1] > near_thresh_m and 'View-Center-To-Entrance' in others:
                    picked.append('View-Center-To-Entrance')
                # 2. Close threshold view when trajectory reaches the entrance wall / exit door
                if (dest_xy[1] <= near_thresh_m or (is_door and dest_xy[1] <= 0.35 * d)):
                    if 'View-By-Entrance' in others and 'View-By-Entrance' not in picked:
                        picked.append('View-By-Entrance')
            elif wall == 'far':
                if sv_fdy <= 0:
                    for cand in ('View-From-Entrance', 'View-Center-To-Far'):
                        if cand in others and cand not in picked:
                            picked.append(cand)
                            break
                elif b.suffix == 'View-From-Entrance' and dest_xy[1] < d - near_thresh_m and 'View-Center-To-Far' in others:
                    picked.append('View-Center-To-Far')
                if (dest_xy[1] >= d - near_thresh_m or (is_door and dest_xy[1] >= 0.65 * d)):
                    if 'View-By-Far-Wall' in others and 'View-By-Far-Wall' not in picked:
                        picked.append('View-By-Far-Wall')
            elif wall in ('right', 'left'):
                facing = ('View-From-Left-Wall', 'View-Center-To-Right') if wall == 'right' else (
                    'View-From-Right-Wall', 'View-Center-To-Left')
                if cand := next((c for c in facing if c in others and c not in picked), None):
                    picked.append(cand)
            if len(picked) >= MAX_EXTRA_TURN_REFS:
                break
        return picked[:MAX_EXTRA_TURN_REFS]

    # Outdoor streets and rooftop edge rigs: rank by heading alignment and target visibility ahead of the view camera.
    scored = []
    for s in others:
        vcx, vcy, vfx, vfy = view_camera(s, b.anchors)
        vn = math.hypot(vfx, vfy) or 1.0
        align = (vfx * hx + vfy * hy) / vn
        if align < 0.52:
            continue
        ahead = (dest_xy[0] - vcx * w) * vfx + (dest_xy[1] - vcy * d) * vfy > -0.5
        dist = math.hypot(dest_xy[0] - vcx * w, dest_xy[1] - vcy * d)
        scored.append((round(align, 2), ahead, -round(dist, 2), s))
    scored.sort(reverse=True)
    return [s for *_, s in scored[:MAX_EXTRA_TURN_REFS]]


def video_turn_refs(
    panel: dict,
    b: RoomBlocking | None,
    nxt: 'RoomBlocking | None',
    lookup,
) -> tuple[list[str], dict[str, str]]:
    """Compute (video_location_references, {slug: reveal_direction}) from actor trajectories and camera movement."""
    if not b or not b.anchors or 'room_m' not in b.anchors:
        return [], {}
    usable = usable_views(b.location, b.suffix, lookup)
    if len(usable) <= 1:
        return [], {}

    w, d = b.room_m
    _, _, sv_fdx, sv_fdy = view_camera(b.suffix, b.anchors)
    (cfx, cfy), (crx, cry) = _cam_horiz_basis(b)

    intent = ((panel.get('drama_requirements') or {}).get('movement_intent') or {})
    mtype = str(intent.get('type') or '').strip()
    traj = str(intent.get('target_trajectory') or '').strip()
    lac = str(panel.get('lights_and_camera') or '').strip()
    shots = [s for s in (panel.get('shots') or []) if isinstance(s, dict)]
    multi_shot = len(shots) > 1
    shots_text = ' '.join(f"{s.get('description', '')} {s.get('camera', '')}" for s in shots[1:])
    cam_blob = f'{mtype} {traj} {lac} {shots_text}'
    is_pullback = mtype == 'Dolly-out' or bool(_CAM_PULLBACK_RE.search(cam_blob))
    cam_dynamic = mtype in ('Pan', 'Truck', 'Dolly-out') or multi_shot or bool(_CAM_DYNAMIC_RE.search(cam_blob))

    # Each event: (origin_xy, dest_xy, human_landmark, is_door, is_pullback)
    events: list[tuple[tuple[float, float], tuple[float, float], str, bool, bool]] = []
    active_names = sorted((b.framed - b.hidden) or (set(b.poses) - b.hidden))
    solo = len(active_names) == 1
    near_thresh_m = min(_THRESHOLD_WALL_M, 0.30 * d)

    for name in active_names:
        pose = b.poses.get(name)
        if not pose:
            continue
        sx, sy = pose.metres(b.room_m)
        act_text = _actor_motion_text(panel, name, solo)
        has_loco = bool(_LOCOMOTION_RE.search(act_text))
        has_exit = bool(_EXIT_VERB_RE.search(act_text))
        matched_items: list[tuple[dict, bool]] = []

        for m in _TARGET_PREP_RE.finditer(act_text):
            tok = m.group(1).lower()
            if item := match_anchor(tok, b.anchors, strict=True):
                verb_prefix = m.group(0).lower()
                turn_only = verb_prefix.startswith(('turn', 'pivot', 'face', 'facing')) and not has_loco and not has_exit
                matched_items.append((item, not turn_only))

        if has_exit and not any(classify_object(it) in ('door', 'gate') for it, _ in matched_items):
            if door := _nearest_exit_door(b.anchors, (sx, sy), (w, d), act_text):
                matched_items.append((door, True))

        for item, is_move in matched_items:
            dx, dy = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
            step = math.hypot(dx - sx, dy - sy)
            is_door = classify_object(item) in ('door', 'gate')
            if not is_move and not cam_dynamic and not is_door:
                continue
            u, _, zp = project(b.camera, (dx, dy, pose.head_z))
            edge_or_out = zp <= 0.2 or u < 0.18 or u > 0.82
            turn_cos = ((dx - sx) * sv_fdx + (dy - sy) * sv_fdy) / step if step > 0.35 else 1.0
            approaches_thresh = (
                VIEW_CANONICAL.get(b.suffix, b.suffix) == 'View-From-Entrance'
                and not b.suffix.startswith('View-By-')
                and step >= 1.2
                and (dy <= near_thresh_m or dy >= d - near_thresh_m)
            )
            if cam_dynamic or is_door or has_exit or edge_or_out or (step >= 0.9 and turn_cos < _TURN_COS_THRESHOLD) or approaches_thresh:
                events.append(((sx, sy), (dx, dy), _human_anchor_name(item), is_door or has_exit, False))

        if nxt and nxt.location == b.location and (end_pose := nxt.poses.get(name)):
            ex, ey = end_pose.metres(b.room_m)
            step = math.dist((sx, sy), (ex, ey))
            if step > _MOVED_M:
                end_item = match_anchor(end_pose.anchor, b.anchors, strict=True) if end_pose.anchor else None
                is_door = bool(end_item and classify_object(end_item) in ('door', 'gate'))
                u, _, zp = project(b.camera, (ex, ey, end_pose.head_z))
                edge_or_out = zp <= 0.2 or u < 0.18 or u > 0.82
                turn_cos = ((ex - sx) * sv_fdx + (ey - sy) * sv_fdy) / step
                approaches_thresh = (
                    VIEW_CANONICAL.get(b.suffix, b.suffix) == 'View-From-Entrance'
                    and not b.suffix.startswith('View-By-')
                    and step >= 1.2
                    and (ey <= near_thresh_m or ey >= d - near_thresh_m)
                )
                if cam_dynamic or is_door or edge_or_out or (step >= 0.9 and turn_cos < _TURN_COS_THRESHOLD) or approaches_thresh:
                    events.append(((sx, sy), (ex, ey), _human_anchor_name(end_item), is_door, False))
            elif cam_dynamic:
                turn_gap = abs((end_pose.facing_deg - pose.facing_deg + 180) % 360 - 180)
                if turn_gap >= 55.0:
                    rad = math.radians(end_pose.facing_deg)
                    events.append(((sx, sy), (sx + math.sin(rad) * 3.0, sy - math.cos(rad) * 3.0), '', False, False))

    # Camera-driven targets (explicit pan/truck direction, off-frame visual_end anchor, or dolly-out pullback).
    if cam_dynamic:
        cam_xy = (b.camera.position[0], b.camera.position[1])
        for tok in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)+', f"{traj} {shots_text} {panel.get('visual_end') or ''}".lower()):
            if item := match_anchor(tok, b.anchors, strict=True):
                ax, ay = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
                az = float(item.get('z', 0.3)) * b.room_h
                if not on_frame(project(b.camera, (ax, ay, az))):
                    is_door = classify_object(item) in ('door', 'gate')
                    events.append((cam_xy, (ax, ay), _human_anchor_name(item), is_door, False))
        if _PAN_RIGHT_RE.search(cam_blob):
            events.append((cam_xy, (cam_xy[0] + crx * 4.0, cam_xy[1] + cry * 4.0), '', False, False))
        elif _PAN_LEFT_RE.search(cam_blob):
            events.append((cam_xy, (cam_xy[0] - crx * 4.0, cam_xy[1] - cry * 4.0), '', False, False))
        if is_pullback:
            events.append((cam_xy, cam_xy, '', False, True))

    chosen_suffixes: list[str] = []
    directions: dict[str, str] = {}
    for origin_xy, dest_xy, landmark, is_door, pull in events:
        via_x, _ = _cam_xz(b.camera, (dest_xy[0], dest_xy[1], CAMERA_HEIGHT_M))
        via_side = 'frame-right' if via_x >= 0 else 'frame-left'
        for s in _select_views_for_event(b, usable, origin_xy, dest_xy, is_door=is_door, is_pullback=pull):
            if s not in chosen_suffixes:
                chosen_suffixes.append(s)
                slug = f'{b.location}-{s}'
                directions[slug] = _describe_turn_reveal(
                    b, s, landmark=landmark, cam_dynamic=cam_dynamic, via_side=via_side
                )
            if len(chosen_suffixes) >= MAX_EXTRA_TURN_REFS:
                break
        if len(chosen_suffixes) >= MAX_EXTRA_TURN_REFS:
            break

    slugs = [f'{b.location}-{s}' for s in chosen_suffixes]
    return slugs, directions


def panel_video_turn_refs(
    panel: dict,
    scene: dict | None,
    lookup,
    aspect: str = '9:16',
    nxt_panel: dict | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Return (slugs, {slug: reveal_direction}) for one panel, honouring stored metadata or computing on the fly."""
    stored = panel.get('video_location_references')
    stored_dirs = dict(panel.get('video_location_directions') or {})
    b = None
    if isinstance(stored, list) and stored:
        primary = set(panel.get('location_references') or [])
        slugs: list[str] = []
        for entry in stored:
            if isinstance(entry, dict):
                slug = str(entry.get('ref') or entry.get('name') or '').strip()
                if slug and entry.get('direction'):
                    stored_dirs.setdefault(slug, str(entry['direction']).strip())
            else:
                slug = str(entry or '').strip()
            if slug and slug not in primary and slug not in slugs:
                slugs.append(slug)
        missing = [s for s in slugs if not stored_dirs.get(s)]
        if missing:
            b = panel_blocking(panel, scene, lookup, aspect)
            if b:
                intent = ((panel.get('drama_requirements') or {}).get('movement_intent') or {})
                cam_blob = f"{intent.get('type') or ''} {intent.get('target_trajectory') or ''} {panel.get('lights_and_camera') or ''}"
                cam_dyn = (intent.get('type') in ('Pan', 'Truck', 'Dolly-out')
                           or len(panel.get('shots') or []) > 1 or bool(_CAM_DYNAMIC_RE.search(cam_blob)))
                prefix = f'{b.location}-'
                for slug in missing:
                    if slug.startswith(prefix) and (suf := slug[len(prefix):]) in _VIEW_CAMERA:
                        stored_dirs[slug] = _describe_turn_reveal(b, suf, cam_dynamic=cam_dyn)
        return slugs[:MAX_EXTRA_TURN_REFS], stored_dirs

    if nxt_panel is None and scene and isinstance(scene.get('panels'), list):
        panels = scene['panels']
        for idx, cand in enumerate(panels):
            if cand is panel or (cand.get('panel_index') is not None and cand.get('panel_index') == panel.get('panel_index')):
                if idx + 1 < len(panels):
                    nxt_panel = panels[idx + 1]
                break
    b = panel_blocking(panel, scene, lookup, aspect)
    if not b:
        return [], {}
    nxt_b = panel_blocking(nxt_panel, scene, lookup, aspect) if nxt_panel else None
    return video_turn_refs(panel, b, nxt_b, lookup)


def scene_video_turn_refs(scenes: list[dict], lookup, aspect: str = '9:16') -> set[str]:
    """All extra turn view slugs referenced or derived across `scenes` (for `room_qa.used_views`)."""
    found: set[str] = set()
    for scene in scenes or []:
        panels = scene.get('panels') or []
        for idx, panel in enumerate(panels):
            nxt = panels[idx + 1] if idx + 1 < len(panels) else None
            slugs, _ = panel_video_turn_refs(panel, scene, lookup, aspect=aspect, nxt_panel=nxt)
            found.update(slugs)
    return found


def head_pitch(name: str, poses: dict, room_m) -> float:
    """Degrees, > 0 up: toward the head of the person this actor looks at (gaze_target), else level."""
    if (other := gaze_target(name, poses, room_m)) is None:
        return 0.0
    pose, target = poses[name], poses[other]
    dist = math.dist(pose.metres(room_m), target.metres(room_m))
    return math.degrees(math.atan2(target.head_z - pose.head_z, dist))


def _mannequin(name: str, pose: Pose, poses: dict[str, Pose], room_m, color=(0.5, 0.5, 0.5)) -> dict:
    """render3d.shapes.build_mannequin occupant for a pose; poses (everyone) give the head pitch toward a gaze target."""
    sx, sy = pose.metres(room_m)
    up = _face_up(pose)  # pitched to the sky, the head turned about so its crown keeps to the pillow
    yaw = _model_yaw(pose.facing_deg + 180 * up)
    return {'id': re.sub(r'[^a-z0-9]+', '-', name.lower()), 'color': color, 'hip': [sx, sy],
            'head': [sx, sy, pose.head_z],
            'yaw_pitch': [yaw, 90.0 if up else max(-_NECK_PITCH, min(_NECK_PITCH, head_pitch(name, poses, room_m)))
                          if name in poses else 0.0],
            'body_yaw': _model_yaw(pose.axis_deg), 'posture': pose.posture, 'seat_z': 0.45, 'floor_z': pose.floor_m,
            **({'animal': list(size)} if (size := animal_size_m(name)) else {})}


_EXTRA_GREY = (0.55, 0.55, 0.55)
_CAMERA_CLEAR_M = 0.6  # no extra drawn this close to the lens: it would fill the frame


def _extras(b: RoomBlocking) -> list[dict]:
    """Grey seated mannequins for the audience, none where the camera stands."""
    return [{'id': f'extra-{i}', 'color': _EXTRA_GREY, 'hip': [x, y], 'head': [x, y, floor + HEAD_Z['seated']],
             'yaw_pitch': [_model_yaw(deg), 0.0], 'body_yaw': _model_yaw(deg), 'posture': 'seated', 'seat_z': 0.45,
             'floor_z': floor}
            for i, (x, y, floor, deg) in enumerate(b.audience)
            if math.dist((x, y), b.camera.position[:2]) > _CAMERA_CLEAR_M]


def neighbour_line(b: RoomBlocking) -> str | None:
    """Who sits beside each seated actor in the raked rows: the same extras, the same empty seats, every panel."""
    if not b.audience:
        return None
    word = {'taken': 'an audience member', 'empty': 'an empty seat', 'aisle': 'the aisle'}
    blocks = [o for o in b.anchors.get('objects', []) if tiers(o)[0]]

    def inside(x: float, y: float) -> bool:
        return any(tier_of(o, x, y, b.room_m) is not None for o in blocks)

    lines = [f"{n} has {word[near[-1]]} on {n}'s left and {word[near[1]]} on {n}'s right"
             for n, p in b.poses.items() if p.posture == 'seated' and n not in b.hidden and inside(*p.metres(b.room_m))
             for near in [seating.neighbours(p.metres(b.room_m), seating.facing({'facing_degrees_y': p.facing_deg}),
                                             b.audience, inside)]]
    return f"Rows: the audience keeps its seats every panel; {'; '.join(lines)}." if lines else None


def _model_yaw(deg: float) -> float:
    """Anchor facing → model yaw (0 = +y)."""
    rad = math.radians(deg)
    return math.degrees(math.atan2(-math.sin(rad), -math.cos(rad)))


def sketch_width(b: RoomBlocking) -> float:
    """Sketch width over frame width: the open gate's, else blocking.sketch_width for this camera and location view."""
    return blocking.gate_width(b.aspect) if b.gate else blocking.sketch_width(b.aspect, b.camera.hfov, b.view_aspect)


def _chairs(b: RoomBlocking) -> list[dict]:
    """A chair under each drawn person seated off any seat (at a table whose chairs the plan keeps in its words, on a
    street, Sevens.07 S5): a seated mannequin over nothing reads as a fault."""
    def seatless(pose: Pose) -> bool:
        item = match_anchor(pose.anchor or '', b.anchors) if pose.anchor else None
        return pose.posture == 'seated' and pose.source != 'vehicle' and not pose.floor_m \
            and not (item and classify_object(item) in _SITTABLE)
    return [{'id': f"chair-{re.sub(r'[^a-z0-9]+', '-', name.lower())}", 'label': 'chair', 'category': 'chair',
             'x': pose.x, 'y': pose.y, 'z': 0.0, 'width_x': _CHAIR_M / b.room_m[0], 'depth_y': _CHAIR_M / b.room_m[1],
             'height_m': 0.9, 'facing_degrees_y': pose.facing_deg}
            for name, pose in b.poses.items() if name not in b.hidden and seatless(pose)]


_CHAIR_M = 0.45


def sketch_spec(b: RoomBlocking, max_px: int = 1024) -> dict:
    """One-view sketch spec (render3d.shapes.room_scenes): the room's objects, this panel's camera and a mannequin per actor."""
    zones = {z.get('id'): z for z in b.anchors.get('zones', [])}
    lost = [{'id': f"lost-{re.sub(r'[^a-z0-9]+', '-', name.lower())}", 'label': label, 'z': 0.0, 'width_x': 0,
             'depth_y': 0,  # sized by its kind
             **({'x': spot['x'], 'y': spot['y'], 'facing_degrees_y': spot['yaw']} if spot
                else {'x': zones[zone].get('x', 0.5), 'y': zones[zone].get('y', 0.5)})}
            for name, zone, label, spot in b.carried] + _chairs(b)
    spec = build_sketch_spec({**b.anchors, 'objects': [*b.anchors.get('objects', []), *lost]} if lost else b.anchors,
                             [], {}, outdoor=b.suffix in _OUTDOOR_VIEW_SUFFIXES)
    cam = b.camera
    fx, fy = cam.target[0] - cam.position[0], cam.target[1] - cam.position[1]
    n = math.hypot(fx, fy) or 1.0
    forward = (fx / n, fy / n)
    w, h = b.aspect
    scale = max_px / max(w, h)
    k = sketch_width(b)
    hfov = cam.hfov if k == 1 else math.degrees(2 * math.atan(math.tan(math.radians(cam.hfov) / 2) * k))
    band = {'frame_width_px': max(1, round(w * scale))} if k > 1 and not b.gate else {}  # unwidened: same cache keys
    colors = palette(b.cast or b.poses, drawn(b))
    mannequins = [_mannequin(name, pose, b.poses, b.room_m, srgb_hex_to_linear(colors[name][1]))
                  for name, pose in b.poses.items() if name not in b.hidden] + _extras(b)
    view = {'name': f'{b.location}-panel', 'suffix': b.suffix, 'position_m': list(cam.position),
            'target_m': list(cam.target), 'forward': list(forward), 'hfov_degrees': hfov, 'roll_degrees': b.roll,
            'width_px': max(1, round(w * scale * k)), 'height_px': max(1, round(h * scale)), **band,
            'mannequins': mannequins, 'clear_m': (clear := lens_clear_m(b)),
            **(_cut(spec['objects'], list(cam.position[:2]), forward, b.cut_back, (cam.position, cam.target, clear),
                    _CUT_PAST_WALL_M)
               if b.cut_back else {})}
    return {'room_m': spec['room_m'], 'objects': spec['objects'], 'outdoor': b.suffix in _OUTDOOR_VIEW_SUFFIXES,
            'views': [view], **{k: spec[k] for k in ('station_level_m', 'station_mass') if k in spec}}


def layer_spec(b: RoomBlocking, max_px: int = 1024) -> dict:
    """The mannequin layer's scene (blocking_sketch.layer_mode): the room and this panel's mannequins, seen from the
    location view's own camera — the one its PNG was rendered from — at that PNG's proportions."""
    spec = sketch_spec(b, max_px)
    view = build_sketch_spec(b.anchors, [f'{b.location}-{b.suffix}'], {},
                             outdoor=b.suffix in _OUTDOOR_VIEW_SUFFIXES)['views'][0]
    aspect = b.view_aspect or view['width_px'] / view['height_px']
    w, h = (max_px, round(max_px / aspect)) if aspect >= 1 else (round(max_px * aspect), max_px)
    spec['views'] = [{**view, 'name': f'{b.location}-layer', 'width_px': max(1, w), 'height_px': max(1, h),
                      'mannequins': spec['views'][0]['mannequins']}]
    return spec


def subject(panel: dict, b: RoomBlocking) -> str | None:
    """Whom the computed camera frames the shot on."""
    return _subject(panel, b.poses)


def _focus_person(panel: dict, poses: dict[str, Pose]) -> str | None:
    """The placed person the primary focus target names, or who holds the prop it names."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    if (holder := prop_holder(panel.get('state') or {}, primary)) in poses:
        return holder
    return person_named(primary, poses)


@functools.lru_cache(maxsize=64)
def _floor_cells(anchors_key: str) -> tuple[set, float, float] | None:
    """Floor cells a person reaches from inside the entrance door (room_plan's walk check), with the room size."""
    anchors = json.loads(anchors_key)
    spec = build_sketch_spec(anchors, [], {})
    w, d = anchors['room_m']
    door = next((o for o in spec['objects'] if o['category'] == 'door'
                 and room_plan._on_wall(*o['center_m'][:2], w, d)[0] == 'entrance'), None)
    if not door:
        return None
    obstacles = room_plan._obstacles(spec)
    return room_plan._reachable(obstacles, w, d, room_plan._inside_point(*door['center_m'][:2], w, d)), w, d


def _unreachable(anchors: dict, item: dict) -> bool:
    """No floor cell within reach of the anchor connects to the entrance; one up a level, of a flight's foot."""
    floor = _floor_cells(json.dumps(anchors, sort_keys=True))
    if not floor or not floor[0]:
        return False
    cells, w, d = floor

    def near_floor(obj: dict) -> bool:
        x, y = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
        hx, hy = (s / 2 for s in _footprint(obj, (w, d)))
        reach = room_plan.REACH_M + room_plan.BODY_M
        return any(max(0.0, abs((i + 0.5) * room_plan.CELL_M - x) - hx) ** 2
                   + max(0.0, abs((j + 0.5) * room_plan.CELL_M - y) - hy) ** 2 <= reach ** 2 for i, j in cells)

    x, y = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    if walkable_floor_m(item) is not None or up_a_level(item) or underfoot_m(x, y, anchors, (w, d)) > LEVEL_M:
        return not any(near_floor(o) for o in anchors.get('objects', []) if is_sloped(o))
    return not near_floor(item)


# where a motion goes, not what it peers across or passes (Sniper S2P7, S3P2)
_MOVE_TO = re.compile(r'\b(?:to|onto|into|reach(?:es|ing)?|cross(?:es|ing)?|down|up|along)\s+(?:the\s+)?\[([a-z0-9]+(?:-[a-z0-9]+)+)\]')


_FALL = re.compile(r'\b(?:fall|falls|fell|falling|tumbl\w*|plung\w*|topples?|crumples?)\b', re.I)


def move_targets(motion: str) -> list[str]:
    return _MOVE_TO.findall(motion or '')


UNFRAMED_FOCUS = 'is the focus but no camera'


def conflicts(panel: dict, b: RoomBlocking) -> list[tuple[str, str]]:
    """(person, message) for each intent this camera cannot honour: the focus or a must_show person not frameable,
    the focus covered by another body, a must_hide person every view shows, a move to an anchor nobody can walk to.
    Pass 1B, which places them and requests the view, retries with these."""
    out = []
    shot = (b.camera, b.note, b.cut_back, b.ots)
    who = _focus_person(panel, b.poses)
    for name in ([who] if who and who not in b.unseen else []) + [
            n for n in (panel.get('state') or {}).get('must_show') or [] if n in b.poses and n != who]:
        if not _shown(shot, b.poses, [name], b.room_m):
            out.append((name, f"{UNFRAMED_FOCUS if name == who else 'is in must_show but no camera'} on "
                              f'{b.location}-{b.suffix} frames them: place them where the view sees them, or name '
                              'another view in camera_position'))
    if who and who not in b.unseen and _shown(shot, b.poses, [who], b.room_m):
        if blockers := _blocked_by(b.camera.position, _head(b.poses[who], b.room_m),
                                     {n: p for n, p in b.poses.items() if n not in b.hidden and n != b.ots},
                                     b.room_m, who):
            out.append((who, f"is the focus but {', '.join(blockers)} covers their head from every camera tried: "
                             'move one of them or name another view in camera_position'))
    out += [(n, 'is in must_hide but every view of the place that frames the shot shows them: place them out of '
                'its sight or behind someone') for n in sorted(b.unseen & set(b.poses))
            if not is_aerial(panel) and _shown(shot, b.poses, [n], b.room_m)]
    if VIEW_CANONICAL.get(b.suffix, b.suffix) == 'View-From-Entrance':
        for a in (panel.get('state') or {}).get('actors') or []:
            for anchor in move_targets(a.get('motion_action')):
                if (item := match_anchor(anchor, b.anchors, strict=True)) and _unreachable(b.anchors, item):
                    out.append((a.get('name', ''), f'moves to [{anchor}], which no walkable floor reaches'))
    if level := b.anchors.get('station_level_m'):  # no stairs between the levels are modelled
        for a in (panel.get('state') or {}).get('actors') or []:
            if (pose := b.poses.get(a.get('name'))) is None or _FALL.search(a.get('motion_action') or ''):
                continue  # a fall needs no stairs (Sniper S2P10)
            here = 'ground' if pose.floor_m < -level / 2 else 'station'
            for anchor in move_targets(a.get('motion_action')):
                item = match_anchor(anchor, b.anchors, strict=True)
                if item and (item.get('level') or 'station') != here:
                    out.append((a.get('name', ''), f"moves to [{anchor}] {'on the ground' if here == 'station' else 'up on the station'}"
                                                   f', {level:.0f} m from where they stand, with no stairs between'))
    return out


_CAMERA_ANCHOR_M = 2.5  # an anchor farther than this from the computed camera is not where it stands


_ABOVE_HEAD_M = 2.1  # an anchor hung with its underside this high is over the camera, never where it stands


def _overhead(item: dict, room_h: float) -> bool:
    """A ceiling anchor, or one hung clear above head height that no wall carries (a projector, a pendant)."""
    z, h = item.get('z'), item.get('height_m')
    return item.get('placement') == 'ceiling' or item.get('placement') != 'wall' and isinstance(z, (int, float)) \
        and float(z) * room_h - (float(h) if isinstance(h, (int, float)) else 0.0) / 2 > _ABOVE_HEAD_M


def _anchor_gaps(b: RoomBlocking) -> dict[str, float]:
    """Anchor id → metres from the computed camera to its footprint; overhead anchors are no camera place (Eagan:
    'cam@ceiling-led-panels', the grid over the whole room nearest every camera)."""
    (x, y, _), (w, d) = b.camera.position, b.room_m
    gap = {}
    for item in (*b.anchors.get('objects', []), *b.anchors.get('zones', [])):
        if item.get('id') and not _overhead(item, b.room_h):
            fx, fy = _footprint(item, b.room_m)
            gap[item['id']] = math.hypot(max(0.0, abs(x - float(item.get('x', 0.5)) * w) - fx / 2),
                                         max(0.0, abs(y - float(item.get('y', 0.5)) * d) - fy / 2))
    return gap


# text ending in a gaze clause: the anchor after it is looked at ('looking down from X' stands at X)
_GAZED = re.compile(r'\b(?:toward|towards|facing|looking|watching|aimed|past|beyond|background)\b'
                    r'(?:(?!\bfrom\b)[^,;:])*$', re.I)


def repoint_camera(panel: dict, b: RoomBlocking) -> None:
    """camera_position names the anchor nearest the computed camera, in place, where it named one far from it: a
    turned view kept 'near right-wall-steel-column' with the camera at the left wall (WWIMF S2P7), and the anchor
    block put the lens on a column 5.8 m ahead of it. A gaze target stays."""
    if not (gap := _anchor_gaps(b)):
        return
    near = min(gap, key=gap.get)
    text = panel.get('camera_position') or ''
    flat = text.lower().replace(' ', '-')
    ids = {i['id'] for i in (*b.anchors.get('objects', []), *b.anchors.get('zones', [])) if i.get('id')}
    named = sorted((at, -len(i), i) for i in ids if (at := flat.find(i)) >= 0)
    own = next(((at, i) for at, _, i in named if not _GAZED.search(text[:at])), None)
    if own and gap.get(own[1], math.inf) > _CAMERA_ANCHOR_M:  # an overhead anchor is never where it stands
        at, i = own
        panel['camera_position'] = text[:at] + near + text[at + len(i):]
    elif not named and b.turned:
        panel['camera_position'] = f'near {near}'


_ANGLE_TOKEN = {'Low-angle': 'low-angle', 'High-angle': 'high-angle', 'Dutch-angle': 'dutch-tilt',
                "Bird's-eye": 'overhead', "Worm's-eye": 'low-angle'}
# a header line Pass 2 wrote, placeholder brackets and all ('[MS] [53]mm [low-angle] cam@near exit-door')
_HEADER_LINE = re.compile(r'^(?:\[SCALE\]\s*)?\[?(?:ECU|CU|MCU|MS|MWS|WS|XWS|Macro)\]?\s+\[?\d{1,3}\]?\s*mm\b|cam@', re.I)


def camera_header(panel: dict, b: RoomBlocking) -> str:
    """The visual_start/end first line from the computed camera: scale, lens, angle and the anchor it stands at.
    Pass 2 writes no geometry on blocked panels; the video prompt reads its lens from this line."""
    drama = panel.get('drama_requirements') or {}
    scale = {'Macro': 'ECU', 'FEET': 'CU', 'HANDS': 'ECU'}.get(s := drama.get('shot_scale') or b.scale, s)
    gap = _anchor_gaps(b)
    at = f' cam@{min(gap, key=gap.get)}' if gap else ''
    return f"{scale} {equivalent_focal_mm(b.camera)}mm {_ANGLE_TOKEN.get(drama.get('camera_angle'), 'eye-level')}{at}"


def with_header(text: str, header: str) -> str:
    """The text with its first line the header: Pass 2's own header replaced, else the header prepended."""
    lines = text.strip().splitlines()
    return '\n'.join([header, *(lines[1:] if lines and _HEADER_LINE.search(lines[0]) else lines)])


def _car_shot(panel: dict, scene: dict, lookup, aspect: str, cast: dict | None = None) -> None:
    """A car panel follows its seat camera (vehicle_geometry.panel_blocking), as a room panel follows its view:
    - the interior view is the one the camera looks along; only an Interior reference is replaced, an Exterior one is
      Pass 2's choice for a camera outside (interiors became the mirror-back and behind-the-rear-seat views);
    - a seated person the block says not to draw is out of frame, out of `references`, and their ACTOR lines leave
      visual_start/visual_end: an older block drew the over-the-shoulder owner as a 'foreground shoulder' the lens
      never shows, and the render drew him and widened a CU to an MS to fit him (Billionaire-fresh S2P4);
    - given the cast, a rider the panel stows as cargo sits in a free seat (vehicle_geometry.seated_riders) and a driver
      sits at a free wheel of a car that drives (vehicle_geometry.seat_driver);
    - every occupant the block draws is in `references` (a driver at the frame edge too)."""
    if cast is not None:
        if base := vehicle_geometry.vehicle_base(panel, scene, cast.get):
            vehicle_geometry.seated_riders(panel.get('state', {}).get('actors', []), cast, ' '.join(
                str((scene or {}).get(k) or '') for k in ('initial_disposition', 'scene_instructions')), base)
        vehicle_geometry.seat_driver(panel, scene, cast)
    if not (b := vehicle_geometry.panel_blocking(panel, scene, lookup, aspect)):
        for field in ('visual_start', 'visual_end'):  # no seat camera: Pass 2's header, its placeholder brackets out
            if (lines := (panel.get(field) or '').splitlines()) and _HEADER_LINE.search(lines[0]):
                panel[field] = '\n'.join([re.sub(r'[\[\]]', '', lines[0]), *lines[1:]])
        return
    b = with_street(b, panel, scene, lookup)
    refs = panel.get('location_references') or ([b.view] if b.street else [])
    if refs and refs[0].endswith(('-Interior-From-Entrance', '-Interior-To-Entrance')) and refs[0] != b.view:
        refs = [b.view, *refs[1:]]
    if b.street and refs:  # its PNG is the render's picture of what the windows show
        refs = [refs[0], *(r for r in refs[1:] if not r.startswith(f'{b.street.place}-View-')), b.street.view]
    if refs:
        panel['location_references'] = refs
    seated, hidden, gone = {o.name for o in b.occupants}, set(b.hidden), set()
    belted = {o.name for o in b.occupants if o.seat in BELTED_SEATS}
    tokens, heads = vehicle_geometry.profile_tokens(b), {}
    for actor in panel.get('state', {}).get('actors', []):
        if (key := actor.get('visual_ref') or actor.get('name')) in seated:
            actor['in_frame'] = key not in hidden
            names = {n for n in (actor.get('name'), actor.get('visual_ref')) if n}
            if key in hidden:
                gone |= names
            elif key in tokens:
                heads.update(dict.fromkeys(names, (tokens[key], key in belted)))
            if key not in hidden and actor.get('visual_ref') and (actor.get('implied_driver') or lookup(key)) \
                    and key not in (refs := panel.setdefault('references', [])):
                refs.append(key)  # whoever the block draws: the driver at the frame edge too (Sevens S2P2)
    if gone:
        panel['references'] = [r for r in panel.get('references') or [] if r not in gone]
    for actor in panel.get('state', {}).get('actors', []):
        if (actor.get('visual_ref') or actor.get('name')) in seated:
            _in_cabin(actor)
    header = car_header(panel, b)
    for field in ('visual_start', 'visual_end'):
        if text := panel.get(field):
            text = '\n'.join(_seated_line(line, heads) for line in text.splitlines()
                             if line.split(':', 1)[0].strip() not in gone)
            panel[field] = with_header(_ANCHOR_REF.sub(_unbracket, text), header)


# A car has no anchors: a place id in a car panel is the street its windows show, where Pass 1B stood the camera and
# seated people (Billionaire S1: 'cam@[right-bus-shelter-30m]', 'rear seat at [station-double-arm-lantern], 1.2m
# toward [behind-end-building-facade]'), beside the VEHICLE BLOCKING's own camera and seats.
_ANCHOR_REF = re.compile(r'\[([a-z0-9]+(?:-[a-z0-9]+)+)\]')
_ANCHOR_CLAUSE = re.compile(r',?\s*(?:(?:about\s+)?[\d.,]+\s*c?m\s+)?(?:at|near|by|beside|behind|toward|towards|'
                            r'away from|from)\s+\[[a-z0-9-]+\](?:\s+from\s+[\w-]+)?', re.I)


def _unbracket(m: re.Match) -> str:
    return m[1].replace('-', ' ')


def _in_cabin(actor: dict) -> None:
    """A seated occupant's text without the street's anchors: the seat says where they are and which way their body
    faces (prompts.CAR_SEATED), a window landmark they look at stays as words."""
    actor.pop('chest_direction', None)
    if actor.get('position'):
        actor['position'] = _ANCHOR_CLAUSE.sub('', actor['position']).strip(' ,')
    for key in ('gaze_target', 'head_direction'):
        if actor.get(key):
            actor[key] = _ANCHOR_REF.sub(_unbracket, actor[key])


def car_header(panel: dict, b) -> str:
    """The visual_start/end first line from the seat camera, as `camera_header` from a room's: Pass 2's own named a
    street anchor and a lens of its choosing (19–172 mm in one car scene), and the video prompt reads its lens."""
    drama = panel.get('drama_requirements') or {}
    scale = {'Macro': 'ECU', 'FEET': 'CU', 'HANDS': 'ECU'}.get(s := drama.get('shot_scale') or b.scale, s)
    return (f"{scale} {equivalent_focal_mm(b.camera)}mm {_ANGLE_TOKEN.get(drama.get('camera_angle'), 'eye-level')} "
            f"cam@{b.shot}")


_PROFILE_TOKEN = re.compile(r'\b(?:FRONTAL|3Q-FRONT|SIDE|3Q-REAR|BACK)(?=\s*→)')
_CHEST = re.compile(r'chest->\[?[^,\]]*\]?')


def _seated_line(line: str, heads: dict[str, tuple[str, bool]]) -> str:
    """An ACTOR line of a seated occupant with the block's PROFILE token and, belted, the chest square to the hood: a
    front seat faces it (prompts.CAR_SEATED); Pass 2 wrote '3Q-REAR, chest->rear-left-seat' for a head the block had
    in profile. A rear passenger's chest stays as written."""
    if (head := heads.get(line.split(':', 1)[0].strip())) is None:
        return line
    line = _PROFILE_TOKEN.sub(head[0], line, count=1)
    return _CHEST.sub('chest->windshield', line, count=1) if head[1] else line


ANNOTATE_PASSES = 4  # a pass writes the widened scale, in_frame and the turned view: inputs of the next pass's blocking


def _shots(scenes: list[dict]) -> list:
    return [(p.get('location_references'), scale_of(p), [a.get('in_frame') for a in p.get('state', {}).get('actors', [])])
            for s in scenes for p in s.get('panels', [])]


def annotate(scenes: list[dict], lookup, aspect: str = '9:16', cast: dict | None = None) -> dict:
    """Write resolved actor `pos`, the derived camera and the computed visual_disposition onto anchored panels, in place.

    Camera fields: camera_x/y/z (normalized, corrected when they contradicted the view), camera_look_x/y/z,
    camera_hfov. Returns {'panels', 'placed', 'in_frame', 'camera_fixed': [(scene, panel, turn)],
    'conflicts': [(scene, panel, person, message)]} (see conflicts()).

    Passes repeat until views, scales and in_frame stop changing, so the stored view is the one panel_blocking computes
    from the stored panel at render time (an ECU widened to a CU is then turned to the face: Learning S4P11)."""
    fixed = []
    for _ in range(ANNOTATE_PASSES):
        before = _shots(scenes)
        stats = _annotate_pass(scenes, lookup, aspect, cast)
        fixed += [f for f in stats['camera_fixed'] if f not in fixed]
        if _shots(scenes) == before:
            break
    else:
        logger.warning(f"    ⚠️  blocking did not settle in {ANNOTATE_PASSES} passes; renders may warn of a stored view")
    return stats | {'camera_fixed': fixed}


def _frame_focus(panel: dict) -> dict | None:
    """The focus person is in frame whatever Pass 1A flagged, unless hidden: Sevens.07 S6P2 focused the Swordsman,
    framed only the Netman, and the MS lens stood over the Swordsman's head; the episode failed (UNFRAMED_FOCUS).
    The actor turned, if any."""
    state = panel.get('state') or {}
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    hidden = set(state.get('must_hide') or [])
    actors = {a.get('name'): a for a in state.get('actors') or [] if a.get('name') not in hidden}
    if (who := person_named(primary, actors)) and not actors[who].get('in_frame'):
        actors[who]['in_frame'] = True
        return actors[who]
    return None


def _annotate_pass(scenes: list[dict], lookup, aspect: str, cast: dict | None) -> dict:
    stats = {'panels': 0, 'placed': 0, 'in_frame': 0, 'camera_fixed': [], 'conflicts': []}
    for scene in scenes:
        panels = scene.get('panels', [])
        for panel in panels:
            panel.pop('screen_directions', None)
            if not video_extra_turn_refs_enabled():
                panel.pop('video_location_references', None)
                panel.pop('video_location_directions', None)
            ground, medium = terrain(panel_view(panel, scene, lookup), lookup)
            if ground and medium == 'air':  # a street's: the video prompts' grounded physics stand
                panel.pop('terrain', None)
            else:
                panel['terrain'] = {'ground': ground, 'medium': medium}
            for actor in panel.get('state', {}).get('actors', []):
                actor.pop('pos', None)
                if actor.pop('out_of_shot', False):  # flags older annotate runs flipped: the story's own back
                    actor['in_frame'] = True
                if actor.pop('into_shot', False):
                    actor['in_frame'] = False
        authored = [_frame_focus(p) for p in panels]
        shots = [panel_blocking(p, scene, lookup, aspect) for p in panels]
        for panel, b, nxt, actor in zip(panels, shots, [*shots[1:], None], authored):
            if not b:
                if actor:  # no blocking frames them: the story's flag stands
                    actor['in_frame'] = False
                _car_shot(panel, scene, lookup, aspect, cast)
                continue
            state = panel['state']
            # the authored flags become the intent once, so in_frame can be derived and a re-run frames the same
            state.setdefault('must_show', sorted(a['name'] for a in state['actors'] if a.get('in_frame') and a.get('name')))
            stats['panels'] += 1
            refs = panel.get('location_references') or [panel_place(panel, scene)]
            if b.scale in _WIDER.values() and b.scale != scale_of(panel):  # widened to frame must_show
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{scale_of(panel)} → {b.scale}: frames {", ".join(sorted(b.framed))}'))
                panel['scale'] = b.scale
                if isinstance(panel.get('drama_requirements'), dict):
                    panel['drama_requirements']['shot_scale'] = b.scale
            if b.turned:  # a close shot turned to the subject's face, or a shot turned to whoever it frames
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{b.location}-{b.asked} {b.turned} → {b.suffix}'))
            if refs[0] != (view := f'{b.location}-{b.suffix}'):  # the requested or turned view is code's
                panel['location_references'] = [view, *refs[1:]]
            w, d = b.room_m
            actors = state['actors']
            for actor in actors:
                if actor.get('name') in b.poses:
                    actor['in_frame'] = actor['name'] in b.framed
            shown = {n for n, _ in b.prop_actions}
            for prop in state.get('props') or []:
                if prop.get('parallel_action'):
                    prop['in_frame'] = prop.get('name') in shown  # the video prompt's BACKGROUND MOTION reads it
            panel['visual_disposition'] = world_disposition(b, actors)
            if (car := riders_car(b)) and lookup(car[0]) \
                    and car[0] not in (named := panel.setdefault('references', [])):  # its picture goes to the render
                named.append(car[0])
            state['anchor_refs'] = sorted({*(p.anchor for p in b.poses.values() if p.anchor), *(a for _, a in b.props),
                                           *(i for i in re.findall(r'\[([a-z0-9-]+)\]', state.get('complete_disposition') or '')
                                             if match_anchor(i, b.anchors, strict=True))})
            if off := off_frame_fixtures(panel, b):  # the video prompt keeps them out (prompt_builder)
                state['off_frame_anchors'] = off
            else:
                state.pop('off_frame_anchors', None)
            turns = {} if is_aerial(panel) else frame_facings(panel, b)
            for actor in actors:
                actor.pop('frame_facing', None)
                if turn := turns.get(actor.get('name')):
                    actor['frame_facing'] = turn  # spells Pass 2's PROFILE token in render prompts
                stats['in_frame'] += bool(actor.get('in_frame'))
                if pose := b.poses.get(actor.get('name')):
                    actor['pos'] = pose.as_dict(b.room_m)
                    stats['placed'] += bool(actor.get('in_frame'))
            if is_aerial(panel):
                continue  # rendered from the text camera, so the eye-level view camera must not overwrite it
            stats['conflicts'] += [(scene.get('scene_id', scene.get('scene_local_id')), panel.get('panel_index'), *c)
                                   for c in conflicts(panel, b)]
            if lines := screen_directions(panel, b, nxt):
                panel['screen_directions'] = lines
            if video_extra_turn_refs_enabled():
                extra_slugs, extra_dirs = video_turn_refs(panel, b, nxt, lookup)
                if extra_slugs:
                    panel['video_location_references'] = extra_slugs
                    panel['video_location_directions'] = extra_dirs
                else:
                    panel.pop('video_location_references', None)
                    panel.pop('video_location_directions', None)
            (x, y, z), (tx, ty, tz) = b.camera.position, b.camera.target
            zs = camera_z_scale_m(b.room_h)
            # camera_z: the 3 m ladder, clamped; camera_z_m: the height (Sniper S3P2 read 1.0 as 'on the ceiling')
            panel.update(camera_x=round(x / w, 3), camera_y=round(y / d, 3), camera_z=round(min(1.0, z / zs), 3),
                         camera_z_m=round(z, 2), camera_look_x=round(tx / w, 3), camera_look_y=round(ty / d, 3),
                         camera_look_z=round(min(1.0, tz / zs), 3), camera_look_z_m=round(tz, 2),
                         camera_hfov=round(b.camera.hfov, 1))
            repoint_camera(panel, b)
            header = camera_header(panel, b)
            for field in ('visual_start', 'visual_end'):
                if panel.get(field):
                    panel[field] = stale_background(with_header(panel[field], header), b)
            # refs follow the framing: the image model drew a framed-out actor whose ref it was given (WWIMF S2P9)
            framed = [v for a in actors if a.get('in_frame') and (v := a.get('visual_ref')) and lookup(v)]
            # what the shot is about stays referenced: a creature or object no state lists (CRAB S4P3/P6: the crab
            # the point of view looks at never reached the image model)
            focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
            targets = [t for t in ((focus.get('primary_target'), focus.get('secondary_target'))
                                   if isinstance(focus, dict) else ()) if isinstance(t, str)]
            dropped = {*b.low_props, *({n for n, a in b.props if _far(b, a)} - set(targets)),
                       *(v for a in actors if a.get('name') in b.poses and not a.get('in_frame')
                         and (v := a.get('visual_ref')) not in framed)}
            people = {a.get('name') for a in actors}
            aimed = [t for t in targets if t not in people and lookup(t)
                     and t not in (panel.get('state') or {}).get('must_hide', ())]
            panel['references'] = [r for r in dict.fromkeys([*(panel.get('references') or []), *framed, *aimed])
                                   if r not in dropped]
    return stats
