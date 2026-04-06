"""Car shots: which one a panel asks for, and its camera."""
import math
import re

from lib.studio.geometry.blocking.blocking import (
    Camera, basis, frame_fovs, on_frame, project, scale_of, screen_device, tight_fov,
)
from lib.studio.geometry.blocking.camera_cues import _camera_side
from lib.studio.geometry.positions.prop_holders import prop_holder, screen_viewer
from lib.studio.geometry.render3d.car_cabin import C_PILLAR_DEPTH_M, C_PILLAR_INSET_M, C_PILLAR_RAKE_M
from lib.studio.geometry.vehicles.car_body import Body, HEAD_ABOVE_CUSHION, has_seat, head_point, seat_label, seat_xy
from lib.studio.geometry.vehicles.car_people import Occupant, Outsider, _face_cos, _matches, _norm, outsider_head
from lib.studio.geometry.vehicles.seats import SEATS, SIDE_SEATS, infer_seat

DOOR_CAMERA_OUT_M, DOOR_CAMERA_FORWARD_M = 1.1, 1.3  # door shot: beyond and ahead of the one at the door


def door_camera(u: Outsider, subject: str | None, body: Body, side: str, aspect: tuple[int, int], scale: str) -> Camera:
    """Forward of the open door, looking back past the one at it into the cabin: both faces turned to each other
    read, and the door leaf stays behind them. A side window camera put them beside its lens."""
    ox, oy, oz = outsider_head(u, body, side)
    sx, sy, sz = head_point(subject or u.gaze_seat or u.door, body, side)
    pos = (ox + math.copysign(DOOR_CAMERA_OUT_M, ox), oy + DOOR_CAMERA_FORWARD_M, oz + 0.1)
    tgt = ((ox + sx) / 2, (oy + sy) / 2, (oz + sz) / 2 - (0.2 if scale in ('MS', 'MWS', 'WS') else 0.0))
    aim = math.atan2(tgt[1] - pos[1], tgt[0] - pos[0])
    spread = max(abs(math.degrees(math.remainder(math.atan2(y - pos[1], x - pos[0]) - aim, math.tau)))
                 for x, y in ((ox, oy), (sx, sy)))
    hfov, vfov = frame_fovs(min(90.0, 2 * spread + (16 if scale in ('CU', 'ECU', 'MCU') else 28)), aspect, 'h')
    return Camera(pos, tgt, hfov, vfov)


# --------------------------------------------------------------------------- shots
SHOT_DESCRIPTIONS = {
    'windshield-front': 'outside the car over the hood, looking in through the windshield at the front row',
    'windshield-driver': 'outside, through the windshield, a single on the driver',
    'windshield-passenger': 'outside, through the windshield, a single on the front passenger',
    'rear-center-forward': 'behind the rear seats at head height, looking forward over the occupants toward the windshield',
    'front-center-back': 'between the two front seats at head height, looking back at the rear seat',
    'mirror-back': 'at the rear-view mirror under the roof, looking back over the whole cabin',
    'rear-window': 'outside behind the car, looking in through the rear window',
}
_SHOT_RE = re.compile(r'^(?:(pov|ots):(?P<a>[a-z-]+)>(?P<b>[a-z-]+)|side-(?P<side>[a-z-]+)|'
                      r'dash-(?P<dash>driver|front-passenger)|lap-(?P<lap>[a-z-]+)|held-(?P<held>[a-z-]+)|'
                      r'screen-(?:(?P<in_dash>dash)-)?(?P<screen>[a-z-]+))$')
_CAR_SCREEN = re.compile(r'\b(?:dash(?:board)?|navigator|gps|sat-?nav|infotainment|console|head unit|car (?:screen|display))\b',
                         re.I)


def describe_shot(shot: str, side: str = 'lhd') -> str:
    if shot in SHOT_DESCRIPTIONS:
        return SHOT_DESCRIPTIONS[shot]
    m = _SHOT_RE.match(shot)
    if not m:
        return shot
    if m['a']:
        a, b = seat_label(m['a'], side), seat_label(m['b'], side)
        return (f'point of view from the {a}, looking at the {b}' if m[1] == 'pov'
                else f'over the shoulder of the occupant of the {a}, looking at the {b}')
    if m['side']:
        return f"outside the car at the {seat_label(m['side'], side)} window, looking in at that occupant"
    if m['dash']:
        return f"dashboard-mounted camera facing the {seat_label(m['dash'], side)}"
    if m['screen']:
        return (f"over the shoulder of the {seat_label(m['screen'], side)} onto the "
                f"{'dashboard centre display' if m['in_dash'] else 'screen in their hands'}")
    if m['held']:
        return f"over the shoulder of the {seat_label(m['held'], side)} onto what they hold in their hands"
    return f"top-down insert onto the lap of the {seat_label(m['lap'], side)}"


def shot_subject_seat(shot: str) -> str | None:
    m = _SHOT_RE.match(shot)
    if not m:
        return {'windshield-driver': 'driver', 'windshield-passenger': 'front-passenger'}.get(shot)
    return m['b'] or m['side'] or m['dash'] or m['lap'] or m['screen'] or m['held']


def valid_shot(shot: str | None, body: Body, side: str = 'lhd') -> bool:
    if not shot:
        return False
    if shot in SHOT_DESCRIPTIONS:
        return True
    m = _SHOT_RE.match(shot)
    if not m:
        return False
    seats = [s for s in (m['a'], m['b'], m['side'], m['dash'], m['lap'], m['screen'], m['held']) if s]
    if not all(s in SEATS for s in seats) or (m['side'] and m['side'] not in SIDE_SEATS) or (m['a'] and m['a'] == m['b']) \
            or (m['in_dash'] and m['screen'] not in ('driver', 'front-passenger')):
        return False
    return all(has_seat(body, s) for s in seats)


# 'over Frelaine's shoulder onto driver' (Sevens S1P6): whose shoulder, in camera_position
_OVER_SHOULDER = re.compile(r"\bover (?:the )?([\w-]+?)(?:'s|’s) (?:left |right )?shoulder")


def _focus(panel: dict, key: str) -> str:
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    return str(focus.get(key) or '') if isinstance(focus, dict) else ''


def _seat_named(text: str, actors: dict, occ: list[Occupant]) -> str | None:
    return next((o.seat for o in occ if text and _matches(text, actors.get(o.name, {'name': o.name}))), None)


def _primary_seat(panel: dict, occ: list[Occupant]) -> str | None:
    target = ((panel.get('drama_requirements') or {}).get('focus_priority') or {})
    target = target.get('primary_target', '') if isinstance(target, dict) else str(target)
    actors = {a.get('visual_ref') or a.get('name'): a for a in panel.get('state', {}).get('actors', [])}
    for o in occ:
        if target and _matches(target, actors.get(o.name, {'name': o.name})):
            return o.seat
    refs = {_norm(r) for r in panel.get('references', [])}
    candidates = ([o for o in occ if actors.get(o.name, {}).get('in_frame')]
                  or [o for o in occ if _norm(o.name) in refs] or occ)
    return candidates[0].seat if candidates else None


HELD_SHOT = 'over the shoulder onto the held prop'
# screen and held inserts: the lens inward of the head (m), back of it, over it. 0.18 m in and back looked
# through the near shoulder of a rear passenger (Sevens S1P2); this far in and up it clears it onto the lap
_OVER_SHOULDER_M = (0.30, 0.02, 0.16)


def held_prop(panel: dict, occ: list[Occupant], subject: str | None) -> str | None:
    """The prop an over-the-shoulder shot (not wide) of a seated subject looks onto: its secondary target, a state
    prop in the subject's hands (Sevens S1P2: 'over Frelaine's shoulder onto his hands and revolver' became a
    mirror two-shot, the revolver below the front seatback)."""
    drama = panel.get('drama_requirements') or {}
    focus = drama.get('focus_priority') or {}
    if drama.get('composition_style') != 'Over-the-shoulder' or scale_of(panel) in ('WS', 'EWS') \
            or not isinstance(focus, dict) or not (holder := next((o.name for o in occ if o.seat == subject), None)):
        return None
    state = panel.get('state') or {}
    names = {a.get('name'): a.get('visual_ref') or a.get('name') for a in state.get('actors') or []}
    if any(_norm(n) not in (_norm(holder), '') and _norm(n) == _norm(str(focus.get('primary_target') or ''))
           for v in names.items() for n in v):  # the shot is on someone else, the Waiter outside (Sevens.07 S2P5)
        return None
    target = str(focus.get('secondary_target') or '').lower()
    return next((p['name'] for p in state.get('props') or [] if p.get('name') and p['name'].lower() in target
                 and names.get(prop_holder(state, p['name'])) == holder), None)


# a camera outside the car: said, or standing in the street, or at a view of the scene's outdoor place
_OUTSIDE_CAMERA = re.compile(r'\b(outside|exterior)\b|\bfrom the (roadway|sidewalk|pavement|curb|kerb|street)\b|-view-')


# the lens in the rear, the windshield what it looks at: 'behind Alisa in the rear seat looking forward … the windshield
# beyond' was filmed from the hood, through the front seatback
_FORWARD = re.compile(r'\blooking forward\b|\bbehind the (?:rear|back) seats?\b'
                      r'|\bfrom behind\b.*\bwindshield (?:\w+ ){0,3}(?:beyond|ahead)\b')


def choose_shot(panel: dict, occ: list[Occupant], body: Body, side: str = 'lhd') -> tuple[str, str]:
    """(shot id, reason): vehicle_shot, else camera_position keywords, else who is in frame."""
    explicit = panel.get('vehicle_shot')
    if valid_shot(explicit, body, side):
        return explicit, 'vehicle_shot'
    seats = {o.seat: o for o in occ}
    actors = {a.get('visual_ref') or a.get('name'): a for a in panel.get('state', {}).get('actors', [])}
    framed = [o for o in occ if actors.get(o.name, {}).get('in_frame')]
    subject = _primary_seat(panel, occ)
    if (device := screen_device(panel)) and (framed or subject):
        names = {a.get('name'): a.get('visual_ref') or a.get('name') for a in actors.values()}
        viewer = names.get(screen_viewer(panel.get('state') or {}, device, list(names)))
        seat = next((o.seat for o in occ if o.name == viewer), subject or framed[0].seat)
        dash = bool(_CAR_SCREEN.search(device)) and seat in ('driver', 'front-passenger')
        return f"screen-{'dash-' if dash else ''}{seat}", 'screen insert'
    if prop := held_prop(panel, occ, subject):
        return f'held-{subject}', f'{HELD_SHOT}: {prop}'
    cam = (panel.get('camera_position') or '').lower()

    def front(seat):
        return seat in ('driver', 'front-passenger')

    if cam:
        if re.search(r'\b(directly over|overhead|top[- ]down|bird)', cam) and subject:
            return f'lap-{subject}', 'camera_position: overhead'
        if 'mirror' in cam:
            return 'mirror-back', 'camera_position: mirror'
        if 'rear window' in cam or 'back window' in cam:
            return 'rear-window', 'camera_position: rear window'
        if ('windshield' in cam or 'looking forward' in cam) and _FORWARD.search(cam) and _camera_side(panel) != 'front':
            return 'rear-center-forward', 'camera_position: behind the rear seats, looking forward'
        if 'windshield' in cam or 'hood' in cam:
            if subject and len(framed) <= 1 and front(subject):
                return ('windshield-driver' if subject == 'driver' else 'windshield-passenger'), 'camera_position: windshield'
            return 'windshield-front', 'camera_position: windshield'
        if re.search(r'\bdash(board)?\b', cam) and subject in ('driver', 'front-passenger'):
            return f'dash-{subject}', 'camera_position: dashboard'
        if re.search(r'between[- ]the[- ]front[- ]seats|between[- ]front[- ]seats|center console|centre console', cam):
            return 'front-center-back', 'camera_position: between front seats'
        if _OUTSIDE_CAMERA.search(cam) and subject in SIDE_SEATS and len(framed) <= 1:
            return f'side-{subject}', 'camera_position: outside window'
        if (over := _OVER_SHOULDER.search(cam)) and (owner := next(
                (o for o in occ if _matches(over[1], actors.get(o.name, {'name': o.name}))), None)):
            looked = subject if subject != owner.seat else _seat_named(_focus(panel, 'secondary_target'), actors, occ)
            if looked and looked != owner.seat:
                return f'ots:{owner.seat}>{looked}', 'camera_position: over the shoulder'
        owner_text = cam.split('pov')[0] if 'pov' in cam else ''
        pov_actor = next((o for o in occ if owner_text and _matches(owner_text, actors.get(o.name, {'name': o.name}))), None)
        cam_seat = pov_actor.seat if pov_actor else infer_seat(cam, side)
        if cam_seat and subject and cam_seat != subject and has_seat(body, cam_seat):
            mode = 'pov' if 'pov' in cam or cam_seat not in seats else 'ots'
            return f'{mode}:{cam_seat}>{subject}', 'camera_position: seat'

    if subject is None:
        return 'mirror-back', 'no seated occupants'
    if len(framed) >= 2:
        rows = {front(o.seat) for o in framed}
        if rows == {False}:
            return 'front-center-back', 'two-shot in the rear row'
        if rows == {True}:
            return 'windshield-front', 'two-shot in the front row'
        return 'mirror-back', 'front and rear occupants in frame'
    gaze = seats[subject].gaze_seat if subject in seats else None
    if gaze:
        return f'ots:{gaze}>{subject}', 'single, looking at another occupant'
    if front(subject):
        return ('windshield-driver' if subject == 'driver' else 'windshield-passenger'), 'single in the front row'
    return 'front-center-back', 'single in the rear row'


# --------------------------------------------------------------------------- camera
_HEAD_HALF_M = 0.1  # half a head: the line of sight clears the pillar by it, at the top of the head


def _side_camera_y(body: Body, hx: float, hy: float, hz: float, cam_x: float) -> float:
    """The y of an outside camera at |x| = cam_x looking in at a head: abeam of it, or forward enough that the line
    of sight passes ahead of a sedan's raked C-pillar (render3d.shapes._build_cabin), which stands beside a rear
    passenger's head: straight in, the sketch was the pillar (Billionaire S2P4)."""
    if not body.trunk_len or body.open_bed or body.roof_z <= body.belt_z:
        return hy + 0.05
    rake = C_PILLAR_RAKE_M / (body.roof_z - body.belt_z)
    front = (body.rear_wall_y + rake * (max(body.belt_z, min(hz + _HEAD_HALF_M, body.roof_z)) - body.belt_z)
             + C_PILLAR_DEPTH_M / 2 * math.hypot(1, rake))  # the slanted pillar's front face at head height
    t = (body.half_width + 0.06 - C_PILLAR_INSET_M - abs(hx)) / (cam_x - abs(hx))  # pillar plane along the sight line
    return max(hy + 0.05, hy + (front + _HEAD_HALF_M - hy) / t)


def build_camera(shot: str, body: Body, side: str, scale: str, aspect: tuple[int, int],
                 subject: str | None = None, group: bool = False) -> Camera:
    """Tight scales re-aim at the subject and narrow the lens; a group MS keeps the mount's framing."""
    head = lambda s: head_point(s, body, side)  # noqa: E731
    front_z = body.cushion_z + HEAD_ABOVE_CUSHION
    rear_wall = body.rear_wall_y
    hw = body.half_width
    hidden = None
    m = _SHOT_RE.match(shot)
    subject = shot_subject_seat(shot) or subject

    if shot == 'windshield-front':
        pos, tgt, fov = (0.0, body.dash_y + 1.15, front_z + 0.1), (0.0, -0.25, front_z - 0.12), 46
    elif shot in ('windshield-driver', 'windshield-passenger'):
        hx, hy, hz = head(subject)
        pos, tgt, fov = (-hx * 0.4, body.dash_y + 1.05, hz + 0.04), (hx, hy, hz - 0.02), 42
    elif shot == 'rear-center-forward':
        pos, tgt, fov = (0.22, body.back_y - 0.5, front_z + 0.12), (0.0, body.dash_y + 0.6, front_z - 0.15), 60
    elif shot == 'front-center-back':
        pos, tgt, fov = (0.0, -0.05, front_z), (0.0, body.back_y - 0.6, front_z - 0.08), 48
    elif shot == 'mirror-back':
        pos, tgt, fov = (0.0, body.dash_y + 0.05, body.roof_z - 0.1), (0.0, body.back_y - 0.35, front_z - 0.12), 64
    elif shot == 'rear-window':
        pos, tgt, fov = (0.0, rear_wall - body.trunk_len - 0.8, front_z + 0.12), (0.0, 0.0, front_z - 0.05), 50
    elif m and m['side']:
        hx, hy, hz = head(subject)
        sign = 1 if hx > 0 else -1
        pos, tgt, fov = (sign * (hw + 1.0), _side_camera_y(body, hx, hy, hz, hw + 1.0), hz), (hx, hy, hz - 0.03), 46
    elif m and m['dash']:
        hx, hy, hz = head(subject)
        pos, tgt, fov = (hx * 0.15, body.dash_y - 0.04, hz - 0.06), (hx, hy, hz), 52
    elif m and m['lap']:
        x, y = seat_xy(subject, body, side)
        pos, tgt, fov = (x, y + 0.12, body.cushion_z + 0.78), (x, y + 0.32, body.cushion_z + 0.05), 50
    elif m and (m['screen'] or m['held']):  # a held prop sits where a held screen does
        hx, hy, hz = head(subject)
        tgt = (0.0, body.dash_y - 0.02, hz - 0.3) if m['in_dash'] else (hx, hy + 0.35, hz - 0.4)
        inward = -1 if hx > 0 else 1  # over the shoulder nearer the cabin centre
        side_m, back_m, up_m = _OVER_SHOULDER_M
        pos, fov = (hx + inward * side_m, hy - back_m, min(hz + up_m, body.roof_z - 0.06)), 50
    elif m and m['a']:
        ax, ay, az = head(m['a'])
        bx, by, bz = head(m['b'])
        seat_x, turned = ax, by < ay - 0.3
        if turned:  # turned around: look past the inner edge of the own headrest
            ax = math.copysign(min(abs(ax), 0.1), ax) if ax else 0.0
            ay -= 0.12
        if m[1] == 'pov':
            pos, hidden = (ax, ay + 0.06, az), m['a']
        else:
            dx, dy = ax - bx, ay - by
            n = math.hypot(dx, dy) or 1.0
            ux, uy = dx / n, dy / n
            px, py = -uy, ux
            centre = (0.0, body.back_y / 2)
            # turned around, the owner's head is already by the centre line: a step toward a centre point could go
            # either way and put the lens against the own headrest; step away from the own seat instead
            if px * seat_x > 0 if turned else px * (centre[0] - ax) + py * (centre[1] - ay) < 0:
                px, py = -px, -py
            # behind the owner, then sideways toward the cabin centre so the owner keeps to a frame edge
            pos = (max(-hw + 0.08, min(hw - 0.08, ax + ux * 0.15 + px * 0.22)),
                   ay + uy * 0.15 + py * 0.22, min(az + 0.05, body.roof_z - 0.06))
        tgt, fov = (bx, by, bz - 0.02), 50
    else:
        raise ValueError(f'unknown shot: {shot}')

    if m and (m['screen'] or m['held']):
        hfov, vfov = tight_fov(fov, aspect, 'MS' if scale == 'WS' else scale, math.dist(pos, tgt))
    elif scale != 'WS' and subject and not (m and m['lap']) and not (group and scale == 'MS'):
        hx, hy, hz = head(subject)
        tgt = (hx, hy, hz - (0.2 if scale == 'MS' else 0.0))  # MS frames to the chest
        if hidden == subject:
            hidden = None
        hfov, vfov = tight_fov(fov, aspect, scale, math.dist(pos, tgt))
    else:
        hfov, vfov = frame_fovs(fov, aspect, 'h')
    return Camera(tuple(pos), tuple(tgt), hfov, vfov, hidden)


_FACE_SEEN = 0.34   # cos(head direction, toward the lens) at three-quarter toward the camera or better
_FACE_LOST = -0.34  # three-quarter from behind or worse: `facing` no longer shows the face


def _face_turn(shot: str, cam: Camera, occ: list[Occupant], body: Body, side: str, scale: str, ratio: tuple[int, int],
               subject: str | None, group: bool, profile: bool = False) -> tuple[str, Camera] | None:
    """A CU or ECU whose mount sees the subject's back of the head (S2P1: the mirror behind a passenger turned to the
    rear seat) — or, in dialogue (they look at someone) unless camera_position asks for a profile, their profile —
    turns to the mount that sees the face, as room close shots do (view_choice.facing_view): over the shoulder of
    whom they look at when that shows the face, else the mount showing it most. Lap and screen inserts look at hands,
    not faces. None keeps the shot."""
    m = _SHOT_RE.match(shot)
    seat = shot_subject_seat(shot) or subject
    o = next((o for o in occ if o.seat == seat), None)
    lost = _FACE_SEEN if o and o.gaze_seat and not profile else _FACE_LOST
    if o is None or (m and (m['lap'] or m['screen'] or m['held'])) or (now := _face_cos(cam, o, body, side)) >= lost:
        return None
    partner = f'ots:{o.gaze_seat}>{seat}' if o.gaze_seat else None
    windshield = {'driver': 'windshield-driver', 'front-passenger': 'windshield-passenger'}.get(seat)
    shots = [s for s in dict.fromkeys([
        partner, *(f'ots:{x.seat}>{seat}' for x in occ), f'side-{seat}', f'dash-{seat}', windshield,
        'mirror-back', 'front-center-back', 'rear-center-forward']) if s and s != shot and valid_shot(s, body, side)]
    scored = {s: (c, _face_cos(c, o, body, side)) for s in shots
              for c in [build_camera(s, body, side, scale, ratio, seat, group=group)]}
    if partner in scored and scored[partner][1] >= _FACE_SEEN:
        return partner, scored[partner][0]
    best = max(scored, key=lambda s: scored[s][1], default=None)
    return (best, scored[best][0]) if best and scored[best][1] > now else None


def _ots_seat(shot: str) -> str | None:
    """The seat whose occupant's shoulder an 'ots:A>B' or a screen shot looks over."""
    m = _SHOT_RE.match(shot)
    return m['a'] if m and m[1] == 'ots' else (m['screen'] or m['held']) if m else None


_SHOULDER_HALF_M = 0.2  # half a seated adult's shoulder width


def _shoulder_side(cam: Camera, o: Occupant, body: Body, side: str) -> str:
    """Frame side of the OTS owner's near shoulder ('' when no part of head or shoulders is on the frame): they sit
    beside the lens, so `placement` calls them out of frame. A long-lens close shot from 0.2 m beside the owner's
    head frames none of them; the block still drew a 'foreground shoulder' the sketch lacks, and the render seated
    the subject on the wrong side to fit it (Billionaire-fresh S1P2)."""
    _, r, _ = basis(cam)
    hx, hy, hz = head_point(o.seat, body, side)
    shoulder = (hx, hy, hz - 0.25)
    points = [(hx, hy, hz), shoulder, *([c + k * _SHOULDER_HALF_M * rc for c, rc in zip(shoulder, r)] for k in (-1, 1))]
    if not any(on_frame(project(cam, q)) for q in points):
        return ''
    across = sum(rc * (p - c) for rc, p, c in zip(r, shoulder, cam.position))
    return 'frame-right' if across > 0 else 'frame-left'
