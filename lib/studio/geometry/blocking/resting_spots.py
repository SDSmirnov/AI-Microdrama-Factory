"""Where a thing left lying is drawn, and whether the frame sees it."""
import math

from lib.studio.geometry.blocking.blocking import project
from lib.studio.geometry.blocking.panel_props import prop_claims
from lib.studio.geometry.blocking.room_model import RoomBlocking
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec

_DEPTH_BANDS = (1.5, 4.0)  # foreground / mid-ground limits, metres, of a close camera


def _floor_point(b: 'RoomBlocking', anchor: str) -> tuple[float, float, float]:
    w, d = b.room_m
    item = next(o for o in [*b.anchors.get('objects', []), *b.anchors.get('zones', [])] if o.get('id') == anchor)
    return float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d, 0.0


def _far(b: 'RoomBlocking', anchor: str, point: tuple | None = None) -> bool:
    """A close shot cannot show what rests past _DEPTH_BANDS' far edge from its lens (Amontillado S4P7/P8: the bottle
    15 m back in a CU's bokeh, referenced, was drawn at Montresor's face)."""
    return b.scale in ('CU', 'ECU', 'MCU') and math.dist(b.camera.position,
                                                         point or _floor_point(b, anchor)) > _DEPTH_BANDS[1]


_CLEAR_M = {'lying': 1.1}  # a person's clearance from a carried thing's box; a lying body is long
_CLEAR_UPRIGHT_M = 0.5
_SPOT_STEP_M, _SPOT_REACH_M, _SPOT_BEARINGS = 0.5, 15.0, 16


def carried_label(name: str, lookup) -> str:
    """A carried thing's sketch label: the sketch sizes it by kind (a Vehicle ref: a car's box)."""
    return name.replace('-', ' ') + (' vehicle' if (lookup(name) or {}).get('type') == 'Vehicle' else '')


def _carried(panel: dict, anchors: dict, lookup) -> tuple:
    """((prop, zone, label, spot | None), ...): the lost-and-found props lying on a zone. One on furniture would sit
    inside its box: the block's line alone places it."""
    zones = {z.get('id') for z in anchors.get('zones', [])}
    claims = prop_claims(panel, anchors)
    marked = {c.name: c.spot for c in claims if c.carried}
    return tuple((c.name, c.resting_anchor, carried_label(c.name, lookup), marked[c.name])
                 for c in claims if c.name in marked and c.resting and c.resting_anchor in zones)


def carried_box(label: str) -> tuple[float, float] | None:
    """(width, depth) in metres the sketch gives a thing of this label; None when it draws none (a bottle)."""
    probe = {'id': 'probe', 'label': label, 'x': 0.5, 'y': 0.5, 'z': 0.0, 'width_x': 0, 'depth_y': 0}
    objects = build_sketch_spec({'room_m': [100, 100], 'objects': [probe], 'zones': []}, [], {})['objects']
    return tuple(objects[0]['size_m'][:2]) if objects else None


def clear_spot(anchors: dict, zone: str, label: str, crowds: list[dict[str, Pose]]) -> dict | None:
    """{x, y, yaw} nearest the zone where the thing's box, unturned or turned 90°, clears everyone the crowds place
    (each of the panels it lies in: one spot, or it would jump between shots) and fits the place. Sniper S4P4: the
    armoured car carried to the barber corner was drawn over the body and the man kneeling at it. None: no box, or no
    room for one."""
    if not (box := carried_box(label)) or not (item := next((z for z in anchors.get('zones', []) if z.get('id') == zone),
                                                             None)):
        return None
    w, d = anchors['room_m']
    zx, zy = float(item.get('x', 0.5)) * w, float(item.get('y', 0.5)) * d
    people = [(p.x * w, p.y * d, _CLEAR_M.get(p.posture, _CLEAR_UPRIGHT_M)) for poses in crowds for p in poses.values()]
    for step in range(int(_SPOT_REACH_M / _SPOT_STEP_M) + 1):
        r = step * _SPOT_STEP_M
        for k in range(_SPOT_BEARINGS if r else 1):
            cx, cy = zx + r * math.cos(2 * math.pi * k / _SPOT_BEARINGS), zy + r * math.sin(2 * math.pi * k / _SPOT_BEARINGS)
            for yaw, (hw, hd) in ((0, (box[0] / 2, box[1] / 2)), (90, (box[1] / 2, box[0] / 2))):
                if (hw <= cx <= w - hw and hd <= cy <= d - hd and all(
                        math.hypot(max(abs(px - cx) - hw, 0), max(abs(py - cy) - hd, 0)) > reach for px, py, reach in people)):
                    return {'x': round(cx / w, 4), 'y': round(cy / d, 4), 'yaw': yaw}
    return None


def prop_seen(b: 'RoomBlocking', anchor: str, spot: dict | None = None) -> float | None:
    """The frame u of a prop lying at this anchor (or its carried spot), or None when the shot cannot show it."""
    point = (spot['x'] * b.room_m[0], spot['y'] * b.room_m[1], 0.0) if spot else _floor_point(b, anchor)
    u, v, z = project(b.camera, point)
    return u if z > 0 and 0 <= u <= 1 and 0 <= v <= 1 and not _far(b, anchor, point) else None
