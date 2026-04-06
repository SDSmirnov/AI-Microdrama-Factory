"""Vehicles on the move around the people of a shot: a race's rivals, a pursuer, passing cars. Each stands where its own
prop says, not the riders' car (street_cars)."""
import re

from lib.core.utils import ANCHOR_BODY
from lib.studio.geometry.blocking.car_track import Spot, bearing, _evidence, _front_at, _turn
from lib.studio.geometry.blocking.panel_props import _anchor_for_text, prop_claim
from lib.studio.geometry.blocking.resting_spots import carried_box
from lib.studio.geometry.positions.people_names import names_person
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.vehicles.seats import vehicle_kind

_STREET_W_M = 30.0  # a wider place has no lanes: a car drives over its anchor
_GAP_M = 2.0  # between two cars nose to tail
_ASIDE_M = 1.0  # between two abreast
_CLEAR_M, _LENS_CLEAR_M = 0.5, 1.5  # a car's body off a person, off the lens
_FLYING_M = 5.0  # a lens higher than this looks over cars, not between them
_SLIDE_M, _SLIDES = 0.5, 60
_TOWARD = re.compile(rf'\b(?:toward|towards|approaching|nearing|to|into|for)\s+(?:the\s+)?\[({ANCHOR_BODY})\]', re.I)
_BESIDE = ('beside', 'alongside', 'abreast of', 'level with')
_FROM_CAR = r'(?:(\d+(?:\.\d+)?)\s?m(?:et(?:er|re)s)?\s+)?\b(behind|ahead of|in front of|{})\s+(?:the\s+)?\[?({})(?![\w-])'


def _base(name: str) -> str:
    return name.removesuffix('-Exterior')


def _is_car(name: str, lookup) -> bool:
    """A Vehicle card with a road car's body: not a train, a boat, a helicopter."""
    card = lookup(name) or lookup(f'{name}-Exterior') or {}
    kind = vehicle_kind(name.replace('-', ' ')) or vehicle_kind(card.get('visual_desc') or '')
    return card.get('type') == 'Vehicle' and kind not in ('none', 'walk-in')


def car_size(label: str) -> tuple[float, float]:
    """(width, length) in metres."""
    return carried_box(label) or (1.8, 4.5)


def _drives(panel: dict, prop: dict) -> bool:
    claim = prop_claim(panel, prop)
    return (claim.state or claim.motion_cue) == 'moving'


def in_focus(panel: dict, name: str) -> bool:
    """The panel's focus targets name the car."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    named = ' '.join(str(focus.get(k) or '') for k in ('primary_target', 'secondary_target')) if isinstance(focus, dict) else str(focus)
    return names_person(_base(name), named.lower())


def _at_anchor(prop: dict, anchors: dict) -> Spot | None:
    """Where the prop's own position puts it, its front to the anchor it drives toward: along the street in the lane of
    that way, or straight at it in the open."""
    text = prop.get('position') or ''
    if not (anchor := _anchor_for_text(text, anchors)):
        return None
    w, d = anchors['room_m'][:2]
    x, y = float(anchor.get('x', 0.5)) * w, float(anchor.get('y', 0.5)) * d
    goal = match_anchor(m[1], anchors, strict=True) if (m := _TOWARD.search(text)) else None
    dx, dy = (float(goal.get('x', 0.5)) * w - x, float(goal.get('y', 0.5)) * d - y) if goal else (0.0, 0.0)
    way = 0 if abs(dy) <= abs(dx) else 1 if dy > 0 else -1
    spot, _ = _evidence({'state': {'props': [prop]}}, anchors, 'lhd', prop['name'], way)
    if w > _STREET_W_M:
        spot = Spot(x, y, bearing(dx, dy) if dx or dy else spot.yaw)
    elif goal and not way and dx:
        spot = _front_at(spot, goal['id'], anchors)
    turn = _turn([f"{prop['name']} {text}"], re.compile(re.escape(prop['name']), re.I))
    return _front_at(spot, turn, anchors) if turn else spot


def _by_car(prop: dict, cars: dict[str, tuple], size, room_w: float) -> Spot | None:
    """Where '5 m behind Ferrari' puts it, off a car already placed; None when it names none."""
    if not cars or not (m := _off_car_named(prop, cars)):
        return None
    other, length = next((s, box[1]) for n, (s, box) in cars.items() if n.lower() == m[3].lower())
    if m[2].lower() in _BESIDE:  # on its stated side, else the street's other half
        left = re.search(r'\bleft\b', prop['position'], re.I) or other.local(room_w / 2, other.y)[0] < 0
        aside = float(m[1] or 0) or size[0] + _ASIDE_M
        return Spot(*other.at(-aside if left else aside, 0), other.yaw)
    gap = float(m[1] or _GAP_M) + (size[1] + length) / 2
    return Spot(*other.at(0, -gap if m[2].lower() == 'behind' else gap), other.yaw)


def _off_car_named(prop: dict, names) -> re.Match | None:
    return re.search(_FROM_CAR.format('|'.join(_BESIDE), '|'.join(map(re.escape, names))), prop.get('position') or '', re.I)


def _over(spot: Spot, size, points) -> bool:
    """The car covers one of the points (x, y, margin)."""
    return any(abs(right) < size[0] / 2 + margin and abs(ahead) < size[1] / 2 + margin
               for x, y, margin in points for right, ahead in [spot.local(x, y)])


def _body(spot: Spot, size) -> list[tuple]:
    return [(*spot.at(r * size[0] / 2, a * size[1] / 2), 0.3) for r in (-1, 0, 1) for a in (-1, -0.5, 0, 0.5, 1)]


def _slid(spot: Spot, size, cars: dict[str, tuple], points: list, room_m) -> Spot | None:
    """The spot, or the nearest along the car's line, back before ahead, inside the place and clear of the cars and the
    points; None when there is none."""
    for k in (*range(0, -_SLIDES, -1), *range(1, _SLIDES)):
        s = Spot(*spot.at(0, k * _SLIDE_M), spot.yaw)
        if 0 <= s.x <= room_m[0] and 0 <= s.y <= room_m[1] and not _over(s, size, points) \
                and not any(_over(s, size, _body(*car)) or _over(*car, _body(s, size)) for car in cars.values()):
            return s
    return None


def ends(cars: tuple, room_m) -> list[Pose]:
    """The nose and the tail of each, at a driver's height, for a lens to hold."""
    spots = [(Spot.of_box(box, room_m), car_size(label)[1] / 2) for _, label, box, _ in cars]
    return [Pose(x / room_m[0], y / room_m[1], s.yaw, 'crouching', None, 'vehicle')
            for s, half in spots for end in (half, -half) for x, y in [s.at(0, end)]]


def traffic(panel: dict, anchors: dict, lookup, poses: dict[str, Pose], lens: tuple | None = None,
            focus: str | None = None, ridden: tuple = ()) -> tuple:
    """((prop, label, {x, y, yaw}, km/h), ...): each moving car but the ridden one (its carried entry), slid along its
    line off the people on foot, the lens and the others, and off the lens's line to the focus if it can be."""
    room_m = anchors['room_m'][:2]
    cars = {_base(name): (Spot.of_box(box, room_m), car_size(label)) for name, _, label, box in ridden}
    todo = [p for p in (panel.get('state') or {}).get('props') or [] if p.get('name') and _base(p['name']) not in cars
            and _is_car(p['name'], lookup) and _drives(panel, p)]
    names = [_base(p['name']) for p in todo]
    points = [(*p.metres(room_m), _CLEAR_M) for p in poses.values() if not p.rides]
    line = []
    if lens and lens[2] < _FLYING_M:
        points.append((*lens[:2], _LENS_CLEAR_M))
        if focus in poses and not poses[focus].rides:
            (x, y), n = poses[focus].metres(room_m), 40
            line = [(lens[0] + (x - lens[0]) * i / n, lens[1] + (y - lens[1]) * i / n, 0.0) for i in range(n)]
    out = []
    for prop in sorted(todo, key=lambda p: bool(_off_car_named(p, names))):  # one named off another after it
        name, label = _base(prop['name']), f"{_base(prop['name']).replace('-', ' ')} vehicle"
        size = car_size(label)
        if name in cars or not (spot := _by_car(prop, cars, size, room_m[0]) or _at_anchor(prop, anchors)):
            continue
        spot = _slid(spot, size, cars, points + line, room_m) or _slid(spot, size, cars, points, room_m) or spot
        cars[name] = spot, size
        out.append((prop['name'], label, {'x': spot.x / room_m[0], 'y': spot.y / room_m[1], 'yaw': spot.yaw},
                    kmh if isinstance(kmh := prop.get('speed_kmh'), (int, float)) else 0))
    return tuple(out)
