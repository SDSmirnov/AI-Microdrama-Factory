"""Who drives, and the seats riders take when the panel names none."""
import re

from lib.studio.geometry.vehicles.car_body import BODIES, INTERIOR_SUFFIXES, drive_side, resolve_body, vehicle_base
from lib.studio.geometry.vehicles.car_people import occupants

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
