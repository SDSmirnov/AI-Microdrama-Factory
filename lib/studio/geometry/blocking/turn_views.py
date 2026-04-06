"""Extra views a clip turns to: where the camera or an actor goes."""
import math
import os
import re

from lib.core.utils import ANCHOR_ID, VIEW_CANONICAL
from lib.studio.geometry.blocking.blocking import on_frame, project
from lib.studio.geometry.blocking.room_blocking import panel_blocking
from lib.studio.geometry.blocking.room_model import RoomBlocking, _MOVED_M, _cam_xz
from lib.studio.geometry.blocking.view_choice import usable_views
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.people_names import names_person
from lib.studio.geometry.rooms.room_geometry import CAMERA_HEIGHT_M
from lib.studio.geometry.rooms.room_models import classify_object
from lib.studio.geometry.views.view_catalog import ROOFTOP_EDGE_VIEWS, ZOOM_VIEWS
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA, view_camera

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
    r'pivots?\s+(?:to|toward|towards)|faces?|facing)\s+(?:the\s+)?\[?({ANCHOR_ID.pattern})\]?',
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
_VIEW_FACING_PHRASE.update({z: f'a 2× zoomed-in view of {_VIEW_FACING_PHRASE[p]}' for z, p in ZOOM_VIEWS.items()})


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
        for tok in ANCHOR_ID.findall(f"{traj} {shots_text} {panel.get('visual_end') or ''}".lower()):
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
    """All extra turn view slugs referenced or derived across `scenes` (for `view_refs.used_views`)."""
    found: set[str] = set()
    for scene in scenes or []:
        panels = scene.get('panels') or []
        for idx, panel in enumerate(panels):
            nxt = panels[idx + 1] if idx + 1 < len(panels) else None
            slugs, _ = panel_video_turn_refs(panel, scene, lookup, aspect=aspect, nxt_panel=nxt)
            found.update(slugs)
    return found
