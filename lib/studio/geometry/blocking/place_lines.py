"""Prompt lines of the place: its light, doors, props and cars."""
import math
import re

from lib.studio.geometry.blocking import blocking
from lib.studio.geometry.blocking.blocking import basis, on_frame, project, sun_line
from lib.studio.geometry.blocking.car_track import Spot
from lib.studio.geometry.blocking.traffic import car_size
from lib.studio.geometry.blocking.lens_clearance import _crossed
from lib.studio.geometry.blocking.panel_props import door_states
from lib.studio.geometry.blocking.resting_spots import _far, carried_box, prop_seen
from lib.studio.geometry.blocking.room_model import RoomBlocking, view_suffix
from lib.studio.geometry.blocking.street_cars import panel_view
from lib.studio.geometry.positions.positions import location_anchors
from lib.studio.continuity.ledger import terrain
from lib.studio.geometry.rooms.street_rules import LANDMARK_GAP_M, nearest_landmark
from lib.studio.geometry.rooms.room_models import WALL_TOL_M, classify_object, is_facade
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
from lib.studio.geometry.views.view_geometry import view_camera
from lib.studio.refs.variations import match_variation_target, panel_variation_requests


def landmark_clause(b: 'RoomBlocking', x_m: float, y_m: float, anchor: str | None = None) -> str:
    """Outdoors, the visible landmark a spot is told by (a zone is open ground): ', 3 m from [barber-pole]'."""
    if b.suffix not in _OUTDOOR_VIEW_SUFFIXES or not (near := nearest_landmark(b.anchors, x_m, y_m, b.room_m)):
        return ''
    mark, gap = near
    return '' if mark == anchor or gap > LANDMARK_GAP_M else f', by [{mark}]' if gap < 1 else f', {gap:.0f} m from [{mark}]'


def _anchor_m(b: 'RoomBlocking', anchor: str) -> tuple[float, float] | None:
    a = next((a for k in ('objects', 'zones') for a in b.anchors.get(k, []) if a.get('id') == anchor), None)
    return (float(a.get('x', 0.5)) * b.room_m[0], float(a.get('y', 0.5)) * b.room_m[1]) if a else None


def prop_lines(b: 'RoomBlocking') -> list[str]:
    lines, acts, spots = [], dict(b.prop_actions), {n: s for n, _, _, s in b.carried if s}
    ridden = {n for n, zone, _, s in b.carried if s and not zone}  # car_lines tells it: one car, one line
    for name, anchor in b.props:
        if name in b.low_props or name in ridden:  # low: dropped from the refs too: one instruction, not both
            continue
        if (u := prop_seen(b, anchor, spots.get(name))) is not None:
            doing = f'; meanwhile: {act}' if (act := acts.pop(name, None)) else ''
            at = f"by [{anchor}], clear of everyone there" if name in spots else f"at [{anchor}]"
            spot = (spots[name]['x'] * b.room_m[0], spots[name]['y'] * b.room_m[1]) if name in spots else _anchor_m(b, anchor)
            at += landmark_clause(b, *spot, anchor) if spot else ''
            lines.append(f"- {name}: lies {at}, {'frame-left' if u < 0.5 else 'frame-right'}, in frame: "
                         f"draw it{doing}.")
    traffic = traffic_lines(b, acts)
    return lines + [f"- {name}: rests below this {b.scale}'s bottom edge: do not draw it, and do not raise it into the "
                    "frame." for name in b.low_props] + [f'- {name}, in frame, meanwhile: {act}.' for name, act in acts.items()] \
        + car_lines(b) + traffic


_CAR_SHOWN = 0.2  # share of a car's box in frame that shows it
_CAR_HEIGHTS_M = (0.1, 0.7, 1.2)  # sill, belt line, under the roof


def _car_seen(b: 'RoomBlocking', car: Spot, box: dict, width: float, length: float) -> float | None:
    """The frame u of the riders' car: of its middle on the ground, else of what the frame holds of its box (a near
    lens has the ground under it below the frame). None when the shot does not show it."""
    if (u := prop_seen(b, '', box)) is not None:
        return u
    if _far(b, '', (car.x, car.y, 0.0)):
        return None
    points = [project(b.camera, (*car.at(right * width, ahead * length), z)) for right in (-0.45, 0, 0.45)
              for ahead in (-0.45, -0.22, 0, 0.22, 0.45) for z in _CAR_HEIGHTS_M]
    seen = [p[0] for p in points if on_frame(p)]
    return sum(seen) / len(seen) if len(seen) >= _CAR_SHOWN * len(points) else None


def riders_car(b: 'RoomBlocking') -> tuple[str, str, str] | None:
    """(name, 'inside', the window the lens looks out of) when the camera stands in the riders' car (riders: a
    carried entry with no zone), (name, 'seen', line) when the shot shows it, else None."""
    for name, zone, label, spot in b.carried:
        if zone or not spot:
            continue
        car = Spot.of_box(spot, b.room_m)
        width, length = carried_box(label) or (1.8, 4.5)
        right, ahead = car.local(*b.camera.position[:2])
        if abs(right) < width / 2 and abs(ahead) < length / 2:
            across, along = (t - c for t, c in zip(car.local(*b.camera.target[:2]), (right, ahead)))
            return name, 'inside', ('windshield' if along > 0 else 'rear window') if abs(along) > abs(across) \
                else f"{'right' if across > 0 else 'left'}-side window"
        if (u := _car_seen(b, car, spot, width, length)) is not None:
            middle, nose = (project(b.camera, (*car.at(0, off), 0.0)) for off in (0, 2))
            if min(middle[2], nose[2]) > 0:
                to_right = nose[0] >= middle[0]
            else:  # an end beside or behind the lens has no place in the frame: its way across the view
                to_right = sum(f * r for f, r in zip(car.turned(0, 1), basis(b.camera)[1])) >= 0
            return name, 'seen', (f"the car in the roadway{landmark_clause(b, car.x, car.y)}, "
                                  f"{'frame-left' if u < 0.5 else 'frame-right'}, its front toward "
                                  f"{'frame-right' if to_right else 'frame-left'}")
    return None


def car_lines(b: 'RoomBlocking') -> list[str]:
    """Where the riders' car stands in frame and which way its front points, or the window a lens inside it looks
    out of."""
    if not (car := riders_car(b)):
        return []
    name, how, where = car
    if how == 'inside':
        return [f'- Camera inside {name.removesuffix("-Exterior")}, looking out through its {where}: its frame and the '
                'car body edge the foreground, out of focus; the street beyond is in focus.']
    return [f'- {name}: {where}; draw it, its riders seen through its glass.']


_FAST_KMH = 60  # from here on the frame streaks


def traffic_lines(b: 'RoomBlocking', acts: dict[str, str]) -> list[str]:
    """Each other moving car the shot shows: where, which way it drives, how fast; takes its action out of `acts`."""
    lines = []
    for name, label, box, kmh in b.traffic:
        car = Spot.of_box(box, b.room_m)
        if (u := _car_seen(b, car, box, *car_size(label))) is None:
            continue
        (fx, fy, _), right, _ = basis(b.camera)
        dx, dy = car.turned(0, 1)
        across, along = dx * right[0] + dy * right[1], dx * fx + dy * fy
        way = ('away from the lens' if along > 0 else 'toward the lens') if abs(along) > abs(across) \
            else f"toward {'frame-right' if across > 0 else 'frame-left'}"
        speed = '' if not kmh else f" at {kmh:g} km/h" + (', its wheels and the ground streaked' if kmh >= _FAST_KMH else '')
        doing = f'; meanwhile: {act}' if (act := acts.pop(name, None)) else ''
        lines.append(f"- {name}: a moving car{landmark_clause(b, car.x, car.y)}, "
                     f"{'frame-left' if u < 0.4 else 'frame-right' if u > 0.6 else 'frame-center'}, "
                     f"{math.dist((car.x, car.y, 0), b.camera.position):.0f} m from the lens, driving {way}{speed}: draw it{doing}.")
    return lines


_EXTERIOR_DOOR = re.compile(
    r'\b(?:exterior|street|outdoors?|outside|garden|yard|courtyard|balcony|terrace|patio|porch|lawn|deck)\b', re.I
)


def _open_door_void_clause(door_id: str, anchors: dict | None, outdoor: bool) -> str:
    """Guard an open interior-building boundary door against leaking exterior sky or opposite-wall windows."""
    if outdoor or not anchors or not anchors.get('room_m'):
        return ''
    w, d = float(anchors['room_m'][0]), float(anchors['room_m'][1])
    obj = next((o for o in anchors.get('objects') or [] if o.get('id') == door_id), None)
    if not obj:
        return ''
    x, y = float(obj.get('x', 0.5)) * w, float(obj.get('y', 0.5)) * d
    if min(x, w - x, y, d - y) > WALL_TOL_M:
        return ''  # interior partition doorway shows the rest of the same room
    blob = ' '.join(str(obj.get(k) or '') for k in ('id', 'label', 'notes', 'description'))
    if _EXTERIOR_DOOR.search(blob):
        return ''
    return (': solid opaque door leaf matching its closed material (never glass unless stated); through the open '
            'doorway show ONLY a dim enclosed interior hallway/vestibule wall — NEVER exterior sky, city buildings, '
            "or the opposite wall's windows")


def door_lines(states: dict[str, str], anchors: dict | None = None, outdoor: bool = False,
               visible_ids: set[str] | None = None) -> list[str]:
    lines = [
        f"Door [{door}] is {state} in this shot; the location reference shows it "
        f"{'open' if state == 'closed' else 'closed'} — draw it {state}"
        + (': every leaf shut flush in its frame, no light or view through the doorway'
           if state == 'closed' else _open_door_void_clause(door, anchors, outdoor)) + '.'
        for door, state in states.items()
    ]
    if anchors and not outdoor and visible_ids:
        for o in anchors.get('objects') or []:
            oid = o.get('id') or ''
            if (oid in visible_ids and oid not in states and classify_object(o) == 'door'
                    and ((o.get('opens') or '') == 'none' or (o.get('leaf_state') or 'closed') != 'closed')):
                if guard := _open_door_void_clause(oid, anchors, outdoor):
                    lines.append(f"Open doorway [{oid}]{guard}.")
    return lines


def view_sun_line(anchors: dict | None, suffix: str | None, light: str, medium: str = 'air') -> str:
    """sun_line for an outdoor view's own camera."""
    if suffix not in _OUTDOOR_VIEW_SUFFIXES:
        return ''
    _, _, fdx, fdy = view_camera(suffix, anchors)
    return sun_line((fdx, fdy), light, (anchors or {}).get('sun'), medium)


def _light(panel: dict, scene: dict | None, ref: str) -> str:
    """The light text of the panel's view `ref`; the weather and time of its location variation win over the scene's."""
    text = f"{(scene or {}).get('lighting_master') or ''} {panel.get('lights_and_camera') or ''}"
    axes = next((r.spec.axes for r in panel_variation_requests(panel) if match_variation_target(r.target, [ref])), {})
    if axes.get('weather', 'clear') != 'clear':
        return 'overcast'
    if (time := axes.get('time')) and not blocking._OVERCAST.search(text):
        return 'night' if time == 'evening' else time
    return text


def arm_lines(b: RoomBlocking) -> list[str]:
    """The streets the frame looks into over a crossroad, by the buildings no facade of this one hides, nearest first."""
    lines = []
    walls = {'objects': [o for o in b.anchors.get('objects', []) if is_facade(o)]}
    for arm in b.arms:
        if on_frame(p := project(b.camera, (*arm.here, 1.5))):
            side = 'left' if p[0] < 1 / 3 else 'right' if p[0] > 2 / 3 else 'middle'
            seen = [re.sub(rf'^{arm.place.lower()}-(?:left-|right-)?', '', o['id']).replace('-', ' ') for o in arm.facades()
                    if not _crossed(walls, b.camera.position[:2], arm.near_end(o), *b.room_m, standing_only=False)]
            lines.append(f"{arm.place} opens off the crossroad at the {side} of the frame"
                         f"{': in it ' + ', '.join(seen[:2]) if seen else ''}.")
    return lines


def place_block(panel: dict, scene: dict | None, lookup) -> str:
    """Door and sun lines for a panel without room blocking."""
    ref = panel_view(panel, scene, lookup)
    suffix = view_suffix(ref)
    anchors = location_anchors(ref, lookup) if suffix else None
    if not anchors:
        return ''
    return '\n'.join(filter(None, [*door_lines(door_states(panel, anchors), anchors, suffix in _OUTDOOR_VIEW_SUFFIXES),
                                   view_sun_line(anchors, suffix, _light(panel, scene, ref), terrain(ref, lookup)[1])]))
