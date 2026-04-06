"""Cars standing in a place: their spot, who sits in them, the room they take."""
import dataclasses
import logging
import math
import re
from typing import NamedTuple

from lib.core.prompts import BELTED_SEATS
from lib.core.utils import ANCHOR_ID
from lib.studio.continuity.ledger import area_of, environment_kind, scene_places, street_turns
from lib.studio.geometry.blocking.blocking import basis, project
from lib.studio.geometry.blocking.car_track import Spot, bearing, car_spot
from lib.studio.geometry.blocking.in_frame import _seen
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _crossed, _segment_hits
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.blocking.resting_spots import carried_box
from lib.studio.geometry.blocking.room_model import view_suffix
from lib.studio.geometry.blocking.view_choice import usable_views
from lib.studio.geometry.render3d.car_cabin import B_PILLAR_Y, PILLAR_M, SIDE_M
from lib.studio.geometry.render3d.lens_lines import LENS_CLEAR_M
from lib.studio.geometry.positions.positions import Pose, location_anchors, panel_place
from lib.studio.geometry.positions.spatial_claims import stated_posture
from lib.studio.geometry.positions.spots import _PERSONAL_M
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.people_names import names_person
from lib.studio.geometry.vehicles import vehicle_geometry, car_body, car_people
from lib.studio.geometry.vehicles.seats import SEATS, _seat_in, infer_seat, vehicle_kind
from lib.studio.geometry.views.view_geometry import view_camera

logger = logging.getLogger(__name__)


def street_place(scene: dict | None, lookup, panel: dict | None = None) -> str | None:
    """The outdoor place a scene's vehicle stands or drives in: an area's, a complex's (its riders get out at the
    gates), a single scene's own street, for a car its text seats someone in (scene_vehicle); of a route's streets the
    one the panel is in. A crosscut's places are apart."""
    if environment_kind(scene) == 'crosscut':
        return None
    streets = {p: a for p in scene_places(scene) if (lookup(f'{p}-View-Primary') or {}).get('type') == 'Outdoor'
               and (a := location_anchors(f'{p}-View-Primary', lookup))}
    told = [panel, *reversed(_before(panel, scene))] if panel and street_turns(scene) else []
    return next(filter(None, (_street_named(p, streets) for p in told)), next(iter(streets), None))


def _before(panel: dict, scene: dict | None) -> list[dict]:
    """The scene's panels before this one, in order."""
    index = panel.get('panel_index') or 0
    return sorted((p for p in (scene or {}).get('panels') or [] if (p.get('panel_index') or 0) < index),
                  key=lambda p: p.get('panel_index') or 0)


def _street_named(panel: dict, streets: dict[str, dict]) -> str | None:
    """The street a panel is set in, else the one whose own anchors its people and props are placed at, else the one of
    the view `annotate` stored after a car's interior (it takes the anchors out of the riders' text)."""
    if (place := area_of(panel_place(panel))) in streets:
        return place
    state = panel.get('state') or {}
    said = {i for t in (*(state.get('actors') or []), *(state.get('props') or []))
            for i in (*ANCHOR_ID.findall((t.get('position') or '').lower()), (t.get('placement') or {}).get('anchor'))}
    ids = {p: {o['id'] for k in ('objects', 'zones') for o in a.get(k, []) if o.get('id')} for p, a in streets.items()}
    own = {p: said & i - set().union(*(j for q, j in ids.items() if q != p)) for p, i in ids.items()}
    return max((p for p in own if own[p]), key=lambda p: len(own[p]), default=None) or next(
        (s for ref in panel.get('location_references') or () if (s := area_of(ref)) in streets), None)


def _spot(panel: dict, scene: dict | None, lookup, street: str, anchors: dict, side: str, car: str) -> Spot | None:
    """car_spot; along a route by the panels in this street only, the car driving away from the corner it
    came by, or to the only one a scene's first street has."""
    if not (corners := street_turns(scene)):
        return car_spot(panel, anchors, side, car, scene)
    before = [(p, street_place(scene, lookup, p)) for p in _before(panel, scene)]
    came = next((s for _, s in reversed(before) if s != street), None)
    back = (street, came) in {(a, b) for a, b, _ in corners} if came else street not in {a for a, _, _ in corners}
    return car_spot(panel, anchors, side, car, {**scene, 'panels': [p for p, s in before if s == street]},
                    way=-1 if back else 1)


_FACE_TO_FACE_M = 0.7  # the least between them: a close-up's lens fits between two faces
_COMPANY_M = 0.8  # between someone at the car's door and whoever stands with them, no distance stated
RIDER_FLOOR_M = 0.2  # a car seat over a chair's: the cabin floor ~0.35 m off the road, its cushion 0.3 m over that


def scene_vehicle(scene: dict | None, lookup, panel: dict | None = None) -> str | None:
    """The scene place that is a vehicle with interior views, else one a panel actor sits in by the text ('seated
    behind the wheel of the cab': Sevens.07 S5P6 sat the driver on the kerb, the cab not among the scene's places)."""
    said = [w.capitalize() for a in ((panel or {}).get('state') or {}).get('actors') or []
            if stated_posture(f"{a.get('pose') or ''} {a.get('position') or ''}") == 'seated'
            for w in re.findall(r'\b(?:in|of|inside) (?:the|a|his|her|their) ([a-z]+)\b', (a.get('position') or '').lower())]
    return next((p for p in (*scene_places(scene), *said) if lookup(f'{p}{car_body.INTERIOR_SUFFIXES[0]}')),
                None)


def _looked_out(actor: dict, others: dict[str, Pose], anchors: dict) -> tuple[float, float] | None:
    """(x, y) metres of whom or what a rider looks at outside: a placed person their gaze or head direction names,
    else an anchor it names."""
    text = f"{actor.get('gaze_target') or ''} {actor.get('head_direction') or ''}".lower()
    if who := next((q for n, q in others.items() if names_person(n, text)), None):
        return who.metres(anchors['room_m'])
    if item := next((o for i in ANCHOR_ID.findall(text)
                     if (o := match_anchor(i, anchors, strict=True))), None):
        return float(item.get('x', 0.5)) * anchors['room_m'][0], float(item.get('y', 0.5)) * anchors['room_m'][1]
    return None


# a rear rider's seated body turns this far toward whom they look at outside, the head the rest: turned square to
# the window, her legs stuck out through the cab's door (Sevens.07 S5P6)
_RIDER_TURN_DEG = 30.0
_BODY_HALF_M = 0.25  # someone standing: half their depth
_CAR_CLEAR_M, _CAR_STEP_M = 3.0, 0.25  # a wide street lens keeps this far off the riders' car, backing off by steps
_ASIDE_COST = 2.0  # a step aside turns the shot, a step back only lengthens it
_OFF_CAR_EDGE = 0.1  # the subject's head keeps this share of the frame width off its sides
# a closer street lens stands in the car only to look out of it (over a rider's shoulder, out of the window); one
# aimed into it keeps this far off its body (Sevens S2P8: an MS from the cab's trunk at its riders)
_CAR_SKIN_M = LENS_CLEAR_M + 0.1  # past the space the sketch strikes a car from (lens_lines.blocks_lens)


def _in_car(car: Spot, label: str, x: float, y: float, margin: float = 0.0) -> bool:
    """A point of the place on the car's box, or within `margin` of its sides."""
    width, length = carried_box(label) or (1.8, 4.5)
    right, ahead = car.local(x, y)
    return abs(right) <= width / 2 + margin and abs(ahead) <= length / 2 + margin


def _off_car(shot: tuple, spot: dict, label: str, room_m, poses: dict[str, Pose], subject: str | None,
             margin: float = _CAR_CLEAR_M) -> tuple:
    """A street shot whose lens stands within `margin` of the riders' car (a wide one _CAR_CLEAR_M; a closer one
    _CAR_SKIN_M, unless it looks out of the car) backs off along its axis until clear, inside the place, stepping aside when a
    rider would cover the subject's head: the car is seen in the street, not through (Sevens S1P3: 0.9 m off its flank
    at 'the cab crawls past the terrace', the driver filled the frame; S1P5: straight back put Janet behind the
    driver's head). The nearest clear spot, straight back before aside: a lens asked head-on stays head-on. A close
    lens is refitted to its new distance. Else it stays."""
    camera = shot[0]
    w, d = room_m
    car = Spot.of_box(spot, room_m)
    if margin == _CAR_SKIN_M and not _in_car(car, label, *camera.target[:2]):
        return shot  # a close lens in the car looking out of it: over a rider's shoulder, out of the window
    cx, cy, cz = camera.position
    fx, fy = camera.target[0] - cx, camera.target[1] - cy
    n = math.hypot(fx, fy) or 1.0
    fx, fy = fx / n, fy / n
    head = _head(poses[subject], room_m) if subject in poses else None

    def clear(px, py) -> bool:
        lens = dataclasses.replace(camera, position=(px, py, cz))
        return 0.1 <= px <= w - 0.1 and 0.1 <= py <= d - 0.1 and not _in_car(car, label, px, py, margin) \
            and not (head and (_blocked_by(lens.position, head, poses, room_m, subject)
                               or not _OFF_CAR_EDGE <= project(lens, head)[0] <= 1 - _OFF_CAR_EDGE))

    if not _in_car(car, label, cx, cy, margin):
        return shot
    spots = ((k * _CAR_STEP_M, s * j * _CAR_STEP_M) for k in range(1, int(2 * max(w, d) / _CAR_STEP_M))
             for j in range(9) for s in ((1, -1) if j else (1,)))
    for back, side in sorted(spots, key=lambda m: m[0] + _ASIDE_COST * abs(m[1])):
        px, py = cx - fx * back - fy * side, cy - fy * back + fx * side
        if clear(px, py):
            logger.info(f"    street camera backed {back:.2f} m, {side:+.2f} m aside, off the riders' car")
            moved = dataclasses.replace(camera, position=(px, py, cz))
            if margin == _CAR_SKIN_M:
                nearer = math.dist(camera.position, camera.target) / math.dist(moved.position, moved.target)
                moved = dataclasses.replace(moved, **{f: math.degrees(2 * math.atan(math.tan(math.radians(
                    getattr(camera, f)) / 2) * nearer)) for f in ('hfov', 'vfov')})
            return (moved, *shot[1:])
    return shot


_ROUND_DEG = sorted(range(-48, 49, 4), key=abs)
_WHOLE_FACE_M = 0.22  # the lens's line to a head passes another this far off: under it half a face is covered


_HEADREST_M = (0.28, 0.1, 0.24)  # wide, deep, high, centred on the head of whoever sits in the seat
_HEADREST_BACK_M = 0.17  # ... and this far behind it
_HALF_FACE_M = 0.07


class Cabin(NamedTuple):
    """What stands between a street lens and the riders of a car, in the car's frame: (x, y, width, depth, height) of
    each front headrest and B-pillar, 0 high = to the roof. The sketch leaves the headrests out, the render draws them
    (Billionaire S3P5: both rear riders filmed through them)."""
    spot: Spot
    solids: tuple

    def covers(self, lens, pose: Pose, room_m) -> bool:
        """One of them covers part of this rider's face."""
        if pose.posture != 'seated' or not pose.rides:
            return False
        head, (cx, cy) = _head(pose, room_m), self.spot.local(*lens[:2])
        hx, hy = self.spot.local(*head[:2])
        n = math.hypot(hx - cx, hy - cy) or 1.0
        ux, uy = (hx - cx) / n, (hy - cy) / n
        return any(_segment_hits((cx, cy, lens[2]), (hx - uy * side, hy + ux * side, head[2]),
                                 (x - w / 2, y - d / 2, head[2] - h / 2 if h else 0.0),
                                 (x + w / 2, y + d / 2, head[2] + h / 2 if h else math.inf), 0.0)
                   for x, y, w, d, h in self.solids for side in (-_HALF_FACE_M, 0.0, _HALF_FACE_M))


def cabin_of(box: tuple, lookup, room_m) -> Cabin | None:
    """The Cabin of the riders' car (its sketch box from `riders`)."""
    if not (found := car_body.cabin(box[0].removesuffix('-Exterior'), lookup)):
        return None
    body = car_body.BODIES[found[0]]
    middle = _box_middle(body)
    rest = -car_body.HEAD_BEHIND_HIP - _HEADREST_BACK_M - middle
    return Cabin(Spot.of_box(box[3], room_m), tuple(
        solid for s in (-1, 1) for solid in ((s * body.front_x, rest, *_HEADREST_M),
                                             (s * (body.half_width + SIDE_M), B_PILLAR_Y - middle, *PILLAR_M, 0.0))))


def _box_middle(body) -> float:
    """The middle of the car's box, bumper to bumper, ahead of the front seats' hips."""
    return (body.dash_y + body.hood_len + body.rear_wall_y - body.trunk_len) / 2


def faces_clear(shot: tuple, poses: dict[str, Pose], names: list[str], room_m, cabin: Cabin | None = None) -> bool:
    """Every head of `names` is in frame with its whole face uncovered (the over-the-shoulder partner covers by design)."""
    others = {n: p for n, p in poses.items() if n != shot[3]}
    return _seen(shot[0], poses, names, room_m) == len(names) and not any(
        _blocked_by(shot[0].position, _head(poses[n], room_m), others, room_m, n, _WHOLE_FACE_M)
        or cabin and cabin.covers(shot[0].position, poses[n], room_m) for n in names if n != shot[3])


def round_company(shot: tuple, box: tuple, poses: dict[str, Pose], names: list[str], subject: str, room_m,
                  cabin: Cabin | None = None) -> tuple | None:
    """The shot swung round its subject, the least that uncovers every head of `names` outside the riders' car; None
    when no swing does. The asked view stays: a rider behind the driver's head, one of a pair behind the other."""
    camera, (sx, sy) = shot[0], poses[subject].metres(room_m)
    car = Spot.of_box(box[3], room_m)

    def swung(point, a):
        dx, dy = point[0] - sx, point[1] - sy
        return sx + dx * math.cos(a) - dy * math.sin(a), sy + dx * math.sin(a) + dy * math.cos(a), point[2]

    for a in map(math.radians, _ROUND_DEG):
        lens = dataclasses.replace(camera, position=swung(camera.position, a), target=swung(camera.target, a))
        x, y, _ = lens.position
        if 0.1 <= x <= room_m[0] - 0.1 and 0.1 <= y <= room_m[1] - 0.1 and not _in_car(car, box[2], x, y, _CAR_SKIN_M) \
                and faces_clear((lens, *shot[1:]), poses, names, room_m, cabin):
            return (lens, *shot[1:])
    return None


_THROUGH_STEPS = 40  # samples of the lens's line: under 0.25 m apart in a 10 m shot, a car is 1.8 m wide


def through_car(camera, person: Pose, box: tuple, room_m) -> bool:
    """The riders' car (its sketch box from `riders`) stands on the lens's line to this person, or holds the lens."""
    _, _, label, spot = box
    car = Spot.of_box(spot, room_m)
    (cx, cy, _), (px, py) = camera.position, person.metres(room_m)
    return any(_in_car(car, label, cx + (px - cx) * t, cy + (py - cy) * t)
               for t in (k / _THROUGH_STEPS for k in range(_THROUGH_STEPS)))


def _not_together(one: Pose, other: Pose, placement: dict, spot: Spot, room_m) -> bool:
    """Two at the car's doors who do not stand as two: in one spot, both named at one door, or across the car."""
    return math.dist(one.metres(room_m), other.metres(room_m)) < _PERSONAL_M \
        or _across_car(one, other, placement, spot, room_m)


def _across_car(one: Pose, other: Pose, placement: dict, spot: Spot, room_m) -> bool:
    """The two stand at opposite flanks, farther apart than the placement says."""
    a, b = one.metres(room_m), other.metres(room_m)
    return spot.local(*a)[0] * spot.local(*b)[0] < 0 and 0 < float(placement.get('distance_m') or 0) < math.dist(a, b)


_OFF_FLANK_M = 0.45  # someone on foot by a car, off its side
_TOGETHER_M = 1.5  # ... and whoever stands this near them moves with them


def _off_body(standing: dict[str, Pose], flank: int, car: str, label: str, spot: Spot, room_m) -> dict[str, Pose]:
    """People on foot whose anchor's spot the car stands on, moved aside off its flank with those they stand with: the
    one the panels before had people get out at (`flank`: 1 its right, -1 its left), else the nearer."""
    width = (carried_box(label) or (1.8, 4.5))[0]
    hit = [n for n, p in standing.items() if _in_car(spot, label, *p.metres(room_m), _BODY_HALF_M)]
    if not hit:
        return {}
    group = [n for n, p in standing.items() if any(math.dist(p.metres(room_m), standing[h].metres(room_m)) <= _TOGETHER_M
                                                   for h in hit)]
    rights = [spot.local(*standing[n].metres(room_m))[0] for n in group]
    side = flank or (1 if sum(rights) >= 0 else -1)
    dx, dy = spot.turned(side * (width / 2 + _OFF_FLANK_M - min(side * r for r in rights)), 0)
    return {n: dataclasses.replace(p, x=p.x + dx / room_m[0], y=p.y + dy / room_m[1], anchor=None,
                                   rides=f'beside {car}', car_at=(spot.x / room_m[0], spot.y / room_m[1]))
            for n in group for p in [standing[n]]}


def _exit_flank(panel: dict, scene: dict | None, body, side: str) -> int:
    """The side of the car (1 right, -1 left) whose door the latest panel before this one has someone out at; 0 none."""
    for p in reversed(_before(panel, scene)):
        if out := car_people.outsiders(p, car_people.occupants(p, side, body), body, side):
            return 1 if car_people.outsider_head(out[0], body, side)[0] > 0 else -1
    return 0


def _door_company(panel: dict, at_door: dict[str, Pose], others: dict[str, Pose], car: str, spot: Spot,
                  room_m) -> dict[str, Pose]:
    """Whoever stands placed against someone at the car's door goes there with them: along the flank toward the rear
    (the open door bars the way forward), at the placement's distance. Two who look at each other
    keep facing. One at their very door, or at a door across the car yet placed nearer than the car is wide, is with them too."""
    moved = {}
    # a stated distance to someone before one only read off their shared spot
    for a in sorted((panel.get('state') or {}).get('actors') or [], key=lambda a: not (a.get('placement') or {}).get('target')):
        name, placement = a.get('name'), a.get('placement') or {}
        own = others.get(name)
        host = placement.get('target') or next((n for n, p in at_door.items() if n != name and name in at_door and math.dist(
            p.metres(room_m), at_door[name].metres(room_m)) < _PERSONAL_M), None)
        if host not in at_door or host in moved or name in at_door and not _not_together(
                at_door[name], at_door[host], placement, spot, room_m) or not own or own.posture != 'standing' or own.carried_by:
            continue
        gap = max(float(placement.get('distance_m') or 0) or _COMPANY_M, _FACE_TO_FACE_M)
        dx, dy = spot.turned(0, -gap)
        looks = own.looks_at == host
        moved[name] = dataclasses.replace(own, x=at_door[host].x + dx / room_m[0],
                                          y=at_door[host].y + dy / room_m[1], anchor=None,
                                          facing_deg=spot.yaw if looks else own.facing_deg, rides=f'beside {car}',
                                          car_at=(spot.x / room_m[0], spot.y / room_m[1]))
        if host in others and others[host].looks_at == name:
            moved[host] = dataclasses.replace(at_door[host], facing_deg=(spot.yaw + 180) % 360, looks_at=name)
    return moved


def riders(panel: dict, scene: dict | None, lookup, base: str, anchors: dict,
           others: dict[str, Pose] | None = None) -> tuple[dict[str, Pose], tuple]:
    """In the street of an area scene with a car: ({name: Pose} of each person seated in it, its sketch box as a
    carried entry), the car at car_spot, its seats where the cabin puts them. A rider is seen through the glass; a rear
    one turns to whom or what they look at out there (others: the street's people). Whoever stands outside at one of
    its doors (car_people.outsiders) stands there, not at the street anchor their placement names (Sevens.07
    S3P1: 4.7 m from the cab whose door the hunter held), and whoever is placed against them with them."""
    others = others or {}
    if not (car := scene_vehicle(scene, lookup, panel)) or street_place(scene, lookup, panel) != base \
            or not (found := car_body.cabin(car, lookup)):
        return {}, ()
    body_key, side = found
    if not (spot := _spot(panel, scene, lookup, base, anchors, side, car)):
        return {}, ()
    body = car_body.BODIES[body_key]
    w, d = anchors['room_m'][:2]
    middle = _box_middle(body)
    facing = spot.yaw
    by_ref = {a.get('visual_ref') or a.get('name'): a for a in (panel.get('state') or {}).get('actors') or []}
    at_door = {}
    for u in car_people.outsiders(panel, car_people.occupants(panel, side, body), body, side):
        said = (by_ref[u.name].get('position') or '').lower()
        if not (car.lower() in said or vehicle_kind(said) or _seat_in(said, side)):
            continue  # at the cafe's door, not the car's
        ox, oy, _ = car_people.outsider_head(u, body, side)
        sx, sy = car_body.seat_xy(u.gaze_seat or u.door, body, side)
        px, py = spot.at(ox, oy - middle)
        at_door[by_ref[u.name].get('name')] = Pose(
            px / w, py / d, bearing(*spot.turned(sx - ox, sy - oy)), 'standing', None, 'vehicle',
            rides=f"at {car}'s open {car_body.door_name(u.door, side, body)}", car_at=(spot.x / w, spot.y / d))
    at_door |= _door_company(panel, at_door, others, car, spot, (w, d))
    label = f"{car.replace('-', ' ')} vehicle"
    on_foot = {a['name']: q for a in by_ref.values() if (q := others.get(a.get('name'))) and a['name'] not in at_door
               and a.get('vehicle_position') not in SEATS and q.posture == 'standing' and not q.carried_by}
    at_door |= _off_body(on_foot, _exit_flank(panel, scene, body, side), car, label, spot, (w, d))
    others = {**others, **at_door}
    seated = {}
    for a in (panel.get('state') or {}).get('actors') or []:
        seat = a.get('vehicle_position')
        if seat not in SEATS and stated_posture(f"{a.get('pose') or ''} {a.get('position') or ''}") \
                == 'seated':  # 'seated behind the wheel of the cab' left 'none' sat on the kerb (Sevens.07 S5P6)
            seat = infer_seat(a.get('position'), side)
        if seat in SEATS and car_body.has_seat(body, seat):
            sx, sy = car_body.seat_xy(seat, body, side)
            rx, ry = spot.at(sx, sy - middle)
            seen = None if seat in BELTED_SEATS else _looked_out(a, others, anchors)  # prompts.CAR_SEATED
            turn = 0.0 if not seen else (bearing(seen[0] - rx, seen[1] - ry) - facing + 180) % 360 - 180
            seated[a['name']] = Pose(rx / w, ry / d, (facing + turn) % 360,
                                     'seated', None, 'vehicle', floor_m=RIDER_FLOOR_M,
                                     rides=f"in {car}'s {car_body.seat_label(seat, side)}, seen through its glass",
                                     body_deg=(facing + max(-_RIDER_TURN_DEG, min(_RIDER_TURN_DEG, turn))) % 360)
    box = (f'{car}-Exterior', '', label, {'x': spot.x / w, 'y': spot.y / d, 'yaw': facing})
    return at_door | seated, (box,)


def with_street(b, panel: dict, scene: dict | None, lookup):
    """A car blocking given the street its camera looks out at in an area scene (vehicle_geometry.Street): the car's
    forward and right turned into the street's, the camera axis cast from the car to the edge of the place."""
    if not (place := street_place(scene, lookup, panel)) or not (anchors := location_anchors(f'{place}-View-Primary', lookup)) \
            or not (spot := _spot(panel, scene, lookup, place, anchors, b.side, b.vehicle)):
        return b
    (fx, fy, fz), _, _ = basis(b.camera)
    if fz < -0.7:  # top-down on a lap: no window in frame
        return b
    x, y, _ = spot
    dx, dy = spot.turned(fx, fy)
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
    if (car := car_body.vehicle_base(panel, scene, lookup)) and car_body.cabin(car, lookup) \
            and (street := street_place(scene, lookup, panel)) and not vehicle_geometry.panel_blocking(panel, scene, lookup):
        ref = street
    if view_suffix(ref):
        return ref
    return next((v for s in ('View-From-Entrance', 'View-Primary') if lookup(v := f'{ref}-{s}')), ref)
