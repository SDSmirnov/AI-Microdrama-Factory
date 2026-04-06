"""Keeps the lens out of solids and bodies, and its line to the subject clear."""
import functools
import logging
import math

from lib.studio.geometry.blocking.blocking import Camera
from lib.studio.geometry.blocking.mannequins import _head, _linked, _mannequin
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import solid_parts
from lib.studio.geometry.render3d import bodies, lens_lines, mesh_prims
from lib.studio.geometry.rooms.room_models import FLOOR_STANDING, classify_object, walkable_floor_m

logger = logging.getLogger(__name__)

_CUT_PAST_WALL_M = 0.05  # a close shot's camera behind a wall clips this far past the wall's inner face
_SOLID_STEPS = 20  # 0.15 m steps a camera takes out of furniture
# Camera moves tried, cheapest first, when someone blocks a close shot: (orbit about the subject °, raise m).
# Raising (cheaper: it keeps an over-the-shoulder framing) looks over a shoulder; the orbit keeps distance and
# lens and stays within 48° of the view's side.
_UNBLOCK_MOVES = sorted(((a, dz) for a in range(-48, 49, 8) for dz in (0.0, 0.15, 0.3)),
                        key=lambda m: (abs(m[0]) / 8 + m[1] / 0.3, -m[1], m[0] < 0))

_BODY_TOP = {'standing': 1.75, 'seated': 1.35, 'kneeling': 1.15, 'crouching': 1.05, 'crawling': 0.85, 'lying': 0.7}


def _inside_body(point, pose: Pose, room_m) -> bool:
    """Point within a mannequin: 0.3 m around the hip axis, or along a lying or crawling body (it extends behind the head)."""
    if not 0 <= point[2] - pose.floor_m <= _BODY_TOP[pose.posture]:
        return False
    hx, hy = pose.metres(room_m)
    if pose.posture in ('lying', 'crawling'):
        rad = math.radians(pose.axis_deg)
        fx, fy = math.sin(rad), -math.cos(rad)
        t = min(1.6 if pose.posture == 'lying' else 1.0, max(0.0, -((point[0] - hx) * fx + (point[1] - hy) * fy)))
        hx, hy = hx - fx * t, hy - fy * t
    return math.hypot(point[0] - hx, point[1] - hy) < 0.3


def _clear_view(x: float, y: float, z: float, forward: tuple[float, float], poses: dict[str, Pose], room_m,
                skip: str | None, inside: bool, anchors: dict | None = None,
                target: tuple[float, float, float] | None = None) -> tuple[float, float, float]:
    """Step past anyone in the first half-metre of the lens, back off out of any body, then clear of furniture
    (_free_lens) looking at target (3 m along the axis when unknown).

    inside: the camera stands in the room, so it stays there (only wall views have a section cut)."""
    w, d = room_m
    fdx, fdy = forward
    keep = (lambda px, py: (min(w - 0.1, max(0.1, px)), min(d - 0.1, max(0.1, py)))) if inside else (lambda px, py: (px, py))
    for name, other in poses.items():
        ox, oy = other.metres(room_m)
        ahead, side = (ox - x) * fdx + (oy - y) * fdy, (ox - x) * fdy - (oy - y) * fdx
        if name != skip and 0 < ahead < 0.5 and abs(side) < 0.35:
            shift = 0.4 if side <= 0 else -0.4
            x, y = keep(x + fdy * shift, y - fdx * shift)
    if target and skip and any(_inside_body((x, y, z), other, room_m) for n, other in poses.items() if n != skip):
        # between the subject and a partner close behind the lens: a step nearer the subject, not back through them
        for step in (0.05, 0.1):
            near = (*keep(x + fdx * step, y + fdy * step), z)
            if not any(_inside_body(near, other, room_m) for other in poses.values()):
                x, y, _ = near
                break
    for _ in range(10):
        if not any(_inside_body((x, y, z), other, room_m) for other in poses.values()):
            break
        nx, ny = keep(x - fdx * 0.15, y - fdy * 0.15)
        if (nx, ny) == (x, y):  # against the wall: stop rather than leave the room
            break
        x, y = nx, ny
    if not anchors:
        return x, y, z
    aim = target or (x + fdx * 3, y + fdy * 3, z)
    return _free_lens((x, y, z), aim, poses, room_m, anchors, keep, sees=target is not None)


_LOW_TOP_M = 1.3  # furniture this low a lens may rise over (a table, a counter, a bed)
_OVER_TOP_M = 0.35  # how far over its top


def _lens_hits(pos, target, parts: list) -> list[str]:
    """Ids of the parts in the lens's own space, as the sketch strikes them (lens_lines.blocks_lens)."""
    d = [t - p for p, t in zip(pos, target)]
    n = math.hypot(*d)
    reach = min(lens_lines.LENS_CLEAR_M, max(0.0, n - lens_lines.SUBJECT_GAP_M)) / n if n > 1e-9 else 0.0
    end = tuple(p + c * reach for p, c in zip(pos, d))
    return [oid for oid, lo, hi in parts if _segment_hits(pos, end, lo, hi, 0.02)]


_HOLDS_M = 0.3  # a part this close around the target holds it (the bed a man lies on): it never hides him


def _hollows(parts: list, point) -> set[str]:
    """Ids of the hollow shapes (a booth: several parts) whose parts' bounds hold the point: the sketch strikes their
    walls between a lens and who stands inside (lens_lines.walls_in)."""
    bounds = {}
    for oid, lo, hi in parts:
        n, blo, bhi = bounds.get(oid, (0, lo, hi))
        bounds[oid] = n + 1, tuple(map(min, blo, lo)), tuple(map(max, bhi, hi))
    return {oid for oid, (n, lo, hi) in bounds.items() if n > 1 and all(lo[i] <= point[i] <= hi[i] for i in range(3))}


def _hiders(pos, target, opaque: list) -> set[str]:
    """Ids of the opaque parts across the line to the target, other than one holding it (glass is seen through)."""
    d = [t - p for p, t in zip(pos, target)]
    n = math.hypot(*d)
    end = tuple(p + c * max(0.0, 1 - lens_lines.SUBJECT_GAP_M / n) for p, c in zip(pos, d)) if n > 1e-9 else tuple(pos)
    return {oid for oid, lo, hi in opaque if _segment_hits(pos, end, lo, hi, 0.0)
            and not all(lo[i] - _HOLDS_M <= target[i] <= hi[i] + _HOLDS_M for i in range(3))}


def _hides(pos, target, opaque: list) -> bool:
    return bool(_hiders(pos, target, opaque))


def _free_lens(pos, target, poses: dict[str, Pose], room_m, anchors: dict, keep=None,
               sees: bool = True) -> tuple[float, float, float]:
    """A lens standing in furniture, or with furniture across its first LENS_CLEAR_M, takes the nearest clear spot:
    along its axis (forward first, never into a person), over low furniture, then around the target as _unblock;
    clear means outside every part and body, nothing struck and no opaque part hiding the target. Else it stays,
    logged: the sketch strikes what it stands in (a bed at the head of a lying man, a booth's back panel). With
    `sees`, the target is the subject and an opaque part anywhere across the line to it moves the lens too (Sevens.07
    S5P6: a CU of Frelaine lying on the rug, shot from behind the couch, showed the couch)."""
    parts = solid_parts(anchors, room_m)
    opaque = solid_parts(anchors, room_m, glass=False)
    hollow = _hollows(parts, target)  # a booth round the target: the sketch strikes its walls
    hit = set(_lens_hits(pos, target, parts)) - hollow
    hidden_by = _hiders(pos, target, opaque) - hollow if sees else set()
    if not hit and not hidden_by:
        return pos
    keep = keep or (lambda px, py: (px, py))
    x, y, z = pos
    n = math.hypot(target[0] - x, target[1] - y) or 1.0
    ux, uy = (target[0] - x) / n, (target[1] - y) / n

    def clear(c) -> bool:
        return (not any(_inside_body(c, p, room_m) for p in poses.values())
                and not any(all(lo[i] - 0.1 <= c[i] <= hi[i] + 0.1 for i in range(3)) for _, lo, hi in parts)
                and not _lens_hits(c, target, parts) and not _hides(c, target, opaque))

    along = [(*keep(x + sign * ux * 0.15 * k, y + sign * uy * 0.15 * k), z)
             for sign in (1, -1) for k in range(1, _SOLID_STEPS + 1)]
    over = [(x, y, top + _OVER_TOP_M) for top in sorted({hi[2] for oid, lo, hi in parts if oid in hit | hidden_by})
            if top < _LOW_TOP_M]
    rx, ry = x - target[0], y - target[1]
    around = [(*keep(target[0] + rx * math.cos(a) - ry * math.sin(a), target[1] + rx * math.sin(a) + ry * math.cos(a)),
               z + dz) for a, dz in ((math.radians(deg), dz) for deg, dz in _UNBLOCK_MOVES)]
    if moved := next((c for c in (*along, *over, *around) if clear(c)), None):
        return moved
    logger.warning(f'    ⚠️  camera at ({x:.1f}, {y:.1f}) ' + (f'stands in {", ".join(sorted(hit))}; the sketch strikes it'
                                                        if hit else 'sees its subject only through furniture'))
    return pos


@functools.lru_cache(maxsize=512)
def _parts(pose: Pose, room_m: tuple[float, float], proxy: bool = True) -> tuple:
    """The mannequin's occlusion proxy for this pose as (AABB low, AABB high, triangles) per part: the sketch's head on
    a solid box body, so a lens never threads the gap between a drawn arm and torso (proxy=False: the body as drawn).
    The head is built level; a gaze pitch moves it by a few centimetres."""
    with mesh_prims._collect() as meshes:
        bodies.build_mannequin(_mannequin('x', pose, {}, room_m), proxy=proxy)
    return tuple((tuple(map(min, zip(*m.verts))), tuple(map(max, zip(*m.verts))),
                  tuple((m.verts[f[0]], m.verts[f[i]], m.verts[f[i + 1]]) for f in m.faces for i in range(1, len(f) - 1)))
                 for m in meshes)


def _segment_crosses(p0, p1, tri) -> bool:
    """Möller–Trumbore, limited to the segment p0→p1."""
    d = [b - a for a, b in zip(p0, p1)]
    e1 = [b - a for a, b in zip(tri[0], tri[1])]
    e2 = [b - a for a, b in zip(tri[0], tri[2])]
    h = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
    det = sum(a * b for a, b in zip(e1, h))
    if abs(det) < 1e-12:
        return False
    s = [a - b for a, b in zip(p0, tri[0])]
    u = sum(a * b for a, b in zip(s, h)) / det
    if not 0.0 <= u <= 1.0:
        return False
    q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0])
    v = sum(a * b for a, b in zip(d, q)) / det
    return v >= 0.0 and u + v <= 1.0 and 0.0 <= sum(a * b for a, b in zip(e2, q)) / det <= 1.0


def _segment_hits(p0, p1, lo, hi, margin: float) -> bool:
    """Slab test: does the segment p0→p1 cross the box grown by margin."""
    t0, t1 = 0.0, 1.0
    for a, b, l, h in zip(p0, p1, lo, hi):
        l, h, d = l - margin, h + margin, b - a
        if abs(d) < 1e-9:
            if not l <= a <= h:
                return False
            continue
        ta, tb = sorted(((l - a) / d, (h - a) / d))
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 > t1:
            return False
    return True


def _inside_part(point, pose: Pose, room_m, margin: float = 0.1) -> bool:
    return any(all(l - margin <= c <= h + margin for c, l, h in zip(point, lo, hi))
               for lo, hi, _ in _parts(pose, tuple(room_m)))


def _near_line(point, a, b) -> float:
    ab = [q - p for p, q in zip(a, b)]
    t = max(0.0, min(1.0, sum((c - p) * d for c, p, d in zip(point, a, ab)) / (sum(d * d for d in ab) or 1.0)))
    return math.dist(point, [p + d * t for p, d in zip(a, ab)])


_BEHIND_CLEAR_M = 0.2  # a head behind the lens is in no frame: the lens only keeps out of it


def _in_the_way(head, pos, target, clear: float) -> bool:
    """A head within `clear` of the line of sight, or, behind the lens, one the lens all but touches: a face-on ECU of
    someone 0.7 m from their partner stands between the two."""
    ahead = sum((h - p) * (t - p) for h, p, t in zip(head, pos, target)) > 0
    return _near_line(head, pos, target) < (clear if ahead else min(clear, _BEHIND_CLEAR_M))


def _blocked_by(pos, target, poses: dict[str, Pose], room_m, subject: str, clear: float = 0.0) -> list[str]:
    """Who stands between the lens and the subject's head: the segment crosses one of their sketch triangles (part
    boxes only pick which parts to test), or passes within `clear` of their head. Over a shoulder and beside a head is
    clear, as in an over-the-shoulder."""
    return [name for name, pose in poses.items() if name != subject
            and not (subject in poses and _linked(pose, poses[subject], name, subject)) and (any(
                _segment_hits(pos, target, lo, hi, 0.0) and any(_segment_crosses(pos, target, t) for t in tris)
                for lo, hi, tris in _parts(pose, tuple(room_m)))
                or clear and math.dist(head := _head(pose, room_m), target) > clear
                and _in_the_way(head, pos, target, clear))]


def _unblock(pos, target, poses: dict[str, Pose], room_m, room_h: float, subject: str,
             clear: float = 0.0) -> tuple[float, float, float]:
    """The cheapest camera move (_UNBLOCK_MOVES) that gives a clear line to the subject's head from outside every
    body, else the original position (logged: the sketch will show the blocker)."""
    if not (blockers := _blocked_by(pos, target, poses, room_m, subject, clear)):
        return pos
    w, d = room_m
    rx, ry = pos[0] - target[0], pos[1] - target[1]
    for deg, dz in _UNBLOCK_MOVES:
        a = math.radians(deg)
        cand = (min(w - 0.1, max(0.1, target[0] + rx * math.cos(a) - ry * math.sin(a))),
                min(d - 0.1, max(0.1, target[1] + rx * math.sin(a) + ry * math.cos(a))),
                min(room_h - 0.3, pos[2] + dz))
        if not any(_inside_body(cand, p, room_m) or _inside_part(cand, p, room_m) for p in poses.values()) \
                and not _blocked_by(cand, target, poses, room_m, subject, clear):
            return cand
    logger.warning(f'    ⚠️  {", ".join(blockers)} blocks every camera on {subject}; the sketch will show it')
    return pos


def _solid_span(p0, p1, box) -> tuple[float, float] | None:
    _, ox, oy, hx, hy, _ = box
    t0, t1 = 0.0, 1.0
    for a, d, lo, hi in ((p0[0], p1[0] - p0[0], ox - hx, ox + hx), (p0[1], p1[1] - p0[1], oy - hy, oy + hy)):
        if abs(d) < 1e-9:
            if not lo <= a <= hi:
                return None
            continue
        ta, tb = sorted(((lo - a) / d, (hi - a) / d))
        t0, t1 = max(t0, ta), min(t1, tb)
    return (t0, t1) if t0 < t1 else None


def _struck(camera: Camera, box, cut: float) -> bool:
    """The section cut hides this solid whole: its centre lies before the cut along the lens axis (room_sketch._cut)."""
    (x, y, _), (tx, ty, _) = camera.position, camera.target
    n = math.hypot(tx - x, ty - y) or 1.0
    return cut > 0 and ((box[1] - x) * (tx - x) + (box[2] - y) * (ty - y)) / n < cut


def _crossed(anchors: dict, start, end, w: float, d: float, standing_only: bool = True) -> list[tuple[float, str]]:
    """(distance, id) of the objects whose footprint the segment start→end passes through, none spanning the whole
    place. standing_only: stairs and furniture only (not walls, floors, fixtures or openings)."""
    found = []
    for o in anchors.get('objects', []):
        fw, fd = float(o.get('width_x') or 0), float(o.get('depth_y') or 0)
        if (fw >= 0.9 and fd >= 0.9) or standing_only and not (
                classify_object(o) in FLOOR_STANDING - {'door'} or walkable_floor_m(o) is not None):
            continue
        ox, oy = float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d
        lo, hi = (ox - fw * w / 2, oy - fd * d / 2, -1.0), (ox + fw * w / 2, oy + fd * d / 2, 1.0)
        if _segment_hits((*start, 0.0), (*end, 0.0), lo, hi, 0.0):
            found.append((math.hypot(ox - start[0], oy - start[1]), o.get('id') or o.get('label', '')))
    return found
