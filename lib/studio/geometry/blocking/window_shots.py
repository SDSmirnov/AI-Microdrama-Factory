"""The camera of a shot that sees someone outside through a window of the room."""
import math

from lib.studio.geometry.blocking.blocking import Camera, frame_fovs, project
from lib.studio.geometry.blocking.in_frame import _through
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _hides, _inside_body, _lens_hits
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import solid_parts

_STEP_M = 0.25  # the grid of lens spots tried
_INSET_M = 0.2  # a spot's distance from the walls
_REACH_M = 6.0  # the farthest spot from the window
_NEAR_M = 0.9  # nobody framed is nearer the lens
_OFF_VIEW_DEG = 90.0  # the look turns this far from the location view's own at most: square to a side window
_APART_DEG = 10.0  # a nearer head this close to the look at someone outside crowds them
_MARGIN_DEG = 7.0  # from an outer head to the frame edge
_WIDEST_DEG = 60.0
_CHEST_M = 0.45
_JAMB_M = 0.25  # half a body: the look to someone outside passes this far inside the window's jambs
_LIFT_M = 0.1  # the lens over the mean of the heads


def window_camera(names: list[str], poses: dict[str, Pose], forward, room_m, room_h: float, aspect: tuple[int, int],
                  anchors: dict, short: float, width_m: float | None = None) -> Camera | None:
    """A lens inside the room that holds the heads of `names`, those outside by head and chest through their window,
    with nobody and nothing opaque before any of them: nobody near the look outside, the most faces, then the longest lens. `short`: the scale's
    lens, the longest for a group; `width_m`: a single's frame width, fitted at the distance. None when no spot
    along the view does."""
    w, d = room_m
    heads = {n: _head(poses[n], room_m) for n in names}
    outside = [n for n in names if poses[n].past]
    window = poses[outside[0]].past
    wx, wy = ((lo + hi) / 2 for lo, hi in zip(window.lo[:2], window.hi[:2]))
    z = min(room_h - 0.2, sum(h[2] for h in heads.values()) / len(heads) + _LIFT_M)
    view = math.atan2(forward[0], forward[1])

    def bearing(x: float, y: float, h) -> float:
        return math.degrees(math.atan2(h[0] - x, h[1] - y))

    def shot(x: float, y: float) -> tuple[tuple, Camera] | None:
        pos = (x, y, z)
        if math.dist((x, y), (wx, wy)) > _REACH_M or any(math.dist((x, y), p.metres(room_m)) < _NEAR_M for p in poses.values()):
            return None
        if not all(_through(Camera(pos, heads[n], 1.0, 1.0), poses[n], (*heads[n][:2], heads[n][2] - drop), _JAMB_M)
                   for n in outside for drop in (0.0, _CHEST_M)):
            return None
        offs = [(bearing(x, y, h) - math.degrees(view) + 180) % 360 - 180 for h in heads.values()]
        lo, hi = min(offs), max(offs)
        if abs(lo + hi) / 2 > _OFF_VIEW_DEG:
            return None
        reach = sum(math.dist((x, y), h[:2]) for h in heads.values()) / len(heads)
        a = view + math.radians((lo + hi) / 2)
        if width_m is None:
            across = max(frame_fovs(short, aspect, 'short')[0], hi - lo + 2 * _MARGIN_DEG)
            if across > _WIDEST_DEG:
                return None
            fovs, drop = frame_fovs(across, aspect, 'h'), _CHEST_M / 2
        else:
            fovs, drop = frame_fovs(min(short, math.degrees(2 * math.atan(width_m / 2 / reach))), aspect, 'short'), 0.0
        tz = sum(h[2] for h in heads.values()) / len(heads) - drop
        camera = Camera(pos, (x + math.sin(a) * reach, y + math.cos(a) * reach, tz), *fovs)
        if not all(p[2] > 0 and 0 <= p[0] <= 1 and 0 <= p[1] <= 1 for h in heads.values() for p in [project(camera, h)]):
            return None
        turned = sum((x - h[0]) * math.sin(r) - (y - h[1]) * math.cos(r) > 0
                     for n, h in heads.items() for r in [math.radians(poses[n].facing_deg)])
        crowding = sum(abs((bearing(x, y, _head(p, room_m)) - bearing(x, y, heads[o]) + 180) % 360 - 180) < _APART_DEG
                       for o in outside for n, p in poses.items() if n != o and not p.past)
        return (crowding, -turned, round(camera.hfov), round(abs(lo + hi) / 2), round(reach, 1)), camera

    parts, opaque = (solid_parts(anchors, room_m, glass=glass) for glass in (True, False))

    def clear(camera: Camera) -> bool:
        pos = camera.position
        return not (any(_inside_body(pos, p, room_m) for p in poses.values())
                    or any(all(lo[i] - 0.1 <= pos[i] <= hi[i] + 0.1 for i in range(3)) for _, lo, hi in parts)
                    or _lens_hits(pos, camera.target, parts)
                    or any(_hides(pos, h, opaque) or _blocked_by(pos, h, poses, room_m, n) for n, h in heads.items()))

    grid = ((_INSET_M + i * _STEP_M, _INSET_M + j * _STEP_M) for i in range(int((w - 2 * _INSET_M) / _STEP_M) + 1)
            for j in range(int((d - 2 * _INSET_M) / _STEP_M) + 1))
    tried = sorted(filter(None, (shot(*spot) for spot in grid)), key=lambda t: t[0])
    return next((camera for _, camera in tried if clear(camera)), None)
