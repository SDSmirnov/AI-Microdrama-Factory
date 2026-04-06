"""The streets a route joins at a corner, each seen from the other: one frame of metres across both."""
import math
from typing import NamedTuple

from lib.studio.continuity.ledger import area_of, location_anchors, street_turns
from lib.studio.geometry.rooms.room_models import is_facade
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.rooms.street_rules import crossroad

CORNER_M = 6.0  # the corner's middle, in from the far end of a street with no crossroad anchor
_DEG = {'left': 90.0, 'right': -90.0, 'ahead': 0.0}  # the next street's way, anticlockwise from this one's


def mouth(anchors: dict, turn: str) -> tuple[float, float]:
    """Where a street's far end opens into the street `turn` leads to, in its metres."""
    w, d = anchors['room_m'][:2]
    y = float(at['y']) * d if (at := crossroad(anchors)) else d - CORNER_M
    return {'left': (0.0, y), 'right': (w, y)}.get(turn, (w / 2, d))


class Arm(NamedTuple):
    """A street joined to this one: its metres turned `deg` anticlockwise about `near`, which lies at `here`."""
    place: str
    anchors: dict
    deg: float
    near: tuple[float, float]
    here: tuple[float, float]

    def point(self, x: float, y: float) -> tuple[float, float]:
        c, s = math.cos(math.radians(self.deg)), math.sin(math.radians(self.deg))
        dx, dy = x - self.near[0], y - self.near[1]
        return self.here[0] + dx * c - dy * s, self.here[1] + dx * s + dy * c

    def facades(self) -> list[dict]:
        """Its buildings as sketch objects (`build_sketch_spec`) of this street, the nearest to the corner first."""
        built = {**self.anchors, 'objects': [o for o in self.anchors.get('objects', []) if is_facade(o)]}
        out = [{**o, 'id': f"{self.place.lower()}-{o['id']}", 'yaw_degrees': o['yaw_degrees'] + self.deg,
                'center_m': [*self.point(*o['center_m'][:2]), o['center_m'][2]]}
               for o in build_sketch_spec(built, [], {}, outdoor=True)['objects']]
        return sorted(out, key=lambda o: math.dist(self.near_end(o), self.here))

    def near_end(self, facade: dict) -> tuple[float, float]:
        """The end of one of `facades` nearest the corner: what is seen of it first."""
        (x, y), half = facade['center_m'][:2], facade['size_m'][1] / 2
        dx, dy = -half * math.sin(math.radians(self.deg)), half * math.cos(math.radians(self.deg))
        return min(((x + dx, y + dy), (x - dx, y - dy)), key=lambda p: math.dist(p, self.here))


def arms(place: str, anchors: dict, scene: dict | None, lookup) -> tuple[Arm, ...]:
    """The streets a route joins to this one over a crossroad its pictures show too."""
    out = []
    for came, went, turn in street_turns(scene):
        other = went if came == area_of(place) else came if went == area_of(place) else None
        theirs = location_anchors(f'{other}-View-Primary', lookup) if other else None
        if not theirs or not crossroad(anchors if other == went else theirs):
            continue
        if other == went:
            out.append(Arm(other, theirs, _DEG[turn], (theirs['room_m'][0] / 2, 0.0), mouth(anchors, turn)))
        else:
            out.append(Arm(other, theirs, -_DEG[turn], mouth(theirs, turn), (anchors['room_m'][0] / 2, 0.0)))
    return tuple(out)
