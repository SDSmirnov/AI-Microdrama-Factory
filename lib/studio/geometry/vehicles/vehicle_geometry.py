"""Car-interior blocking: seats, shots and projection shared by the prompt block and the 3D sketch.

Vehicle frame: x = toward the vehicle's right, y = toward the hood (0 = front hip point), z = up from the floor.
"""
import logging
import math
from dataclasses import dataclass

from lib.studio.geometry.blocking.blocking import (
    Camera, basis, gate_width, parse_aspect, placement, project, scale_of, sketch_width,
)
from lib.studio.geometry.rooms.room_models import srgb_hex_to_linear
from lib.studio.geometry.vehicles.car_body import (
    BODIES, Body, INTERIOR_SUFFIXES, _no_cabin, cabin, door_name, has_seat, head_point, seat_xy, vehicle_base,
)
from lib.studio.geometry.vehicles.car_people import (
    Occupant, Outsider, ROAD_Z, _is_outside, _matches, _undrawn, facing_outsiders, head_yaw, occupants, outsider_head,
    outsider_yaw, outsiders, scene_cast, speaker_seat,
)
from lib.studio.geometry.vehicles.car_shots import (
    _OUTSIDE_CAMERA, _face_turn, _ots_seat, _primary_seat, _shoulder_side, build_camera, choose_shot, door_camera,
)
from lib.studio.geometry.vehicles.seats import SEATS

logger = logging.getLogger(__name__)

DOOR_SHOT = 'reframed forward of the open door to hold who stands at it'


def _placement(cam: Camera, o: Occupant, body: Body, side: str) -> tuple[str, bool, bool]:
    if cam.hidden_seat == o.seat:
        return 'the camera IS this person (POV) — not visible', False, False
    hx, hy, hz = head_point(o.seat, body, side)
    place = placement(cam, (hx, hy, hz), (hx, hy + 0.05, body.cushion_z + 0.3))
    u, v, depth = project(cam, (hx, hy, hz))
    if o.seat == 'driver' and not place[1] and depth > 0 and 0 <= v <= 1 and -_DRIVER_EDGE <= u <= 1 + _DRIVER_EDGE:
        # a render frames a little wider than the lens: a driver just past the edge drew an empty wheel (Sevens S2P2)
        return f"at the {'frame-left' if u < 0.5 else 'frame-right'} edge, at the wheel, cut by the frame", True, False
    return place


_DRIVER_EDGE = 0.25  # share of the frame width past its edge the driver's head still counts as drawn


def _out_placement(cam: Camera, u: Outsider, body: Body, side: str) -> tuple[str, bool, bool]:
    hx, hy, hz = outsider_head(u, body, side)
    return placement(cam, (hx, hy, hz), (hx, hy, hz - 0.6))


CAR_SKETCH_WIDTH = 2.0  # portrait car sketch width over frame width, at least (blocking.SKETCH_HFOV_MAX still caps it)


@dataclass(frozen=True)
class Street:
    """The street outside a car in an area scene (street_cars.with_street): its place, its view looking the way
    the camera does, and the anchors that axis crosses beyond the car, nearest first."""
    place: str
    view: str
    seen: tuple[str, ...] = ()


@dataclass(frozen=True)
class Blocking:
    vehicle: str
    body_key: str
    side: str
    shot: str
    reason: str
    camera: Camera
    occupants: tuple[Occupant, ...]
    aspect: tuple[int, int]
    scale: str = 'WS'
    view_aspect: float = 0.0  # interior view PNG width / height (blocking_sketch.panel_blocking)
    gate: tuple[int, int] | None = None  # open gate: the aspect rendered, all of it spanned by an unmarked sketch
    outsiders: tuple[Outsider, ...] = ()
    street: Street | None = None

    @property
    def sketch_width(self) -> float:
        """A portrait cabin sketch shows at least CAR_SKETCH_WIDTH frames across: the 3:4 interior view gave thin
        side bands, too little cabin around a close shot to place it. An open gate's spans its render."""
        if self.gate:
            return gate_width(self.aspect, self.gate)
        w, h = self.aspect
        least = CAR_SKETCH_WIDTH * w / h if h > w else 0.0
        return sketch_width(self.aspect, self.camera.hfov, max(self.view_aspect, least))

    @property
    def body(self) -> Body:
        return BODIES[self.body_key]

    @property
    def view(self) -> str:
        """The interior view the camera looks along: toward the rear is From-Entrance (from the rear-view mirror),
        toward the hood or across the cabin To-Entrance (from behind the rear seat), so the view PNG shows what the
        panel's background shows (vehicle_views)."""
        return self.vehicle + INTERIOR_SUFFIXES[basis(self.camera)[0][1] >= 0]

    @property
    def hidden(self) -> tuple[str, ...]:
        """Occupants the block says not to draw: out of the camera's view and not its over-the-shoulder partner."""
        shoulder = _ots_seat(self.shot)
        return tuple(o.name for o in self.occupants
                     if not (_shoulder_side(self.camera, o, self.body, self.side) if o.seat == shoulder
                             else _placement(self.camera, o, self.body, self.side)[1])) + tuple(
            u.name for u in self.outsiders if not _out_placement(self.camera, u, self.body, self.side)[1])


_STREET_SCALES = ('EWS', 'WS', 'MWS')  # a street camera this wide shows the car in the street, not its cabin


def _street_shot(panel: dict, scene: dict | None, lookup, in_frame: list[dict], at_car: set[str]) -> bool:
    """In an area, complex or route scene with an outdoor place, a panel aimed at someone away from the car (the woman at her café
    table, over a rider's shoulder) or a wide street camera (_OUTSIDE_CAMERA): the street's blocking draws the car and
    its riders (street_cars.riders). A close shot on a rider, with her seen through the glass behind him, and a
    written vehicle_shot are the cabin's."""
    environment = (scene or {}).get('environment') or {}
    if panel.get('vehicle_shot') or environment.get('kind') not in ('area', 'complex', 'route') or not any(
            (lookup(f'{p}-View-Primary') or {}).get('type') == 'Outdoor' for p in environment.get('places') or []):
        return False
    if scale_of(panel) in _STREET_SCALES and _OUTSIDE_CAMERA.search((panel.get('camera_position') or '').lower()):
        return True
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    target = str(focus.get('primary_target') or '') if isinstance(focus, dict) else ''
    on_rider = any(_matches(target, a) for a in in_frame if (a.get('visual_ref') or a.get('name')) in at_car)
    away = any((a.get('visual_ref') or a.get('name')) not in at_car for a in in_frame)
    return away and not (on_rider and scale_of(panel) in _FACE_SCALES + ('MCU',))


def panel_blocking(panel: dict, scene: dict | None, lookup, aspect: str = '9:16') -> Blocking | None:
    """`lookup(name) -> ref JSON | None`."""
    base = vehicle_base(panel, scene, lookup)
    if not base:
        return None
    if not (found := cabin(base, lookup)):
        _no_cabin(base)
        return None
    body_key, side = found
    body = BODIES[body_key]
    cast = scene_cast(panel, scene)
    occ = occupants(panel, side, body, cast)
    seated = {o.name for o in occ}
    outs = outsiders(panel, occ, body, side, cast)
    occ = facing_outsiders(occ, outs, panel, body, side)
    in_frame = [a for a in panel.get('state', {}).get('actors', []) if a.get('in_frame')]
    # someone in frame half in the car (leaning out of a door, at the rear glass) breaks seat geometry
    if not seated & {a.get('visual_ref') or a.get('name') for a in in_frame} or any(
            (a.get('visual_ref') or a.get('name')) not in seated and not _is_outside(a) for a in in_frame):
        return None
    drawn = seated | {u.name for u in outs}
    for a in in_frame:
        if (name := a.get('visual_ref') or a.get('name')) not in drawn:
            _undrawn(panel.get('panel_index'), name, base)
    if _street_shot(panel, scene, lookup, in_frame, seated | {u.name for u in outs}):
        return None
    shot, reason = choose_shot(panel, occ, body, side)
    ratio, scale, subject, group = parse_aspect(aspect), scale_of(panel), _primary_seat(panel, occ), len(in_frame) >= 2
    cam = build_camera(shot, body, side, scale, ratio, subject, group=group)
    if lost := next((u for u in outs if not _out_placement(cam, u, body, side)[1]), None):
        cam, reason = door_camera(lost, subject, body, side, ratio, scale), f'{reason}; {DOOR_SHOT}'
        return Blocking(base, body_key, side, shot, reason, cam, tuple(occ), ratio, scale, outsiders=tuple(outs))
    profile = 'profile' in (panel.get('camera_position') or '').lower()
    if scale in _FACE_SCALES and (turn := _face_turn(shot, cam, occ, body, side, scale, ratio, subject, group, profile)):
        if reason == 'vehicle_shot':  # Pass 2 wrote the frame text for this mount: a turned sketch contradicts it
            logger.warning("panel %s: %s %s sees the back of %s's head; re-run `scenes` for %s",
                           panel.get('panel_index'), scale, shot, next((o.name for o in occ if o.seat == subject), subject), turn[0])
        else:
            shot, cam = turn
            reason = f'{reason}; turned to see the face'
    # the one speaking is the shot at any scale: the image model turns a speaker's back of the head to the lens
    # whatever the block says (Billionaire S1P3: a mirror-back two-shot of the front passenger talking to the rear
    # seat), so even a mount Pass 2 chose turns; a profile is enough below a close-up
    elif (speaker := speaker_seat(panel, occ)) and scale in _SPEAKER_SCALES \
            and (turn := _face_turn(shot, cam, occ, body, side, scale, ratio, speaker, group, profile=True)):
        logger.info("panel %s: %s %s sees the back of the speaker's head: %s", panel.get('panel_index'), scale, shot, turn[0])
        shot, cam = turn
        reason = f'{reason}; turned to see the speaker'
    return Blocking(base, body_key, side, shot, reason, cam, tuple(occ), ratio, scale, outsiders=tuple(outs))


_FACE_SCALES = ('CU', 'ECU')
_SPEAKER_SCALES = ('MCU', 'MS', 'MWS')


def sketch_spec(b: Blocking, max_px: int = 1024) -> dict:
    body = b.body
    w, h = b.aspect
    scale = max_px / max(w, h)
    k = b.sketch_width
    hfov = b.camera.hfov if k == 1 else math.degrees(2 * math.atan(math.tan(math.radians(b.camera.hfov) / 2) * k))
    band = {'frame_width_px': max(1, round(w * scale))} if k > 1 and not b.gate else {}  # unwidened: same cache keys
    return {
        'body': {k: getattr(body, k) for k in Body.__dataclass_fields__ if k != 'label'},
        'drive_side': b.side,
        'seats': {s: [*seat_xy(s, body, b.side)] for s in SEATS if has_seat(body, s)},
        'occupants': [{
            'name': o.name, 'seat': o.seat, 'color': srgb_hex_to_linear(o.color_hex),
            'hip': [*seat_xy(o.seat, body, b.side)],
            'head': [*head_point(o.seat, body, b.side)],
            'yaw_pitch': [*head_yaw(o, body, b.side)],
            'hidden': b.camera.hidden_seat == o.seat,
        } for o in b.occupants] + [{
            'name': u.name, 'seat': f'outside-{u.door}', 'color': srgb_hex_to_linear(u.color_hex),
            'hip': [*(hp := outsider_head(u, body, b.side))[:2]], 'head': [*hp],
            'yaw_pitch': [*outsider_yaw(u, body, b.side)], 'body_yaw': math.copysign(90.0, hp[0]),
            'posture': 'standing', 'floor_z': ROAD_Z - body.floor_h,
        } for u in b.outsiders],
        **({'open_doors': sorted({door_name(u.door, b.side, body) for u in b.outsiders})} if b.outsiders else {}),
        'camera': {'position': list(b.camera.position), 'target': list(b.camera.target), 'hfov': hfov},
        'width_px': max(1, round(w * scale * k)), 'height_px': max(1, round(h * scale)), **band,
    }
