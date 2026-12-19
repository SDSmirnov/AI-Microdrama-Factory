"""Car-interior blocking: seats, shots and projection shared by the prompt block and the Blender sketch.

Vehicle frame: x = toward the vehicle's right, y = toward the hood (0 = front hip point), z = up from the floor.
"""
import functools
import logging
import math
import os
import re
import zlib
from dataclasses import dataclass, replace

from lib.core.prompts import MANNEQUIN_LEGEND
from lib.core.utils import speaker_lines
from lib.studio.blocking import (
    BLOCKING_OVERRIDES, Camera, basis, equivalent_focal_mm, eyeline, facing, frame_band_line, frame_fovs, gate_width,
    head_views, lateral, on_frame, parse_aspect, placement, project, scale_of, screen_device, screen_line, shot_size_line,
    sketch_width, tight_fov,
)
from lib.studio.room_models import srgb_hex_to_linear
from lib.studio.render3d.shapes import C_PILLAR_DEPTH_M, C_PILLAR_INSET_M, C_PILLAR_RAKE_M

logger = logging.getLogger(__name__)

INTERIOR_SUFFIXES = ('-Interior-From-Entrance', '-Interior-To-Entrance')

SEATS = ('driver', 'front-passenger', 'rear-left', 'rear-center', 'rear-right',
         'third-left', 'third-center', 'third-right')
SIDE_SEATS = tuple(s for s in SEATS if not s.endswith('center'))

# Distinct from the grey cabin; a person's colour is hashed from their name (palette).
MANNEQUIN_COLORS = (
    ('red', '#d62828'), ('blue', '#1d6fd6'), ('yellow', '#f2c400'), ('green', '#2a9d3f'),
    ('magenta', '#c2188f'), ('cyan', '#10a5b8'), ('orange', '#ef7d10'), ('purple', '#6a3fc1'),
)
_DISTINCT = [c for c in MANNEQUIN_COLORS if c[0] in ('red', 'blue', 'yellow', 'magenta')]  # no furniture green
_REST = [c for c in MANNEQUIN_COLORS if c not in _DISTINCT]


def palette(names, shown=()) -> dict[str, tuple[str, str]]:
    """Name → (colour, hex) hashed from the name; one set of names (a scene's cast) gives every panel the same colours,
    in a room and in a car alike. A cast past the 8 colours repeats them: of the people `shown` in one frame, a later
    one sharing a colour takes one the frame has free (Sevens.07 S5P11: Frelaine, the Woman-Spectator, both blue)."""
    out = {}
    for name in sorted(names):
        start = zlib.crc32(name.encode()) % len(_DISTINCT)
        probe = _DISTINCT[start:] + _DISTINCT[:start] + _REST
        out[name] = next((c for c in probe if c not in out.values()), probe[0])
    taken = []
    for name in sorted(n for n in shown if n in out):
        if out[name] in taken:
            out[name] = next((c for c in MANNEQUIN_COLORS if c not in taken), out[name])
        taken.append(out[name])
    return out


@dataclass(frozen=True)
class Body:
    label: str
    half_width: float      # inner half width at shoulder height
    front_x: float         # |x| of the front seats
    rear_x: float          # |x| of the outer rear seats
    rear_y: float | None   # rear-row hip point, None = one row (a truck or single-cab pickup)
    third_y: float | None  # third-row hip point, None = two rows
    rear_wall_y: float     # rear glass (sedan parcel shelf / SUV tailgate / pickup cab back)
    roof_z: float
    belt_z: float          # window sill height
    cushion_z: float       # seat cushion top
    dash_y: float = 0.62   # dashboard rear face
    hood_len: float = 1.1
    trunk_len: float = 0.0  # sedan trunk or pickup bed behind the rear glass
    open_bed: bool = False  # the trunk is an open pickup bed
    floor_h: float = 0.0    # cab floor above a car's (sketch road and wheels)

    @property
    def back_y(self) -> float:
        """Hip point of the last seat row."""
        return min(y for y in (0.0, self.rear_y, self.third_y) if y is not None)

    @property
    def rows(self) -> int:
        return 1 + (self.rear_y is not None) + (self.third_y is not None)


def has_seat(body: Body, seat: str) -> bool:
    return {'rear': body.rear_y, 'third': body.third_y}.get(seat.partition('-')[0], 0.0) is not None


BODIES = {
    'sedan': Body('sedan', 0.72, 0.36, 0.44, -0.92, None, -1.38, 1.12, 0.62, 0.30, trunk_len=0.95),
    'suv': Body('2-row SUV', 0.78, 0.40, 0.48, -0.98, None, -2.00, 1.25, 0.68, 0.34),
    'suv3': Body('3-row SUV', 0.80, 0.40, 0.48, -0.98, -1.88, -2.55, 1.28, 0.68, 0.34),
    'minivan': Body('minivan', 0.80, 0.42, 0.50, -1.02, -1.95, -2.60, 1.35, 0.62, 0.36),
    'pickup': Body('crew-cab pickup', 0.76, 0.40, 0.46, -0.90, None, -1.30, 1.22, 0.72, 0.36, hood_len=1.3,
                   trunk_len=1.7, open_bed=True, floor_h=0.25),
    'pickup1': Body('single-cab pickup', 0.76, 0.40, 0.46, None, None, -0.45, 1.22, 0.72, 0.36, hood_len=1.3,
                    trunk_len=2.2, open_bed=True, floor_h=0.25),
    'truck': Body('truck cab', 0.98, 0.52, 0.48, None, None, -0.95, 1.60, 0.85, 0.45, dash_y=0.75, hood_len=0.4,
                  floor_h=0.9),
}

# The first vehicle noun a description names is the vehicle ('a sedan parked by the bus stop' is a sedan). 'walk-in':
# people walk an aisle between rows, so casting makes its inside a room; no car cabin either (a ship or
# spaceship is rooms of its own, a bulldozer one operator's seat): 'none'. Neither gets car blocking.
_BODY_WORDS = tuple((key, re.compile(rf'\b(?:{words})s?\b')) for key, words in (
    ('pickup', r'pick-?up'),
    ('truck', r'truck|lorry|semi-truck|semi-trailer|tractor[- ]trailer|big rig|18-wheeler|kamaz'),
    ('minivan', r'minivan|people carrier|van'),
    ('suv', r'suv|crossover|jeep|land cruiser|escalade|range rover|g-wagon'),
    ('sedan', r'sedan|saloon|hatchback|coupe|coupé|convertible|cabriolet|limousine|limo|taxi|station wagon|'
              r'estate car|car|automobile|taxicab|'  # 'cab' a taxi, not a truck's or a pickup's
              r'(?<!single[- ])(?<!regular[- ])(?<!double[- ])(?<!crew[- ])(?<!extended[- ])cab(?! of|[- ]?over)'),
    # a phrase starts before the generic word inside it: 'route taxi' (a marshrutka) is no taxi, 'shuttle bus' no shuttle
    ('walk-in', r'(?:passenger|dining|sleeping|sleeper|rail|train|tram|trolley|subway|metro|baggage) car|train|'
                r'carriage|railcar|wagon|tram|tramcar|streetcar|trolleycar|trolleybus|subway|metro|bus|minibus|omnibus|'
                r'double-decker|marshrutka|(?:fixed-)?route taxi|shuttle bus|coach|airliner|aircraft|airplane|plane'),
    ('none', r'locomotive|ship|boat|yacht|ferry|freighter|tanker|submarine|spaceship|starship|battleship|cruiser|'
           r'space shuttle|helicopter|bulldozer|excavator|tractor|tank|motorcycle|motorbike|bike|scooter|cart|sled|sleigh'),
))
# modifiers of the body a noun named
_BODY_VARIANTS = (('suv', 'suv3', re.compile(r'third[- ]row|three-row|3-row|7-seat|seven-seat|8-seat')),
                  ('pickup', 'pickup1', re.compile(r'single[- ]cab|regular[- ]cab|two-door')))

HEAD_ABOVE_CUSHION = 0.66   # seated eye/head-centre height above the cushion
HEAD_BEHIND_HIP = 0.12      # reclined torso puts the head behind the hip point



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


# --------------------------------------------------------------------------- seats

def drive_side(vehicle_info: dict | None = None) -> str:
    side = ((vehicle_info or {}).get('drive_side') or os.getenv('AI_DRIVE_SIDE') or 'lhd').lower()
    return side if side in ('lhd', 'rhd') else 'lhd'


def seat_xy(seat: str, body: Body, side: str = 'lhd') -> tuple[float, float]:
    """Hip point of a seat. The driver sits on the vehicle's left in LHD cars."""
    driver_sign = -1 if side == 'lhd' else 1
    if seat == 'driver':
        return driver_sign * body.front_x, 0.0
    if seat == 'front-passenger':
        return -driver_sign * body.front_x, 0.0
    row, _, lateral = seat.partition('-')
    y = body.rear_y if row == 'rear' else body.third_y
    if y is None:
        raise ValueError(f'{body.label} has no {row} row')
    return {'left': -body.rear_x, 'center': 0.0, 'right': body.rear_x}[lateral], y


def head_point(seat: str, body: Body, side: str = 'lhd') -> tuple[float, float, float]:
    x, y = seat_xy(seat, body, side)
    return x, y - HEAD_BEHIND_HIP, body.cushion_z + HEAD_ABOVE_CUSHION


def seat_row(seat: str) -> str:
    """'front', 'rear' or 'third'."""
    return {'rear': 'rear', 'third': 'third'}.get(seat.partition('-')[0], 'front')


def seat_label(seat: str, side: str = 'lhd') -> str:
    """Human seat name; rear seats also say whom they sit behind."""
    behind = {'left': 'driver' if side == 'lhd' else 'front passenger',
              'right': 'front passenger' if side == 'lhd' else 'driver'}
    row, _, lateral = seat.partition('-')
    if seat in ('driver', 'front-passenger'):
        return seat.replace('-', ' ') + ' seat'
    where = f'behind the {behind[lateral]}' if lateral in behind else 'middle'
    return f"{seat.replace('-', ' ')} seat ({where})"


_OUTSIDE = re.compile(r'\b(outside|sidewalk|curb|street|on the road)\b')

_SEAT_PATTERNS = (
    ('third-center', r'third[- ]row.*(middle|cent(er|re))|(middle|cent(er|re)).*third[- ]row'),
    ('third-left', r'third[- ]row.*left|left.*third[- ]row'),
    ('third-right', r'third[- ]row.*right|right.*third[- ]row'),
    ('rear-center', r'(middle|cent(er|re)) of the (rear|back)|(rear|back)[- ](middle|cent(er|re))|(middle|cent(er|re)) (rear|back) seat'),
    ('rear-driver-side', r'(rear|back)\b[^.;]*driver|behind the driver'),
    ('rear-passenger-side', r'(rear|back)\b[^.;]*passenger|behind the (front )?passenger'),
    ('rear-left', r'(rear|back)[- ]left|left (rear|back)'),
    ('rear-right', r'(rear|back)[- ]right|right (rear|back)'),
    ('driver', r"driver'?s? seat|behind the wheel"),
    ('front-passenger', r'(front[- ])?passenger seat|shotgun|front[- ]passenger'),
)


def infer_seat(text: str | None, side: str = 'lhd') -> str | None:
    if not text:
        return None
    if text in SEATS:
        return text
    low = text.lower()
    if _OUTSIDE.search(low) and 'seat' not in low:
        return None
    return _seat_in(low, side)


def _seat_in(low: str, side: str) -> str | None:
    for seat, pattern in _SEAT_PATTERNS:
        if re.search(pattern, low):
            if seat == 'rear-driver-side':
                return 'rear-left' if side == 'lhd' else 'rear-right'
            if seat == 'rear-passenger-side':
                return 'rear-right' if side == 'lhd' else 'rear-left'
            return seat
    return None


# --------------------------------------------------------------------------- vehicle lookup

def vehicle_base(panel: dict, scene: dict | None = None, lookup=None) -> str | None:
    """The vehicle whose interior view the panel names, else its place (Pass 1A's, else the scene's): an interior view, or (given
    `lookup`) a bare vehicle name with interior views, since Pass 1B writes no view."""
    location = (panel.get('state') or {}).get('place') or (scene or {}).get('location', '')  # ledger.panel_place
    refs = panel.get('location_references') or [location]
    for name in refs:
        for suffix in INTERIOR_SUFFIXES:
            if name and name.endswith(suffix):
                return name[: -len(suffix)]
    # its own Exterior is Pass 2's camera outside the window: still a panel in the car (Sevens.07 S2P8 had no sketch)
    if location and lookup and lookup(f'{location}{INTERIOR_SUFFIXES[0]}') \
            and all(r == f'{location}-Exterior' for r in panel.get('location_references') or ()):
        return location
    return None


def vehicle_kind(text: str) -> str | None:
    """What the first vehicle noun in text names: a BODIES key, 'walk-in', 'none' (no car cabin), or None (no
    vehicle named)."""
    text = text.lower()
    hits = [(m.start(), i, key) for i, (key, word) in enumerate(_BODY_WORDS) if (m := word.search(text))]
    if not hits:
        return None
    key = min(hits)[2]
    return next((variant for base, variant, words in _BODY_VARIANTS if key == base and words.search(text)), key)


def resolve_body(infos: list[dict]) -> str | None:
    """A BODIES key: the ref's `body` ('none': no car cabin), else the first vehicle noun its descriptions name;
    None when that noun is no car (_BODY_WORDS) or none is named."""
    for info in infos:
        if info.get('body') in (*BODIES, 'none'):
            return BODIES.get(info['body']) and info['body']
    for info in infos:
        if kind := vehicle_kind(f"{info.get('visual_desc', '')} {info.get('video_visual_desc', '')}"):
            return kind if kind in BODIES else None
    return None


@functools.cache
def _no_cabin(vehicle: str) -> None:
    logger.warning(f"    ⚠️  {vehicle}: no car cabin in its description (or `body: none`) — no car blocking; "
                   f"set `body` ({', '.join(BODIES)}) on its JSON if it is one")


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
    result = []
    for i, (seat, actor) in enumerate(seated):
        gaze_text = (actor.get('gaze_target') or '').lower()
        hits = [(pos, s) for s, other in seated if other is not actor
                if (pos := _mention(gaze_text, other)) is not None]
        gaze_seat = min(hits)[1] if hits else None  # 'X, then Y' looks at X
        gaze = (gaze_seat or ('down' if re.search(r'\b(phone|lap|down|hands|floor)\b', gaze_text)
                              else 'window' if re.search(r'\b(window|door)', gaze_text) else 'forward'))
        color, hex_ = colors[actor.get('name') or f'occupant-{i}']
        result.append(Occupant(actor.get('visual_ref') or actor.get('name', f'occupant-{i}'),
                               seat, color, hex_, gaze_seat, gaze))
    return result



# A door someone stands at outside the car: the image model drew the door shut and the person through it, or seated
# them inside (Shekley S9P4: the man at the open rear door was missing from the sketch and the block).
_AT_DOOR = re.compile(r"\b(?:at|by|beside|in|holding|leaning (?:in|on|into|through))\s+(?:the\s+)?(?:open(?:ed)?\s+)?"
                      r"(?:[\w'-]+\s+){0,3}(?:door|doorway|window)\b")  # not 'beyond [rear-window]': a passer-by
STAND_OUT_M = 0.45    # an outsider's centre beyond the door sill
STAND_BACK_M = 0.1    # and toward the rear: in the V of the open door and the body, abreast of the seat
STAND_HEAD_M = 1.6    # positions.HEAD_Z standing
ROAD_Z = -0.65        # road surface under a car's floor (render3d.shapes._build_cabin)


def door_of(seat: str | None) -> str | None:
    """The seat whose door serves this seat: a third row's is the rear door; a middle seat has none."""
    if not seat or seat.endswith('center'):
        return None
    return seat.replace('third-', 'rear-')


def door_name(door: str, side: str = 'lhd', body: Body | None = None) -> str:
    x = seat_xy(door, body or BODIES['sedan'], side)[0]
    return f"{'front' if seat_row(door) == 'front' else 'rear'} {'left' if x < 0 else 'right'} door"


def outsiders(panel: dict, occ: list[Occupant], body: Body, side: str, cast: tuple = ()) -> list[Outsider]:
    """Who is in frame outside the car at a door: the door their position names, else that of the first occupant
    their position or gaze names, else the first occupant's."""
    actors = panel.get('state', {}).get('actors', [])
    by_name = {a.get('visual_ref') or a.get('name'): a for a in actors}
    seated = {o.name for o in occ}
    colors = palette(cast or scene_cast(panel, None))
    out = []
    for a in actors:
        name, pos = a.get('visual_ref') or a.get('name'), (a.get('position') or '').lower()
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


DOOR_CAMERA_OUT_M, DOOR_CAMERA_FORWARD_M = 1.1, 1.3  # door shot: beyond and ahead of the one at the door
DOOR_SHOT = 'reframed forward of the open door to hold who stands at it'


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


def facing_outsiders(occ: list[Occupant], outs: list[Outsider], panel: dict, body: Body, side: str) -> list[Occupant]:
    """An occupant whose gaze names no other occupant but names someone at a door looks at them."""
    actors = {a.get('visual_ref') or a.get('name'): a for a in panel.get('state', {}).get('actors', [])}
    def turned(o):
        gaze = (actors.get(o.name, {}).get('gaze_target') or '').lower()
        hit = None if o.gaze_seat else next((u for u in outs if _matches(gaze, actors.get(u.name, {'name': u.name}))), None)
        return replace(o, gaze=hit.name, gaze_at=outsider_head(hit, body, side)) if hit else o
    return [turned(o) for o in occ]

# --------------------------------------------------------------------------- the driver

# A car the story does not say stands still is driven: Billionaire's bible had Ruslan's driver Mikhail only as a name,
# the screenplay seated nobody at the wheel, and every clip drove a driverless Maybach.
_PARKED = re.compile(r'(?<![\w-])(?:parked|stationary|standstill|stands still|engine (?:off|cut|switched off|dead)|'
                     r'self-driving|driverless|autopilot|robo-?taxi)(?![\w-])', re.I)
_DRIVER_ROLE = re.compile(r'\b(?:driver|chauffeur|cabbie|cab driver|taxi driver)\b', re.I)
IMPLIED_DRIVER = 'Driver'  # an extra at the wheel when no character's role is driving


def drives(info: dict | None) -> bool:
    """A base character whose role is driving (a cabbie, a chauffeur)."""
    return bool(info) and info.get('type') == 'Character' and not info.get('character_ref') and bool(
        _DRIVER_ROLE.search(f"{info.get('name') or ''} {info.get('logline_subject_info') or ''} {info.get('role') or ''}"
                            .replace('-', ' ')))


# the person, up to two words ('sits', 'is'), then the driving: never someone watching a car that drives
_DRIVING = r"(?:[\s,]+[\w']+){0,2}?[\s,]+(?:drives|is driving|steers|takes the wheel|at the wheel|behind the wheel)\b"


def said_of(name: str, text: str) -> int | None:
    """Where the text names this person (any of their name's words over two letters), else None."""
    parts = [p for p in name.split('-') if len(p) > 2]
    m = parts and re.search(rf"\b(?:{'|'.join(map(re.escape, parts))})\b", text, re.I)
    return m.start() if m else None


def said_driving(name: str, text: str) -> bool:
    """The text puts this person at the wheel: 'Frelaine drives', 'Stanton, behind the wheel', 'Frelaine sits at the
    wheel'; not 'Frelaine watches the cab driving'."""
    parts = [p for p in name.split('-') if len(p) > 2]
    return bool(parts) and bool(re.search(rf"\b(?:{'|'.join(map(re.escape, parts))})\b{_DRIVING}", text, re.I))


def at_the_wheel(state: list[dict], refs: dict, text: str = '') -> list[str]:
    """A scene state's driver seated anywhere but the wheel while nobody holds it, moved to it: the one the text says
    drives (a hero driving himself), else a character whose role is driving (Sevens.07: Cab-Driver in front-passenger
    in every cab scene, the wheel empty). The names moved."""
    seated = [i for i in state if i.get('vehicle_position') not in (None, '', 'none', 'outside')]
    if any(i['vehicle_position'] == 'driver' for i in seated):
        return []
    moved = next(([i] for i in seated if said_driving(i.get('character', ''), text)), []) or \
        next(([i] for i in seated if drives(refs.get(i.get('character', '')))), [])
    for i in moved:
        i['vehicle_position'] = 'driver'
    return [i['character'] for i in moved]


_STOWED = re.compile(r'\b(?:trunk|boot|cargo|load (?:space|bed)|hold|stowed|bound|tied)\b', re.I)


_SIDE_SAID = re.compile(r'\b(?:(sidewalk|pavement|curb|kerb)|road|street|traffic)[- ]side\b', re.I)


def _sides(info: dict) -> tuple[str, str]:
    """(kerb, road) rear seats: a left-hand drive car keeps right, its kerb on its right."""
    return ('rear-right', 'rear-left') if drive_side(info) == 'lhd' else ('rear-left', 'rear-right')


def _car(refs: dict, location: str) -> dict | None:
    return refs.get(f'{location}-Exterior') or refs.get(f'{location}{INTERIOR_SUFFIXES[0]}')


def kerb_riders(state: list[dict], refs: dict, text: str, location: str) -> list[str]:
    """A scene contract's rear rider the text sits on the kerb (sidewalk) or road side, on that side, whoever sat
    there taking their seat (Sevens.07 S2: 'Frelaine sits in the rear seat, on the sidewalk side', rear-left: the cab
    passed the cafe with him at the far window). The contract only: a panel's own text names its seat, and its seat
    camera is set from it. The names reseated."""
    if not (info := _car(refs, location)):
        return []
    kerb, road = _sides(info)
    moved = []
    for i in state:
        who = i.get('character') or ''
        said = [m for s in re.split(r'(?<=[.;])\s+', text) if (at := said_of(who, s)) is not None
                for m in _SIDE_SAID.finditer(s, at)]  # the side said after the name: '…, Janet on the road side'
        if said and i.get('vehicle_position') in (kerb, road) and i['vehicle_position'] != (
                want := kerb if said[0][1] else road):
            for other in state:
                if other.get('vehicle_position') == want:
                    other['vehicle_position'] = i['vehicle_position']
            i['vehicle_position'] = want
            moved.append(who)
    return moved


def seated_riders(state: list[dict], refs: dict, text: str = '', location: str = '') -> list[str]:
    """A person a car scene's state puts in its 'cargo' or 'trunk' while the text stows no one there, in a free
    passenger seat, the kerb side first (Sevens.07: the cab's two riders 'cargo' all the ride home, its sketches
    blank). A scene contract's items or a panel's actors; the names reseated."""
    if not (info := _car(refs, location)) or _STOWED.search(text):
        return []
    kerb, road = _sides(info)
    taken, moved = {i.get('vehicle_position') for i in state}, []
    for i in state:
        who = i.get('character') or i.get('name') or ''
        if i.get('vehicle_position') in ('cargo', 'trunk') and (refs.get(who) or {}).get('type', '').lower() == 'character':
            if seat := next((s for s in (kerb, road, 'front-passenger', 'rear-center') if s not in taken), None):
                i['vehicle_position'] = seat
                taken.add(seat)
                moved.append(who)
    return moved
    taken = {i.get('vehicle_position') for i in state}
    for i in state:
        who = i.get('character') or i.get('name') or ''
        if i.get('vehicle_position') in ('cargo', 'trunk') and (refs.get(who) or {}).get('type', '').lower() == 'character':
            if seat := next((s for s in (kerb, road, 'front-passenger', 'rear-center') if s not in taken), None):
                i['vehicle_position'] = seat
                taken.add(seat)
                moved.append(who)
    return moved


def driver_ref(vehicle: str, cast: dict, riders: tuple = (), text: str = '') -> str:
    """The base character whose role is driving and who belongs here: their role names this vehicle or a rider (Mihail,
    'Ruslan's personal driver'), or the scene names them; IMPLIED_DRIVER when none (a cabbie never drives the hero's
    own car)."""
    def role(i: dict) -> str:
        return f"{i.get('logline_subject_info') or ''} {i.get('role') or ''}".lower()
    mine = [n for n, i in cast.items() if drives(i) and (
        vehicle.lower() in role(i) or any(r.split('-')[0].lower() in role(i) for r in riders if r)
        or re.search(rf"\b{re.escape(n.split('-')[0])}\b", text, re.I))]
    return sorted(mine, key=lambda n: vehicle.lower() not in role(cast[n]))[0] if mine else IMPLIED_DRIVER


def seat_driver(panel: dict, scene: dict | None, cast: dict) -> bool:
    """Seat a driver in a car panel whose wheel is free while someone rides and nothing says the car stands still:
    the vehicle's driving character (driver_ref), else an unnamed extra. Marked `implied_driver`, so a re-run seats
    them afresh. True when seated."""
    actors = panel.setdefault('state', {}).setdefault('actors', [])
    actors[:] = [a for a in actors if not a.get('implied_driver')]
    if not (base := vehicle_base(panel, scene, cast.get)):
        return False
    infos = [i for i in (cast.get(f'{base}{s}') for s in ('-Exterior', *INTERIOR_SUFFIXES)) if i]
    if not (body_key := resolve_body(infos)):
        return False
    occ = occupants(panel, drive_side(next((i for i in infos if i.get('drive_side')), None)), BODIES[body_key])
    text = ' '.join(str(x or '') for x in (
        *((scene or {}).get(k) for k in ('location', 'scene_logline', 'initial_disposition', 'entry_state', 'exit_state')),
        *(panel.get(k) for k in ('visual_start', 'motion_prompt', 'motion_action')),
        *(a.get(k) for a in actors for k in ('pose', 'position', 'motion_action'))))
    if not occ or any(o.seat == 'driver' for o in occ) or _PARKED.search(text):
        return False
    if hero := next((a for a in actors if a.get('vehicle_position') and said_driving(a.get('name', ''), text)), None):
        hero['vehicle_position'] = 'driver'  # the text says they drive: never an extra beside them at the wheel
        return True
    name = driver_ref(base, cast, tuple(a.get('name', '') for a in actors), text)
    actors.append({'name': name, **({'visual_ref': name} if name != IMPLIED_DRIVER else {}),
                   'vehicle_position': 'driver', 'in_frame': False, 'implied_driver': True,
                   'pose': "seated at the wheel, both hands on it, body square in the seat",
                   'gaze_target': 'the road ahead',
                   'parallel_action': 'drives: both hands on the wheel, eyes on the road ahead'})
    return True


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
    from lib.studio.positions import prop_holder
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
        from lib.studio.positions import screen_viewer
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


_BODY_TOWARD = {'camera': 'with the body toward the camera', 'away': 'with their back to the camera',
                '': 'facing the hood'}


def _face_xy(o: Occupant, body: Body, side: str) -> tuple[float, float]:
    yaw = math.radians(head_yaw(o, body, side)[0])
    return -math.sin(yaw), math.cos(yaw)


def _facing(cam: Camera, o: Occupant, body: Body, side: str) -> str:
    """How the head reads in this camera; a head turned toward the rear names the body too: 'three-quarter from
    behind' alone drew Ruslan sitting reversed in his front seat (Billionaire-fresh S1P4), and 'twisted round over the
    shoulder' turned his torso and then the seat: the body stays in the seat, only the head turns."""
    head = facing(cam, head_point(o.seat, body, side), _face_xy(o, body, side))
    if abs(head_yaw(o, body, side)[0]) <= 90:
        return head
    return f'seated {_BODY_TOWARD[seats_face(cam)]}, glancing back over the shoulder, the body square in the seat; head: {head}'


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


def _inside_cabin(cam: Camera, body: Body) -> bool:
    x, y, z = cam.position
    return abs(x) < body.half_width + 0.02 and body.rear_wall_y < y < body.dash_y + 0.25 and z < body.roof_z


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


CAR_SKETCH_WIDTH = 2.0  # portrait car sketch width over frame width, at least (blocking.SKETCH_HFOV_MAX still caps it)


@dataclass(frozen=True)
class Street:
    """The street outside a car in an area scene (room_blocking.with_street): its place, its view looking the way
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
    gate: bool = False  # open gate: the sketch spans the whole GATE_ASPECT render, unmarked
    outsiders: tuple[Outsider, ...] = ()
    street: Street | None = None

    @property
    def sketch_width(self) -> float:
        """A portrait cabin sketch shows at least CAR_SKETCH_WIDTH frames across: the 3:4 interior view gave thin
        side bands, too little cabin around a close shot to place it. An open gate's spans its render."""
        if self.gate:
            return gate_width(self.aspect)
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
    """In an area scene with an outdoor place, a panel aimed at someone away from the car (the woman at her café
    table, over a rider's shoulder) or a wide street camera (_OUTSIDE_CAMERA): the street's blocking draws the car and
    its riders (room_blocking.riders). A close shot on a rider, with her seen through the glass behind him, and a
    written vehicle_shot are the cabin's."""
    environment = (scene or {}).get('environment') or {}
    if panel.get('vehicle_shot') or environment.get('kind') != 'area' or not any(
            (lookup(f'{p}-View-Primary') or {}).get('type') == 'Outdoor' for p in environment.get('places') or []):
        return False
    if scale_of(panel) in _STREET_SCALES and _OUTSIDE_CAMERA.search((panel.get('camera_position') or '').lower()):
        return True
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    target = str(focus.get('primary_target') or '') if isinstance(focus, dict) else ''
    on_rider = any(_matches(target, a) for a in in_frame if (a.get('visual_ref') or a.get('name')) in at_car)
    away = any((a.get('visual_ref') or a.get('name')) not in at_car for a in in_frame)
    return away and not (on_rider and scale_of(panel) in _FACE_SCALES + ('MCU',))


def cabin(base: str, lookup) -> tuple[str, str] | None:
    """(body key, drive side) of a vehicle from its Exterior and interior refs; None when no car cabin fits."""
    infos = [i for i in (lookup(f'{base}{s}') for s in ('-Exterior', *INTERIOR_SUFFIXES)) if i]
    if not (body_key := resolve_body(infos)):
        return None
    return body_key, drive_side(next((i for i in infos if i.get('drive_side')), None))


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
    def outside(a):  # said so, or placed at an anchor of a place and in no vehicle
        return a.get('vehicle_position') == 'outside' or bool(_OUTSIDE.search((a.get('position') or '').lower())) \
            or a.get('vehicle_position') == 'none' and bool((a.get('placement') or {}).get('anchor'))

    # someone in frame half in the car (leaning out of a door, at the rear glass) breaks seat geometry
    if not seated & {a.get('visual_ref') or a.get('name') for a in in_frame} or any(
            (a.get('visual_ref') or a.get('name')) not in seated and not outside(a) for a in in_frame):
        return None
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


def speaker_seat(panel: dict, occ: list[Occupant]) -> str | None:
    """The seat of the first occupant the panel's dialogue gives a line ('Ruslan-Vikontov (m): "…"')."""
    seats = {_norm(o.name): o.seat for o in occ}
    return next((seat for head, _ in speaker_lines(panel.get('dialogue') or '')
                 if (seat := seats.get(_norm(re.sub(r'\s*\(.*?\)', '', head))))), None)
_FACE_SEEN = 0.34   # cos(head direction, toward the lens) at three-quarter toward the camera or better
_FACE_LOST = -0.34  # three-quarter from behind or worse: `facing` no longer shows the face


def _face_cos(cam: Camera, o: Occupant, body: Body, side: str) -> float:
    hx, hy, _ = head_point(o.seat, body, side)
    yaw = math.radians(head_yaw(o, body, side)[0])
    dx, dy = cam.position[0] - hx, cam.position[1] - hy
    return (-math.sin(yaw) * dx + math.cos(yaw) * dy) / (math.hypot(dx, dy) or 1.0)


def _face_turn(shot: str, cam: Camera, occ: list[Occupant], body: Body, side: str, scale: str, ratio: tuple[int, int],
               subject: str | None, group: bool, profile: bool = False) -> tuple[str, Camera] | None:
    """A CU or ECU whose mount sees the subject's back of the head (S2P1: the mirror behind a passenger turned to the
    rear seat) — or, in dialogue (they look at someone) unless camera_position asks for a profile, their profile —
    turns to the mount that sees the face, as room close shots do (room_blocking.facing_view): over the shoulder of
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
