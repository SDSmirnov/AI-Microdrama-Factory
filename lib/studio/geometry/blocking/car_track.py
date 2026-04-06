"""Where the riders' car stands in the street, panel after panel: a stopped car keeps its spot, one that drove off is
gone."""
import math
import re
from typing import NamedTuple

from lib.core.utils import ANCHOR_BODY
from lib.studio.geometry.blocking.panel_props import _anchor_for_text
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.vehicles.seats import SEATS

LANE_M = 1.8  # a car's centre off the street's middle, in the lane on its anchor's side
_ON_M = 0.5  # nearer than this to an anchor, the car stands on it


class Spot(NamedTuple):
    """A car on the ground: its middle in metres and where its front points (facing convention: 0 toward y=0, 90
    toward x=1, 180 toward y=d)."""
    x: float
    y: float
    yaw: float

    @classmethod
    def of_box(cls, box: dict, room_m) -> 'Spot':
        """From a carried entry's normalized {x, y, yaw}."""
        return cls(box['x'] * room_m[0], box['y'] * room_m[1], box['yaw'])

    def turned(self, right: float, ahead: float) -> tuple[float, float]:
        """A vector in the car's frame (its right, its front) in the place's x, y."""
        a = math.radians(self.yaw)
        fx, fy = round(math.sin(a), 12), round(-math.cos(a), 12)
        return right * fy + ahead * fx, ahead * fy - right * fx

    def at(self, right: float, ahead: float) -> tuple[float, float]:
        """A point in the car's frame, off its middle, in the place's metres."""
        dx, dy = self.turned(right, ahead)
        return self.x + dx, self.y + dy

    def local(self, x: float, y: float) -> tuple[float, float]:
        """(right, ahead) of the car's middle of a point of the place."""
        (rx, ry), (fx, fy) = self.turned(1, 0), self.turned(0, 1)
        dx, dy = x - self.x, y - self.y
        return dx * rx + dy * ry, dx * fx + dy * fy


def bearing(dx: float, dy: float) -> float:
    """The facing of a direction in the place's x, y."""
    return math.degrees(math.atan2(dx, -dy)) % 360


_LEAVES, _MOVES, _RESTS = 'leaves', 'moves', 'rests'
_CUES = re.compile(
    r'\b(?:'
    rf'(?P<{_LEAVES}>(?:pull|drive|speed|roll|move)(?:s|ing)? (?:\w+ )?(?:away|off)|depart\w*|disappear\w*|vanish\w*|'
    r'(?:turn|round|go|drive|swing|take|skid|screech)(?:s|es|ing)? (?:\w+ ){0,2}the corner|'
    r'out of sight|(?:is |has )gone)|'
    rf'(?P<{_RESTS}>stops|stopped|stopping|brakes|braking|halts|halted|parks|parked|parking|idles|idling|waits|waiting|'
    r'stationary|pulls? (?:up|over)|(?:comes?|rolls?) to a (?:stop|halt))|'
    rf'(?P<{_MOVES}>drives|driving|steers|steering(?! wheel)|crawls|crawling|cruises|cruising|rolls|rolling|speeds|'
    r'speeding|accelerat\w*|passes|passing|moves|moving|swings|circles|circling|begins? to roll)'
    r')\b', re.I)
_CAR = r'the (?:[a-z]+ )?(?:car|cab|taxi|sedan|suv|van|truck)'  # the scene's own, by a common noun


# the car off the street's line, said of the car itself: standing across the roadway, or its front at an anchor
_ACROSS = 'across'
_WAY = r'(?:the |both )?\[?(?:[\w-]+-)?(?:road(?:way)?|street|lanes?|driveway|alley|asphalt)\b'
_TURN = re.compile(
    r'\b(?:(?:parked|stopped|stops|slewed|slews|skids?|jackknifed) (?:\w+ ){0,3}(?:sideways|crossways|broadside)\b|'
    rf'(?:stands?|standing|parked|stopped|stops|slewed|slews|skids?|swings|jackknifed) (?:\w+ ){{0,3}}across {_WAY}|'
    rf'(?:blocks|blocking) {_WAY}|turns (?:in |off )?(?:into|onto) (?:the )?\[(?P<into>{ANCHOR_BODY})\])|'
    r'\b(?:nose|hood|bonnet|headlights|its front) (?:\w+ ){0,2}(?:toward|towards|against|to) (?:the )?'
    rf'\[(?P<nose>{ANCHOR_BODY})\]', re.I)
_NEAR_WORDS = 3  # between the car and what it does: farther on, the clause is about someone by it


class _Known(NamedTuple):
    """What the panels so far tell of the car."""
    spot: Spot | None = None
    sure: bool = False     # said of the car or its riders, and it has stood still since
    here: bool = False     # in the street, whether or not a panel mentions it
    rolling: bool = False
    turn: str = ''         # _ACROSS or the anchor its front is at; '' along the street


def _placed(people: list[dict], anchors: dict) -> dict | None:
    return next((o for a in people if (o := match_anchor((a.get('placement') or {}).get('anchor') or '', anchors,
                                                         strict=True))), None)


def _evidence(panel: dict, anchors: dict, side: str, car: str, way: int = 0) -> tuple[Spot | None, bool]:
    """(spot, whether the car or its riders say it) the panel alone gives, in the lane on its anchor's side, driving
    with the traffic its drive side keeps to (a left-hand drive car keeps right). A street runs along y (View-Primary
    looks down it). By the riders' placement, else the car prop's position, else the riders' own
    (enforce._apply_placements drops a seated rider's placement), else abreast of the people on foot it stops by. way:
    1 down the street, -1 up it, whichever side the anchor is on; 0 not known."""
    state = panel.get('state') or {}
    actors = state.get('actors') or []
    seated = [a for a in actors if a.get('vehicle_position') in SEATS]
    afoot = [a for a in actors if a.get('vehicle_position') not in SEATS]
    own = [p for p in state.get('props') or [] if p.get('name') in (car, f'{car}-Exterior')]

    def said(things: list[dict]) -> dict | None:
        return next((o for t in things if (o := _anchor_for_text(t.get('position'), anchors))), None)

    of_car = _placed(seated, anchors) or said(own) or said(seated)
    if not (anchor := of_car or _placed(afoot, anchors)):
        return None, False
    w, d = anchors['room_m'][:2]
    keeps = 1 if side == 'lhd' else -1
    lane = way * keeps or (1 if float(anchor.get('x', 0.5)) >= 0.5 else -1)
    down = lane * keeps
    return Spot(w / 2 + lane * LANE_M, float(anchor.get('y', 0.5)) * d, 180.0 if down > 0 else 0.0), bool(of_car)


def _front_at(spot: Spot, turn: str, anchors: dict) -> Spot:
    """The car turned off the street's line: across it, over its middle, its front to the far side; or its front to the
    nearest point of an anchor (a long facade is faced squarely). One that stands on that anchor keeps its line."""
    w, d = anchors['room_m'][:2]
    if turn == _ACROSS:
        return Spot(w / 2, spot.y, 270.0 if spot.x > w / 2 else 90.0)
    if not (item := match_anchor(turn, anchors, strict=True)):
        return spot
    x, y = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    half_x, half_y = float(item.get('width_x') or 0) * w / 2, float(item.get('depth_y') or 0) * d / 2
    dx = max(x - half_x, min(spot.x, x + half_x)) - spot.x
    dy = max(y - half_y, min(spot.y, y + half_y)) - spot.y
    return spot._replace(yaw=bearing(dx, dy)) if math.hypot(dx, dy) > _ON_M else spot


class _Told(NamedTuple):
    present: bool  # the panel has the car in it
    does: str      # what it last says the car does: _LEAVES | _MOVES | _RESTS | ''
    stands: str    # its turn off the street's line as the panel starts
    ends: str      # the one its action gives it


def _turn(clauses: list[str], subject: re.Pattern) -> str:
    """The last turn off the street's line (_Known.turn) the clauses say of the subject."""
    turn = ''
    for clause in clauses:
        for m in _TURN.finditer(clause):
            before = [w for w in subject.finditer(clause) if w.end() <= m.start()]
            if before and (m['nose'] or len(clause[before[-1].end():m.start()].split()) <= _NEAR_WORDS):
                turn = (m['nose'] or m['into'] or _ACROSS).lower()
    return turn


def _told(panel: dict, car: str) -> _Told:
    state = panel.get('state') or {}
    actors, props = state.get('actors') or [], state.get('props') or []
    seated = [a.get('name') or '' for a in actors if a.get('vehicle_position') in SEATS]
    drivers = [a.get('name') or '' for a in actors if a.get('vehicle_position') == 'driver']
    name = re.escape(car).replace(r'\-', '[- ]')
    named = re.compile(rf'(?<![\w-])(?:{name}(?:-Exterior)?|{_CAR})(?![\w-])', re.I)
    mover = re.compile('|'.join([named.pattern, *(rf'(?<![\w-]){re.escape(d)}(?![\w-])' for d in drivers if d)]), re.I)
    # the action first: it says how the panel leaves the car
    texts = [panel.get('motion_action'),
             *(f"{a.get('name')} {a.get('position')} {a.get('motion_action') or ''}" for a in actors),
             *(f"{p.get('name')} {p.get('position')} {p.get('prop_change') or ''} {p.get('state') or ''}" for p in props),
             panel.get('visual_start')]
    clauses = [[c for c in re.split(r'[.;\n]', t or '')] for t in texts]
    does = next((cues[-1].lastgroup for part in clauses
                 if (cues := [m for c in part if (who := mover.search(c)) for m in _CUES.finditer(c)
                              if m.start() >= who.start() or m.lastgroup == _RESTS])), '')
    poses = [f"{t.get('name')} {t.get('position')}" for t in (*props, *actors)] + [panel.get('visual_start') or '']
    return _Told(bool(seated) or any(named.search(c) for part in clauses for c in part), does,
                 _turn([c for t in poses for c in re.split(r'[.;\n]', t)], named), _turn(clauses[0], mover))


def _next(known: _Known, panel: dict, anchors: dict, side: str, car: str, way: int) -> tuple[Spot | None, _Known]:
    """(the car's spot as this panel starts, what is known after it)."""
    if (panel.get('state') or {}).get('time_cut'):
        known = _Known()
    spot, sure = _evidence(panel, anchors, side, car, way)
    told = _told(panel, car)
    does = told.does
    if known.spot and (not sure or known.sure and does != _MOVES):
        spot = known.spot if sure or told.present or known.here else None
    elif not sure and (not told.present or does == _LEAVES or known.rolling and not does):
        spot = None  # people on foot place only a car that is there: not one that left and they look after
    turn = told.stands or known.turn
    stands = _front_at(spot, turn, anchors) if spot and turn else spot
    if does == _LEAVES:
        return stands, _Known(rolling=True)
    turn = told.ends or ('' if does == _MOVES else turn)  # driving on, it is back in its lane
    if does == _MOVES or known.rolling and does != _RESTS:
        return stands, _Known(spot or known.spot, rolling=True, turn=turn)
    settled = does != _RESTS or not (known.rolling or known.spot is None)
    return stands, _Known(spot or known.spot, (sure or known.sure) and settled, known.here or spot is not None,
                          turn=turn)


def car_spot(panel: dict, anchors: dict, side: str, car: str, scene: dict | None = None, way: int = 0) -> Spot | None:
    """The car's spot in the panel, None when it is not in the street. A car no earlier panel of the scene has driven
    off keeps its spot, whatever anchor a later panel names it or its riders by; a panel that says nothing of it
    keeps it too. One rolling is where each panel puts it. It points along the street, the `way` given, unless the text
    turns it."""
    index = panel.get('panel_index') or 0
    known = _Known()
    for earlier in sorted((p for p in (scene or {}).get('panels') or [] if (p.get('panel_index') or 0) < index),
                          key=lambda p: p.get('panel_index') or 0):
        _, known = _next(known, earlier, anchors, side, car, way)
    return _next(known, panel, anchors, side, car, way)[0]
