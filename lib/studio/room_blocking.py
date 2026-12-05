"""Room and outdoor blocking: panel camera from its view, actor positions → frame side, depth, facing."""
import functools
import logging
import math
import re
import zlib
from dataclasses import dataclass

from lib.core.prompts import MANNEQUIN_LEGEND
from lib.core.utils import VIEW_CANONICAL
from lib.studio.artist.view_catalog import _OUTDOOR_VIEW_SUFFIXES, _VIEW_CAMERA_PHRASES
from lib.studio.artist.view_geometry import _VIEW_CAMERA, _is_wall_camera, _view_rig, view_camera
from lib.studio.blocking import (
    BLOCKING_OVERRIDES, ROOM_BLOCKING_TITLE, _LEVEL_DEG, basis, below_frame_props, eyeline, on_frame, scale_frame_m, Camera, equivalent_focal_mm, facing, feet_shot,
    bottom_edge_line, frame_fovs, is_aerial, parse_aspect, placement, project, scale_of, screen_device, screen_line, shot_size_line, sun_line,
)
from lib.studio.render3d import shapes
from lib.studio.positions import (
    IN_VEHICLE, Pose, _footprint, location_anchors, match_anchor, names_person, prop_holder, resolve, holder_of, screen_viewer, solids,
)
from lib.studio.room_geometry import CAMERA_HEIGHT_M, WALL_INSET_M, WALL_NAMES, camera_z_scale_m, resolve_room_height_m
from lib.studio.room_models import FLOOR_STANDING, classify_object, srgb_hex_to_linear, walkable_floor_m
from lib.studio.room_sketch import _cut, build_sketch_spec
from lib.studio.vehicle_geometry import MANNEQUIN_COLORS

_CONSISTENT = 0.35   # max normalized distance of an LLM camera_x/y from its view's camera
_WIDE_HFOV_MAX = 70  # a room view's fit-the-wall lens is too wide for a panel frame
_DEPTH_BANDS = (1.5, 4.0)
_ON_WALL_M = 0.8
_NEAR_AXIS_M = 1.5
_MIN_SHORT_FOV = 8.0  # the longest lens a tight shot gets (≈ 170 mm full-frame on the short side)
_CUT_PAST_WALL_M = 0.05  # a close shot's camera behind a wall clips this far past the wall's inner face
# Short-side lens per tight scale (≈ 35/45/50/70 mm full-frame); the camera dollies to fit scale_frame_m.
_TIGHT_SHORT_FOV = {'MS': 37.0, 'MCU': 30.0, 'CU': 27.0, 'ECU': 19.5}
_TOWARD_VIEW = math.cos(math.radians(60))  # a named camera or a partner counts only within 60° of the view axis
_DIALOGUE_VIEW = -math.cos(math.radians(45))  # a dialogue close shot sees the face within 45° of frontal
_PROFILE = re.compile(r'\bprofile\b', re.I)  # camera_position asking for a profile keeps it
# Pass 1B names an anchor on most panels; only an explicit rear shot is intent
_REAR = re.compile(r'\b(?:from behind|behind (?:him|her|them)|(?:his|her|their) back|back to (?:the )?(?:camera|lens)|rear (?:shot|view|angle))\b', re.I)
_OTS_REACH_M = 1.3  # a partner this close to the subject, on the camera side, frames an over-the-shoulder
_OTS_GAZE_REACH_M = 2.2  # ... and the person the subject looks at, this close (social distance, across a table)
_OTS_SHOULDER_DROP_M = 0.15  # an over-the-shoulder lens stands this far below the partner's eyes
_NAMED_STEP_M = 0.5  # a named camera steps this far off its anchor toward the subject
_NECK_PITCH = 35  # max mannequin head tilt, degrees; the eyes do the rest
_OVERHEAD_M = 3.0  # outdoors, an anchor whose underside is higher is not background
_FEET_Z_M = 0.1  # aim height of a feet insert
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
_HANGING_M = 2.2  # an underside above this hangs over the heads
_FULL_BODY_M = 2.0  # a standing person with headroom: a wide shot backs off until the nearest one fits the frame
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
    note: str | None   # LLM camera contradicting the view, replaced by the view camera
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

    def __hash__(self):
        return hash((self.location, self.suffix, self.camera, tuple(self.poses.items()), self.aspect, self.hidden,
                     self.doors))

    def colors(self) -> dict[str, str]:
        return {name: color for name, (color, _) in palette(self.cast or self.poses).items()}


_DISTINCT = [c for c in MANNEQUIN_COLORS if c[0] in ('red', 'blue', 'yellow', 'magenta')]  # no furniture green
_REST = [c for c in MANNEQUIN_COLORS if c not in _DISTINCT]


DUTCH_DEG = 10.0


def palette(names) -> dict[str, tuple[str, str]]:
    """Name → (colour, hex) hashed from the name; one set of names (a scene's cast) gives every panel the same colours."""
    out = {}
    for name in sorted(names):
        start = zlib.crc32(name.encode()) % len(_DISTINCT)
        probe = _DISTINCT[start:] + _DISTINCT[:start] + _REST
        out[name] = next((c for c in probe if c not in out.values()), probe[0])
    return out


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
    return next((n for n in framed if n.lower() in target or target in n.lower() and target), framed[0] if framed else None)


def _group(panel: dict, poses: dict[str, Pose], subject: str | None, room_m) -> list[str]:
    """The framed people a medium shot can hold together: within _GROUP_REACH_M of the subject (a crowd 12 m
    behind them is background, not part of the group)."""
    if subject is None:
        return []
    here = poses[subject].metres(room_m)
    return [n for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and (n := a.get('name')) in poses
            and math.dist(poses[n].metres(room_m), here) <= _GROUP_REACH_M]


def _tight(panel: dict, poses: dict[str, Pose], scale: str, subject: str | None, room_m) -> bool:
    """A shot framed on one subject (a group MS frames the group)."""
    return bool(scale != 'WS' and subject and not (scale == 'MS' and len(_group(panel, poses, subject, room_m)) >= 2))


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
    if screen := _screen(panel, poses):  # the view looking the way the viewer reads
        (hx, hy, _), (tx, ty, _) = _head(poses[screen[1]], (w, d)), _screen_point(panel, *screen, poses, anchors)
        n = math.hypot(tx - hx, ty - hy) or 1.0

        def reads(s: str) -> tuple:
            cx, cy, fdx, fdy = view_camera(s, anchors)
            return -round((fdx * (tx - hx) + fdy * (ty - hy)) / n, 3), s != suffix, math.hypot(cx * w - hx, cy * d - hy)

        return min((suffix, *usable_views(base, suffix, lookup)), key=reads)
    if not _tight(panel, poses, scale, subject, (w, d)):
        return suffix
    rad = math.radians(poses[subject].facing_deg)
    face = (math.sin(rad), -math.cos(rad))
    sx, sy = poses[subject].metres((w, d))
    back = scale_frame_m(scale, aspect) / 2 / math.tan(math.radians(_TIGHT_SHORT_FOV[scale]) / 2)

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


def usable_views(base: str, suffix: str, lookup) -> list[str]:
    """The views of the place a panel may switch to: its ref JSON exists. Neither QA, PNG nor `needs_regenerate` gates
    it: the camera comes from the anchors, and the view's PNG is (re-)rendered by `room-views`, so a screenplay written
    while rooms are still being detailed and rendered turns the same way (WWIMF: six failed views left every panel on
    the entrance axis, the mirror close-ups in profile)."""
    family = VIEW_CANONICAL.get(suffix, suffix)
    return [s for s in _VIEW_CAMERA if VIEW_CANONICAL.get(s, s) == family and lookup(f'{base}-{s}')]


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


_BODY_TOP = {'standing': 1.75, 'seated': 1.35, 'kneeling': 1.15, 'crouching': 1.05, 'lying': 0.7}


def _inside_body(point, pose: Pose, room_m) -> bool:
    """Point within a mannequin: 0.3 m around the hip axis, or along a lying body (it extends behind the head)."""
    if not 0 <= point[2] - pose.floor_m <= _BODY_TOP[pose.posture]:
        return False
    hx, hy = pose.metres(room_m)
    if pose.posture == 'lying':
        rad = math.radians(pose.facing_deg)
        fx, fy = math.sin(rad), -math.cos(rad)
        t = min(1.6, max(0.0, -((point[0] - hx) * fx + (point[1] - hy) * fy)))
        hx, hy = hx - fx * t, hy - fy * t
    return math.hypot(point[0] - hx, point[1] - hy) < 0.3


def _in_solid(x: float, y: float, z: float, blocks: list) -> bool:
    return any(abs(x - ox) < hx + 0.1 and abs(y - oy) < hy + 0.1 and z < h for _, ox, oy, hx, hy, h in blocks)


def _clear_view(x: float, y: float, z: float, forward: tuple[float, float], poses: dict[str, Pose], room_m,
                skip: str | None, inside: bool, anchors: dict | None = None) -> tuple[float, float, float]:
    """Step past anyone in the first half-metre of the lens, back off out of any body, then out of any solid along
    the axis (forward first, never into a person).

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
    blocks = solids(anchors, room_m) if anchors else []
    if _in_solid(x, y, z, blocks):
        for sign in (1, -1):
            for k in range(1, _SOLID_STEPS + 1):
                nx, ny = keep(x + sign * fdx * 0.15 * k, y + sign * fdy * 0.15 * k)
                if any(_inside_body((nx, ny, z), p, room_m) for p in poses.values()):
                    break
                if not _in_solid(nx, ny, z, blocks):
                    return nx, ny, z
        logger.warning(f'    ⚠️  camera at ({x:.1f}, {y:.1f}) stands inside furniture; the sketch will show it')
    return x, y, z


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


def _blocked_by(pos, target, poses: dict[str, Pose], room_m, subject: str) -> list[str]:
    """Who stands between the lens and the subject's head: the segment crosses one of their sketch triangles (part
    boxes only pick which parts to test). Over a shoulder and beside a head is clear, as in an over-the-shoulder."""
    return [name for name, pose in poses.items() if name != subject
            and not (subject in poses and _linked(pose, poses[subject], name, subject)) and any(
        _segment_hits(pos, target, lo, hi, 0.0) and any(_segment_crosses(pos, target, t) for t in tris)
        for lo, hi, tris in _parts(pose, tuple(room_m)))]


def _unblock(pos, target, poses: dict[str, Pose], room_m, room_h: float, subject: str) -> tuple[float, float, float]:
    """The cheapest camera move (_UNBLOCK_MOVES) that gives a clear line to the subject's head from outside every
    body, else the original position (logged: the sketch will show the blocker)."""
    if not (blockers := _blocked_by(pos, target, poses, room_m, subject)):
        return pos
    w, d = room_m
    rx, ry = pos[0] - target[0], pos[1] - target[1]
    for deg, dz in _UNBLOCK_MOVES:
        a = math.radians(deg)
        cand = (min(w - 0.1, max(0.1, target[0] + rx * math.cos(a) - ry * math.sin(a))),
                min(d - 0.1, max(0.1, target[1] + rx * math.sin(a) + ry * math.cos(a))),
                min(room_h - 0.3, pos[2] + dz))
        if not any(_inside_body(cand, p, room_m) or _inside_part(cand, p, room_m) for p in poses.values()) \
                and not _blocked_by(cand, target, poses, room_m, subject):
            return cand
    logger.warning(f'    ⚠️  {", ".join(blockers)} blocks every camera on {subject}; the sketch will show it')
    return pos


def _aim_drop(panel: dict, pose: Pose, scale: str) -> float:
    if feet_shot(panel):
        return pose.head_z - pose.floor_m - _FEET_Z_M
    return 0.25 if scale == 'MS' else 0.0


def _head(pose: Pose, room_m, drop: float = 0.0) -> tuple[float, float, float]:
    x, y = pose.metres(room_m)
    return x, y, pose.head_z - drop


def _toward(origin, target, forward, min_dist: float = 0.5) -> bool:
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    n = math.hypot(dx, dy)
    return n > min_dist and (dx * forward[0] + dy * forward[1]) / n >= _TOWARD_VIEW


def _named_camera(panel: dict, anchors: dict, room_m, target, forward) -> tuple[float, float, float] | None:
    """camera_position naming an anchor ('inside taxi at street-curb') that looks at the target along the view."""
    text = panel.get('camera_position') or ''
    for token in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)+', text.lower()) or [text]:
        item = match_anchor(token, anchors, strict=True)
        if not item:
            continue
        ax, ay = float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]
        if not _toward((ax, ay), target, forward):
            return None
        dx, dy = target[0] - ax, target[1] - ay
        n = math.hypot(dx, dy)
        step = min(_NAMED_STEP_M, n / 3)  # off a wall or furniture face, toward the subject
        seated = IN_VEHICLE.search(text) or re.search(r'\b(?:seated|sitting)\b', text, re.I)
        return ax + dx / n * step, ay + dy / n * step, _SEATED_EYE_M if seated else CAMERA_HEIGHT_M
    return None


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
    """(device, viewer): the framed person who holds or looks at the device, else the subject."""
    if not (device := screen_device(panel)):
        return None
    framed = [a['name'] for a in panel.get('state', {}).get('actors', []) if a.get('in_frame') and a.get('name') in poses]
    viewer = screen_viewer(panel.get('state') or {}, device, framed) or _subject(panel, poses)
    return (device, viewer) if viewer else None


def _screen_point(panel: dict, device: str, viewer: str, poses: dict[str, Pose], anchors: dict) -> tuple:
    """An anchor the device names within reach of the viewer, else held in front of their eyes."""
    room_m, pose = tuple(anchors['room_m']), poses[viewer]
    hx, hy, hz = _head(pose, room_m)
    if not holder_of(panel.get('state') or {}, device, [viewer]) and (item := match_anchor(device, anchors, strict=True)):
        x, y = float(item.get('x', 0.5)) * room_m[0], float(item.get('y', 0.5)) * room_m[1]
        if math.dist((x, y), (hx, hy)) <= _FACING_REACH_M:
            z = float(item.get('z') or 0.0) * resolve_room_height_m(anchors)[0]
            return x, y, z if z > 0 else hz - _HELD_SCREEN_M[1]
    rad = math.radians(pose.facing_deg)
    ahead, below = _HELD_SCREEN_M
    return hx + math.sin(rad) * ahead, hy - math.cos(rad) * ahead, hz - below


def _screen_camera(panel: dict, device: str, viewer: str, poses: dict[str, Pose], room_m, room_h: float,
                   aspect: tuple[int, int], anchors: dict) -> Camera:
    """Over the viewer's right shoulder onto the screen."""
    hx, hy, hz = _head(poses[viewer], room_m)
    target = _screen_point(panel, device, viewer, poses, anchors)
    n = math.hypot(target[0] - hx, target[1] - hy) or 1.0
    ux, uy = (target[0] - hx) / n, (target[1] - hy) / n
    pos = (min(room_m[0] - 0.1, max(0.1, hx - ux * _SCREEN_BACK_M + uy * _SCREEN_SIDE_M)),
           min(room_m[1] - 0.1, max(0.1, hy - uy * _SCREEN_BACK_M - ux * _SCREEN_SIDE_M)), hz + 0.08)
    pos = _unblock(pos, target, poses, room_m, room_h, viewer)
    fit = math.degrees(2 * math.atan(scale_frame_m(scale_of(panel), aspect) * 1.4 / 2 / max(0.2, math.dist(pos, target))))
    return Camera(pos, target, *frame_fovs(max(8.0, fit), aspect, 'short'))


def _focus_depth(panel: dict) -> str:
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    return str(focus.get('focus_depth') or '') if isinstance(focus, dict) else ''


def _deep_partners(panel: dict, poses: dict[str, Pose], subject: str) -> frozenset:
    """In-frame people a close shot keeps as its foreground plane however far from the subject: named in its focus
    targets, or everyone in frame when the focus is deep ("the Groom frozen small at the threshold")."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    if not isinstance(focus, dict):
        return frozenset()
    named = ' '.join(str(focus.get(k) or '') for k in ('primary_target', 'secondary_target')).lower()
    return frozenset(n for a in panel.get('state', {}).get('actors', []) if a.get('in_frame')
                     and (n := a.get('name')) in poses and n != subject
                     and (focus.get('focus_depth') == 'Deep' or names_person(n, named)))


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


def panel_camera(panel: dict, suffix: str, poses: dict[str, Pose], room_m, room_h: float,
                 aspect: tuple[int, int], anchors: dict | None = None) -> tuple[Camera, str | None, float, str | None]:
    """(camera, contradiction note, wall-cut distance — 0 unless the view camera stands behind a wall, OTS partner)."""
    w, d = room_m
    cx, cy, fdx, fdy = view_camera(suffix, anchors)
    hfov, back = _view_rig(suffix, list(room_m), room_h)
    step = WALL_INSET_M - back if _is_wall_camera(cx, cy) else 0.0
    x, y = cx * w + fdx * step, cy * d + fdy * step
    note, cut = None, back if step else 0.0
    scale, subject = scale_of(panel), _subject(panel, poses)
    tight = _tight(panel, poses, scale, subject, room_m)
    lx, ly = panel.get('camera_x'), panel.get('camera_y')
    if not tight and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in (lx, ly)):
        if math.hypot(lx - cx, ly - cy) <= _CONSISTENT:
            x, y, cut = lx * w, ly * d, 0.0
        else:
            note = f'camera_x/y ({lx:.2f}, {ly:.2f}) contradict {suffix}; the view camera is used'
    lz = panel.get('camera_z')
    z = lz * camera_z_scale_m(room_h) if isinstance(lz, (int, float)) and 0 < lz <= 1 else CAMERA_HEIGHT_M
    pos, ots = (x, y, z), None
    framed_poses = [poses[a['name']] for a in panel.get('state', {}).get('actors', [])
                    if a.get('in_frame') and a.get('name') in poses]
    if tight:
        aim = _head(poses[subject], room_m, _aim_drop(panel, poses[subject], scale))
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
        return _screen_camera(panel, *screen, poses, room_m, room_h, aspect, anchors), None, 0.0, screen[1]
    named = _named_camera(panel, anchors, room_m, aim, (fdx, fdy)) if anchors else None
    if named:
        # the story's camera: stand where camera_position says, aim at the subject, lens from the framing and distance
        width = scale_frame_m(scale, aspect) if tight else group_width
        if width is None:  # a wide shot named at someone's own spot backs off until they fit
            named = _stand_off(named, (fdx, fdy), framed_poses, room_m,
                               *frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h'), inside=True)
        pos = _clear_view(*named, (fdx, fdy), poses, room_m, subject, inside=True, anchors=anchors)
        if tight:
            pos = _unblock(pos, aim, poses, room_m, room_h, subject)
        if width is None:
            camera = Camera(pos, aim, *frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h'))
        else:
            camera = Camera(pos, aim, *frame_fovs(math.degrees(2 * math.atan(width / 2 / max(0.3, math.dist(pos, aim)))),
                                                  aspect, 'short'))
        if width is None or equivalent_focal_mm(camera) <= _MAX_NAMED_LENS_MM:
            return camera, None, 0.0, None
    deep = _deep_partners(panel, poses, subject) if tight else frozenset()
    framed_names = {a.get('name') for a in panel.get('state', {}).get('actors', []) if a.get('in_frame')}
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
        back = group_width / 2 / math.tan(math.radians(frame_fovs(short, aspect, 'short')[0]) / 2)
        start = (min(w - 0.1, max(0.1, aim[0] - fdx * back)), min(d - 0.1, max(0.1, aim[1] - fdy * back)))
        pos = _clear_view(*start, CAMERA_HEIGHT_M, (fdx, fdy), poses, room_m, None, inside=True, anchors=anchors)
        return Camera(pos, aim, *frame_fovs(short, aspect, 'short')), note, 0.0, None
    if tight:
        # dolly in along the view axis: the view decides the side, the scale decides the distance
        pose = poses[subject]
        sx, sy = pose.metres(room_m)
        target = (sx, sy, pose.head_z - _aim_drop(panel, pose, scale))
        short = _TIGHT_SHORT_FOV[scale]
        back = scale_frame_m(scale, aspect) / 2 / math.tan(math.radians(short) / 2)
        from_above = feet_shot(panel) or pose.posture == 'lying' and not pose.carried_by
        cz = target[2] + (0.6 if from_above else 0.0)
        bx, by = sx - fdx * back, sy - fdy * back
        # a subject at a wall or in a doorway: the camera keeps its distance behind the wall, which a section cut
        # removes, as in the wall views; clamped inside it stood 0.1 m from the face (S2P5)
        out = max(-bx, bx - w, -by, by - d, 0.0)  # how far behind the wall's inner face
        start = (bx, by) if out else (min(w - 0.1, max(0.1, bx)), min(d - 0.1, max(0.1, by)))
        pos = _clear_view(*start, cz, (fdx, fdy), poses, room_m, subject, inside=not out, anchors=anchors)
        cut = out + _CUT_PAST_WALL_M if out else 0.0  # clip just past the wall, never into the subject
        pos = _unblock(pos, target, poses, room_m, room_h, subject)
        # the lens fits the scale at the distance the camera ended at: stepped back past someone in front, the
        # scale's own lens framed an ECU as a CU (WWIMF S1P7, failed QA as 'CU instead of ECU')
        fit = math.degrees(2 * math.atan(scale_frame_m(scale, aspect) / 2 / max(0.2, math.dist(pos, target))))
        hfov, vfov = frame_fovs(max(_MIN_SHORT_FOV, min(short, fit)), aspect, 'short')
    else:
        inside = 0 <= x <= w and 0 <= y <= d
        hfov, vfov = frame_fovs(min(hfov, _WIDE_HFOV_MAX), aspect, 'h')
        pos = _stand_off((x, y, z), (fdx, fdy), framed_poses, room_m, hfov, vfov, inside)
        pos = _clear_view(*pos, (fdx, fdy), poses, room_m, None, inside=inside, anchors=anchors)
        target = (pos[0] + fdx * 10, pos[1] + fdy * 10, z)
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


_RESTING = re.compile(r'\b(?:lies|lying|rests?|resting|scattered|spread|fallen|dropped|heaped|pooled|flat on|on(?:to)? \[)',
                      re.I)


def resting_props(state: dict, anchors: dict) -> tuple:
    """Props lying at an anchor (its zone first): renders drop what the panel text forgets, so the block names them."""
    out, zones = [], {z.get('id') for z in anchors.get('zones', [])}
    for prop in state.get('props') or []:
        name, text = prop.get('name'), prop.get('position') or ''
        # the verb, not an anchor id: '[fallen-green-dress-zone]' is no 'fallen'
        if not name or not _RESTING.search(re.sub(r'\[[a-z0-9-]+\]', '[', text)) or prop_holder(state, name) \
                or prop_holder(state, name, 'prop_change'):
            continue
        ids = re.findall(r'\[([a-z0-9-]+)\]', text)
        if item := next((match_anchor(i, anchors, strict=True) for i in sorted(ids, key=lambda i: i not in zones)), None):
            out.append((name, item['id']))
    return tuple(out)


def prop_lines(b: 'RoomBlocking') -> list[str]:
    w, d = b.room_m
    lines = []
    for name, anchor in b.props:
        if name in b.low_props:  # dropped from the refs too: one instruction, not both
            continue
        item = next(o for o in [*b.anchors.get('objects', []), *b.anchors.get('zones', [])] if o.get('id') == anchor)
        u, v, z = project(b.camera, (float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d, 0.0))
        if z > 0 and 0 <= u <= 1 and 0 <= v <= 1:
            lines.append(f"- {name}: lies at [{anchor}], {'frame-left' if u < 0.5 else 'frame-right'}, in frame: draw it.")
    return lines + [f"- {name}: rests below this {b.scale}'s bottom edge: do not draw it, and do not raise it into the "
                    "frame." for name in b.low_props]


def door_lines(states: dict[str, str]) -> list[str]:
    return [f"Door [{door}] is {state} in this shot; the location reference shows it "
            f"{'open' if state == 'closed' else 'closed'} — draw it {state}"
            f"{': every leaf shut flush in its frame, no light or view through the doorway' if state == 'closed' else ''}."
            for door, state in states.items()]


def view_sun_line(anchors: dict | None, suffix: str | None, light: str) -> str:
    """sun_line for an outdoor view's own camera."""
    if suffix not in _OUTDOOR_VIEW_SUFFIXES:
        return ''
    _, _, fdx, fdy = view_camera(suffix, anchors)
    return sun_line((fdx, fdy), light, (anchors or {}).get('sun'))


def _light(panel: dict, scene: dict | None) -> str:
    return f"{(scene or {}).get('lighting_master') or ''} {panel.get('lights_and_camera') or ''}"


def place_block(panel: dict, scene: dict | None, lookup) -> str:
    """Door and sun lines for a panel without room blocking."""
    ref = (panel.get('location_references') or [(scene or {}).get('location', '')])[0]
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return ''
    return '\n'.join(filter(None, [*door_lines(door_states(panel, anchors)),
                                   view_sun_line(anchors, suffix, _light(panel, scene))]))


def panel_blocking(panel: dict, scene: dict | None, lookup, aspect: str = '9:16') -> RoomBlocking | None:
    """None outside anchored rooms/outdoor locations or when no in-frame actor resolves."""
    ref = (panel.get('location_references') or [(scene or {}).get('location', '')])[0]
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return None
    anchors = with_doors(anchors, doors := door_states(panel, anchors))
    actors = panel.get('state', {}).get('actors', [])
    poses = resolve(panel, anchors)
    unplaced = tuple(a['name'] for a in actors if a.get('name') in poses
                     and outsized(lookup(a.get('visual_ref') or '') or lookup(a['name'])))
    poses = {n: p for n, p in poses.items() if n not in unplaced}
    if not any(a.get('in_frame') and a.get('name') in poses for a in actors):
        return None
    hidden = frozenset(a['name'] for a in actors if not a.get('in_frame') and a.get('name') in poses)
    room_m = tuple(anchors['room_m'])
    room_h, _ = resolve_room_height_m(anchors)
    ratio = parse_aspect(aspect)
    base, own = ref.rsplit(f'-{suffix}', 1)[0], suffix
    framed = [a['name'] for a in actors if a.get('in_frame') and a.get('name') in poses]
    suffix = facing_view(panel, suffix, poses, base, lookup, anchors, ratio)
    shot = panel_camera(panel, suffix, poses, room_m, room_h, ratio, anchors)
    screen = _screen(panel, poses)
    if suffix != own and not screen and scale_of(panel) not in ('CU', 'ECU'):
        # the face, unless that loses someone else the panel's own view shows
        kept = shot, panel_camera(panel, own, poses, room_m, room_h, ratio, anchors)
        if _shown(kept[0], poses, framed, room_m) < _shown(kept[1], poses, framed, room_m):
            suffix, shot = own, kept[1]
    who = _subject(panel, poses)
    turned = (None if suffix == own else f"does not look the way {screen[1]} reads {screen[0]}" if screen
              else f"does not keep what {who} looks at behind them"
              if poses[who].landmark and _wants_landmark(panel, poses[who], anchors) else f"does not see {who}'s face")
    if not screen and not _seen(shot[0], poses, framed, room_m):
        seeing = [(n, s, c) for s in usable_views(base, suffix, lookup) if s != suffix
                  and (n := _seen((c := panel_camera(panel, s, poses, room_m, room_h, ratio, anchors))[0],
                                  poses, framed, room_m))]
        _, _, fdx, fdy = view_camera(suffix, anchors)
        if seeing:  # most people seen; the same heading first, so the frame keeps its direction
            _, suffix, shot = min(seeing, key=lambda t: (-t[0], view_camera(t[1], anchors)[2:] != (fdx, fdy)))
            turned = "has nobody in frame (everyone is behind its camera)"
        else:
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
    camera, note, cut, ots = shot
    forward = camera.target[0] - camera.position[0], camera.target[1] - camera.position[1]
    sun = sun_line(forward, _light(panel, scene), anchors.get('sun')) if suffix in _OUTDOOR_VIEW_SUFFIXES else ''
    return RoomBlocking(base, suffix, camera, poses, room_m, room_h, anchors, note, ratio, cut, ots,
                        'FEET' if feet_shot(panel) else scale_of(panel),
                        hidden - {ots}, unplaced, turned if suffix != own else None, screen, tuple(doors.items()), sun,
                        DUTCH_DEG if (panel.get('drama_requirements') or {}).get('camera_angle') == 'Dutch-angle' else 0.0,
                        resting_props(panel.get('state', {}), anchors), tuple(below_frame_props(panel)),
                        tuple(sorted({n for p in (scene or {}).get('panels', [panel])
                                      for a in p.get('state', {}).get('actors', []) if (n := a.get('name'))} | set(poses))))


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
    feet = b.scale == 'FEET'
    head_z = pose.floor_m + _FEET_Z_M if feet else pose.head_z
    head, chest = (sx, sy, head_z), (sx, sy, head_z if feet else max(0.3, head_z - 0.45))
    return *placement(b.camera, head, chest, _DEPTH_BANDS), head


def _turn(b: RoomBlocking, pose: Pose, head: tuple) -> str:
    rad = math.radians(pose.facing_deg)
    return facing(b.camera, head, (math.sin(rad), -math.cos(rad)))


def frame_facings(panel: dict, b: RoomBlocking) -> dict[str, str]:
    """Name → how each drawn face turns in this camera ('in profile, facing frame-left'), as its block line says."""
    out = missed(panel, b) | b.hidden
    return {name: _turn(b, pose, head) for name, pose in b.poses.items() if name not in out and b.scale != 'FEET'
            for _, visible, head_on, head in [_framing(b, pose)] if visible and head_on}


def actor_lines(b: RoomBlocking, with_sketch: bool = False, colors: dict[str, str] | None = None) -> list[str]:
    lines = []
    for name, pose in b.poses.items():
        feet = b.scale == 'FEET'
        text, visible, head_on, head = _framing(b, pose)
        where = f"{_stance(pose)}{f', at [{pose.anchor}]' if pose.anchor else ''}"
        if name in b.hidden:
            lines.append(f'- {name} ({where}): out of frame in this shot — do not draw this person.')
            continue
        edge = None if visible else _edge_of_frame(b.camera, pose, b.room_m)
        tag = f' [{colors[name]} mannequin]' if with_sketch and (visible or edge) and colors and name in colors else ''
        if edge:  # head and chest off frame, body in it: the near shoulder of an over-the-shoulder, or a passer-by
            role = 'over-the-shoulder foreground' if name == b.ots else 'foreground edge'
            lines.append(f'- {name}{tag} ({where}): {role} at {edge}: part of the back or shoulder, out of focus; '
                         'the face is not visible.')
            continue
        if not visible:
            lines.append(f'- {name} ({where}): {text} — do not draw this person.')
            continue
        if feet:
            lines.append(f'- {name}{tag} ({where}): {text}; only the feet and shoes.')
            continue
        turn = f'; {_turn(b, pose, head)}' if head_on else ''
        if head_on and (other := gaze_target(name, b.poses, b.room_m)):
            turn += f'; {eyeline(b.camera, head, _head(b.poses[other], b.room_m), head_pitch(name, b.poses, b.room_m), other)}'
        if name == b.ots:  # a deep-focus partner walking out toward the lens shows the face (WWIMF S2P4 drew his back)
            seen = 'face' if 'toward the camera' in _turn(b, pose, head) else 'back'
            turn += f'; over-the-shoulder foreground: their {seen} and shoulder, out of focus'
        lines.append(f'- {name}{tag} ({where}): {text}{turn}.')
    return lines


def order_line(b: RoomBlocking) -> str | None:
    """The faces in frame, left to right: two people in one third both read 'frame-right', and an image model
    then picks their order itself (S1P8: Groom and Evelin swapped)."""
    heads = []
    for name, pose in b.poses.items():
        if name in b.hidden or b.scale == 'FEET':
            continue
        sx, sy = pose.metres(b.room_m)
        if (p := project(b.camera, (sx, sy, pose.head_z)))[2] > 0 and 0 <= p[0] <= 1 and 0 <= p[1] <= 1:
            heads.append((p[0], name))
    return f"Left to right in frame: {', '.join(n for _, n in sorted(heads))}." if len(heads) > 1 else None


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
    return f"carried in {pose.carried_by}'s arms" if pose.carried_by else pose.posture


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
        under = abs(tx - ox) <= float(o.get('width_x') or 0) * w / 2 and abs(ty - oy) <= float(o.get('depth_y') or 0) * d / 2
        z, h = o.get('z'), o.get('height_m')
        overhead = (classify_object(o) not in FLOOR_STANDING and isinstance(z, (int, float)) and isinstance(h, (int, float))
                    and z * b.room_h - h / 2 > _OVERHEAD_M)
        return under or overhead

    behind = [i for _, i in sorted(_crossed(b.anchors, (tx, ty), end, w, d, standing_only=False))
              if not (i in objects and out_of_line(objects[i]))]
    if not behind:
        return None
    shown = [*behind[:3], *behind[-1:]] if len(behind) > 3 else behind
    return f"Background behind the subject: {', then '.join(f'[{i}]' for i in shown)}."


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

    near = sorted((g[1], o.get('id') or o.get('label', '')) for o in b.anchors.get('objects', [])
                  if (g := gaps(o))[0] <= _ON_WALL_M and g[1] <= _NEAR_AXIS_M)
    objects = f" — on it near the camera axis: {', '.join(f'[{i}]' for _, i in near[:3])}" if near else ''
    between = [f'[{i}]' for _, i in sorted(_crossed(b.anchors, (tx, ty), (hx, hy), w, d))[:2]]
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
    """A side-by-side MS widens to fit the people across a portrait frame: name where its bottom edge falls."""
    if b.scale != 'MS':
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


def blocking_block(b: RoomBlocking, with_sketch: bool = False, colors: dict[str, str] | None = None) -> str:
    lines = [
        f'{ROOM_BLOCKING_TITLE} — AUTHORITATIVE (positions resolved from the location anchors; {BLOCKING_OVERRIDES}):',
        f"Camera: {b.location}, {_VIEW_CAMERA_PHRASES.get(b.suffix, b.suffix)}; lens ≈ {equivalent_focal_mm(b.camera)} mm full-frame equivalent.",
        screen_line(b.screen[1], b.screen[0], b.scale) if b.screen else shot_size_line(_framed_scale(b)),
        *filter(None, [_bottom_edge(b)]),
        *filter(None, [background_line(b), overhead_line(b)]),
        *door_lines(dict(b.doors)),
        *filter(None, [b.sun]),
        *([f'Camera roll: dutch tilt {b.roll:g}°, the horizon and verticals lean as in the sketch; keep the tilt.']
          if b.roll else []),
        *filter(None, [order_line(b)]),
        *actor_lines(b, with_sketch, colors),
        *prop_lines(b),
        *([f"- {', '.join(b.unplaced)}: not one human figure (a crowd, a giant, airborne) — not in the blocking; the panel text places "
           "them."] if b.unplaced else []),
    ]
    if with_sketch:
        lines.append('IMAGE 1 is a 3D blocking sketch of this exact camera: copy its camera position, lens, perspective, '
                     f'furniture layout and each coloured mannequin\'s place, posture and head direction. {MANNEQUIN_LEGEND} '
                     'Grey shapes take the location reference\'s materials.')
        if sketch_width(b) > 1:
            lines.append('IMAGE 1 is wider than the panel, in the location reference\'s proportions: the panel frame is '
                         'its undimmed central band between the two black lines. The dimmed sides only show the room '
                         'around the frame, to match the sketch to the location reference: never draw them.')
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
        clauses = [f'{name} {_stance(pose)}{where}']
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
            seen = [i for i, pt in enumerate(path) if on_frame(project(b.camera, pt))]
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
    rad = math.radians(pose.facing_deg)
    yaw = math.degrees(math.atan2(-math.sin(rad), -math.cos(rad)))  # anchor facing → model yaw (0 = +y)
    return {'id': re.sub(r'[^a-z0-9]+', '-', name.lower()), 'color': color, 'hip': [sx, sy],
            'head': [sx, sy, pose.head_z],
            'yaw_pitch': [yaw, max(-_NECK_PITCH, min(_NECK_PITCH, head_pitch(name, poses, room_m))) if name in poses else 0.0],
            'body_yaw': yaw, 'posture': pose.posture, 'seat_z': 0.45, 'floor_z': pose.floor_m}


_SKETCH_HFOV_MAX = 100.0  # a wider sketch lens bends the room more than the location view does


def sketch_width(b: RoomBlocking) -> float:
    """Sketch width over frame width: the view's proportions at the frame's height, so a close-up keeps the room."""
    w, h = b.aspect
    lens = math.tan(math.radians(b.camera.hfov) / 2)
    k = min(b.view_aspect * h / w, math.tan(math.radians(_SKETCH_HFOV_MAX) / 2) / lens)
    return k if k > 1.05 else 1.0


def sketch_spec(b: RoomBlocking, max_px: int = 1024) -> dict:
    """One-view sketch spec (render3d.shapes.room_scenes): the room's objects, this panel's camera and a mannequin per actor."""
    spec = build_sketch_spec(b.anchors, [], {})
    cam = b.camera
    fx, fy = cam.target[0] - cam.position[0], cam.target[1] - cam.position[1]
    n = math.hypot(fx, fy) or 1.0
    forward = (fx / n, fy / n)
    w, h = b.aspect
    scale = max_px / max(w, h)
    k = sketch_width(b)
    hfov = cam.hfov if k == 1 else math.degrees(2 * math.atan(math.tan(math.radians(cam.hfov) / 2) * k))
    band = {'frame_width_px': max(1, round(w * scale))} if k > 1 else {}  # unwidened specs keep their cache keys
    colors = palette(b.cast or b.poses)
    mannequins = [_mannequin(name, pose, b.poses, b.room_m, srgb_hex_to_linear(colors[name][1]))
                  for name, pose in b.poses.items() if name not in b.hidden]
    view = {'name': f'{b.location}-panel', 'suffix': b.suffix, 'position_m': list(cam.position),
            'target_m': list(cam.target), 'forward': list(forward), 'hfov_degrees': hfov, 'roll_degrees': b.roll,
            'width_px': max(1, round(w * scale * k)), 'height_px': max(1, round(h * scale)), **band,
            'mannequins': mannequins,
            **(_cut(spec['objects'], list(cam.position[:2]), forward, b.cut_back) if b.cut_back else {})}
    return {'room_m': spec['room_m'], 'objects': spec['objects'], 'outdoor': b.suffix in _OUTDOOR_VIEW_SUFFIXES,
            'views': [view]}


def missed(panel: dict, b: RoomBlocking) -> set[str]:
    """In-frame actors the computed camera misses (their block line says 'do not draw'), unless it misses
    everyone: then the view is wrong, not the flags."""
    shot = (b.camera, b.note, b.cut_back, b.ots)
    framed = [n for a in panel['state']['actors'] if a.get('in_frame') and (n := a.get('name')) in b.poses]
    out = {n for n in framed if not _shown(shot, b.poses, [n], b.room_m)}
    return out if len(out) < len(framed) else set()


def subject(panel: dict, b: RoomBlocking) -> str | None:
    """Whom the computed camera frames the shot on."""
    return _subject(panel, b.poses)


def _frame_out(panel: dict, b: RoomBlocking) -> None:
    """In-frame actors the computed camera misses go out of frame (no ref image, no video lock)."""
    if is_aerial(panel):
        return
    out = missed(panel, b)
    for a in panel['state']['actors']:
        if a.get('name') in out:
            a.update(in_frame=False, out_of_shot=True)


_CAMERA_ANCHOR_M = 2.5  # an anchor farther than this from the computed camera is not where it stands
_CAM_HEADER = re.compile(r'(cam@\s*(?:near\s+)?\[?)([a-z0-9-]+)', re.I)


def repoint_camera(panel: dict, b: RoomBlocking) -> None:
    """camera_position and the visual_start/end 'cam@' header name the anchor nearest the computed camera, in place,
    where they named one far from it: a turned view kept 'near right-wall-steel-column' with the camera at the left
    wall (WWIMF S2P7), and the anchor block put the lens on a column 5.8 m ahead of it."""
    (x, y, _), (w, d) = b.camera.position, b.room_m
    gap = {}
    for item in (*b.anchors.get('objects', []), *b.anchors.get('zones', [])):
        if item.get('id'):
            fx, fy = _footprint(item, b.room_m)
            gap[item['id']] = math.hypot(max(0.0, abs(x - float(item.get('x', 0.5)) * w) - fx / 2),
                                         max(0.0, abs(y - float(item.get('y', 0.5)) * d) - fy / 2))
    if not gap:
        return
    near = min(gap, key=gap.get)
    far = {i for i, g in gap.items() if g > _CAMERA_ANCHOR_M}
    text = panel.get('camera_position') or ''
    named = [i for i in gap if i in text.lower().replace(' ', '-')]
    if named and set(named) <= far:
        for i in named:
            text = re.sub(re.escape(i).replace('\\-', '[- ]'), near, text, flags=re.I)
        panel['camera_position'] = text
    elif not named and b.turned:
        panel['camera_position'] = f'near {near}'
    for field in ('visual_start', 'visual_end'):
        if panel.get(field):
            panel[field] = _CAM_HEADER.sub(
                lambda m: m.group(1) + (near if m.group(2).lower() in far else m.group(2)), panel[field], count=1)


def annotate(scenes: list[dict], lookup, aspect: str = '9:16') -> dict:
    """Write resolved actor `pos`, the derived camera and the computed visual_disposition onto anchored panels, in place.

    Camera fields: camera_x/y/z (normalized, corrected when they contradicted the view), camera_look_x/y/z,
    camera_hfov. Returns {'panels', 'placed', 'in_frame', 'camera_fixed': [(scene, panel, note)]}.
    """
    stats = {'panels': 0, 'placed': 0, 'in_frame': 0, 'camera_fixed': []}
    for scene in scenes:
        panels = scene.get('panels', [])
        for panel in panels:
            panel.pop('screen_directions', None)
            for actor in panel.get('state', {}).get('actors', []):
                actor.pop('pos', None)
                if actor.pop('out_of_shot', False):  # this function's own earlier call, not the story's choice
                    actor['in_frame'] = True
        shots = [panel_blocking(p, scene, lookup, aspect) for p in panels]
        for panel, b, nxt in zip(panels, shots, [*shots[1:], None]):
            if not b:
                continue
            stats['panels'] += 1
            refs = panel.get('location_references') or [scene.get('location', '')]
            if b.turned:  # a close shot turned to the subject's face, or a shot turned to whoever it frames
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{refs[0]} {b.turned} → {b.suffix}'))
                panel['location_references'] = [f'{b.location}-{b.suffix}', *refs[1:]]
            w, d = b.room_m
            actors = panel['state']['actors']
            panel['visual_disposition'] = world_disposition(b, actors)
            turns = {} if is_aerial(panel) else frame_facings(panel, b)
            _frame_out(panel, b)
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
            if not panel.get('is_reversed') and (lines := screen_directions(panel, b, nxt)):
                panel['screen_directions'] = lines
            (x, y, z), (tx, ty, tz) = b.camera.position, b.camera.target
            zs = camera_z_scale_m(b.room_h)
            panel.update(camera_x=round(x / w, 3), camera_y=round(y / d, 3), camera_z=round(min(1.0, z / zs), 3),
                         camera_look_x=round(tx / w, 3), camera_look_y=round(ty / d, 3),
                         camera_look_z=round(min(1.0, tz / zs), 3), camera_hfov=round(b.camera.hfov, 1))
            repoint_camera(panel, b)
            # refs follow the framing: the image model drew a framed-out actor whose ref it was given (WWIMF S2P9)
            dropped = {*b.low_props, *(a.get('visual_ref') for a in actors if a.get('out_of_shot'))}
            framed = [v for a in actors if a.get('in_frame') and (v := a.get('visual_ref')) and lookup(v)]
            panel['references'] = [r for r in dict.fromkeys([*(panel.get('references') or []), *framed])
                                   if r not in dropped]
            if b.note:
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'), b.note))
    return stats
