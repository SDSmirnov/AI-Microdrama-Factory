"""What the blocking says a panel shows: its background and visible anchors."""
from typing import Dict

from lib.core.utils import bracketed_refs, canonical_ref_name, view_suffix
from lib.studio.artist.panels import _panel_camera_xy, panel_anchor_block_enabled
from lib.studio.geometry.rooms.room_geometry import WALL_NAMES
from lib.studio.geometry.views.anchor_prompt import _anchor_id, _anchor_visibility_block, _extract_camera_anchor_labels


def _compute_background_ground_truth(panel_meta: Dict, ref_catalog: Dict[str, Dict]) -> str:
    """Return a SPATIAL GROUND TRUTH block for injection into the critic prompt.

    Uses camera_x/y from panel_meta and subject anchor coords from anchor_points
    to compute the expected background wall via camera→subject→wall ray projection.
    Returns empty string when data is insufficient.
    """
    cx = panel_meta.get('camera_x')
    cy = panel_meta.get('camera_y')
    if cx is None or cy is None:
        return ''

    anchor_points = None
    for ref_name in panel_meta.get('location_references', []):
        entry = ref_catalog.get(canonical_ref_name(ref_name)) or ref_catalog.get(ref_name)
        if entry:
            ap = entry.get('json', {}).get('anchor_points')
            if ap:
                anchor_points = ap
                break

    if not anchor_points:
        return ''

    objects_by_id = {o['id']: o for o in anchor_points.get('objects', [])}

    # Find the primary in-frame subject and resolve their anchor
    lines = []
    for actor in panel_meta.get('state', {}).get('actors', []):
        if not actor.get('in_frame'):
            continue
        # Parse actor's position string for [bracket-ids] first (actor-specific),
        # then fall back to state-level anchor_refs (shared, less precise)
        anchor_ids = bracketed_refs(actor.get('position') or '')
        if not anchor_ids:
            anchor_ids = list(panel_meta.get('state', {}).get('anchor_refs', []))

        # Prefer anchors with facing_degrees_y >= 0 (chairs/seats — more precise for background)
        # over omnidirectional objects (tables, -1 or missing). Try facing anchors first.
        sub_obj = None
        candidates_plain = []
        for aid in anchor_ids:
            obj = objects_by_id.get(aid)
            if obj and obj.get('x') is not None and obj.get('y') is not None:
                if obj.get('facing_degrees_y', -1) >= 0:
                    sub_obj = obj
                    break
                candidates_plain.append(obj)
        if sub_obj is None and candidates_plain:
            sub_obj = candidates_plain[0]

        if sub_obj is None:
            continue

        sx, sy = sub_obj['x'], sub_obj['y']
        dx, dy = sx - cx, sy - cy
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            continue  # camera on top of subject — degenerate

        # Find smallest positive t for each wall
        candidates = {}
        if dx < -1e-6:
            candidates['x0'] = sx / (-dx)
        elif dx > 1e-6:
            candidates['x1'] = (1 - sx) / dx
        if dy < -1e-6:
            candidates['y0'] = sy / (-dy)
        elif dy > 1e-6:
            candidates['y1'] = (1 - sy) / dy

        if not candidates:
            continue
        wall_key = min(candidates, key=candidates.get)
        wall_label = WALL_NAMES[wall_key]

        # Cross-check with facing_degrees_y on the subject's anchor (chair etc.)
        facing = sub_obj.get('facing_degrees_y', -1)
        facing_note = ''
        if facing >= 0:
            # back wall = OPPOSITE of facing direction
            # facing 0=toward entrance(y0)  → back=far wall(y1)
            # facing 90=toward image-right(x1) → back=image-left(x0)
            # facing 180=toward far wall(y1)  → back=entrance(y0)
            # facing 270=toward image-left(x0) → back=image-right(x1)
            back_map = [(315, 45, 'y1'), (45, 135, 'x0'), (135, 225, 'y0'), (225, 315, 'x1')]
            back_wall = None
            for lo, hi, w in back_map:
                if lo <= hi:
                    if lo <= facing < hi:
                        back_wall = w
                        break
                else:  # wraps 315→360→45
                    if facing >= lo or facing < hi:
                        back_wall = w
                        break
            if back_wall and back_wall != wall_key:
                facing_note = f' (chair facing_degrees_y={facing:.0f}° suggests back toward {WALL_NAMES[back_wall]}; ray projection takes precedence)'
            elif back_wall:
                facing_note = f' (confirmed by chair facing_degrees_y={facing:.0f}°)'

        lines.append(
            f"  {actor['name']}: camera ({cx:.2f},{cy:.2f}) → anchor \"{sub_obj['id']}\" ({sx:.2f},{sy:.2f})"
            f" → ray direction ({dx:.2f},{dy:.2f}) → exits through {wall_label}{facing_note}."
        )

    if not lines:
        return ''

    return (
        "\n## SPATIAL GROUND TRUTH — AUTHORITATIVE, DO NOT CONTRADICT\n\n"
        "The background visible behind each subject was determined geometrically by projecting "
        "a ray from the camera position through the subject's anchor and finding which room wall "
        "it exits through. This is the CORRECT background for the camera angle used.\n\n"
        "**DO NOT flag the following backgrounds as spatial errors:**\n"
        + '\n'.join(lines)
        + "\n\nIf the rendered image shows content consistent with the expected wall above, "
        "it is CORRECT. Flag as a spatial error ONLY if the image shows a wall that is "
        "geometrically impossible given the camera position — e.g., the opposite wall appears "
        "behind the subject when the ray clearly exits through a different wall.\n"
    )


def _compute_anchor_visibility(panel_meta: Dict, ref_catalog: Dict[str, Dict]) -> str:
    """Return a filtered anchor visibility block for the panel's active location ref.

    Includes objects named in panel.state.anchor_refs plus any anchor referenced by
    panel.camera_position (annotated as the camera placement anchor).
    Mirrors _panel_anchor_context from artist.py but operates on ref_catalog.
    Returns empty string when anchor data is unavailable.
    """
    anchor_refs = set(panel_meta.get('state', {}).get('anchor_refs', []))

    if not panel_anchor_block_enabled():
        return ''

    view = None
    anchor_points = None
    for ref_name in panel_meta.get('location_references', []):
        view = view_suffix(ref_name)
        if not view:
            continue
        entry = ref_catalog.get(canonical_ref_name(ref_name)) or ref_catalog.get(ref_name)
        if entry:
            anchor_points = entry.get('json', {}).get('anchor_points')
        break

    if not anchor_points or not view:
        return ''

    camera_anchors = _extract_camera_anchor_labels(panel_meta.get('camera_position', ''), anchor_points)
    include = anchor_refs | camera_anchors
    if not include:
        return ''

    filtered = dict(anchor_points)
    filtered['objects'] = [
        obj for obj in anchor_points.get('objects', [])
        if _anchor_id(obj) in include
    ]
    if not filtered['objects']:
        return ''

    block = _anchor_visibility_block(filtered, view, frozenset(camera_anchors), _panel_camera_xy(panel_meta))
    if not block:
        return ''
    return '\n## ANCHOR POSITIONS IN THIS VIEW (view-space coordinates)\n' + block
