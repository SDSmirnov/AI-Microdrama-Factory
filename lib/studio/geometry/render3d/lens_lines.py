"""What stands between a lens and its subject, and the walls pulled out of the way."""
import math

from lib.studio.geometry.render3d.custom_shapes import custom_parts
from lib.studio.geometry.render3d.furniture import ring_boxes
from lib.studio.geometry.render3d.scene import View

LENS_CLEAR_M = 0.5  # the camera's own space: its body and this much of its sight line hold no object
SUBJECT_GAP_M = 0.15  # the cleared line stops this short of the target: the table under a prop insert stays

# struck only in the lens's own space: a doorway frames the shot through it; a car carries the riders the shot is on, a
# platform those who stand on it
_FRAMING = ('door', 'window', 'vehicle', 'platform')


def blocks_lens(obj, position, target, pad=0.02, reach=LENS_CLEAR_M):
    """True when the object stands in the camera's own space: around the lens or across the first `reach` metres of
    its line to the target (LENS_CLEAR_M, or up to the people a panel frames: blocking.lens_clear_m). The sketch drops
    it, as a crew strikes what the camera stands in (Doppelganger S3P4: a window wall pressed to the far wall filled a
    close shot cut from behind that wall). A custom shape is met by its parts: a lens inside a hollow fence's box or
    over a ring's arena (ring_boxes) stands in none of them."""
    d = [t - p for p, t in zip(position, target)]
    length = math.hypot(*d)
    reach = min(LENS_CLEAR_M if obj.get('category') in _FRAMING else reach, max(0.0, length - SUBJECT_GAP_M))
    start = _unturned([p - c for p, c in zip(position, obj['center_m'])], obj['yaw_degrees'])
    step = _unturned([c * reach / length for c in d], obj['yaw_degrees']) if length > 1e-9 else (0.0, 0.0, 0.0)
    boxes = ([(centre, size, yaw) for _, _, centre, size, yaw in ring_boxes(obj)] if obj.get('ring') else
             [(centre, size, 0.0) for _, centre, size in custom_parts(obj)]) or [((0.0, 0.0, 0.0), obj['size_m'], 0.0)]
    return any(_segment_in_box(_unturned([s0 - c for s0, c in zip(start, centre)], yaw), _unturned(step, yaw), size, pad)
               for centre, size, yaw in boxes) or walls_in(obj, position, target)


def walls_in(obj, position, target) -> bool:
    """A hollow custom shape (a booth) holding the target, an opaque part of it across the line to the target: struck
    as a set's wild wall, so the lens sees who stands inside (Shekley S2: a close shot of the face at a booth's phone
    came from behind the back panel). A platform's deck and rails are no walls: struck, they leave who stands on it in
    mid-air."""
    if obj.get('ring') or obj.get('category') == 'platform' or not (parts := custom_parts(obj)):
        return False
    inner = _unturned([t - c for t, c in zip(target, obj['center_m'])], obj['yaw_degrees'])
    if any(abs(v) > e / 2 for v, e in zip(inner, obj['size_m'])):
        return False
    d = [t - p for p, t in zip(position, target)]
    length = math.hypot(*d)
    if length <= SUBJECT_GAP_M:
        return False
    start = _unturned([p - c for p, c in zip(position, obj['center_m'])], obj['yaw_degrees'])
    step = _unturned([c * (1 - SUBJECT_GAP_M / length) for c in d], obj['yaw_degrees'])
    return any(_segment_in_box([s0 - c for s0, c in zip(start, centre)], step, size, 0.0)
               for tone, centre, size in parts if tone != 'glass')


def _unturned(v, yaw_degrees: float) -> tuple[float, float, float]:
    """A vector into the frame of a box turned yaw_degrees about z."""
    a = math.radians(yaw_degrees)
    return v[0] * math.cos(a) + v[1] * math.sin(a), -v[0] * math.sin(a) + v[1] * math.cos(a), v[2]


def _segment_in_box(start, step, size, pad) -> bool:
    """Slab test of the segment start → start + step against a box centred at the origin, grown by pad."""
    lo, hi = 0.0, 1.0
    for s0, ds, extent in zip(start, step, size):
        half = extent / 2 + pad
        if abs(ds) < 1e-12:
            if abs(s0) > half:
                return False
            continue
        t0, t1 = sorted(((-half - s0) / ds, (half - s0) / ds))
        lo, hi = max(lo, t0), min(hi, t1)
        if lo > hi:
            return False
    return True


def _view(view: dict, clip: float | None) -> View:
    target = view.get('target_m') or [view['position_m'][0] + view['forward'][0],
                                      view['position_m'][1] + view['forward'][1], view['position_m'][2]]
    return View(tuple(view['position_m']), tuple(target), view['hfov_degrees'], view['width_px'], view['height_px'], clip,
                view.get('roll_degrees', 0.0))


def lens_blockers(objects: list[dict], view: dict) -> set[str]:
    """Ids of the objects in this spec view's camera space (blocks_lens)."""
    pos, target = view['position_m'], _view(view, None).target
    return {o['id'] for o in objects if blocks_lens(o, pos, target, reach=view.get('clear_m', LENS_CLEAR_M))}


def pulled_walls(spec: dict, view: dict) -> set[str]:
    """The room shell's pieces the camera stands behind, pulled as a set's wild walls. A near plane is square to the
    lens and cannot clear a wall the lens meets at a slant: a wide shot backed out through a side wall and re-aimed
    at the people drew that wall over half the frame (Learning S1P1)."""
    if spec.get('outdoor'):
        return set()
    w, d, h = spec['room_m']
    x, y, z = view['position_m']
    return {name for name, behind in (('left-wall', x < 0), ('right-wall', x > w), ('far-wall', y > d),
                                      *((f'entrance-wall{p}', y < 0) for p in ('', '-left', '-right', '-lintel', '-sill')),
                                      ('ceiling', z > h)) if behind}
