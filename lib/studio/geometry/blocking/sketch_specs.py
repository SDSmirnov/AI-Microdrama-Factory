"""The 3D scene of a panel sketch: room, mannequins, extras, chairs."""
import math
import re

from lib.studio.geometry.blocking import blocking
from lib.studio.geometry.blocking.background_lines import lens_clear_m
from lib.studio.geometry.blocking.lens_clearance import _CUT_PAST_WALL_M
from lib.studio.geometry.blocking.mannequins import _mannequin, _model_yaw
from lib.studio.geometry.blocking.room_model import RoomBlocking, drawn
from lib.studio.geometry.positions.positions import HEAD_Z, Pose
from lib.studio.geometry.positions.spatial_claims import _SITTABLE
from lib.studio.geometry.positions.room_solids import GREENERY, match_anchor, within
from lib.studio.geometry.rooms.room_models import classify_object, srgb_hex_to_linear
from lib.studio.geometry.rooms.room_sketch import _cut, build_sketch_spec
from lib.studio.geometry.vehicles.mannequin_colors import palette
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES

_EXTRA_GREY = (0.55, 0.55, 0.55)
_ABREAST_M = 0.6  # between two people of a group standing side by side
_GROUP_MAX = 5  # of a bigger group the sketch draws this many
_CAMERA_CLEAR_M = 0.6  # no extra drawn this close to the lens: it would fill the frame


def _extras(b: RoomBlocking) -> list[dict]:
    """Grey seated mannequins for the audience, none where the camera stands."""
    return [{'id': f'extra-{i}', 'color': _EXTRA_GREY, 'hip': [x, y], 'head': [x, y, floor + HEAD_Z['seated']],
             'yaw_pitch': [_model_yaw(deg), 0.0], 'body_yaw': _model_yaw(deg), 'posture': 'seated', 'seat_z': 0.45,
             'floor_z': floor}
            for i, (x, y, floor, deg) in enumerate(b.audience)
            if math.dist((x, y), b.camera.position[:2]) > _CAMERA_CLEAR_M]


def _company(b: RoomBlocking, name: str, body: dict) -> list[dict]:
    """The rest of a group (its card's headcount) in its colour, to its left and right by turns; none in the lens."""
    x, y = body['hip']
    a = math.radians(body['body_yaw'])
    out = []
    for i in range(1, min(b.heads(name), _GROUP_MAX)):
        off = (i + 1) // 2 * _ABREAST_M * (-1) ** i
        px, py = x + off * math.cos(a), y + off * math.sin(a)
        if 0 < px < b.room_m[0] and 0 < py < b.room_m[1] and math.dist((px, py), b.camera.position[:2]) > _CAMERA_CLEAR_M:
            out.append({**body, 'id': f"{body['id']}-{i + 1}", 'hip': [px, py], 'head': [px, py, body['head'][2]]})
    return out


def sketch_width(b: RoomBlocking) -> float:
    """Sketch width over frame width: the open gate's, else blocking.sketch_width for this camera and location view."""
    if b.gate:
        return blocking.gate_width(b.aspect, b.gate)
    return blocking.sketch_width(b.aspect, b.camera.hfov, b.view_aspect)


def _chairs(b: RoomBlocking) -> list[dict]:
    """A chair under each drawn person seated off any seat (at a table whose chairs the plan keeps in its words, on a
    street, Sevens.07 S5): a seated mannequin over nothing reads as a fault."""
    def seatless(pose: Pose) -> bool:
        item = match_anchor(pose.anchor or '', b.anchors) if pose.anchor else None
        return pose.posture == 'seated' and pose.source != 'vehicle' and not pose.floor_m \
            and not (item and classify_object(item) in _SITTABLE)
    return [{'id': f"chair-{re.sub(r'[^a-z0-9]+', '-', name.lower())}", 'label': 'chair', 'category': 'chair',
             'x': pose.x, 'y': pose.y, 'z': 0.0, 'width_x': _CHAIR_M / b.room_m[0], 'depth_y': _CHAIR_M / b.room_m[1],
             'height_m': 0.9, 'facing_degrees_y': pose.facing_deg}
            for name, pose in b.poses.items() if name not in b.hidden and seatless(pose)]


_CHAIR_M = 0.45


def sketch_spec(b: RoomBlocking, max_px: int = 1024) -> dict:
    """One-view sketch spec (render3d.shapes.room_scenes): the room's objects, this panel's camera and a mannequin per actor."""
    zones = {z.get('id'): z for z in b.anchors.get('zones', [])}
    lost = [{'id': f"lost-{re.sub(r'[^a-z0-9]+', '-', name.lower())}", 'label': label, 'z': 0.0, 'width_x': 0,
             'depth_y': 0,  # sized by its kind
             **({'x': spot['x'], 'y': spot['y'], 'facing_degrees_y': spot['yaw']} if spot
                else {'x': zones[zone].get('x', 0.5), 'y': zones[zone].get('y', 0.5)})}
            for name, zone, label, spot in (*b.carried, *((n, '', l, s) for n, l, s, _ in b.traffic))] + _chairs(b)
    spec = build_sketch_spec({**b.anchors, 'objects': [*b.anchors.get('objects', []), *lost]} if lost else b.anchors,
                             [], {}, outdoor=b.suffix in _OUTDOOR_VIEW_SUFFIXES)
    lens = b.camera.position[0] / b.room_m[0], b.camera.position[1] / b.room_m[1]
    inside = [lens, *((p.x, p.y) for n, p in b.poses.items() if n not in b.hidden)]
    # a crown or thicket drawn over whoever, or the lens, is in it
    woods = {o.get('id') for o in b.anchors.get('objects', [])
             if classify_object(o) in GREENERY and any(within(o, *at) for at in inside)}
    spec['objects'] = [o for o in spec['objects'] if o['id'] not in woods]
    spec['objects'] += [o for arm in b.arms for o in arm.facades()]
    cam = b.camera
    fx, fy = cam.target[0] - cam.position[0], cam.target[1] - cam.position[1]
    n = math.hypot(fx, fy) or 1.0
    forward = (fx / n, fy / n)
    w, h = b.aspect
    scale = max_px / max(w, h)
    k = sketch_width(b)
    hfov = cam.hfov if k == 1 else math.degrees(2 * math.atan(math.tan(math.radians(cam.hfov) / 2) * k))
    band = {'frame_width_px': max(1, round(w * scale))} if k > 1 and not b.gate else {}  # unwidened: same cache keys
    colors = palette(b.cast or b.poses, drawn(b))
    mannequins = [m for name, pose in b.poses.items() if name not in b.hidden
                  for body in [_mannequin(name, pose, b.poses, b.room_m, srgb_hex_to_linear(colors[name][1]))]
                  for m in (body, *_company(b, name, body))] + _extras(b)
    past = {p.past for n, p in b.poses.items() if p.past and n not in b.hidden}
    openings = sorted((p.lo, p.hi) for p in past)
    for o in spec['objects']:  # a side wall's window turned along it: built along x, its frame closed over the glass
        if o['id'] in {p.id for p in past} and o['size_m'][1] > o['size_m'][0]:
            o.update(size_m=[o['size_m'][1], o['size_m'][0], o['size_m'][2]], yaw_degrees=90.0)
    view = {'name': f'{b.location}-panel', 'suffix': b.suffix, 'position_m': list(cam.position),
            'target_m': list(cam.target), 'forward': list(forward), 'hfov_degrees': hfov, 'roll_degrees': b.roll,
            'width_px': max(1, round(w * scale * k)), 'height_px': max(1, round(h * scale)), **band,
            'mannequins': mannequins, 'clear_m': (clear := lens_clear_m(b)),
            **(_cut(spec['objects'], list(cam.position[:2]), forward, b.cut_back, (cam.position, cam.target, clear),
                    _CUT_PAST_WALL_M)
               if b.cut_back else {})}
    return {'room_m': spec['room_m'], 'objects': spec['objects'], 'outdoor': b.suffix in _OUTDOOR_VIEW_SUFFIXES,
            **({'openings': openings} if openings else {}),  # only then: the other sketches keep their cache keys
            'views': [view], **{k: spec[k] for k in ('station_level_m', 'station_mass') if k in spec}}


def layer_spec(b: RoomBlocking, max_px: int = 1024) -> dict:
    """The mannequin layer's scene (blocking_sketch.layer_mode): the room and this panel's mannequins, seen from the
    location view's own camera — the one its PNG was rendered from — at that PNG's proportions."""
    spec = sketch_spec(b, max_px)
    view = build_sketch_spec(b.anchors, [f'{b.location}-{b.suffix}'], {},
                             outdoor=b.suffix in _OUTDOOR_VIEW_SUFFIXES)['views'][0]
    aspect = b.view_aspect or view['width_px'] / view['height_px']
    w, h = (max_px, round(max_px / aspect)) if aspect >= 1 else (round(max_px * aspect), max_px)
    spec['views'] = [{**view, 'name': f'{b.location}-layer', 'width_px': max(1, w), 'height_px': max(1, h),
                      'mannequins': spec['views'][0]['mannequins']}]
    return spec
