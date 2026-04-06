"""Writes the template JSONs beside this file: `python -m lib.studio.geometry.vehicle_templates.build`.

Sizes are typical of the class (ED4M-type elektrichka, 81-717-type metro car), not one model's drawings.
"""
import json
from pathlib import Path

OUT = Path(__file__).parent
AXES = 'x: image-left→image-right from the entrance; y: entrance→far wall; z: floor→ceiling (fraction of room height)'


def r(v: float) -> float:
    return round(v, 4)


class Plan:
    def __init__(self, w, d, h):
        self.w, self.d, self.h = w, d, h
        self.objects, self.zones, self.vocab = [], [], []

    def obj(self, id, label, x0, x1, y0, y1, h, z0=0.0, facing=-1, notes='', vocab='', **extra):
        self.objects.append({'id': id, 'label': label, 'x': r((x0 + x1) / 2 / self.w), 'y': r((y0 + y1) / 2 / self.d),
                             'z': r((z0 + h / 2) / self.h), 'width_x': r((x1 - x0) / self.w),
                             'depth_y': r((y1 - y0) / self.d), 'facing_degrees_y': facing, 'height_m': h,
                             'notes': notes, **extra})
        self.vocab.append({'id': id, 'kind': 'object', 'description': vocab or notes})

    def zone(self, id, label, x, y, vocab):
        self.zones.append({'id': id, 'label': label, 'x': r(x / self.w), 'y': r(y / self.d)})
        self.vocab.append({'id': id, 'kind': 'zone', 'description': vocab})

    def anchors(self):
        return {'axes': AXES, 'room_m': [self.w, self.d], 'room_height_m': self.h,
                'objects': self.objects, 'zones': self.zones}


def door(p, id, label, wall, u, width, notes, opens='sliding'):
    """A door in a wall: u is its centre along the wall."""
    t = 0.02
    if wall == 'entrance':
        box = (u - width / 2, u + width / 2, 0, t)
    elif wall == 'far':
        box = (u - width / 2, u + width / 2, p.d - t, p.d)
    elif wall == 'left':
        box = (0, t, u - width / 2, u + width / 2)
    else:
        box = (p.w - t, p.w, u - width / 2, u + width / 2)
    facing = {'entrance': 180, 'far': 0, 'left': 90, 'right': 270}[wall]
    p.obj(id, label, *box, h=1.95, facing=facing, notes=notes, opens=opens, leaf_state='closed')


def commuter():
    """Russian elektrichka saloon (ED4M / EP2D class): 3+2 transverse benches in bays, central aisle, end doors."""
    W, H, BENCH_D, LEG, END = 3.1, 2.4, 0.5, 0.75, 0.5
    left_w, right_w = 1.3, 0.95            # 3-seat bench on the left, 2-seat on the right
    bays = 9
    pitch = 2 * BENCH_D + LEG
    D = r(2 * END + bays * pitch)
    p = Plan(W, D, H)
    aisle_x = (left_w + W - right_w) / 2
    door(p, 'entrance-end-door', 'Entrance end door', 'entrance', aisle_x, 0.8,
         'Sliding glazed end door from the vestibule into the saloon, at the aisle.')
    door(p, 'far-end-door', 'Far end door', 'far', aisle_x, 0.8,
         'Sliding glazed end door at the far end of the saloon into the far vestibule, at the aisle.')
    for i in range(bays):
        y0, n = END + i * pitch, i + 1
        for side, x0, x1, seats in (('left', 0, left_w, 'Three'), ('right', W - right_w, W, 'Two')):
            p.obj(f'bay{n}-{side}-entrance-bench', f'Bay {n} {side} entrance-end bench', x0, x1, y0, y0 + BENCH_D, 1.1,
                  facing=180, notes=f'{seats}-seat transverse bench against the {side} wall, back to the entrance; '
                                    'faces the far wall.',
                  vocab=f'{seats}-seat bench of bay {n}, {side} of the aisle, nearer the entrance end, facing the far end; '
                        'its window seat is at the wall, its aisle seat at the aisle.')
            p.obj(f'bay{n}-{side}-far-bench', f'Bay {n} {side} far bench', x0, x1, y0 + BENCH_D + LEG,
                  y0 + pitch, 1.1, facing=0,
                  notes=f'{seats}-seat transverse bench against the {side} wall, back to the far end; faces the entrance.',
                  vocab=f'{seats}-seat bench of bay {n}, {side} of the aisle, nearer the far end, facing the entrance end, '
                        f'across {LEG} m of legroom from bay {n} {side} entrance-end bench.')
        p.zone(f'bay{n}-aisle-spot', f'Bay {n} aisle', aisle_x, y0 + pitch / 2,
               f'Standing spot in the central aisle beside bay {n}, between its four benches.')
    for side, x0, x1 in (('left', 0, 0.02), ('right', W - 0.02, W)):
        for i in range(bays):
            yc = END + (i + 0.5) * pitch
            p.obj(f'bay{i + 1}-{side}-window', f'Bay {i + 1} {side} window', x0, x1, yc - 0.6, yc + 0.6, 0.9, z0=0.95,
                  notes=f'Window in the {side} wall over bay {i + 1}, its sill at 0.95 m.',
                  vocab=f'Window of bay {i + 1} in the {side} wall, between its two benches.')
        lx0, lx1 = (0, 0.45) if side == 'left' else (W - 0.45, W)
        p.obj(f'{side}-luggage-rack', f'{side.title()} luggage rack', lx0, lx1, END, D - END, 0.08, z0=1.85,
              notes=f'Continuous overhead luggage rack along the {side} wall above the benches, 1.85 m up.',
              vocab=f'Overhead luggage rack along the {side} wall above the benches.')
    p.obj('ceiling-light-strip', 'Ceiling light strip', aisle_x - 0.15, aisle_x + 0.15, END, D - END, 0.05, z0=H - 0.06,
          notes='Continuous ceiling light strip above the aisle.', vocab='Light strip along the ceiling above the aisle.')
    p.zone('entrance-door-spot', 'Inside the entrance door', aisle_x, END / 2 + 0.05,
           'Standing spot just inside the entrance end door, at the head of the aisle.')
    p.zone('far-door-spot', 'Before the far door', aisle_x, D - END / 2 - 0.05,
           'Standing spot at the foot of the aisle before the far end door.')
    return {
        'name': 'commuter-carriage',
        'match': ['elektrichka', 'электричк', 'электропоезд', 'suburban train', 'commuter train', 'suburban carriage',
                  'commuter carriage', 'electric train', 'regional train'],
        'description': (f'Passenger saloon of a suburban electric train carriage, {W} m wide, {D} m long, {H} m to the '
                        f'ceiling. A central aisle runs the length of the carriage from the entrance end door to the far '
                        f'end door. {bays} seating bays line it: in each, two transverse benches face each other across '
                        f'{LEG} m of legroom — a three-seat bench on the image-left of the aisle and a two-seat bench on '
                        'the image-right — one window per bay on each side wall, a continuous luggage rack above the '
                        'benches on both walls, a light strip along the ceiling.'),
        'anchor_points': p.anchors(),
        'room_vocabulary': [{'id': 'commuter-carriage', 'kind': 'room-wide',
                             'description': f'The saloon itself: {W} x {D} m, {H} m high, lit by the windows and the '
                                            'ceiling light strip.'}] + p.vocab,
    }


def subway():
    """Moscow-type metro car (81-717 class): longitudinal benches between four door pairs per side, end doors."""
    W, D, H, BENCH_D, DOOR_W = 2.6, 18.2, 2.15, 0.45, 1.2
    p = Plan(W, D, H)
    end, seg = 1.3, 3.6
    doors = [end + DOOR_W / 2 + k * (DOOR_W + seg) for k in range(4)]
    door(p, 'entrance-end-door', 'Entrance end door', 'entrance', W / 2, 0.7,
         'Hinged end door to the next car, closed to passengers; the camera of the long view stands in it.',
         opens='outward')
    door(p, 'far-end-door', 'Far end door', 'far', W / 2, 0.7,
         'Hinged end door at the far end of the car to the next car, closed to passengers.', opens='outward')
    benches = [(0.1, end)] + [(doors[k] + DOOR_W / 2, doors[k + 1] - DOOR_W / 2) for k in range(3)] + [(D - end, D - 0.1)]
    names = ['end', 'a', 'b', 'c', 'far-end']
    for n, (y0, y1) in zip(names, benches):
        for side, x0, x1, facing, faces in (('left', 0, BENCH_D, 90, 'image right'), ('right', W - BENCH_D, W, 270, 'image left')):
            seats = round((y1 - y0) / 0.5)
            p.obj(f'{side}-bench-{n}', f'{side.title()} bench {n}', x0, x1, y0, y1, 1.0, facing=facing,
                  notes=f'Longitudinal bench against the {side} wall, {seats} seats; faces {faces}.',
                  vocab=f'{"Short end" if n in ("end", "far-end") else "Long"} longitudinal bench of {seats} seats '
                        f'along the {side} wall, {"at the " + ("entrance" if n == "end" else "far") + " end" if n in ("end", "far-end") else "between door pairs"}, '
                        'facing across the car.')
    for k, yc in enumerate(doors, 1):
        for side in ('left', 'right'):
            door(p, f'{side}-door-{k}', f'{side.title()} side door {k}', side, yc, DOOR_W,
                 f'Double-leaf sliding passenger door {k} in the {side} wall.', opens='sliding')
            p.vocab[-1]['description'] = (f'Passenger door pair {k} counted from the entrance end, in the {side} wall: '
                                          'two leaves slide apart.')
        p.obj(f'door-{k}-grab-post', f'Door {k} grab post', W / 2 - 0.03, W / 2 + 0.03, yc - 0.03, yc + 0.03, H, notes=
              f'Vertical floor-to-ceiling grab pole at the car centre between door pair {k}.',
              vocab=f'Vertical grab pole in the middle of the car between door pair {k}.')
        p.zone(f'door-{k}-spot', f'At door pair {k}', W / 2, yc + 0.5,
               f'Standing spot in the middle of the car at door pair {k}, beside its pole.')
    for n, (y0, y1) in zip(names[1:4], benches[1:4]):
        p.zone(f'aisle-{n}-spot', f'Aisle at benches {n}', W / 2, (y0 + y1) / 2,
               f'Standing spot in the middle of the car between the two {n} benches, under the handrails.')
    for side in ('left', 'right'):
        x0 = 0.55 if side == 'left' else W - 0.6
        p.obj(f'{side}-grab-rail', f'{side.title()} overhead grab rail', x0, x0 + 0.05, 0.1, D - 0.1, 0.04, z0=1.85,
              notes=f'Horizontal overhead grab rail running the car\'s length above the {side} benches\' front edge.',
              vocab=f'Overhead horizontal grab rail along the {side} side, above the bench fronts.')
        wx0, wx1 = (0, 0.02) if side == 'left' else (W - 0.02, W)
        for n, (y0, y1) in zip(names, benches):
            p.obj(f'{side}-window-{n}', f'{side.title()} window {n}', wx0, wx1, y0 + 0.15, y1 - 0.15, 0.75, z0=1.0,
                  notes=f'Window in the {side} wall above bench {n}; tunnel wall outside.',
                  vocab=f'Window in the {side} wall above the {side} bench {n}.')
    for side, xc in (('left', W / 2 - 0.5), ('right', W / 2 + 0.5)):
        p.obj(f'{side}-ceiling-light-strip', f'{side.title()} ceiling light strip', xc - 0.1, xc + 0.1, 0.2, D - 0.2, 0.05,
              z0=H - 0.06, notes=f'Continuous ceiling light strip along the {side} half of the car.',
              vocab=f'Light strip along the ceiling, {side} of the centre line.')
    return {
        'name': 'subway-carriage',
        'match': ['metro', 'метро', 'subway', 'underground train', 'tube train', 'metro car', 'subway car'],
        'description': (f'Interior of a metro car, {W} m wide, {D} m long, {H} m to the ceiling. Four double-leaf '
                        'sliding door pairs in each side wall, opposite each other; longitudinal benches along both '
                        'side walls between the door pairs and short benches at both ends, all facing across the car; '
                        'a vertical grab pole in the middle at each door pair, overhead grab rails along both sides, '
                        'windows above the benches, closed end doors at both ends.'),
        'anchor_points': p.anchors(),
        'room_vocabulary': [{'id': 'subway-carriage', 'kind': 'room-wide',
                             'description': f'The car itself: {W} x {D} m, {H} m high, lit by ceiling light strips.'}]
                           + p.vocab,
    }


_COUNT = {1: 'One', 2: 'Two', 3: 'Three', 4: 'Four', 5: 'Five'}


def rows(name: str, match: list[str], what: str, w: float, d: float, h: float, left: int, right: int,
         doors: list[tuple[str, float, float]], seat_w: float = 0.45, pitch: float = 0.75, rear: int = 0,
         standing: tuple[float, float] | None = None, racks: bool = False, back_door: bool = False) -> dict:
    """Forward-facing seat rows either side of an aisle (a bus, trolleybus, coach, school bus, tram, minibus): a rough
    plan, the image model draws the make and era. y runs front → back: the entrance wall is the partition behind the
    driver, its opening the camera of View-From-Entrance; doors are in the right wall, (id, centre y, width);
    `standing` is a seatless floor (y0, y1) on both sides, `rear` a full-width back bench of that many seats."""
    SEAT_D, FRONT = 0.45, 0.6
    p = Plan(w, d, h)
    lw, rw = left * seat_w, right * seat_w
    aisle_x = (lw + w - rw) / 2
    door(p, 'cab-opening', 'Cab opening', 'entrance', aisle_x, 0.7,
         "Opening in the partition behind the driver's cab, at the head of the aisle.", opens='none')
    p.objects[-1]['leaf_state'] = 'open'
    for id_, yc, width in doors:
        door(p, id_, id_.replace('-', ' ').capitalize(), 'right', yc, width,
             f'Passenger door in the right wall, {width:g} m wide.', opens='bifold')
        p.zone(f'{id_}-spot', f'Inside the {id_.replace("-", " ")}', aisle_x + 0.2, yc,
               f'Standing spot inside the {id_.replace("-", " ")}, on the aisle.')
    if back_door:
        door(p, 'rear-emergency-door', 'Rear emergency door', 'far', aisle_x, 0.7,
             'Emergency door in the back wall at the end of the aisle.', opens='outward')
    blocked = [(yc - width / 2 - 0.1, yc + width / 2 + 0.1) for _, yc, width in doors]
    end = d - (SEAT_D + 0.35 if rear else 0.1)
    n, y = 0, FRONT
    while y + SEAT_D <= end - (0.6 if back_door and not rear else 0):
        n += 1
        clear = not (standing and standing[0] < y + SEAT_D and y < standing[1])
        for side, k, x0, x1 in (('left', left, 0, lw), ('right', right, w - rw, w)):
            if not k or not clear or side == 'right' and any(a < y + SEAT_D and y < b for a, b in blocked):
                continue
            plural = 's' if k > 1 else ''
            p.obj(f'row{n}-{side}-seat{plural}', f'Row {n} {side} seat{plural}', x0, x1, y, y + SEAT_D, 1.05, facing=0,
                  notes=f'{_COUNT[k]} forward-facing seat{plural} by the {side} wall, row {n} from the front.',
                  vocab=f'{_COUNT[k]} seat{plural} of row {n} from the front, {side} of the aisle, facing forward'
                        + ('; the window seat at the wall, the aisle seat at the aisle.' if k > 1 else '.'))
        if n % 2:
            p.zone(f'aisle-row{n}-spot', f'Aisle at row {n}', aisle_x, y + SEAT_D / 2,
                   f'Standing spot in the aisle beside row {n}.')
        y += pitch
    if standing:
        p.zone('standing-area-spot', 'Standing area', w / 2, sum(standing) / 2,
               'Seatless standing floor across the vehicle by the middle door, under the grab rails.')
    if rear:
        p.obj('rear-bench', 'Rear bench', 0, w, d - SEAT_D - 0.05, d - 0.05, 1.05, facing=0,
              notes=f'{_COUNT[rear]}-seat bench across the back wall, facing forward.',
              vocab=f'{_COUNT[rear]}-seat bench across the back of the vehicle, facing forward down the aisle.')
    for side, x0, x1 in (('left', 0, 0.02), ('right', w - 0.02, w)):
        p.obj(f'{side}-window-band', f'{side.title()} window band', x0, x1, FRONT, d - 0.2, 0.8, z0=0.95,
              notes=f'Windows along the {side} wall above the seats, between the pillars.',
              vocab=f'Row of windows along the {side} wall.')
        if racks:
            rx0, rx1 = (0, 0.4) if side == 'left' else (w - 0.4, w)
            p.obj(f'{side}-luggage-rack', f'{side.title()} luggage rack', rx0, rx1, FRONT, d - 0.2, 0.08, z0=h - 0.3,
                  notes=f'Overhead luggage rack along the {side} wall above the seats.',
                  vocab=f'Overhead luggage rack along the {side} side.')
    p.obj('aisle-grab-rail', 'Aisle overhead grab rail', aisle_x - 0.03, aisle_x + 0.03, 0.2, d - 0.3, 0.04,
          z0=h - 0.25, notes='Horizontal grab rail along the ceiling over the aisle.',
          vocab='Overhead grab rail along the aisle.')
    seats = f'{left}+{right}' if left and right else str(left or right)
    desc = (f'Passenger saloon of {what}, {w} m wide, {d} m long from the partition behind the driver to the back '
            f'wall, {h} m to the ceiling. {n} rows of forward-facing seats, {seats} across, either side of an aisle'
            + (f', and a {rear}-seat bench across the back' if rear else '')
            + f"; {len(doors)} passenger door{'s' * (len(doors) > 1)} in the right wall"
            + (', a seatless standing area by the middle door' if standing else '')
            + (', an emergency door in the back wall' if back_door else '')
            + (', luggage racks over the seats' if racks else '') + '; windows along both walls.')
    return {'name': name, 'match': match, 'description': desc, 'anchor_points': p.anchors(),
            'room_vocabulary': [{'id': name, 'kind': 'room-wide',
                                 'description': f'The saloon itself: {w} x {d} m, {h} m high.'}] + p.vocab}


def wheeled() -> list[dict]:
    """Rough plans of road and street vehicles; the make, era and region are the casting text's."""
    return [
        rows('city-bus', ['city bus', 'trolleybus', 'trolley bus', 'shuttle bus', 'omnibus', 'double-decker',
                          'bus', 'автобус', 'троллейбус'],
             'a city bus or trolleybus', 2.5, 10.8, 2.3, 2, 1,
             [('front-door', 0.9, 1.2), ('middle-door', 5.2, 1.3), ('rear-door', 9.4, 1.2)],
             rear=5, standing=(4.4, 6.0)),
        rows('coach', ['intercity coach', 'tour coach', 'motor coach', 'coach bus', 'tour bus', 'intercity bus',
                       'междугородн'],
             'an intercity coach', 2.45, 10.8, 2.0, 2, 2, [('front-door', 0.9, 1.0)], racks=True),
        rows('school-bus', ['school bus', 'школьн'], 'a school bus', 2.3, 9.0, 1.9, 2, 2,
             [('front-door', 0.5, 0.8)], seat_w=0.425, pitch=0.8, back_door=True),
        rows('tram', ['tram', 'tramcar', 'streetcar', 'trolley car', 'трамва'], 'a tram', 2.4, 13.0, 2.2, 1, 1,
             [('front-door', 1.0, 1.2), ('middle-door', 6.5, 1.3), ('rear-door', 11.8, 1.2)], seat_w=0.5,
             standing=(5.7, 7.3)),
        rows('minibus', ['minibus', 'marshrutka', 'route taxi', 'fixed-route taxi', 'gazelle', 'маршрутк', 'газел'],
             'a minibus (marshrutka)', 1.9, 3.6, 1.85, 1, 2, [('sliding-door', 0.75, 1.2)], seat_w=0.425, rear=4),
    ]


def stairwell():
    """One storey of a dog-leg stairwell (a block of flats, an office, a hotel): every storey of the building is this
    module, so a descent from the roof to the basement walks it storey by storey."""
    W, D, H, LANDING, FLIGHT, WELL = 2.7, 5.8, 3.0, 1.6, 1.25, 0.2
    p = Plan(W, D, H)
    rise, mid = H / 2, LANDING + (D - LANDING - LANDING) / 2
    for id, label, wall, u, hinge, notes in (
            ('storey-door', 'Storey door', 'entrance', W / 2, 'x0',
             "Door off the floor landing into this storey's corridor (in the basement the cellar door, on the ground "
             "floor the street door); the camera of the long view stands in it."),
            ('left-flat-door', 'Left flat door', 'left', LANDING / 2, 'y0', 'Door of a flat in the left wall of the floor landing.'),
            ('right-flat-door', 'Right flat door', 'right', LANDING / 2, 'y0', 'Door of a flat in the right wall of the floor landing.')):
        x0, x1, y0, y1 = ((u - 0.45, u + 0.45, 0, 0.02) if wall == 'entrance' else
                          (0, 0.02, u - 0.45, u + 0.45) if wall == 'left' else (W - 0.02, W, u - 0.45, u + 0.45))
        p.obj(id, label, x0, x1, y0, y1, 2.05, facing={'entrance': 180, 'left': 90, 'right': 270}[wall], notes=notes,
              hinge_side=hinge, opens='outward', leaf_state='closed')
    p.obj('lower-stair-flight', 'Lower stair flight', 0, FLIGHT, LANDING, D - LANDING, rise, facing=0,
          notes=f'Flight of nine steps along the left wall, its foot at the floor landing, climbing {rise:g} m toward '
                'the far wall to the half landing; a railing on its well side.',
          vocab='The flight up from the floor landing to the half landing, along the left wall; going down, the last '
                'flight before this storey.')
    p.obj('half-landing-platform', 'Half landing', 0, W, D - LANDING, D, rise,
          notes=f'Half landing across the far wall, {rise:g} m up, between the two flights.',
          vocab='The half landing between storeys, across the far wall under the window.')
    p.obj('upper-stair-flight', 'Upper stair flight', W - FLIGHT, W, LANDING, D - LANDING, rise, z0=rise, facing=180,
          notes=f'Flight of nine steps along the right wall, its foot at the half landing, climbing {rise:g} m back '
                'toward the entrance to the opening in the ceiling over the floor landing, where the next storey begins; '
                'a railing on its well side.',
          vocab='The flight from the half landing up to the next storey, along the right wall; going down from the '
                'storey above, the first flight of this one.')
    p.obj('stair-window', 'Stair window', W / 2 - 0.6, W / 2 + 0.6, D - 0.02, D, 0.9, z0=rise + 0.45, facing=0,
          notes='Window in the far wall over the half landing, its sill 0.45 m above the landing.',
          vocab='Window lighting the stairwell from the far wall over the half landing.')
    p.obj('wall-radiator', 'Wall radiator', W / 2 - 0.5, W / 2 + 0.5, D - 0.12, D - 0.02, 0.5, z0=rise + 0.1, facing=0,
          notes='Cast-iron radiator under the window, standing on the half landing.',
          vocab='Radiator under the stair window on the half landing.')
    p.obj('ceiling-lamp', 'Ceiling lamp', W / 2 - 0.15, W / 2 + 0.15, LANDING / 2 - 0.15, LANDING / 2 + 0.15, 0.1,
          z0=H - 0.1, notes='Lamp on the ceiling over the floor landing.', vocab='Lamp over the floor landing.',
          placement='ceiling')
    p.obj('storey-sign', 'Storey sign', W / 2 + 0.6, W / 2 + 0.9, 0, 0.02, 0.3, z0=1.5, facing=180,
          notes='Small storey-number plate on the entrance wall beside the storey door.',
          vocab="Plate beside the storey door; it carries the number of the storey a shot is on, blank in the empty views.")
    p.zone('floor-landing', 'Floor landing', W / 2, LANDING / 2,
           'Standing spot on the floor landing between the storey door and the flat doors.')
    p.zone('lower-flight-steps', 'Lower flight steps', FLIGHT / 2, mid, 'On the steps of the lower flight, halfway.')
    p.zone('half-landing', 'Half landing', W / 2, D - LANDING / 2, 'Standing spot on the half landing by the window.')
    p.zone('upper-flight-steps', 'Upper flight steps', W - FLIGHT / 2, mid, 'On the steps of the upper flight, halfway.')
    return {
        'name': 'stairwell', 'kind': 'building',
        # a building's stair cage only: a bare 'staircase' may be a spiral down to catacombs (Amontillado)
        'match': ['stairwell', 'stair well', 'back stairs', 'service stairs', 'fire stairs', 'emergency stairs',
                  'лестничн', 'подъезд', 'lestnichnaya', 'podezd', 'podyezd'],
        'description': (f'One storey of a dog-leg stairwell, {W} m wide, {D} m deep, {H} m from floor to floor; every '
                        f'storey is the same. A {LANDING} m floor landing at the storey door, a flat door in each side '
                        f'wall; from it a flight of nine steps climbs along the left wall to a half landing {rise:g} m '
                        'up across the far wall under a window; a second flight climbs back along the right wall to the '
                        f'opening over the floor landing, where the next storey begins; a {WELL} m well between the '
                        'flights, railings on their well sides.'),
        'anchor_points': p.anchors(),
        'room_vocabulary': [{'id': 'stairwell', 'kind': 'room-wide',
                             'description': f'The stairwell itself, one storey of it: {W} x {D} m, {H} m from floor '
                                            'to floor, the flights of the storeys above and below seen through the '
                                            'well.'}] + p.vocab,
    }


if __name__ == '__main__':
    for t in (commuter(), subway(), *wheeled(), stairwell()):
        (OUT / f"{t['name']}.json").write_text(json.dumps(t, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
        print(t['name'], len(t['anchor_points']['objects']), 'objects', len(t['anchor_points']['zones']), 'zones')
