"""Bare 3D room sketches rendered from anchor_points.

The sketch is a geometry reference for image generation: it carries camera
position, perspective and object placement, but no materials. render3d builds
and renders the scenes; this module builds the spec and commits the PNGs.
"""
import json
import logging
import math
import tempfile
from pathlib import Path

from lib.core.utils import atomic_write, safe_name
from lib.studio.geometry.blocking.blocking import Camera, basis
from lib.studio.geometry.render3d.factory import commit_sidecar, get_engine
from lib.studio.geometry.render3d.lens_lines import LENS_CLEAR_M, blocks_lens, lens_blockers
from lib.studio.geometry.render3d.shapes import room_scenes
from lib.studio.geometry.views.view_catalog import _ROOM_VIEWS
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA, _view_aspect_ratio, _view_rig
from lib.studio.geometry.views.view_geometry import CLEAR_M, CUT_STATIONS, CUT_STRADDLE_M, rooftop_rig, view_camera, view_inset_m
from lib.studio.geometry.views.view_catalog import ZOOM_VIEWS, _OUTDOOR_VIEW_SUFFIXES, _STREET_VIEW_SUFFIXES, outdoor_views, rooftop
from lib.studio.geometry.rooms.room_geometry import CAMERA_HEIGHT_M, WALL_INSET_M, on_level, rebased, room_eye_m
from lib.studio.geometry.rooms.flights import (
    LEVEL_M, STEP_REACH_M, entrance_floor_m, flight_base_m, flight_facing, underfoot_m,
)
from lib.studio.geometry.rooms.furnishing_rules import cabin_at, glazed
from lib.studio.geometry.rooms.raked_floor import rake_rail_m, raked_floor_m, stepped_by_rake
from lib.studio.geometry.rooms.room_height import resolve_room_height_m
from lib.studio.geometry.rooms.raised_stations import station_mass
from lib.studio.geometry.rooms.room_models import (
    tiers,
    is_oval,
    is_ring,
    CATEGORY_HEX,
    DEFAULT_FOOTPRINT_M,
    DEFAULT_HEIGHT_M,
    FACING_ALIGNED,
    FLOOR_STANDING,
    PARTITION,
    PROP_MAX_HEIGHT_M,
    PROP_MAX_SPAN_M,
    SKIP_CATEGORY,
    THIN,
    WALL_MOUNTED,
    WALL_TOL_M,
    ZERO_FOOTPRINT,
    classify_object,
    door_opens,
    is_armless,
    is_facade,
    is_backless,
    is_enclosed_desk,
    is_sunken,
    is_swivel,
    keyword_dims_m,
    partition_pieces,
    row_count,
    srgb_hex_to_linear,
    walkable_floor_m,
)
from lib.studio.refs.ref_store import load_character_refs

logger = logging.getLogger(__name__)

MAX_SKETCH_DIMENSION = 1024


def sketch_path(ref_dir: Path, view_name: str) -> Path:
    return ref_dir / f"{safe_name(view_name)}.sketch.png"


def _fraction(value, low=0.0, high=1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return min(high, max(low, number))


def _pixel_size(aspect: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in aspect.split(':'))
    except (ValueError, AttributeError):
        width, height = 4, 3
    scale = MAX_SKETCH_DIMENSION / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _is_full_height_wall(obj: dict, category: str) -> bool:
    """True for wall-spanning features that should reach the ceiling.

    Old anchor sets describe these by id/label ("fireplace-feature-wall",
    "far-window-wall", "display-shelving-wall") but carry no height. Rendering
    them with the default 1.2 m window / 2.4 m panel height makes them float or
    look like strips instead of the floor-to-ceiling walls they are.
    """
    if category not in ('window', 'panel', 'shelf'):
        return False
    text = f" {obj.get('id', '')} {obj.get('label', '')} ".lower()
    return any(
        token in text
        for token in (' feature wall ', ' window wall ', ' shelving wall ',
                      ' full height wall ', ' floor to ceiling wall ')
    )


_LONG_SEATS = frozenset({'bed', 'sofa', 'bench'})


def long_seat_facing(category: str, facing: float, along_x: bool, xf: float, yf: float) -> float:
    """The way a long seat's front points, snapped to its footprint: a bed's foot along its length, a sofa's or a
    bench's front across it; the stated facing's side, else away from the nearer wall it backs onto. Turned by a
    facing on the wrong axis, a 1.75 m bed was built 1.75 m wide and a sofa backed onto its own end (Learning)."""
    front_x = along_x if category == 'bed' else not along_x
    if facing >= 0:
        rad = math.radians(facing)
        toward = math.sin(rad) if front_x else -math.cos(rad)  # toward x=1 / toward y=1
        if abs(toward) > 0.5:
            return (90.0 if toward > 0 else 270.0) if front_x else (180.0 if toward > 0 else 0.0)
    return (90.0 if xf < 0.5 else 270.0) if front_x else (180.0 if yf < 0.5 else 0.0)


def _hinge_sign(hinge_side, along_x: bool) -> int:
    """-1/+1 = hinges toward the low/high end of the door's run; 0 = unknown or off-axis."""
    return {('x0', True): -1, ('x1', True): 1, ('y0', False): -1, ('y1', False): 1}.get(
        (hinge_side, along_x), 0)


def _cut(objects: list[dict], position: list[float], forward: tuple[float, float],
         back: float, lens: tuple | None = None, inset: float = WALL_INSET_M, station: bool = False) -> dict:
    """Section cut `back` metres ahead of the camera, `inset` metres into the room (a close shot's: just past the wall).

    Objects centred before the cut are hidden whole, as the anchor block lists
    them hidden. The clip plane stops at the nearest kept object's front face so
    none is sliced, and never falls short of the wall's inner face: a ceiling or partition running the room's depth
    reaches that face, and a close shot's clip snapped onto it (Doppelganger S3P4 drew the far wall). lens: (camera,
    target[, metres of its line cleared]) in metres; objects in the camera's own space (blocks_lens) are struck, not
    clipped against. station: a
    Center or By-* cut, where an object reaching CUT_STRADDLE_M past the cut is kept, sliced, and listed `sliced_ids`.
    """
    if lens:
        objects = [o for o in objects if not blocks_lens(o, *lens[:2], reach=lens[2] if len(lens) > 2 else LENS_CLEAR_M)]

    def depth(obj):
        return sum((c - p) * f for c, p, f in zip(obj['center_m'], position, forward))

    def half_extent(obj):
        sx, sy, _ = obj['size_m']
        return max(sx, sy) / 2 if obj['yaw_degrees'] else (sx if forward[0] else sy) / 2

    sliced = {o['id'] for o in objects if station and depth(o) < back
              and round(depth(o) + half_extent(o) - back, 2) > CUT_STRADDLE_M}
    culled_objs = [o for o in objects if depth(o) < back and o['id'] not in sliced]
    culled_tables = [o for o in culled_objs if o.get('category') in ('table', 'counter')]
    culled_ids = {o['id'] for o in culled_objs}
    # Cull orphan chairs facing directly into a desk/counter that was removed by the wall cut.
    for o in objects:
        if o['id'] in culled_ids or o.get('category') != 'chair':
            continue
        rad = math.radians(o.get('yaw_degrees') or 0.0)
        fx, fy = math.sin(rad), -math.cos(rad)
        cx, cy = o['center_m'][0], o['center_m'][1]
        for t in culled_tables:
            dx, dy = t['center_m'][0] - cx, t['center_m'][1] - cy
            along = dx * fx + dy * fy
            across = abs(dx * fy - dy * fx)
            if 0.0 < along <= max(t['size_m'][:2]) / 2 + 0.95 and across <= max(t['size_m'][:2]) / 2 + 0.2:
                culled_ids.add(o['id'])
                break
    culled = [o['id'] for o in objects if o['id'] in culled_ids]
    kept_front = [depth(o) - half_extent(o) for o in objects if o['id'] not in culled_ids | sliced]
    clip = max(back - inset + 0.02, min([back, *kept_front])) if back > 0 else 0.0
    # A camera standing inside the room (back < inset) has its wall behind it: nothing ahead to clip, and a
    # near plane at or behind the lens renders one flat colour.
    return {'culled_ids': culled, 'clip_start_m': clip if clip > 0 else None,
            **({'sliced_ids': [o['id'] for o in objects if o['id'] in sliced]} if sliced else {})}




def extent_along(obj: dict, forward: tuple[float, float]) -> float:
    """Half the object's footprint along a horizontal heading. size_m is (width, depth) in its own frame: a facade
    yawed 90° lies along the place's depth, its 36 m length no depth from an edge camera across the street (the
    Shekley street's side facades cut its ortho views 35 m deep: an empty sketch)."""
    rad = math.radians(obj.get('yaw_degrees') or 0.0)
    sx, sy = obj['size_m'][:2]
    fx, fy = forward
    return (sx * abs(math.cos(rad) * fx + math.sin(rad) * fy) + sy * abs(math.sin(rad) * fx - math.cos(rad) * fy)) / 2


EDGE_FACADE_M = 3.0  # a facade whose back is this near an edge camera stands before it, not across the street


def _edge_cut(objects: list[dict], facades: set[str], position: list[float], forward: tuple[float, float],
              reach: float) -> float:
    """Cut depth for an outdoor edge camera standing in its facade: WALL_INSET_M past the street face of the facades
    it stands in, as a room's cut lies past its wall's inner face, so their doors, shutters and sconces go with them
    (Carnival-Street: a 0.61 m facade, its arched door 0.7 m out, in front of the lens). A facade whose back stops
    short of the edge still holds the camera, up to CLEAR_M (Dahl's annex ended 9 cm short: the view was its inside);
    one right across the lens on its own side of the place, up to EDGE_FACADE_M (houses 2 m in from the edge walled
    the camera off from their street)."""
    side = (abs(forward[1]), abs(forward[0]))

    def across(o) -> bool:
        return abs(sum((c - p) * s for c, p, s in zip(o['center_m'], position, side))) <= extent_along(o, side)

    def span(o):
        depth = sum((c - p) * f for c, p, f in zip(o['center_m'], position, forward))
        half = extent_along(o, forward)
        return depth - half, depth + half
    return max((far for o in objects if o['id'] in facades for near, far in [span(o)]
                if near <= CLEAR_M or near <= EDGE_FACADE_M and far <= reach / 2 and across(o)),
               default=0.0) + WALL_INSET_M
OUTDOOR_HEIGHT_M = 18.0  # a five-storey street front; anchors' room_height_m wins


_RESTING_TOL_M = 0.15  # an anchor's stated foot this close to a floor piece's top under it stands on that top


def _rows_floor_m(anchors: dict, x: float, y: float) -> float:
    """The hall floor stepped with its rows under a thing beside them, whatever its stated foot: studio cameras stood
    1.4 m deep in the aisle's steps. Stands round an arena step no floor outside them."""
    return raked_floor_m({**anchors, 'objects': [o for o in anchors.get('objects', []) if not is_ring(o)]}, x, y)


_THRESHOLD_GAP_M = 1.0  # steps or a landing this near a door lead to it


def _threshold_m(obj: dict, anchors: dict, room_m, room_h: float, height_m: float) -> float:
    """Floor a door stands on: the top of the steps or landing at it that its stated sill lies on (a church's plank
    door over four steps was drawn from the ground), else the ground."""
    sill = _fraction(obj.get('z')) * room_h - height_m / 2
    x, y = _fraction(obj.get('x')) * room_m[0], _fraction(obj.get('y')) * room_m[1]
    return max((top for o in anchors.get('objects', []) if (top := walkable_floor_m(o, 1.0)) is not None
                and abs(top - sill) <= _RESTING_TOL_M
                and abs(x - _fraction(o.get('x')) * room_m[0]) <= _fraction(o.get('width_x')) * room_m[0] / 2 + _THRESHOLD_GAP_M
                and abs(y - _fraction(o.get('y')) * room_m[1]) <= _fraction(o.get('depth_y')) * room_m[1] / 2 + _THRESHOLD_GAP_M),
               default=0.0)


_WALL_SLAB_M, _PROUD_M = 0.6, 0.03  # a flat front this thin at most; the leaf of its doors and windows this far out of it


def _open_in_walls(objects: list[dict]) -> None:
    """Outdoor doors and windows drawn inside a flat front moved out to its street face: a church's door lay behind
    its clapboard wall and the sketch showed a blank front. The face is the side the front faces, else the side the
    opening's own middle lies on."""
    fronts = [o for o in objects if o['category'] == 'panel' and not o.get('custom_shape')
              and min(o['size_m'][:2]) <= _WALL_SLAB_M]
    for o in objects:
        if o['category'] not in ('door', 'window'):
            continue
        for axis, along in ((1, 0), (0, 1)):
            if o['size_m'][axis] > o['size_m'][along]:
                continue  # its thin side is the other one
            holding = [f for f in fronts if f['size_m'][axis] < f['size_m'][along]
                       and abs(f['center_m'][along] - o['center_m'][along]) + o['size_m'][along] / 2
                       <= f['size_m'][along] / 2 + _PROUD_M
                       and abs(f['center_m'][axis] - o['center_m'][axis])
                       <= (f['size_m'][axis] + o['size_m'][axis]) / 2 + _PROUD_M]
            if not holding:
                continue
            facing = next((f['facing'] for f in holding if f.get('facing') is not None), None)
            toward = ((-math.cos(math.radians(facing)) if axis else math.sin(math.radians(facing)))
                      if facing is not None else o['center_m'][axis] - holding[0]['center_m'][axis])
            sign = 1 if toward > 0 else -1
            face = max(sign * f['center_m'][axis] + f['size_m'][axis] / 2 for f in holding)
            o['center_m'][axis] = sign * max(sign * o['center_m'][axis], face + _PROUD_M)


def _resting_top_m(obj: dict, anchors: dict, room_m, foot: float) -> float:
    """Top of the floor piece an anchor's stated foot rests on, 0 without one: a 'floor' TV on its console was
    sunk to the floor inside it (Learning). Only stated heights count: a default is no surface to rest on."""
    def footprint(o):
        return [(_fraction(o.get(k)) * m, _fraction(o.get(s)) * m / 2) for k, s, m in (('x', 'width_x', room_m[0]),
                                                                                        ('y', 'depth_y', room_m[1]))]
    (x, _), (y, _) = footprint(obj)
    return max((top for o in anchors.get('objects', ()) if o.get('id') != obj.get('id') and (o.get('placement') == 'floor' or (
                    o.get('placement') is None and classify_object(o) in FLOOR_STANDING))
                for (ox, hx), (oy, hy) in [footprint(o)] if abs(x - ox) <= hx and abs(y - oy) <= hy
                for top in [o.get('height_m')] if isinstance(top, (int, float)) and abs(top - foot) <= _RESTING_TOL_M),
               default=0.0)


SUNKEN_TOP_M = 0.08  # a hollow's rim shows over the ground laid round it
_GROUNDED = frozenset({'door', 'column'})  # doors and the columns holding a deck up stand on the floor
_ROW_SEAT_M = 0.7  # widest single chair a counted row is cut into
_ROW_SEAT_FILL = 0.8  # of each seat's share of the row: the rest is the gap between chairs


def _row_seats(obj: dict, x: float, y: float, sx: float, sy: float) -> list[tuple[float, float, float, float]]:
    """(centre x, y, size x, y) per chair of a counted chair row given as one anchor, evenly along its long side:
    'operator-chairs' ('Three ... chairs', 3.2 m) was drawn as one stretched chair, a bench (Lincor control room).
    The anchor itself unchanged when it is not one; positions seats people on the same centres (row_count)."""
    n = row_count(obj)
    if n < 2:
        return [(x, y, sx, sy)]
    along_x = sx >= sy
    length = max(sx, sy)
    seat = min(_ROW_SEAT_FILL * length / n, _ROW_SEAT_M)
    offsets = [(i + 0.5) * length / n - length / 2 for i in range(n)]
    return [(x + o, y, seat, sy) if along_x else (x, y + o, sx, seat) for o in offsets]


def build_sketch_spec(anchor_points: dict, view_names: list[str], config: dict,
                      visual_desc: str = '', outdoor: bool = False,
                      room_vocabulary: list[dict] | None = None) -> dict:
    """Convert anchor_points into a render spec for render3d."""
    anchor_points = rebased(anchor_points)
    level = float(anchor_points.get('station_level_m') or 0.0)
    room_m = anchor_points.get('room_m')
    if not isinstance(room_m, (list, tuple)) or len(room_m) != 2:
        raise ValueError('anchor_points.room_m must contain [width_m, depth_m]')
    width_m, depth_m = float(room_m[0]), float(room_m[1])
    if width_m <= 0 or depth_m <= 0:
        raise ValueError('room dimensions must be positive')
    room_h, height_source = resolve_room_height_m(anchor_points, visual_desc)
    outdoor = outdoor or any(n.endswith(f'-{s}') for n in view_names for s in _OUTDOOR_VIEW_SUFFIXES)
    if outdoor and height_source != 'anchor_points.room_height_m':
        room_h, height_source = OUTDOOR_HEIGHT_M, 'outdoor default'

    vocab_desc = {p['id']: p.get('description', '') for p in (room_vocabulary or []) if isinstance(p, dict) and p.get('id')}
    seen_keys: set[tuple] = set()
    objects = []
    for obj in anchor_points.get('objects', []):
        if obj.get('id') in vocab_desc and not obj.get('description'):
            obj = {**obj, 'description': vocab_desc[obj['id']]}
        width_x = _fraction(obj.get('width_x'))
        depth_y = _fraction(obj.get('depth_y'))
        category = classify_object(obj)
        if category == SKIP_CATEGORY or stepped_by_rake(obj, anchor_points, (width_m, depth_m)):
            continue
        ground = level and obj.get('level') == 'ground'
        floor_anchors = on_level(anchor_points, obj.get('level') or 'station') if level else anchor_points
        kw_height, kw_span, kw_depth = keyword_dims_m(obj)
        explicit_h = obj.get('height_m')
        has_explicit_h = isinstance(explicit_h, (int, float)) and explicit_h > 0
        height_m = (float(explicit_h) if has_explicit_h
                    else kw_height or DEFAULT_HEIGHT_M[category])
        rows, rise = tiers(obj)  # a raked block: its top row's step plus a seat
        height_m += (rows - 1) * rise if rows else 0.0

        # Roof spans, ceiling panels and skylights sit in the top 15% of the
        # room. Their wall-sized default height would render as a thick slab
        # floating in the middle of the view, so treat them as thin surfaces.
        if (not has_explicit_h and category in ('panel', 'window')
                and _fraction(obj.get('z')) >= 0.85):
            height_m = min(height_m, 0.25)
        if is_sunken(obj):  # its height is its depth
            height_m = SUNKEN_TOP_M
        if category == 'pool':  # water at ground level, whatever depth the anchor states: a 1.6 m box struck the lens
            height_m = DEFAULT_HEIGHT_M['pool']

        full_height_wall = not has_explicit_h and (
            _is_full_height_wall(obj, category)
            or outdoor and is_facade(obj))
        local_footprint = False
        custom_shape = (obj.get('custom_shape') if isinstance(obj.get('custom_shape'), dict)  # rows are drawn
                        and obj['custom_shape'].get('operations') and not rows else None)  # from tiers, not the model
        placement = obj.get('placement')
        on_floor = (
            placement == 'floor'
            or (placement not in ('wall', 'ceiling') and category in FLOOR_STANDING and not (  # a wall shelf set hangs
                category == 'shelf' and has_explicit_h and height_m < 1.2
                and _fraction(obj.get('z')) * room_h - height_m / 2 > 0.8))
        )

        # Floor-standing furniture stands on the floor, or on the stairs, landing or stage under it that its stated
        # foot reaches (the attic ladder on the attic landing): anchor z often encodes a visual position, not the
        # physical centre, and floats tables/chairs.
        if full_height_wall:
            size_z = room_h
            center_z = room_h / 2
        elif on_floor:
            if category == 'door':
                base = _threshold_m(obj, floor_anchors, (width_m, depth_m), room_h, height_m)
            elif category in _GROUNDED or rows:
                base = 0.0
            elif walkable_floor_m(obj) is not None:  # a flight from a landing starts on it
                base = flight_base_m(obj, floor_anchors, (width_m, depth_m))
            else:
                foot = max(0.0, _fraction(obj.get('z')) * room_h - height_m / 2)
                at = _fraction(obj.get('x')) * width_m, _fraction(obj.get('y')) * depth_m
                base = max(underfoot_m(*at, floor_anchors, (width_m, depth_m), up_to=foot + STEP_REACH_M),
                           0.0 if outdoor else _rows_floor_m(floor_anchors, *at),
                           _resting_top_m(obj, floor_anchors, (width_m, depth_m), foot))
            size_z = min(height_m, room_h - base)
            center_z = base + size_z / 2
        elif category == 'artwork':
            # Wall art hangs at human height. Old anchor sets normalise z to a
            # 3 m room, so a 6 m room would otherwise put a painting at 3.6 m.
            size_z = min(height_m, room_h)
            center_z = min(max(_fraction(obj.get('z')) * room_h, 1.0), 2.4)
        else:
            center_z = _fraction(obj.get('z')) * room_h
            half = max(0.03, height_m / 2)
            low, high = max(0.0, center_z - half), min(room_h, center_z + half)
            if high - low < 0.06:
                center_z = min(max(center_z, 0.03), room_h - 0.03)
                size_z = 0.06
            else:
                center_z = (low + high) / 2
                size_z = high - low

        if ground:
            center_z -= level
        facing = flight_facing(obj, anchor_points)
        facing = -1 if facing is None else facing
        size_x = max(0.05, width_x * width_m)
        size_y = max(0.05, depth_y * depth_m)
        if (has_explicit_h and explicit_h < PROP_MAX_HEIGHT_M and max(size_x, size_y) < PROP_MAX_SPAN_M
                and category not in THIN):  # a jug or a tap: drawn as a table or box it would misplace the room
            continue
        center_x = _fraction(obj.get('x')) * width_m
        center_y = _fraction(obj.get('y')) * depth_m
        if category in _LONG_SEATS and not rows and abs(size_x - size_y) > 0.1:  # rows face as stated, however deep
            facing = long_seat_facing(category, facing, size_x > size_y, center_x / width_m, center_y / depth_m)

        # Legacy anchors describe wall features by their projected footprint in
        # the entrance view, so a feature can be declared wider across the room
        # than along its wall (the mansion fireplace: 3 m x 1 m). Rendering that
        # literally builds a partition jutting into the room. Snap full-height
        # wall features to their nearest wall and keep the long axis along it.
        if full_height_wall:
            xf = _fraction(obj.get('x'))
            yf = _fraction(obj.get('y'))
            nearest_wall = min(
                (xf, 'left'), (1.0 - xf, 'right'),
                (yf, 'entrance'), (1.0 - yf, 'far'),
                key=lambda item: item[0],
            )[1]
            span = max(size_x, size_y)
            thickness = 0.02 if outdoor else min(min(size_x, size_y), 0.5)  # a facade slab would bury its doors and windows
            if nearest_wall in ('left', 'right'):
                center_x = thickness / 2 if nearest_wall == 'left' else width_m - thickness / 2
                size_x, size_y = (span, thickness) if custom_shape else (thickness, span)
            else:
                center_y = thickness / 2 if nearest_wall == 'entrance' else depth_m - thickness / 2
                size_x, size_y = span, thickness
            if custom_shape:
                facing = {'far': 0.0, 'left': 90.0, 'entrance': 180.0, 'right': 270.0}[nearest_wall]
                local_footprint = True
        elif width_x < ZERO_FOOTPRINT and depth_y < ZERO_FOOTPRINT:
            # Zero-footprint anchors (31% of legacy objects) carry no size and
            # would render as 5 cm posts. Use a plausible footprint: wall items
            # on their nearest wall, free-standing ones along their facing.
            default_span, default_depth = DEFAULT_FOOTPRINT_M[category]
            span, thickness = kw_span or default_span, kw_depth or default_depth
            if category in WALL_MOUNTED:
                xf = _fraction(obj.get('x'))
                yf = _fraction(obj.get('y'))
                nearest_wall = min(
                    (xf, 'left'), (1.0 - xf, 'right'),
                    (yf, 'entrance'), (1.0 - yf, 'far'),
                    key=lambda item: item[0],
                )[1]
                if nearest_wall in ('left', 'right'):
                    center_x = thickness / 2 if nearest_wall == 'left' else width_m - thickness / 2
                    size_x, size_y = thickness, span
                else:
                    center_y = thickness / 2 if nearest_wall == 'entrance' else depth_m - thickness / 2
                    size_x, size_y = span, thickness
            else:
                # Local model size, turned to the facing below; kept inside
                # the room whatever the yaw.
                size_x, size_y = span, thickness
                local_footprint = True
                reach = min(max(span, thickness) / 2, width_m / 2, depth_m / 2)
                center_x = min(max(center_x, reach), width_m - reach)
                center_y = min(max(center_y, reach), depth_m - reach)
        elif (category in FACING_ALIGNED or rows or (custom_shape and category != 'door')) and isinstance(facing, (int, float)) and facing >= 0:
            # Directional models (stairs, benches, fences, animals) turn by facing_degrees_y; width_x/depth_y are
            # world extents, so a model turned sideways takes them swapped. Keep the footprint inside the room.
            local_footprint = True
            angle = math.radians(float(facing))
            cos_a, sin_a = abs(math.cos(angle)), abs(math.sin(angle))
            if sin_a > cos_a:
                size_x, size_y = size_y, size_x
            reach_x = min((size_x * cos_a + size_y * sin_a) / 2, width_m / 2)
            reach_y = min((size_x * sin_a + size_y * cos_a) / 2, depth_m / 2)
            center_x = min(max(center_x, reach_x), width_m - reach_x)
            center_y = min(max(center_y, reach_y), depth_m - reach_y)

        for center_x, center_y, size_x, size_y in _row_seats(obj, center_x, center_y, size_x, size_y):
            # width_x/depth_y are world-axis extents. Rotating a long row (server
            # racks, counters) would turn its footprint across the room, so only
            # near-square props follow the declared facing. Local +Y is the back
            # of the procedural models, so yaw = facing points the front along the
            # schema direction (0 = toward entrance, 90 = toward x=1).
            squareish = abs(size_x - size_y) <= 0.25 * max(size_x, size_y)
            yaw = (float(facing) if (squareish or local_footprint)
                   and isinstance(facing, (int, float)) and facing >= 0 else 0.0)
            door, along_x = {}, size_x >= size_y
            oid = obj.get('id') or obj.get('label', f'object-{len(objects)}')
            dedup_key = (oid, round(center_x, 3), round(center_y, 3), round(center_z, 3))
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            if category == 'door':  # wall-aligned; the model needs which way the room is
                gap, wall = min((center_x, 'left'), (width_m - center_x, 'right'),
                                (center_y, 'entrance'), (depth_m - center_y, 'far'))
                interior = gap > WALL_TOL_M  # in no wall: along its own run, opening toward the far wall or right
                if interior:
                    wall = 'entrance' if along_x else 'left'
                yaw, along_x = 0.0, wall in ('entrance', 'far')
                door = {'inward': {'left': [1, 0], 'right': [-1, 0], 'entrance': [0, 1], 'far': [0, -1]}[wall],
                        'opens': door_opens(obj), 'leaf_state': obj.get('leaf_state') or '',
                        **({'interior': True} if interior else {}),
                        **({'glazed': True} if glazed(obj, anchor_points, (width_m, depth_m)) else {})}
                objects += [{'id': f'{oid}-partition-{i}', 'category': PARTITION, 'doorway': oid,
                             'color': srgb_hex_to_linear(CATEGORY_HEX[PARTITION]), 'center_m': c, 'size_m': size,
                             'yaw_degrees': 0.0, 'hinge_sign': 0}
                            for i, (c, size) in enumerate(() if outdoor or cabin_at(center_x, center_y, anchor_points, (
                                width_m, depth_m)) else partition_pieces(
                                [center_x, center_y, center_z], [size_x, size_y, size_z], width_m, depth_m, room_h))]
                if custom_shape and door['opens'] in ('', 'none'):
                    size_x, size_y = (size_x, size_y) if along_x else (size_y, size_x)
                    yaw = {'far': 0.0, 'left': 90.0, 'entrance': 180.0, 'right': 270.0}[wall]
            objects.append({
                'id': oid,
                'category': category,
                'color': srgb_hex_to_linear(CATEGORY_HEX[category]),
                'center_m': [center_x, center_y, center_z],
                'size_m': [size_x, size_y, size_z],
                'yaw_degrees': yaw,
                **({'facing': float(facing)} if category == 'panel' and facing >= 0 else {}),
                'hinge_sign': _hinge_sign(obj.get('hinge_side'), along_x),
                **door,
                **({'custom_shape': custom_shape} if custom_shape and (category != 'door' or door.get('opens') in ('', 'none')) else {}),
                **({'swivel': True} if category == 'chair' and is_swivel(obj) else {}),
                **({'armless': True} if category == 'chair' and is_armless(obj) else {}),
                **({'backless': True} if is_backless(obj) else {}),
                **({'enclosed': True} if category == 'table' and is_enclosed_desk(obj) else {}),
                **({'tiers': [rows, rise]} if rows else {}),
                **({'sunken': True} if is_sunken(obj) else {}),
                **({'ring': [obj['inner_x'], obj['inner_y'], is_oval(obj), [float(a) for a in aisles if isinstance(
                    a, (int, float))] if isinstance(aisles := obj.get('aisles_deg'), list) else []]}
                   if is_ring(obj) else {}),
            })

    objects += _rakes(anchor_points, (width_m, depth_m))
    if outdoor:
        _open_in_walls(objects)
    views = []
    facades = {o.get('id') for o in anchor_points.get('objects', [])
               if outdoor and is_facade(o)}
    for name in view_names:
        suffix = next((s for s in sorted(_VIEW_CAMERA, key=len, reverse=True) if name.endswith(f'-{s}')), None)
        if suffix is None:
            raise ValueError(f'unknown view suffix in: {name}')
        cx, cy, fdx, fdy = view_camera(suffix, anchor_points)
        if rig := rooftop_rig(suffix, name, anchor_points):  # an elevated rooftop camera, aimed, nothing to cut
            pixel_w, pixel_h = _pixel_size(_view_aspect_ratio(suffix, (width_m, depth_m), config, room_h))
            views.append({'name': name, 'suffix': suffix, 'position_m': list(rig[0]), 'target_m': list(rig[1]),
                          'forward': [fdx, fdy], 'hfov_degrees': _view_rig(suffix)[0],
                          'width_px': pixel_w, 'height_px': pixel_h})
            continue
        # Wall views cut the room WALL_INSET_M inside the camera wall, Center and By-* stations at their spot
        # (view_inset_m); the camera stands `back` metres behind that cut, outside the room when a natural lens
        # needs the distance.
        inset = view_inset_m(suffix, cx, cy)  # outdoors: an edge camera in its facade, a raised station's on the deck
        if suffix in CUT_STATIONS:  # the cut lies this far into the room from the wall behind it
            inset = (fdx > 0) * cx * width_m + (fdx < 0) * (1 - cx) * width_m + (fdy > 0) * cy * depth_m + (fdy < 0) * (1 - cy) * depth_m
        hfov, back = _view_rig(suffix, (width_m, depth_m), room_h)
        *position, eye = view_lens_m(suffix, anchor_points, room_h, outdoor)
        if suffix == 'View-From-Entrance' and rake_rail_m(anchor_points) is not None:
            back = _RAIL_CUT_M  # the lens stands at the rail inside the room: the cut just ahead of it
        pixel_w, pixel_h = _pixel_size(
            _view_aspect_ratio(suffix, (width_m, depth_m), config, room_h)
        )
        sill = entrance_floor_m(anchor_points) if suffix == 'View-From-Entrance' else 0.0
        reach = abs(fdx) * width_m + abs(fdy) * depth_m
        views.append({
            'name': name,
            'suffix': suffix,
            'position_m': [*position, eye],
            **({'target_m': aim} if (aim := across_rake(anchor_points, position, (fdx, fdy), eye)) else
               {'target_m': _look_down(position, (fdx, fdy), eye, depth_m - position[1], hfov, pixel_w / pixel_h)}
               if sill else {}),
            **((_cut(objects, position, (fdx, fdy), cut := _edge_cut(objects, facades, position, (fdx, fdy), reach), inset=cut)
                if suffix in _OUTDOOR_VIEW_SUFFIXES else _cut(objects, position, (fdx, fdy), back, inset=inset,
                                                               station=suffix in CUT_STATIONS))
               if inset is not None else {}),
            'forward': [fdx, fdy],
            'hfov_degrees': hfov,
            'width_px': pixel_w,
            'height_px': pixel_h,
        })

    return {
        'room_m': [width_m, depth_m, room_h],
        'objects': objects,
        'views': views,
        'meta': {'room_height_source': height_source},
        **({'station_level_m': level, 'station_mass': station_mass(anchor_points)} if level else {}),
    }


def _rakes(anchors: dict, room_m) -> list[dict]:
    """The stepped floor under each raked block (raked_floor.rake_floor_m): its rows across the room's width and the
    landing behind its top row to the wall, one per rake however many blocks share it."""
    w, d = room_m
    out, seen = [], set()
    for o in anchors.get('objects', []):
        rows, rise = tiers(o)
        deg = o.get('facing_degrees_y')
        if not rise or not isinstance(deg, (int, float)) or deg < 0:
            continue
        deg = round(deg / 90) % 4 * 90.0
        fx, fy = round(math.sin(math.radians(deg))), round(-math.cos(math.radians(deg)))
        bx, by = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        depth = abs(fx) * float(o.get('width_x') or 0) * w + abs(fy) * float(o.get('depth_y') or 0) * d
        behind = (fx > 0) * bx + (fx < 0) * (w - bx) + (fy > 0) * by + (fy < 0) * (d - by)  # to the wall at its back
        length = depth / 2 + behind
        front = (bx + fx * depth / 2, by + fy * depth / 2)
        if (key := (deg, round(front[0] * abs(fx) + front[1] * abs(fy), 1))) in seen or not depth:
            continue
        seen.add(key)
        across = d if fx else w
        cx, cy = (front[0] - fx * length / 2, d / 2) if fx else (w / 2, front[1] - fy * length / 2)
        top = (rows - 1) * rise
        out.append({'id': f"{o.get('id')}-rake", 'category': 'rake', 'color': srgb_hex_to_linear(CATEGORY_HEX['platform']),
                    'center_m': [cx, cy, top / 2], 'size_m': [across, length, top], 'yaw_degrees': deg, 'hinge_sign': 0,
                    'tiers': [rows, rise], 'tread_m': depth / rows})
    return out


def view_lens_m(suffix: str, anchor_points: dict, room_h: float, outdoor: bool = False) -> tuple[float, float, float]:
    """Where a location view's sketch camera stands, in metres: a wall view or a Center/By-* station `back` behind
    its cut (outside the room when set back past a wall), the others at their canonical spot; at mid-wall height indoors, eye level outdoors,
    a raised entrance's sill above that."""
    width_m, depth_m = map(float, anchor_points['room_m'][:2])
    cx, cy, fdx, fdy = view_camera(suffix, anchor_points)
    _, back = _view_rig(suffix, (width_m, depth_m), room_h)
    inset = view_inset_m(suffix, cx, cy)
    step = inset - back if inset is not None else 0.0
    x, y = cx * width_m + fdx * step, cy * depth_m + fdy * step
    if back == 0:
        x, y = min(width_m - 0.05, max(0.05, x)), min(depth_m - 0.05, max(0.05, y))
    if suffix == 'View-From-Entrance' and (rail := rake_rail_m(anchor_points)) is not None:
        y = max(y, rail)  # at the top of a rake, at the landing's rail
    eye = ((CAMERA_HEIGHT_M if outdoor or suffix in _OUTDOOR_VIEW_SUFFIXES else room_eye_m(room_h))
           + (entrance_floor_m(anchor_points) if suffix == 'View-From-Entrance' else raked_floor_m(anchor_points, x, y)))
    return x, y, eye


_RAIL_CUT_M = 0.3
_AIM_HEAD_M = 1.5  # over the floor at a rake's far end: the lecturer's head on the stage, the last row's heads


def across_rake(anchors: dict, position, forward, eye: float) -> list[float] | None:
    """Target of a view across a raked hall: head height over the floor at the far end of its look (down from the
    entrance landing at the stage and board, up from the stage at the last row); None in a hall with no rake or
    when that is level with the lens."""
    if not any(tiers(o)[1] for o in anchors.get('objects', [])):
        return None
    w, d = map(float, anchors['room_m'][:2])
    run = min(((w if forward[0] > 0 else 0.0) - position[0]) / forward[0] if forward[0] else math.inf,
              ((d if forward[1] > 0 else 0.0) - position[1]) / forward[1] if forward[1] else math.inf) - 0.5
    far = position[0] + forward[0] * run, position[1] + forward[1] * run
    head = underfoot_m(*far, anchors, (w, d)) + _AIM_HEAD_M
    return [*far, head] if abs(head - eye) > LEVEL_M else None


def _look_down(position, forward, eye: float, run: float, hfov: float, aspect: float) -> list[float]:
    """Target of a camera standing in an entrance above the floor: pitched down until the foot of the far wall sits
    in the lower part of the frame (the place below is what the view is of); level when it already does."""
    half_vfov = math.atan(math.tan(math.radians(hfov) / 2) / aspect)
    pitch = max(0.0, math.atan2(eye, max(run, 0.1)) - 0.7 * half_vfov)
    return [position[0] + forward[0], position[1] + forward[1], eye - math.tan(pitch)]


def _shown_by(obj: dict, lens_z: float) -> list[list[float]]:
    """The points that put an object in a frame: a metre grid over what rises past the lens, at the height nearest it
    (a canyon wall fills a frame its middle is out of); the middle of what is lower, as bare ground is no landmark."""
    (cx, cy, cz), (sx, sy, sz) = obj['center_m'], obj['size_m']
    if cz + sz / 2 < lens_z:
        return [[cx, cy, cz]]
    yaw, z = math.radians(obj.get('yaw_degrees') or 0), max(cz - sz / 2, lens_z)
    us, vs = ([s * (i / n - 0.5) for i in range(n + 1)] for s in (sx, sy) for n in [math.ceil(s) or 1])
    return [[cx + u * math.cos(yaw) - v * math.sin(yaw), cy + u * math.sin(yaw) + v * math.cos(yaw), z] for u in us for v in vs]


def _view_meta(spec: dict) -> dict:
    """Per view, per object: image x (as the render camera projects it, mirrored behind the lens), in_front, visible."""
    meta = {}
    for view in spec['views']:
        pos = view['position_m']
        target = view.get('target_m') or [pos[0] + view['forward'][0], pos[1] + view['forward'][1], pos[2]]
        tan_h = math.tan(math.radians(view['hfov_degrees']) / 2)
        cam = Camera(tuple(pos), tuple(target), view['hfov_degrees'],
                     math.degrees(2 * math.atan(tan_h * view['height_px'] / view['width_px'])))
        f, r, u = basis(cam)
        culled = set(view.get('culled_ids', ())) | lens_blockers(spec['objects'], view)
        meta[view['name']] = {}

        def image(point) -> tuple[float, float, float]:
            d = [c - p for c, p in zip(point, pos)]
            z = sum(a * b for a, b in zip(d, f))
            depth = z if abs(z) > 1e-9 else 1e-9
            return (0.5 + sum(a * b for a, b in zip(d, r)) / depth / (2 * tan_h),
                    0.5 + sum(a * b for a, b in zip(d, u)) / depth / (2 * math.tan(math.radians(cam.vfov) / 2)), z)

        for obj in spec['objects']:
            x, _, z = image(obj['center_m'])
            shown = obj['id'] not in culled
            meta[view['name']][obj['id']] = {'img_x': x, 'in_front': bool(z > 0 and shown), 'visible': shown and any(
                pz > 0 and 0 <= px <= 1 and 0 <= py <= 1 for px, py, pz in map(image, _shown_by(obj, pos[2])))}
    return meta


def _render_views(spec_path: Path, meta_path: Path) -> None:
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    get_engine().render(list(zip(room_scenes(spec), map(Path, spec['outputs']))))
    meta_path.write_text(json.dumps(_view_meta(spec), ensure_ascii=False), encoding='utf-8')


def render_sketches(project, config: dict,
                    meta_dir: Path | None = None,
                    room_filter: set[str] | None = None) -> dict[str, Path]:
    """Render sketches for every derived room view that has entrance anchors.

    room_filter limits the run to the given room base names (case-insensitive).

    PNGs are staged in a temporary directory and committed only after all
    renders succeed. View JSONs are marked stale only when sketch bytes change.
    meta_dir, when given, receives projection metadata for verification.
    """

    load_character_refs(project)
    wanted = {name.lower() for name in room_filter} if room_filter else None
    entrance_suffix = 'View-From-Entrance'
    derived_suffixes = [s for s, _ in _ROOM_VIEWS if s != entrance_suffix]
    groups = []
    for name, info in project.character_info.items():
        kind = info.get('type')
        primary = entrance_suffix if kind == 'Room' else 'View-Primary' if kind == 'Outdoor' else None
        if not primary or not name.endswith(f'-{primary}') or not info.get('anchor_points'):
            continue
        base = name[: -(len(primary) + 1)]
        if wanted and base.lower() not in wanted and name.lower() not in wanted:
            continue
        if kind == 'Room':  # a floor plan predates VFE, so VFE renders from its sketch too
            view_names = [f'{base}-{s}' for s in ([entrance_suffix] if info.get('floor_plan') else []) + derived_suffixes]
        elif rooftop(base):  # View-Primary too: its aerial renders from the anchors' sketch
            view_names = [f'{base}-{s}' for s, _ in outdoor_views(base)
                          if s == 'View-Primary' or f'{base}-{s}' in project.character_info]
        else:  # outdoor: Opposite plus cross-axis views (and View-Primary when pre-planned from text, plus existing zoom views)
            prim = ['View-Primary'] if info.get('floor_plan') else []
            zoom = [z for z in sorted(ZOOM_VIEWS) if f'{base}-{z}' in project.character_info]
            view_names = [f'{base}-{s}' for s in prim + sorted(_STREET_VIEW_SUFFIXES - {'View-Primary'})
                          if s in ('View-Primary', 'View-Opposite') or f'{base}-{s}' in project.character_info] + [
                          f'{base}-{z}' for z in zoom]
        groups.append((info, base, view_names, kind == 'Outdoor'))

    if not groups:
        logger.info('  No anchored rooms or outdoor locations found; nothing to sketch.')
        return {}

    staged: list[list] = []
    changed: list[str] = []
    with tempfile.TemporaryDirectory(prefix='room-sketches-') as tmp:
        tmp_dir = Path(tmp)
        for entrance_info, base, view_names, outdoor in groups:
            anchors = entrance_info['anchor_points']
            try:
                spec = build_sketch_spec(
                    anchors, view_names, config, entrance_info.get('visual_desc', ''),
                    room_vocabulary=entrance_info.get('room_vocabulary'),
                )
            except ValueError as exc:
                logger.warning(f'  Sketch skipped for {base}: {exc}')
                continue
            spec['outdoor'] = outdoor

            spec_path = tmp_dir / f'{safe_name(base)}.spec.json'
            meta_path = tmp_dir / f'{safe_name(base)}.meta.json'
            outputs = [str(tmp_dir / f'{safe_name(name)}.sketch.png') for name in view_names]
            spec['outputs'] = outputs
            spec_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding='utf-8')
            try:
                _render_views(spec_path, meta_path)
            except RuntimeError as exc:
                logger.error(f'  Sketch failed for {base}: {exc}')
                raise
            if meta_dir is not None:
                meta_dir.mkdir(parents=True, exist_ok=True)
                (meta_dir / f'{safe_name(base)}.meta.json').write_bytes(meta_path.read_bytes())
            meta = json.loads(meta_path.read_text(encoding='utf-8')) if outdoor else {}
            blank = {name for name, objs in meta.items() if not any(o['visible'] for o in objs.values())}
            for name in sorted(blank):  # a bare horizon passed as geometry truth contradicts the description
                logger.warning(f'  ⚠️  {name}: no anchored landmark in frame — no sketch; it renders from '
                               'View-Primary and its description (add anchors on that side to get one)')
            staged.append([view_names, outputs, blank])

        commit_plan = []
        for view_names, outputs, blank in staged:
            for name, out_path in zip(view_names, outputs):
                target = sketch_path(project.ref_dir, name)
                if name in blank:
                    target.with_suffix('.scene.json').unlink(missing_ok=True)
                    if target.exists():
                        target.unlink()
                        changed.append(name)
                    continue
                current = Path(out_path).read_bytes()
                if not current:
                    raise RuntimeError(f'empty sketch for {name}')
                commit_plan.append((name, target, out_path,
                                    target.read_bytes() if target.exists() else None, current))

        rendered: dict[str, Path] = {}
        try:
            for name, target, out_path, previous, current in commit_plan:
                staged_target = target.with_name(target.name + '.tmp')
                staged_target.write_bytes(current)
                staged_target.replace(target)
                commit_sidecar(Path(out_path), target)
                rendered[name] = target
                if previous != current:
                    changed.append(name)
        except OSError as exc:
            for name, target, out_path, previous, current in commit_plan:
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    staged_target = target.with_name(target.name + '.tmp')
                    staged_target.write_bytes(previous)
                    staged_target.replace(target)
            raise RuntimeError(f'failed to commit sketches: {exc}') from exc

    for name in changed:
        # VTE renders from its sketch only when a floor_plan predates VFE/VTE.
        if name.endswith('-View-To-Entrance'):
            vfe_name = f"{name[:-len('-View-To-Entrance')]}-View-From-Entrance"
            if not (project.character_info.get(vfe_name) or {}).get('floor_plan'):
                continue
        json_path = project.ref_dir / f'{safe_name(name)}.json'
        if not json_path.exists():
            continue
        data = json.loads(json_path.read_text(encoding='utf-8'))
        if data.get('needs_regenerate'):
            continue
        data['needs_regenerate'] = True
        atomic_write(json_path, json.dumps(data, indent=2, ensure_ascii=False))
        project.character_info[name] = data
    logger.info(f'  Rendered {len(rendered)} sketch(es); marked {len(changed)} view(s) stale')
    return rendered
