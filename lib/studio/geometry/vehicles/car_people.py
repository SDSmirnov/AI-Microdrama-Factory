"""Who sits in the car and who stands at its door, and where they look."""
import functools
import logging
import math
import re
from dataclasses import dataclass, replace

from lib.core.utils import off_screen_source, speaker_lines
from lib.studio.geometry.blocking.blocking import Camera, basis, lateral
from lib.studio.geometry.vehicles.car_body import Body, door_of, has_seat, head_point, seat_xy
from lib.studio.geometry.vehicles.mannequin_colors import MANNEQUIN_COLORS, palette
from lib.studio.geometry.vehicles.seats import SEATS, _OUTSIDE, _seat_in, infer_seat

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Occupant:
    name: str
    seat: str
    color: str = 'red'
    color_hex: str = '#d62828'
    gaze_seat: str | None = None   # seat of the occupant they look at
    gaze: str = 'forward'          # forward | window | down | <seat> | <outsider's name>
    gaze_at: tuple | None = None   # head of the outsider they look at


@dataclass(frozen=True)
class Outsider:
    """Someone in frame standing outside the car at an open door: getting in or out, talking in, holding it."""
    name: str
    door: str                      # the seat whose door they stand at
    color: str = 'red'
    color_hex: str = '#d62828'
    gaze_seat: str | None = None   # seat of the occupant they look at; else into the car at the door's seat


def _norm(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', '', (name or '').lower())


def _mention(text: str, actor: dict) -> int | None:
    """Where the actor is named in text, or None. 'Kidnapper' names The-Kidnapper."""
    norm = _norm(text)
    keys = {_norm(actor.get('name', '')), _norm(actor.get('visual_ref', ''))} - {''}
    found = [norm.find(k) for k in keys if k in norm] + [0 for k in keys if norm and norm in k]
    return min(found) if found else None


def _matches(text: str, actor: dict) -> bool:
    return _mention(text, actor) is not None


def scene_cast(panel: dict, scene: dict | None) -> tuple[str, ...]:
    """Everyone named in the scene's panels: the names palette colours, so a person keeps one colour all scene."""
    return tuple(sorted({n for p in (scene or {}).get('panels', [panel])
                         for a in p.get('state', {}).get('actors', []) if (n := a.get('name'))}))


@functools.cache
def _undrawn(panel_index, name: str, base: str) -> None:
    logger.warning(f"    ⚠️  P{panel_index}: {name} is in frame outside {base}, away from its doors: the sketch cannot "
                   "draw them, the render places them from the text")


def _is_outside(a: dict) -> bool:
    """Outside the vehicle: said so, or placed at an anchor of a place and in no vehicle."""
    return a.get('vehicle_position') == 'outside' or bool(_OUTSIDE.search((a.get('position') or '').lower())) \
        or a.get('vehicle_position') == 'none' and bool((a.get('placement') or {}).get('anchor'))


def occupants(panel: dict, side: str, body: Body, cast: tuple = ()) -> list[Occupant]:
    """Seated actors, coloured by name over the scene's cast; legacy panels without vehicle_position fall back to the
    position text."""
    seated = {}
    for actor in panel.get('state', {}).get('actors', []):
        explicit = actor.get('vehicle_position')
        seat = infer_seat(explicit if explicit else actor.get('position'), side)
        if seat and has_seat(body, seat):
            seated.setdefault(seat, actor)
    seated = sorted(seated.items(), key=lambda item: SEATS.index(item[0]))
    colors = palette({*(cast or scene_cast(panel, None)), *(a.get('name') or f'occupant-{i}' for i, (_, a) in enumerate(seated))})
    out = [a for a in panel.get('state', {}).get('actors', []) if _is_outside(a)]
    result = []
    for i, (seat, actor) in enumerate(seated):
        gaze_text = (actor.get('gaze_target') or '').lower()
        hits = [(pos, s) for s, other in seated if other is not actor
                if (pos := _mention(gaze_text, other)) is not None]
        gaze_seat = min(hits)[1] if hits else None  # 'X, then Y' looks at X
        # at someone outside the car, or a head turned to the glass: out of the window (Sevens.07 S1 P2/P4 looked at
        # Janet at her cafe table and faced the hood)
        looks_out = any(_matches(gaze_text, o) for o in out) or re.search(
            r'\b(window|door)', f"{gaze_text} {(actor.get('head_direction') or '').lower()}")
        gaze = (gaze_seat or ('down' if re.search(r'\b(phone|lap|down|hands|floor)\b', gaze_text)
                              else 'window' if looks_out else 'forward'))
        color, hex_ = colors[actor.get('name') or f'occupant-{i}']
        result.append(Occupant(actor.get('visual_ref') or actor.get('name', f'occupant-{i}'),
                               seat, color, hex_, gaze_seat, gaze))
    return result


# A door someone stands at outside the car: the image model drew the door shut and the person through it, or seated
# them inside (Shekley S9P4: the man at the open rear door was missing from the sketch and the block).
_AT_DOOR = re.compile(r"\b(?:at|by|beside|in|outside|holding|leaning (?:in|on|into|through))\s+(?:the\s+)?(?:open(?:ed)?\s+)?"
                      r"(?:[\w'-]+\s+){0,3}(?:door|doorway|window)\b")  # not 'beyond [rear-window]': a passer-by
# 'facing Ruslan, who stands at the open rear-right door': where the other one is, not this person's own door
_OTHERS_CLAUSE = re.compile(r'\bwho\b[^,;.]*')
STAND_OUT_M = 0.45    # an outsider's centre beyond the door sill
STAND_BACK_M = 0.1    # and toward the rear: in the V of the open door and the body, abreast of the seat
STAND_HEAD_M = 1.6    # positions.HEAD_Z standing
ROAD_Z = -0.65        # road surface under a car's floor (render3d.shapes._build_cabin)


def outsiders(panel: dict, occ: list[Occupant], body: Body, side: str, cast: tuple = ()) -> list[Outsider]:
    """Who is in frame outside the car at a door: the door their position names, else that of the first occupant
    their position or gaze names, else the first occupant's."""
    actors = panel.get('state', {}).get('actors', [])
    by_name = {a.get('visual_ref') or a.get('name'): a for a in actors}
    seated = {o.name for o in occ}
    colors = palette(cast or scene_cast(panel, None))
    out = []
    for a in actors:
        name, pos = a.get('visual_ref') or a.get('name'), _OTHERS_CLAUSE.sub('', (a.get('position') or '').lower())
        if not a.get('in_frame') or name in seated or not _AT_DOOR.search(pos) or not (
                a.get('vehicle_position') == 'outside' or _OUTSIDE.search(pos)):
            continue
        gaze = (a.get('gaze_target') or '').lower()

        def named(text):
            hits = [(_mention(text, by_name.get(o.name, {'name': o.name})), i) for i, o in enumerate(occ)]
            return [occ[i].seat for at, i in sorted(h for h in hits if h[0] is not None)]
        door = next((d for d in (door_of(_seat_in(pos, side)), *map(door_of, named(pos) + named(gaze)),
                                 *(door_of(o.seat) for o in occ)) if d and has_seat(body, d)), None)
        if door:
            color, hex_ = colors.get(a.get('name'), MANNEQUIN_COLORS[0])
            out.append(Outsider(name, door, color, hex_, next(iter(named(gaze)), None)))
    return out


def outsider_head(u: Outsider, body: Body, side: str) -> tuple[float, float, float]:
    x, y = seat_xy(u.door, body, side)
    return (math.copysign(body.half_width + 0.06 + STAND_OUT_M, x), y - STAND_BACK_M,
            ROAD_Z - body.floor_h + STAND_HEAD_M)


def _look(head, target) -> tuple[float, float]:
    """(yaw, pitch) in degrees from head to target; yaw 0 = toward the hood, +90 = toward the vehicle's left."""
    dx, dy, dz = (t - h for t, h in zip(target, head))
    return math.degrees(math.atan2(-dx, dy)), math.degrees(math.atan2(dz, math.hypot(dx, dy)))


def outsider_yaw(u: Outsider, body: Body, side: str) -> tuple[float, float]:
    return _look(outsider_head(u, body, side), head_point(u.gaze_seat or u.door, body, side))


def facing_outsiders(occ: list[Occupant], outs: list[Outsider], panel: dict, body: Body, side: str) -> list[Occupant]:
    """An occupant whose gaze names no other occupant but names someone at a door looks at them."""
    actors = {a.get('visual_ref') or a.get('name'): a for a in panel.get('state', {}).get('actors', [])}
    def turned(o):
        gaze = (actors.get(o.name, {}).get('gaze_target') or '').lower()
        hit = None if o.gaze_seat else next((u for u in outs if _matches(gaze, actors.get(u.name, {'name': u.name}))), None)
        return replace(o, gaze=hit.name, gaze_at=outsider_head(hit, body, side)) if hit else o
    return [turned(o) for o in occ]


# A belted sitter turns the head over the shoulder about this far from the hood and looks the rest with the eyes:
# the full 139° to Alisa behind him read 'three-quarter from behind, twisted round' from the mirror, and every render
# turned his seat round to fit it (Billionaire-fresh S1P4, S1P8, S2P3).
HEAD_TURN_MAX_DEG = 100.0


def head_yaw(o: Occupant, body: Body, side: str) -> tuple[float, float]:
    """(yaw, pitch) in degrees; yaw 0 = toward the hood, +90 = toward the vehicle's left (−x); at most
    HEAD_TURN_MAX_DEG either way."""
    hx, hy, hz = head_point(o.seat, body, side)
    if o.gaze_at:
        yaw, pitch = _look((hx, hy, hz), o.gaze_at)
        return math.copysign(min(abs(yaw), HEAD_TURN_MAX_DEG), yaw), pitch
    if o.gaze_seat:
        tx, ty, _ = head_point(o.gaze_seat, body, side)
        yaw = math.degrees(math.atan2(-(tx - hx), ty - hy))
        return math.copysign(min(abs(yaw), HEAD_TURN_MAX_DEG), yaw), 0.0
    if o.gaze == 'window':
        return (90.0 if hx < 0 else -90.0), 0.0
    return 0.0, (-35.0 if o.gaze == 'down' else 0.0)


def _face_xy(o: Occupant, body: Body, side: str) -> tuple[float, float]:
    yaw = math.radians(head_yaw(o, body, side)[0])
    return -math.sin(yaw), math.cos(yaw)


def speaker_seat(panel: dict, occ: list[Occupant]) -> str | None:
    """The seat of the first occupant the panel's dialogue gives a line ('Ruslan-Vikontov (m): "…"')."""
    seats = {_norm(o.name): o.seat for o in occ}
    return next((seat for head, _ in speaker_lines(panel.get('dialogue') or '')
                 if off_screen_source(head) is None and (seat := seats.get(_norm(re.sub(r'\s*\(.*?\)', '', head))))), None)


def _face_cos(cam: Camera, o: Occupant, body: Body, side: str) -> float:
    hx, hy, _ = head_point(o.seat, body, side)
    yaw = math.radians(head_yaw(o, body, side)[0])
    dx, dy = cam.position[0] - hx, cam.position[1] - hy
    return (-math.sin(yaw) * dx + math.cos(yaw) * dy) / (math.hypot(dx, dy) or 1.0)


def _window_side(cam: Camera, o: Occupant, body: Body, side: str) -> str:
    """Frame side of the person's own door window, '' for a middle seat, a door behind the lens or a camera outside
    at that window: the side the panel judge's seats_seen is held to."""
    x, y = seat_xy(o.seat, body, side)
    if not x or abs(cam.position[0]) > body.half_width and cam.position[0] * x > 0:
        return ''
    return lateral(cam, (math.copysign(body.half_width, x), y, body.belt_z + 0.2)) or ''


def seats_face(cam: Camera) -> str:
    """'camera' when the lens looks toward the rear (every seat faces the hood, so toward it), 'away' toward the
    hood, '' across the cabin."""
    f = basis(cam)[0][1]
    return 'camera' if f < -0.5 else 'away' if f > 0.5 else ''
