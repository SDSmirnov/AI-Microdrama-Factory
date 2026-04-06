"""Which view of the place a panel is shot from."""
import logging
import math
import re

from lib.core.utils import ANCHOR_ID, ANCHOR_ID_BODY, VIEW_CANONICAL, anchor_token_spans, rooftop
from lib.studio.geometry import vehicle_templates
from lib.studio.geometry.blocking.blocking import scale_frame_m, scale_of
from lib.studio.geometry.blocking.camera_cues import (
    _camera_anchor_field, _is_profile_request, _is_rear_request, is_looked_at_anchor_mention, is_off_frame_mention,
)
from lib.studio.geometry.blocking.lens_clearance import _hides
from lib.studio.geometry.blocking.mannequins import _face_up, _head, gaze_target
from lib.studio.geometry.blocking.panel_props import _prop_claim_for_target
from lib.studio.geometry.blocking.room_model import _shoulder_of, _subject
from lib.studio.geometry.blocking.screen_inserts import (
    _FRONT_INSERTS, _TIGHT_SHORT_FOV, _insert_kind, _screen, _screen_point,
)
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.people_names import _name_ref, names_person, persons_named
from lib.studio.geometry.positions.prop_holders import holder_of
from lib.studio.geometry.positions.room_solids import match_anchor, solid_parts
from lib.studio.geometry.rooms.room_geometry import WALL_INSET_M
from lib.studio.geometry.views.view_catalog import ROOFTOP_EDGE_VIEWS
from lib.studio.geometry.views.view_geometry import (
    _VIEW_CAMERA, CUT_STATIONS, _is_wall_camera, _view_hfov, _view_rig, view_camera,
)

logger = logging.getLogger(__name__)

_TOWARD_VIEW = math.cos(math.radians(60))  # a named camera or a partner counts only within 60° of the view axis
_DIALOGUE_VIEW = -math.cos(math.radians(45))  # a dialogue close shot sees the face within 45° of frontal
_NAMED_STEP_M = 0.5  # a named camera steps this far off its anchor toward the subject
_LANDMARK_COS = math.cos(math.radians(40))  # a view keeps a looked-at landmark within 40° of its axis
_GROUP_REACH_M = 3.0  # a medium shot holds together the framed people this close to its subject
_GROUP_NAMED_REACH_M = 6.0  # ... and whom camera_position names this close: farther, they are its background


def _group(panel: dict, poses: dict[str, Pose], subject: str | None, room_m) -> list[str]:
    """The framed people a medium shot can hold together: within _GROUP_REACH_M of the subject (a crowd 12 m
    behind them is background, not part of the group), or within _GROUP_NAMED_REACH_M named by camera_position
    (Sevens S3P5: 'Stanton at the marble table, Janet opposite him, the waiter beyond' 4 m off framed the waiter over
    Stanton's shoulder, Janet's chair at the lens; Sevens S6P8: 'at the gladiator' named three, two 40 m off, and
    the MS backed off to a 40 m wide shot), or with them the primary target (Sevens S6P2: 'Swordsman and Netman'
    3.2 m apart was shot over Netman's shoulder at 0.6 m)."""
    if subject is None:
        return []
    here = poses[subject].metres(room_m)
    framed = [n for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and (n := a.get('name')) in poses]
    named = _framed_by_camera(panel, set(framed))
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    pair = set(persons_named(str(focus.get('primary_target') or ''), framed)) if isinstance(focus, dict) else set()
    return [n for n in framed if (gap := math.dist(poses[n].metres(room_m), here)) <= _GROUP_REACH_M
            or gap <= _GROUP_NAMED_REACH_M and (len(named) > 2 and n in named or len(pair) > 1 and n in pair)]


def _tight(panel: dict, poses: dict[str, Pose], scale: str, subject: str | None, room_m) -> bool:
    """A shot framed on one subject (a group MS frames the group)."""
    return bool(scale != 'WS' and subject and not (scale == 'MS' and len(_group(panel, poses, subject, room_m)) >= 2))


_POV_STEP_M = 1.0  # an anchor camera_position names this near the subject is where they stand, not what they look at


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
            or _is_rear_request(panel):
        # the anchor the look goes 'toward' first (Sniper S1P4 'from behind crawling across crawling-deck-zone …
        # toward left-party-edge' looked at the zone beside him), then the others in order
        tokens = ANCHOR_ID.findall(text)
        toward = re.findall(rf'\btowards?\s+(?:the\s+)?\[?({ANCHOR_ID_BODY})', text)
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
    if _face_up(up := poses[subject]) or up.face_down:
        # shot across the body (face up: from above), from the room's side of it (a bed's other side is its wall): past the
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
    if along(suffix) <= (_DIALOGUE_VIEW if talk and not _is_profile_request(panel)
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
        claim = _prop_claim_for_target(panel, str(text or ''))
        if claim and (claim.holder in actors or claim.wearer in actors) \
                or holder_of(panel.get('state') or {}, str(text or ''), actors):
            continue
        item = match_anchor(str(text or ''), anchors, strict=True)
        if item and (item.get('id') == pose.anchor or math.dist(
                (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d), mark) < 0.5):
            return True
    text = panel.get('camera_position') or ''
    if not _is_rear_request(panel):
        return False
    sx, sy = pose.metres((w, d))
    anchor = _camera_anchor_field(panel)
    for token in ([anchor] if anchor else ANCHOR_ID.findall(text.lower())):
        if item := match_anchor(token, anchors, strict=True):
            cx, cy = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
            return (sx - cx) * (mark[0] - sx) + (sy - cy) * (mark[1] - sy) > 0
    return False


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

    anchor = _camera_anchor_field(panel)

    def anchored():
        candidates = [(anchor, None)] if anchor else anchor_token_spans(text)
        for token, span in candidates:
            if span is not None and is_looked_at_anchor_mention(text, span):
                continue
            if item := match_anchor(token, anchors, strict=True):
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


_BARE_ID = re.compile(rf'(?<![\w-]){ANCHOR_ID_BODY}(?![\w-])')  # lower-case kebab: an anchor id, never a person


def _framed_by_camera(panel: dict, names: set[str]) -> set[str]:
    """People Pass 1B's camera_position puts in the frame: named, not as its POV nor 'out of frame' (Sevens S3P5:
    'Stanton at the marble table, Janet opposite him, the waiter beyond' — Pass 1A left Janet out, and the camera
    stood in her chair and showed him alone at the table). An anchor id names nobody: 'gladiatorials-arena-stands'
    is no Arena-Attendant (Sevens S6P4)."""
    text = _BARE_ID.sub(' ', panel.get('camera_position') or '')
    return {n for n in persons_named(text, names) if not _pov_of(n, text.lower())
            and not is_off_frame_mention(text, n)}


def _pov_of(name: str, text: str) -> bool:
    """camera_position puts the lens in this person's eyes ("Karlos's POV", "POV of Karlos", "through Karlos's
    eyes"). A bare mention lists who the frame holds: Pass 2's 'the writing-desk with American-Boy seated at it and
    Karlos beside him' took Karlos and English-Girl out of a WS they stood in (Pari S6P1)."""
    who = _name_ref(name)
    return bool(re.search(rf"{who}['’]s?\s+(?:pov|point\s+of\s+view|viewpoint|eyes?)\b"
                          rf"|\b(?:pov|point\s+of\s+view)\s+(?:of|from)\s+(?:the\s+)?{who}", text))
