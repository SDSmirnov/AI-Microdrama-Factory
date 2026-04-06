"""Anchor prompting: anchor ids, entrance points, spatial visibility block."""
import json
import logging
import math

from lib.core.project import Project
from lib.core.utils import safe_name
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES, _X_AXIS_VIEWS
from lib.studio.geometry.views.view_geometry import (
    _VIEW_CAMERA, _VIEW_FACING_WALL, _VIEW_POSITION_LABEL, view_camera,
    CUT_STRADDLE_M, _is_wall_camera, _project_image_x, _view_hfov, _view_rig, view_inset_m,
)
from lib.studio.geometry.rooms.room_geometry import CAMERA_HEIGHT_M, room_eye_m
from lib.studio.geometry.rooms.flights import entrance_floor_m
from lib.studio.geometry.rooms.room_height import resolve_room_height_m

logger = logging.getLogger(__name__)


def _anchor_id(obj: dict) -> str:
    """The name panels use for an anchor: its kebab-case `id`. `label` is free display text
    ("Heavy watertight hatch (open)") and only stands in for anchors saved without an id."""
    return obj.get('id') or obj.get('label', '')


def _anchor_title(obj: dict) -> str:
    name, label = _anchor_id(obj), obj.get('label', '')
    return f'{name} ({label})' if label and label != name else name


def _extract_camera_anchor_labels(camera_position: str, anchor_points: dict) -> set[str]:
    """Parse a camera_position string (e.g. 'near master-bed') and return the anchor ids it names."""
    if not camera_position or not anchor_points:
        return set()
    cp = camera_position.lower()
    cp_hyphenated = cp.replace(' ', '-')
    ids = {_anchor_id(obj) for obj in anchor_points.get('objects', [])}
    return {i for i in ids if i and (i in cp_hyphenated or i.replace('-', ' ') in cp)}


def _anchor_visibility_block(anchor_points: dict, view_suffix: str, camera_anchor_labels: frozenset = frozenset(),
                             camera_xy: tuple[float, float] | None = None,
                             camera_inset_m: float = 0.0,
                             room_height_m: float | None = None) -> str:
    """Produce camera setup header + per-object projected position data for a render prompt.

    Camera header describes position, facing wall, H-FOV, and perspective rules.
    For each visible anchor object outputs view-space coordinates:
      img_x   — normalised [0=image-left … 1=image-right] lateral position in this view
      depth   — normalised distance from camera along the viewing axis; also in metres when room_m present
      z       — object height (0=floor, 1=ceiling; unchanged across views)
      span    — projected footprint width in image-x (from width_x or depth_y depending on axis)

    Objects at or behind the camera plane (depth ≤ 0.02) are listed as NOT VISIBLE.
    Returns empty string when anchor_points is absent or has no objects.

    Wall views measure depth from the cut plane camera_inset_m into the room, Center and By-* stations from the
    cut at their spot (view_inset_m);
    the lens and the camera's distance behind that cut come from _view_rig,
    as in the sketch (room_height_m defaults to the anchors' own height).

    camera_xy — a panel's own camera position in room coords. The view's canonical camera
    sits on a wall; a panel camera usually does not, so depth and the behind-camera split
    are measured from camera_xy. Its lens is unknown here, so lateral position is given as
    an offset from the camera axis instead of an image-x fraction.
    """
    objects = anchor_points.get('objects', []) if anchor_points else []
    if not objects or view_suffix not in _VIEW_CAMERA:
        return ''

    raw_cx, raw_cy, fdx, fdy = view_camera(view_suffix, anchor_points)
    cx, cy = raw_cx, raw_cy
    if camera_xy:
        cx, cy = camera_xy
    room_m: list = anchor_points.get('room_m') or []
    # Match the sketch camera: wall-mounted views cut 0.5 m into the room, Center and By-* stations at their spot
    # (view_inset_m). This hides what lies before the cut (behind the lens; the sketch culls it), instead of telling
    # the model it is visible.
    inset = view_inset_m(view_suffix, cx, cy) if camera_inset_m and not camera_xy and len(room_m) >= 2 else None
    if inset is not None and _is_wall_camera(cx, cy):
        inset = camera_inset_m
    inset_applied = inset is not None
    if inset_applied:
        room_w0, room_d0 = float(room_m[0]), float(room_m[1])
        if room_w0 > 0:
            cx += fdx * inset / room_w0
        if room_d0 > 0:
            cy += fdy * inset / room_d0
    # Depth axis physical dimension: Y-axis views → room depth (room_m[1]); X-axis views → room width (room_m[0]);
    # a wide view's three-quarter heading → the place's extent along it
    depth_dim_m: float | None = (
        abs(fdx) * float(room_m[0]) + abs(fdy) * float(room_m[1]) if len(room_m) >= 2 else
        float(room_m[0]) if fdx != 0 and len(room_m) >= 1 else None
    )
    # Lateral axis: Y-axis views project room-X to image-X; X-axis views project room-Y to image-X.
    lateral_is_y = view_suffix in _X_AXIS_VIEWS
    lateral_dim_m: float | None = (
        float(room_m[1]) if lateral_is_y and len(room_m) >= 2 else
        float(room_m[0]) if not lateral_is_y and len(room_m) >= 1 else None
    )

    def _offset_label(lat: float) -> str:
        """Signed offset from the camera axis (positive = image-right), in metres when known."""
        if abs(lat) < 0.03:  # under ~15 cm in a 5 m room: closer than anchor estimates are accurate
            return 'on camera axis'
        size = f'{abs(lat) * lateral_dim_m:.1f}m' if lateral_dim_m else f'{abs(lat):.2f} of room span'
        return f"{size} {'right' if lat > 0 else 'left'} of camera axis"

    def _x_label(v: float) -> str:
        if v < 0.25:
            return 'image-left'
        if v > 0.75:
            return 'image-right'
        if v < 0.42:
            return 'left-of-center'
        if v > 0.58:
            return 'right-of-center'
        return 'image-center'

    def _depth_label(d: float) -> str:
        if d < 0.15:
            return 'near-camera'
        if d < 0.40:
            return 'mid-ground'
        if d < 0.70:
            return 'background'
        return 'far-background'

    def _height_label(obj: dict, oz: float, rh: float) -> str:
        h = obj.get('height_m')
        if isinstance(h, (int, float)) and h > 0 and rh > 0:
            low_m = max(0.0, oz * rh - float(h) / 2.0)
            top_m = min(rh, low_m + float(h))
            band = ('floor-to-near-ceiling' if low_m < 0.25 and top_m >= 0.72 * rh else
                    'tall floor-standing' if low_m < 0.25 and top_m >= 1.35 else
                    'waist/desk-height' if low_m < 0.25 and top_m >= 0.65 else
                    'low floor-level' if top_m < 0.65 else
                    'upper-wall/ceiling-mounted' if low_m >= 1.2 else 'mid-wall-mounted')
            return f"{low_m:.1f}–{top_m:.1f}m ({band})"
        if oz < 0.15:
            return 'floor-level'
        if oz < 0.45:
            return 'lower-half'
        if oz < 0.75:
            return 'mid-height'
        return 'ceiling-level'

    # ── Camera header ──────────────────────────────────────────────────────────
    pos_label = _VIEW_POSITION_LABEL.get(view_suffix, '')
    facing = _VIEW_FACING_WALL.get(view_suffix, '')
    if room_height_m is None:
        room_height_m, _ = resolve_room_height_m(anchor_points, '')
    hfov, back = (_view_rig(view_suffix, room_m, room_height_m) if inset_applied
                  else (_view_hfov(view_suffix, room_m), 0.0))
    # Physical camera position in metres when room_m available
    room_w = float(room_m[0]) if len(room_m) >= 1 else None
    room_d = float(room_m[1]) if len(room_m) >= 2 else None
    pos_m = ''
    if room_w and room_d:
        left_edge, near_edge = ('left edge', 'near end') if view_suffix in _OUTDOOR_VIEW_SUFFIXES else ('left wall', 'entrance')
        pos_m = f'  ({cx * room_w:.1f}m from {left_edge}, {cy * room_d:.1f}m from {near_edge})'
    # Apparent size ∝ 1 / distance from the lens, which stands `back` behind depth 0.
    back_frac = back / depth_dim_m if depth_dim_m else 0.0
    size_ratio = (1.0 + back_frac) / (0.25 + back_frac)
    eye_z = min(0.95, (CAMERA_HEIGHT_M if view_suffix in _OUTDOOR_VIEW_SUFFIXES else room_eye_m(room_height_m))
                / max(1.5, float(room_height_m or 3.0)))
    perspective_note = (
        f"  Perspective: objects at depth 0.25 appear ~{size_ratio:.1f}× larger than at depth 1.0; "
        "closer objects sit lower in frame, farther objects converge toward the horizon "
        f"(eye-level ≈ z={eye_z:.2f}). Strict 1-point rectilinear perspective: opposite wall horizontal lines run parallel to top/bottom frame edges."
    )
    cam_lines = [
        'CAMERA SETUP:',
        f"  Position: room_x={cx:.2f}, room_y={cy:.2f}{pos_m}  — {'this shot camera' if camera_xy else pos_label}",
        f'  Facing:   {facing}',
        *([f'  Height:   the entrance opens {sill:.1f} m above the floor; the camera stands in it at eye level, '
           f'{sill + CAMERA_HEIGHT_M:.1f} m up, looking DOWN into the place below: the floor lies far beneath the lens, and stairs '
           'or raked rows that reach the entrance run DOWN from it, never up']
          if (sill := entrance_floor_m(anchor_points) if view_suffix == 'View-From-Entrance' and not camera_xy else 0.0)
          else []),
        *([] if camera_xy else [f'  H-FOV:    ~{hfov:.0f}°']),
        *([f'  Near clip: objects within {inset:.1f} m of the camera wall are behind the lens and excluded'] if inset
          else ['  Near clip: the room is cut at this position; everything behind the cut is removed and excluded']
          if inset_applied else []),
        *([f'  Optics:   set back {back - (inset or 0.0):.1f} m for natural rectilinear perspective, zero wide-angle or corner distortion']
          if back > (inset or 0.0) else
          [f'  Camera:   {back:.1f} m behind the cut, inside the room'] if back > 0 else []),
        perspective_note,
    ]

    # ── Per-object projection ──────────────────────────────────────────────────
    visible: list[str] = []
    hidden: list[str] = []
    partial: list[str] = []  # straddling a Center or By-* cut: sliced in the sketch (room_sketch._cut)
    station = inset == 0.0 and bool(depth_dim_m)
    outside_frustum: list[str] = []
    use_frustum = bool(not camera_xy and room_w and room_d and hfov > 0)
    tan_half_hfov = math.tan(math.radians(hfov) / 2.0) if use_frustum else 0.0
    lens_x_m = (raw_cx * room_w + fdx * (inset - back)) if (use_frustum and inset_applied) else (cx * (room_w or 1.0))
    lens_y_m = (raw_cy * room_d + fdy * (inset - back)) if (use_frustum and inset_applied) else (cy * (room_d or 1.0))

    for obj in objects:
        ox = float(obj.get('x', 0.5))
        oy = float(obj.get('y', 0.5))
        oz = float(obj.get('z', 0.3))
        wx = float(obj.get('width_x', 0.0))
        dy = float(obj.get('depth_y', 0.0))

        depth = (((ox - cx) * fdx * room_w + (oy - cy) * fdy * room_d) / depth_dim_m if room_w and room_d and depth_dim_m
                 else (ox - cx) * fdx + (oy - cy) * fdy)  # in metres: a three-quarter heading is a unit vector in them

        is_cam_anchor = _anchor_id(obj) in camera_anchor_labels
        # a known camera measures what is ahead of it: a named anchor there is what it looks at
        cam_remark = '  ← CAMERA POSITION: camera lens is placed here' if is_cam_anchor and not camera_xy else ''

        # depth ≤ 0.02: at or behind the camera plane
        if depth <= 0.02 and camera_xy and is_cam_anchor:
            # The lens sits at this object: it has a footprint, so an edge may still be in frame.
            visible.append(
                f"  - {_anchor_title(obj)}  ← CAMERA POSITION: lens is at this object — "
                "foreground edge at most, never in mid or far background"
            )
            continue
        if station and depth < 0:  # the sketch's own rule (room_sketch._cut): before the cut, strictly
            reach_m = (depth + (wx if lateral_is_y else dy) / 2) * depth_dim_m  # its far face past the cut
            (partial if round(reach_m, 2) > CUT_STRADDLE_M else hidden).append(
                f"  - {_anchor_title(obj)}")
            continue
        if depth <= 0.02 and not station:
            suffix = ' ← CAMERA POSITION: at/behind camera — MUST NOT appear in this view' if is_cam_anchor else ''
            hidden.append(f"  - {_anchor_title(obj)}{suffix}")
            continue

        crop_note = ''
        if use_frustum:
            ox_m, oy_m = ox * room_w, oy * room_d
            z_lens = (ox_m - lens_x_m) * fdx + (oy_m - lens_y_m) * fdy
            lat_m = (ox_m - lens_x_m) * fdy - (oy_m - lens_y_m) * fdx
            half_lat_m = ((dy * room_d) if lateral_is_y else (wx * room_w)) / 2.0
            half_dep_m = ((wx * room_w) if lateral_is_y else (dy * room_d)) / 2.0
            u_corners = [
                0.5 + lc / (2.0 * zc * tan_half_hfov)
                for lc in (lat_m - half_lat_m, lat_m + half_lat_m)
                for zc in (max(0.2, z_lens - half_dep_m), max(0.2, z_lens + half_dep_m))
            ]
            raw_lo, raw_hi = min(u_corners), max(u_corners)
            if raw_hi <= 0.01 or raw_lo >= 0.99:
                outside_frustum.append(f"  - {_anchor_title(obj)}")
                continue
            img_x = 0.5 + lat_m / (2.0 * max(0.2, z_lens) * tan_half_hfov)
            span_lo, span_hi = max(0.0, raw_lo), min(1.0, raw_hi)
            footprint = span_hi - span_lo
            if raw_lo < -0.02 or raw_hi > 1.02:
                edge = 'image-left' if raw_lo < -0.02 and raw_hi <= 1.02 else ('image-right' if raw_hi > 1.02 and raw_lo >= -0.02 else 'both')
                crop_note = f"  [PARTIALLY CROPPED at {edge} border — show only edge slice, do NOT widen or angle camera]"
            img_x = min(1.0, max(0.0, img_x))
        else:
            img_x = _project_image_x(ox, oy, view_suffix)
            footprint = dy if lateral_is_y else wx
            half = footprint / 2.0
            span_lo = max(0.0, img_x - half)
            span_hi = min(1.0, img_x + half)

        dist_str = f', ~{depth * depth_dim_m:.1f}m' if depth_dim_m else ''
        # A shot camera with known metres uses the DEPTH bands of pass2_visual.md (FG ≤1.5 m,
        # MG 1.5–4 m, BG >4 m), so this block and visual_start cannot disagree; the
        # room-fraction labels would call 1.1 m "background" in a 2.5 m room.
        depth_m = depth * depth_dim_m if camera_xy and depth_dim_m else None
        depth_label = (
            _depth_label(depth) if depth_m is None else
            'FG' if depth_m <= 1.5 else 'MG' if depth_m <= 4 else 'BG'
        )
        # Image-right is the forward vector rotated clockwise: (fdy, -fdx).
        lateral_str = (
            _offset_label((ox - cx) * fdy - (oy - cy) * fdx) if camera_xy else
            f"img_x≈{img_x:.2f} ({_x_label(img_x)})"
        )
        line = (
            f"  - {_anchor_title(obj)}{cam_remark}\n"
            f"    {lateral_str}"
            f"  depth≈{depth:.2f} ({depth_label}{dist_str})"
            f"  height: {_height_label(obj, oz, float(room_height_m or 3.0))}"
        )
        if footprint > 0.02 and not camera_xy:
            line += f"  span img_x {span_lo:.2f}–{span_hi:.2f}"
        if crop_note:
            line += crop_note
        if cam_remark:
            line += '  — do NOT render this object in mid or far background'
        visible.append(line)

    if not visible and not hidden and not partial and not outside_frustum:
        return ''

    lines: list[str] = cam_lines + ['']
    if visible:
        lines.append(
            'OBJECTS AHEAD OF THIS CAMERA (offset from camera axis, depth along it):' if camera_xy else
            'OBJECTS VISIBLE FROM THIS CAMERA ANGLE (view-space coordinates):'
        )
        lines.extend(visible)
    if outside_frustum:
        lines.append('OBJECTS OUTSIDE THIS CAMERA FRUSTUM — DO NOT INCLUDE OR ROTATE CAMERA TO SHOW THEM:')
        lines.extend(outside_frustum)
    if hidden:
        lines.append('OBJECTS BEHIND THE CAMERA — MUST NOT APPEAR IN THIS IMAGE:')
        lines.extend(hidden)
    if partial:
        lines.append('OBJECTS PARTIALLY VISIBLE — CUT BY THE ROOM SECTION AT THE CAMERA; SHOW ONLY THE PART THE 3D '
                     'SKETCH SHOWS, AT ITS PLACE AND SIZE:')
        lines.extend(partial)
    return '\n'.join(lines) + '\n'


def _load_entrance_anchor_points(name: str, view_suffix: str | None, project: Project) -> dict:
    """Load anchor_points from the canonical sibling JSON (View-From-Entrance for rooms,
    View-Primary for outdoor locations), if available.

    Falls back to any anchor_points already embedded in the char dict.
    Returns empty dict when unavailable.
    """
    canonical = 'View-Primary' if view_suffix in _OUTDOOR_VIEW_SUFFIXES else 'View-From-Entrance'
    if view_suffix and view_suffix != canonical:
        base = name[: -(len(view_suffix) + 1)]
        entrance_json = project.ref_dir / f"{safe_name(f'{base}-{canonical}')}.json"
        if entrance_json.exists():
            try:
                data = json.loads(entrance_json.read_text(encoding='utf-8'))
                ap = data.get('anchor_points')
                if ap:
                    return ap
            except Exception as e:
                logger.warning(f"⚠️  Unreadable {entrance_json.name}: {e}")
    return {}

