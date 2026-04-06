"""The panel camera: distance, height, lens and aim for its scale and angle, and the 180-degree line."""
import logging
import math
import re

from lib.core.utils import ANCHOR_ID
from lib.studio.geometry.blocking.blocking import (
    Camera, equivalent_focal_mm, frame_fovs, is_aerial, orientation, part_shot, project, scale_frame_m, scale_of,
)
from lib.studio.geometry.blocking.camera_cues import _camera_anchor_field
from lib.studio.geometry.blocking.in_frame import _edge_of_frame, _seen
from lib.studio.geometry.blocking.lens_clearance import (
    _CUT_PAST_WALL_M, _blocked_by, _clear_view, _free_lens, _hollows, _solid_span, _struck, _unblock,
)
from lib.studio.geometry.blocking.mannequins import _CROWN_ABOVE_EYE_M, _face_up, _head, _linked, _part_z, gaze_target
from lib.studio.geometry.blocking.room_model import _RAISED_GROUP_M, _shoulder_of, _subject
from lib.studio.geometry.blocking.screen_inserts import (
    _FRONT_INSERTS, _TIGHT_SHORT_FOV, _insert_kind, _screen, _screen_camera,
)
from lib.studio.geometry.blocking.view_choice import (
    _LANDMARK_COS, _NAMED_STEP_M, _TOWARD_VIEW, _group, _panel_rig, _pov, _tight,
)
from lib.studio.geometry.blocking.window_shots import window_camera
from lib.studio.geometry.positions.spatial_claims import IN_VEHICLE
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.people_names import _name_ref, names_person
from lib.studio.geometry.positions.room_solids import match_anchor, solid_parts, solids, upper_sill_m
from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.room_geometry import CAMERA_HEIGHT_M, WALL_INSET_M, camera_z_scale_m
from lib.studio.geometry.rooms.flights import entrance_floor_m
from lib.studio.geometry.rooms.raked_floor import RING_TREAD_M, raked_floor_m, ring_share
from lib.studio.geometry.rooms.room_models import is_ring
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
from lib.studio.geometry.views.view_geometry import _is_wall_camera, view_camera

logger = logging.getLogger(__name__)

# camera_angle → height on the camera_z ladder (camera_z_scale_m); eye level is CAMERA_HEIGHT_M
_ANGLE_Z = {"Worm's-eye": 0.18, 'Low-angle': 0.3, 'High-angle': 0.8, "Bird's-eye": 0.95}
_FACE_TILT = math.tan(math.radians(35))  # steeper, a close high angle shows the crown and a low one the chin
_HIGH_ANGLES = ('High-angle', "Bird's-eye")
_OVER_HEADS_M = 1.5  # ... and this far over the highest person it frames
_CRANE_M = 12.0  # the highest a wide shot from above rises over a tall hall's floor
_WIDE_HFOV_MAX = 70  # a room view's fit-the-wall lens is too wide for a panel frame
_MIN_SHORT_FOV = 8.0  # the longest lens a tight shot gets (≈ 170 mm full-frame on the short side)
# Short-side lens per tight scale (≈ 35/45/50/70 mm full-frame); the camera dollies to fit scale_frame_m.
_GROUP_NEAR_M = 1.0  # a group MS keeps its nearest person this far from the lens
_OTS_REACH_M = 1.3  # a partner this close to the subject, on the camera side, frames an over-the-shoulder
_OTS_GAZE_REACH_M = 2.2  # ... and the person the subject looks at, this close (social distance, across a table)
_OTS_DEEP_REACH_M = 8.0  # ... and a deep-focus partner this close: the Groom 4 m behind the Bride; 40 m off, a speck
# (behind the partner, aside of them) tried until their shoulder is in the frame: a 9:16 close shot is too narrow for
# the first, which a wide frame takes (Sevens.07 S5P6: a CU 13° wide, the shoulder 24° off its axis)
_OTS_STEPS = [(back, side) for back in (0.55, 0.75, 0.95, 1.2, 1.5) for side in (0.25, 0.2, 0.15)]
_OTS_FACE_M = 0.14  # ... whose head the line to the subject passes this far off: a head's half and a little
_OTS_SHOULDER_DROP_M = 0.15  # an over-the-shoulder lens stands this far below the partner's eyes
_SEATED_EYE_M = 1.2
_MAX_NAMED_LENS_MM = 100  # a named camera that would need a longer lens is too far for the shot: dolly instead
_FULL_BODY_M = 2.0  # a standing person with headroom: a wide shot backs off until the nearest one fits the frame
_WIDE_FIT_MAX = 90.0  # Sniper S4P1: 70° lost the hero
_WIDE_MARGIN_DEG = 6.0
_LONG_WIDE_M = 15.0  # Sniper S2P7: 46 m at 33 mm
_POV_BACK_M, _POV_SIDE_M = 0.7, 0.3  # a point-of-view camera: behind the subject's head, beside their shoulder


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
    hfov, vfov = frame_fovs(hfov, aspect, 'h')
    if near <= _LONG_WIDE_M:  # its own tilt, unless someone low beside the lens falls under the frame (Prize S7P10)
        low = min((h[2] - pos[2]) / max(0.1, math.dist(pos[:2], h[:2]) * math.cos(math.radians(off - (lo + hi) / 2)))
                  for h, off in zip(heads, offs))
        tilt = math.atan(low) + math.radians(vfov) / 2 * (1 - 2 * _HEAD_MARGIN)
        tz = min(camera.target[2], pos[2] + math.tan(tilt) * reach)
    return Camera(pos, (pos[0] + math.sin(a) * reach, pos[1] + math.cos(a) * reach, tz), hfov, vfov)


# a single's sightline passes no nearer another head, unless that head is this near the subject's (an embrace): over
# the partner's crown on a couch, it filled the bottom third of a CU and an ECU's mouth (Shekley S8P3, S8P10)
_HEAD_CLEAR_M = 0.3

_HEADROOM_M = 0.27  # frame top over the eyes: head top + air (Sniper S4P4 cut the head)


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


def _toward(origin, target, forward, min_dist: float = 0.5) -> bool:
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    n = math.hypot(dx, dy)
    return n > min_dist and (dx * forward[0] + dy * forward[1]) / n >= _TOWARD_VIEW


_OVER_SILL_M = 0.5  # a lens at a window up a facade
_LENS_OFF_FLOOR_M = 0.1


def _face_height(z: float, face_z: float, run: float, angle: str | None, floor: float) -> float:
    """A close face shot's lens height `run` metres from the face, a low or high angle held to _FACE_TILT (Sevens.07
    S2P6: 0.85 m over a face 0.4 m away) and over the `floor` (Prize S3P5: 0.3 m under a prone man's)."""
    most = run * _FACE_TILT if angle in ('Low-angle', 'High-angle') else math.inf
    return max(floor + _LENS_OFF_FLOOR_M, face_z + max(-most, min(most, z - face_z)))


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
    anchor = _camera_anchor_field(panel)
    for token in ([anchor] if anchor else ANCHOR_ID.findall(text.lower()) or [text]):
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
        if anchor:
            at = text.lower().find(anchor)
            before = text[:at] if at >= 0 else text
        else:
            before = text if token == text else text[:text.lower().find(token)]
        seated = IN_VEHICLE.search(text) or re.search(r'\b(?:seated|sitting)\b', before, re.I)
        x, y = ax + dx / n * step, ay + dy / n * step
        if sill := upper_sill_m(item, anchors):  # from that window, whatever camera_angle: it looks down
            return x, y, sill + _OVER_SILL_M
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
    table, or a deep-focus partner: Sevens S6P10 stood the lens at a tunnel 40 m from the archer) and on the camera
    side of them."""
    sx, sy, _ = _head(poses[subject], room_m)
    partner = gaze_target(subject, poses, room_m)
    near = [(math.dist(_head(p, room_m)[:2], (sx, sy)), n) for n, p in poses.items()
            if n != subject and not p.past and not _linked(p, poses[subject], n, subject)]
    near = [(dist, n) for dist, n in near
            if dist < (_OTS_DEEP_REACH_M if n in deep else _OTS_GAZE_REACH_M if n == partner else _OTS_REACH_M)
            and _toward(_head(poses[n], room_m), (sx, sy), forward, min_dist=0.05)]
    return min(near)[1] if near else None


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


_BY_CAR_M = 0.5  # a car's middle this far off the line of two standing at it lies on one side of it


def _line_side(a: str, b: str, poses: dict[str, Pose], room_m) -> tuple[float, float]:
    """Unit normal of the line of action between two people, toward the entrance camera's side (anchor point
    (0.5, 0): the master side, the same room point for every shot). The pair is ordered by name, so a shot and
    its reverse stand on one side of the line and neither crosses it. Two at a car's flank are filmed from the side
    away from it: the entrance's may be through the car, and the shots that clear it would cross the line."""
    (ax, ay), (bx, by) = (poses[name].metres(room_m) for name in sorted((a, b)))
    lx, ly = bx - ax, by - ay
    n = math.hypot(lx, ly) or 1.0
    nx, ny = -ly / n, lx / n  # left of a→b
    side = nx * (room_m[0] / 2 - ax) + ny * (0 - ay)
    if car := poses[a].car_at or poses[b].car_at:
        off = nx * (ax - car[0] * room_m[0]) + ny * (ay - car[1] * room_m[1])
        side = off if abs(off) >= _BY_CAR_M else side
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


_BACK_COS = 0.5  # the lens looks within 60° of the way someone faces


def _back_to(camera: Camera, pose: Pose, room_m) -> bool:
    """The lens sees this person's back."""
    (x, y), rad = pose.metres(room_m), math.radians(pose.facing_deg)
    dx, dy = x - camera.position[0], y - camera.position[1]
    return dx * math.sin(rad) - dy * math.cos(rad) > _BACK_COS * math.hypot(dx, dy)


_OVER_SOLID_M = 0.2
_OVER_SOLID_PITCH = math.tan(math.radians(40))
_OVER_SOLID_TOP_M = 2.5  # a lens held over a solid reaches this high; a taller one (a lamppost) the cut takes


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


_AERIAL_GROUND_M = 20.0  # an aerial frame holds at least this much ground across its short side: the action and its place
_AERIAL_MARGIN_M = 3.0
_AERIAL_FOV = 45.0
_AERIAL_PITCHES = (45, 60, 75)  # a helicopter's look down, steeper when a roof or a crown stands in it
_STRAIGHT_DOWN_DEG = 88  # not quite 90: the frame's up stays the view's heading
_STRAIGHT_DOWN = re.compile(r"\b(?:straight down|top[- ]down|bird'?s[- ]eye|directly (?:above|over|overhead))\b", re.I)


def aerial_camera(panel: dict, suffix: str, held: list[Pose], room_m, aspect: tuple[int, int], anchors: dict) -> Camera:
    """An outdoor shot from the air along the view's heading, the people held and the ground about them: a bird's-eye
    angle straight down, a helicopter's or drone's look slanted, steeper where a solid hides someone."""
    _, _, fx, fy = view_camera(suffix, anchors)
    heads = [_head(p, room_m) for p in held] or [(room_m[0] / 2, room_m[1] / 2, 0.0)]
    across, along = ([h[0] * ux + h[1] * uy for h in heads] for ux, uy in ((fy, -fx), (fx, fy)))
    a, b = (min(across) + max(across)) / 2, (min(along) + max(along)) / 2
    aim = a * fy + b * fx, b * fy - a * fx, 0.0
    fovs = frame_fovs(_AERIAL_FOV, aspect, 'short')
    dist = max((max(_AERIAL_GROUND_M if fov == min(fovs) else 0.0, max(v) - min(v) + 2 * _AERIAL_MARGIN_M)
                / 2 / math.tan(math.radians(fov) / 2)) for fov, v in zip(fovs, (across, along)))
    down = (panel.get('drama_requirements') or {}).get('camera_angle') == "Bird's-eye" \
        or _STRAIGHT_DOWN.search(panel.get('camera_position') or '')
    blocks = solids(anchors, room_m, glass=False)

    def fly(pitch: float) -> Camera:
        run, up = dist * math.cos(math.radians(pitch)), dist * math.sin(math.radians(pitch))
        return Camera((aim[0] - fx * run, aim[1] - fy * run, up), aim, *fovs)

    def hides(camera: Camera) -> bool:
        z = camera.position[2]
        return any((span := _solid_span(h, camera.position, box)) and min(h[2] + (z - h[2]) * t for t in span) < box[5]
                   for h in heads for box in blocks)

    if down:
        return fly(_STRAIGHT_DOWN_DEG)
    return next((c for p in _AERIAL_PITCHES if not hides(c := fly(p))), fly(_AERIAL_PITCHES[-1]))


def panel_camera(panel: dict, suffix: str, poses: dict[str, Pose], room_m, room_h: float,
                 aspect: tuple[int, int], anchors: dict | None = None) -> tuple[Camera, str | None, float, str | None]:
    if anchors and is_aerial(panel) and suffix in _OUTDOOR_VIEW_SUFFIXES:
        held = [poses[a['name']] for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and a.get('name') in poses]
        return aerial_camera(panel, suffix, held, room_m, aspect, anchors), None, 0.0, None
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
    ceiling = math.inf if suffix in _OUTDOOR_VIEW_SUFFIXES else room_h - 0.2  # the open air has none
    framed_poses = [poses[a['name']] for a in panel.get('state', {}).get('actors', [])
                    if a.get('in_frame') and a.get('name') in poses]
    if tight:
        aim = _head(poses[subject], room_m, _aim_drop(panel, poses[subject], scale, aspect))
    else:
        heads = [_head(p, room_m, 0.3) for p in framed_poses] or [(x + fdx, y + fdy, z)]
        aim = tuple(sum(c) / len(heads) for c in zip(*heads))
    group_width, raised = None, False
    if not tight and scale == 'MS' and len(group := [poses[n] for n in _group(panel, poses, subject, room_m)]) >= 2:
        # the group, not the background people farther off
        heads = [_head(p, room_m, 0.3) for p in group]
        aim = tuple(sum(c) / len(heads) for c in zip(*heads))
        spread = [p.metres(room_m)[0] * fdy - p.metres(room_m)[1] * fdx for p in group]  # along the view's right
        group_width = max(spread) - min(spread) + 1.2
        # a group up off the ground (a wire, a stage) is shot from its own height, as a close shot is: from the stands
        # the lens looked 5 m up at the high-wire duel with an 84° lens (Sevens S6P11)
        raised = min(p.floor_m for p in group) > _RAISED_GROUP_M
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
    # someone outside: the lens stands where the window opens on them, not down the view's axis (Doppelganger S2P4)
    held = [subject] if tight else sorted(framed_names & poses.keys())
    if anchors and any(poses[n].past for n in held):
        lens = _TIGHT_SHORT_FOV.get(scale, _TIGHT_SHORT_FOV['MS'])
        for names in dict.fromkeys((tuple(held), tuple(n for n in held if poses[n].past))):
            if camera := window_camera(list(names), poses, (fdx, fdy), room_m, room_h, aspect, anchors, lens,
                                       scale_frame_m(scale, aspect) if tight else None):
                return camera, None, 0.0, None
    # 'at cobblestone-roadway, over Fortunato's shoulder': the shoulder is the camera, not the anchor (Amontillado S1P9)
    shoulder = tight and any(re.search(rf"\bover\s+(?:the\s+)?{_name_ref(n)}'s\s+(?:left\s+|right\s+)?shoulders?\b",
                                       (panel.get('camera_position') or '').lower())
                             for n in framed_names - {subject} if n in poses)
    # a close shot's height from the subject's own eye, camera_angle as its offset from eye level on the same ladder
    # (a seated or raised subject gets the same tilt); lying, from above, unless on the stomach. A named camera at standing height looked
    # 50° down at a girl lying on the sand for an 'Eye-level' CU (Learning S4P4)
    lift = _ANGLE_Z[angle] * camera_z_scale_m(room_h) - CAMERA_HEIGHT_M if angle in _ANGLE_Z else 0.0
    from_above = tight and (part_shot(panel) or poses[subject].posture == 'lying' and not poses[subject].carried_by
                          and not poses[subject].prone)
    close_z = aim[2] + (0.6 if from_above else lift) if tight else z
    if raised:
        close_z = aim[2] + 0.3 + lift
    named = _named_camera(panel, anchors, room_m, aim, (fdx, fdy), close_z, None if tight or raised else floor) \
        if anchors and not shoulder else None
    if named and tight and not from_above and named[2] - close_z < HEADROOM_M:  # one up at a window stays there
        named = (*named[:2], _face_height(named[2], aim[2], math.dist(named[:2], aim[:2]), angle,
                                         poses[subject].floor_m))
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
        aside = 0.15 if math.cos(rad) * uy - math.sin(rad) * ux > 0.5 else 0.25
        short = _TIGHT_SHORT_FOV[scale]

        def behind(back: float, side: float) -> Camera:
            # no lower than a taller partner's shoulder: below it the lens looks through their torso
            pos = (min(w - 0.1, max(0.1, px - ux * back + ox * side)), min(d - 0.1, max(0.1, py - uy * back + oy * side)),
                   min(pz, max(aim[2] + 0.1, pz - _OTS_SHOULDER_DROP_M)))
            pos = _unblock(pos, aim, poses, room_m, room_h, subject)
            if anchors:  # a seated partner's chair back at the lens (the sketch struck it)
                pos = _free_lens(pos, aim, poses, room_m, anchors,
                                 lambda px, py: (min(w - 0.1, max(0.1, px)), min(d - 0.1, max(0.1, py))))
            fit = math.degrees(2 * math.atan(scale_frame_m(scale, aspect) * 1.4 / 2 / math.dist(pos, aim)))
            if ots in deep and n > _OTS_GAZE_REACH_M and _focus_depth(panel) == 'Deep':
                fit = short * 1.4  # deep focus: the lens of the scale, the far subject small behind the shoulder
            # otherwise a long lens keeps the scale: a CU over a shoulder 4 m off is still a close-up (S2P5 rendered
            # the Groom full height with the scale's 35 mm and failed QA as 'wrong shot scale')
            return Camera(pos, aim, *frame_fovs(max(_MIN_SHORT_FOV, min(short * 1.4, fit)), aspect, 'short'))

        def holds(camera: Camera) -> bool:
            return bool(_seen(camera, poses, [ots], room_m) or _edge_of_frame(camera, poses[ots], room_m))

        if holds(first := behind(0.55, aside)):
            return first, None, 0.0, ots
        for back, side in _OTS_STEPS:
            if side <= aside and holds(camera := behind(back, side)) \
                    and not _blocked_by(camera.position, aim, poses, room_m, subject, _OTS_FACE_M):
                return camera, None, 0.0, ots
        logger.info(f'    {ots}: the over-the-shoulder camera on {subject} loses their shoulder; framing {subject} alone')
        look = math.radians(poses[subject].facing_deg)
        if math.sin(look) * fdx - math.cos(look) * fdy > 0 and _faces(first, poses, [subject], room_m):
            return first, None, 0.0, None  # down the view's axis the lens would see the back of their head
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
        cz = min(ceiling, max(0.15, sum(h[2] for h in heads) / len(heads) + 0.3 + lift))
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
        # an animal's shot frames as much of its body as a person's of theirs, from outside it (Sevens S6P8: a rhino's
        # MS at a person's 1.6 m stood the lens in its flank)
        size = pose.animal
        frame = scale_frame_m(scale, aspect) * max(1.0, size[1] / _FULL_BODY_M) if size else scale_frame_m(scale, aspect)
        back = max(frame / 2 / math.tan(math.radians(short) / 2), size[1] / 2 + _GROUP_NEAR_M if size else 0.0)
        # a face to the sky from 45° above, over a nightstand at the bed's head (Shekley S3P4)
        cz = min(ceiling, max(close_z, target[2] + back)) if _face_up(pose) \
            else close_z if from_above else _face_height(close_z, target[2], back, angle, pose.floor_m)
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
        fit = math.degrees(2 * math.atan(frame / 2 / max(0.2, math.dist(pos, target))))
        hfov, vfov = frame_fovs(max(_MIN_SHORT_FOV, min(short, fit)), aspect, 'short')
    else:
        inside = 0 <= x <= w and 0 <= y <= d
        # a wide shot from above in a hall taller than the ladder's room rises with the hall, looking down at the
        # people: the 3 m ladder held a 'High-angle' 'crane' WS 2.4 m over an 18 m arena's sand (Sevens.07 S6P13)
        if crane := angle in _HIGH_ANGLES and room_h > camera_z_scale_m(room_h):
            z = floor + min(_CRANE_M, _ANGLE_Z[angle] * room_h)
            # over people up on a wire too, as far as the ceiling lets it (Sevens.07 S3P4: 8 m under the fighters)
            top = max((p.head_z for p in framed_poses), default=0.0)
            z = max(z, min(room_h - 0.3, top + _OVER_HEADS_M))
        hfov, vfov = frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h')
        pos = _stand_off((x, y, z), (fdx, fdy), framed_poses, room_m, hfov, vfov, inside)
        pos = _clear_view(*pos, (fdx, fdy), poses, room_m, None, inside=inside, anchors=anchors)
        target = aim if sill or crane else (pos[0] + fdx * 10, pos[1] + fdy * 10, z)  # from above: down at them
        return _fit_wide(Camera(pos, target, hfov, vfov), framed_poses, room_m, aspect), note, cut, None
    return Camera(pos, target, hfov, vfov), note, cut, None
