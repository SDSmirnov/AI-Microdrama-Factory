"""Car bodies: seats and head points in the vehicle frame, and which body a ref names."""
import functools
import logging
import os
from dataclasses import dataclass

from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.vehicles.seats import vehicle_kind

logger = logging.getLogger(__name__)

INTERIOR_SUFFIXES = ('-Interior-From-Entrance', '-Interior-To-Entrance')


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

HEAD_ABOVE_CUSHION = 0.66   # seated eye/head-centre height above the cushion
HEAD_BEHIND_HIP = 0.12      # reclined torso puts the head behind the hip point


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


def door_of(seat: str | None) -> str | None:
    """The seat whose door serves this seat: a third row's is the rear door; a middle seat has none."""
    if not seat or seat.endswith('center'):
        return None
    return seat.replace('third-', 'rear-')


def door_name(door: str, side: str = 'lhd', body: Body | None = None) -> str:
    x = seat_xy(door, body or BODIES['sedan'], side)[0]
    return f"{'front' if seat_row(door) == 'front' else 'rear'} {'left' if x < 0 else 'right'} door"


def _inside_cabin(cam: Camera, body: Body) -> bool:
    x, y, z = cam.position
    return abs(x) < body.half_width + 0.02 and body.rear_wall_y < y < body.dash_y + 0.25 and z < body.roof_z


def cabin(base: str, lookup) -> tuple[str, str] | None:
    """(body key, drive side) of a vehicle from its Exterior and interior refs; None when no car cabin fits."""
    infos = [i for i in (lookup(f'{base}{s}') for s in ('-Exterior', *INTERIOR_SUFFIXES)) if i]
    if not (body_key := resolve_body(infos)):
        return None
    return body_key, drive_side(next((i for i in infos if i.get('drive_side')), None))
