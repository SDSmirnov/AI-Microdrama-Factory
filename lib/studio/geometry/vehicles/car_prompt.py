"""The car blocking prompt block, and what QA checks of it."""
import math

from lib.core.prompts import MANNEQUIN_LEGEND
from lib.studio.geometry.blocking.blocking import (
    BLOCKING_OVERRIDES, Camera, basis, equivalent_focal_mm, eyeline, facing, frame_band_line, head_views, screen_line,
    shot_size_line,
)
from lib.studio.geometry.vehicles.car_body import (
    Body, _inside_cabin, door_name, head_point, seat_label, seat_row, seat_xy,
)
from lib.studio.geometry.vehicles.car_people import (
    Occupant, _face_xy, _window_side, head_yaw, outsider_head, outsider_yaw, seats_face,
)
from lib.studio.geometry.vehicles.car_shots import HELD_SHOT, _SHOT_RE, _ots_seat, _shoulder_side, describe_shot
from lib.studio.geometry.vehicles.vehicle_geometry import Blocking, DOOR_SHOT, Street, _out_placement, _placement

_BODY_TOWARD = {'camera': 'with the body toward the camera', 'away': 'with their back to the camera',
                '': 'facing the hood'}


def _facing(cam: Camera, o: Occupant, body: Body, side: str) -> str:
    """How the head reads in this camera; a head turned toward the rear names the body too: 'three-quarter from
    behind' alone drew Ruslan sitting reversed in his front seat (Billionaire-fresh S1P4), and 'twisted round over the
    shoulder' turned his torso and then the seat: the body stays in the seat, only the head turns."""
    head = facing(cam, head_point(o.seat, body, side), _face_xy(o, body, side))
    if abs(head_yaw(o, body, side)[0]) <= 90:
        return head
    return f'seated {_BODY_TOWARD[seats_face(cam)]}, glancing back over the shoulder, the body square in the seat; head: {head}'


def _door(cam: Camera, o: Occupant, body: Body, side: str) -> str:
    x, _ = seat_xy(o.seat, body, side)
    if not x:
        return ''
    if abs(cam.position[0]) > body.half_width and cam.position[0] * x > 0:
        return 'their door window frames them in the foreground'
    side_of = _window_side(cam, o, body, side)
    return f'their own door and window on {side_of}' if side_of else 'their own door is behind the camera'


def _background(cam: Camera, body: Body) -> str:
    f, _, _ = basis(cam)
    y = cam.position[1]
    if f[2] < -0.7:
        return 'Background: seat cushion, lap and footwell (top-down).'
    if not _inside_cabin(cam, body):
        if y > body.dash_y:
            return ('Camera outside, in front of the car: hood edge, windshield frame and A-pillars in the '
                    'foreground; the cabin and rear seats behind the occupants.')
        if y < body.rear_wall_y:
            return ('Camera outside, behind the car: rear-glass frame in the foreground; headrests and the '
                    'occupants, then the windshield with the road ahead.')
        return 'Camera outside at a side window: door and window frame in the foreground; the far-side windows behind the occupants.'
    if f[1] < -0.5:
        return ('Background: the seat rows behind and the rear window / tailgate glass, with the road receding; '
                'the windshield and dashboard are behind the camera and NOT visible.')
    if f[1] > 0.5:
        return 'Background: the dashboard and the windshield, with the road ahead.'
    return f"Background: the vehicle's {'right' if f[0] > 0 else 'left'}-side doors and windows."


def _eyeline(b: Blocking, o: Occupant) -> str | None:
    if o.gaze == 'down':
        return 'eyes lowered'
    if o.gaze_at:
        return eyeline(b.camera, head_point(o.seat, b.body, b.side), o.gaze_at, head_yaw(o, b.body, b.side)[1], o.gaze)
    looked_at = next((x for x in b.occupants if o.gaze_seat and x.seat == o.gaze_seat), None)
    if looked_at is None:
        return None
    return eyeline(b.camera, head_point(o.seat, b.body, b.side), head_point(looked_at.seat, b.body, b.side),
                   head_yaw(o, b.body, b.side)[1], looked_at.name)


_SEATS_FACE = {
    'camera': 'Every seat faces the hood, so here every seat faces the camera: draw seat cushions and backrest fronts '
              'toward the lens, never a seat back; anyone turned toward the rear twists in their forward-facing seat '
              '(hips and body toward the camera, head and shoulders turned), never sits reversed.',
    'away': 'Every seat faces the hood, away from the camera: the lens sees backrests; anyone turned '
            'toward the camera twists over their own seatback, never sits reversed.',
}

# Pass 2's PROFILE token for each head view of blocking.facing
_PROFILE_TOKENS = (('face toward', 'FRONTAL'), ('three-quarter toward', '3Q-FRONT'), ('in profile', 'SIDE'),
                   ('three-quarter from behind', '3Q-REAR'), ('back of the head', 'BACK'))


def profile_tokens(b: Blocking) -> dict[str, str]:
    """name → the PROFILE token of each drawn occupant's head in this camera: Pass 2 wrote 3Q-REAR from Pass 1A's
    chest toward the rear seat, where the block had the head in profile (Billionaire-fresh S1P4)."""
    hidden, cam = b.hidden, b.camera
    return {o.name: next(t for k, t in _PROFILE_TOKENS
                         if facing(cam, head_point(o.seat, b.body, b.side), _face_xy(o, b.body, b.side)).startswith(k))
            for o in b.occupants if o.name not in hidden and _placement(cam, o, b.body, b.side)[2]}


def seat_truth(b: Blocking) -> dict[str, tuple]:
    """name → (row, own window's frame side or '', which way their seat faces or '', the head views a judge may read
    their head as (blocking.head_views; () with the head off frame), the block's head text) for each seated person, the
    POV holder (the camera) and people the block does not draw excepted: what the panel judge's seats_seen is held
    to (qa_gate.apply_seat_gate). A drawn intruder is the judge's own BLOCKING artifact, not a seat to check."""
    hidden, cam, body, side = b.hidden, b.camera, b.body, b.side
    truth = {}
    for o in b.occupants:
        if o.seat == cam.hidden_seat or o.name in hidden:
            continue
        head = _placement(cam, o, body, side)[2] and (head_point(o.seat, body, side), _face_xy(o, body, side))
        truth[o.name] = (seat_row(o.seat), _window_side(cam, o, body, side), seats_face(cam),
                         head_views(cam, *head) if head else (), facing(cam, *head) if head else '')
    return truth


def street_line(street: Street) -> str:
    seen = f": {', then '.join(f'[{i}]' for i in street.seen)}" if street.seen else ''
    return (f'Beyond the glass behind them: the street of {street.place}, as its reference {street.view} shows it'
            f'{seen}.')


def blocking_block(b: Blocking, with_sketch: bool = False, band: bool = True) -> str:
    """band: the sketch is sent whole, its frame a band (False: no band note); an open gate's sketch spans the render
    (`blocking.gate_line`, in the panel prompt)."""
    body = b.body
    wheel = 'left' if b.side == 'lhd' else 'right'
    rows = body.rows
    shoulder = _ots_seat(b.shot)
    size = shot_size_line(b.scale)
    where = ('outside the car, forward of the open door, looking back past whoever stands at it into the cabin'
             if b.reason.endswith(DOOR_SHOT) else describe_shot(b.shot, b.side))
    if (m := _SHOT_RE.match(b.shot)) and m['screen']:
        viewer = next((o.name for o in b.occupants if o.seat == shoulder), 'the occupant')
        size = screen_line(viewer, 'the dashboard centre display' if m['in_dash'] else 'the screen in their hands', b.scale)
    elif m and m['held']:
        viewer = next((o.name for o in b.occupants if o.seat == shoulder), 'the occupant')
        prop = b.reason.split(f'{HELD_SHOT}: ', 1)[-1].split(';')[0]
        size = (f"Shot size: {b.scale} over {viewer}'s shoulder onto {prop} in their hands: the shoulder and the back "
                f"of the head edge the frame, out of focus; the hands and {prop} are sharp in the frame centre.")
    lines = [
        f'VEHICLE BLOCKING — AUTHORITATIVE (computed from 3D seat geometry; {BLOCKING_OVERRIDES}, and any seat or '
        'visibility wording):',
        f"Vehicle: {b.vehicle}, {body.label}, {rows} seat row{'s' * (rows > 1)}, steering wheel on the vehicle's "
        f'{wheel} side.',
        f'Shot: {b.shot} — camera {where}; lens ≈ {equivalent_focal_mm(b.camera)} mm full-frame equivalent.',
        size,
        _background(b.camera, body),
        *([street_line(b.street)] if b.street else []),
    ]
    for o in b.occupants:
        if o.seat == shoulder:
            edge = _shoulder_side(b.camera, o, body, b.side)
            lines.append(f'- {o.name} — {seat_label(o.seat, b.side)}: ' + (
                f'over-the-shoulder foreground at {edge}: back of the head and shoulder, out of focus; the face is '
                'not visible.' if edge else 'beside the lens, out of frame: the camera sits at their shoulder, and '
                'at this lens none of them shows — do not draw this person.'))
            continue
        place, visible, head = _placement(b.camera, o, body, b.side)
        details = [_facing(b.camera, o, body, b.side), _eyeline(b, o)] if head else []
        tail = ''.join(f'; {d}' for d in [*details, _door(b.camera, o, body, b.side)] if d) if visible \
            else ' — do not draw this person'
        sketch = f' [{o.color} mannequin]' if with_sketch and visible else ''
        lines.append(f'- {o.name}{sketch} — {seat_label(o.seat, b.side)}: {place}{tail}.')
    for u in b.outsiders:
        place, visible, head = _out_placement(b.camera, u, body, b.side)
        hp, (yaw, pitch) = outsider_head(u, body, b.side), outsider_yaw(u, body, b.side)
        looked = next((o for o in b.occupants if o.seat == (u.gaze_seat or '')), None)
        details = [facing(b.camera, hp, (-math.sin(math.radians(yaw)), math.cos(math.radians(yaw)))),
                   looked and eyeline(b.camera, hp, head_point(looked.seat, body, b.side), pitch, looked.name)] if head else []
        tail = ''.join(f'; {d}' for d in details if d) if visible else ' — do not draw this person'
        sketch = f' [{u.color} mannequin]' if with_sketch and visible else ''
        lines.append(f'- {u.name}{sketch} — standing outside the car at the open {door_name(u.door, b.side, body)}: '
                     f'{place}{tail}.')
    for door in dict.fromkeys(u.door for u in b.outsiders):
        lines.append(f'The {door_name(door, b.side, body)} stands open on its front hinges, its rear edge swung out; '
                     'whoever stands at it is outside the car, between the open door and the body, never in the cabin.')
    f, r, _ = basis(b.camera)
    if abs(f[1]) > 0.5:
        left_on = 'frame-right' if r[0] < 0 else 'frame-left'
        lines.append(f"The vehicle's left side appears on {left_on} in this shot "
                     f"(camera faces the {'hood' if f[1] > 0 else 'rear'}).")
        lines.append(_SEATS_FACE[seats_face(b.camera)])  # Billionaire-fresh S1P4/P8: front seats drawn reversed
    lines.append(f'Physical rules: exactly {rows} seat rows; one person per seat, seated upright and belted-in posture '
                 'unless the action says otherwise; heads below the roof liner; only the listed people are in the car.')
    if with_sketch:
        lines.append('IMAGE 1 is a 3D blocking sketch of this exact camera: copy its camera position, lens, perspective, '
                     'seat layout, pillars and window openings, and each coloured mannequin\'s place, size and head '
                     f'direction. {MANNEQUIN_LEGEND} Grey cabin shapes take the vehicle reference\'s materials; empty '
                     'window openings are tinted glass with the scene\'s exterior behind them.')
        if b.gate:
            lines.append('IMAGE 1 spans the whole image you render, from this camera.')
        elif band and b.sketch_width > 1:
            lines.append(frame_band_line('cabin'))
    return '\n'.join(lines)
