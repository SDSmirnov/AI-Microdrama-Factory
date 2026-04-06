"""Who the frame shows: seen, cut by its edge, hidden behind another."""
from lib.studio.geometry.blocking.blocking import Camera, project
from lib.studio.geometry.blocking.lens_clearance import _blocked_by, _parts, _segment_hits
from lib.studio.geometry.blocking.mannequins import _head
from lib.studio.geometry.positions.positions import Pose


def _through(camera: Camera, pose: Pose, point, inset: float = 0.0) -> bool:
    """The line to the point passes the window a person outside the room is seen through, `inset` metres inside its
    jambs; true of anyone inside."""
    if not pose.past:
        return True
    along = [inset * (o == 0) for o in pose.past.out] + [0.0]
    return _segment_hits(camera.position, point, [v + i for v, i in zip(pose.past.lo, along)],
                         [v - i for v, i in zip(pose.past.hi, along)], 0.0)


def _hidden(camera: Camera, poses: dict[str, Pose], names: list[str], room_m, ots: str | None = None) -> int:
    """How many of these people have their head covered by another of them (the over-the-shoulder partner is
    meant to be in front and covers nobody, and is not counted)."""
    framed = {n: poses[n] for n in names if n != ots}
    return sum(bool(_blocked_by(camera.position, _head(p, room_m), framed, room_m, n)) for n, p in framed.items())


def _shown(shot: tuple, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """People a panel_camera shot shows at all: head or chest on frame, or a body at its edge (a shoulder)."""
    cam = shot[0]
    return sum(n == shot[3] or bool(_seen(cam, poses, [n], room_m) or _edge_of_frame(cam, poses[n], room_m))
               for n in names)


def _visible(shot: tuple, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """People a shot shows (_shown) whose head nobody covers: the over-the-shoulder partner counts as shown."""
    return sum(n == shot[3] or bool(_shown(shot, poses, [n], room_m)
                                    and not _blocked_by(shot[0].position, _head(poses[n], room_m), poses, room_m, n))
               for n in names)


def _seen(camera: Camera, poses: dict[str, Pose], names: list[str], room_m) -> int:
    """How many of these people have their head or chest on the frame."""
    def on_frame(pose: Pose) -> bool:
        x, y = pose.metres(room_m)
        return any(z > 0 and 0 <= u <= 1 and 0 <= v <= 1 and _through(camera, pose, point)
                   for point in ((x, y, pose.head_z - drop) for drop in (0.0, 0.45))
                   for u, v, z in [project(camera, point)])
    return sum(on_frame(poses[n]) for n in names)


_EDGE_MIN_AREA = 0.04  # share of the frame a partly visible mannequin covers to read as a shoulder, not a sliver


def _edge_of_frame(cam: Camera, pose: Pose, room_m) -> str | None:
    """Frame side where the sketch shows part of this mannequin (head and chest may both be off frame), else None.
    A box face can cross the frame with every corner outside it, so each triangle counts by its part inside the
    frame, not by its vertices."""
    share, side = _edge_share(cam, pose, room_m)
    return side if share >= _EDGE_MIN_AREA else None


def _edge_share(cam: Camera, pose: Pose, room_m) -> tuple[float, str]:
    """(share of the frame this mannequin covers, the frame side it is on). By the clipped triangles, not their
    boxes: a partner wholly outside a 9:16 frame was 'a shoulder and arm in frame' (Sevens.07 S2P2, S5P6)."""
    if not any(_through(cam, pose, _head(pose, room_m, drop)) for drop in (0.0, 0.45)):
        return 0.0, ''
    area = moment = 0.0
    for _, _, tris in _parts(pose, tuple(room_m), proxy=False):
        for tri in tris:
            pts = [project(cam, v) for v in tri]
            if any(z <= 0.05 for _, _, z in pts):
                continue
            if inside := _clipped([p[:2] for p in pts]):
                a = _area(inside) / 2  # a closed body covers each point twice, by its front and its back
                area, moment = area + a, moment + a * sum(u for u, _ in inside) / len(inside)
    return area, ('frame-left' if moment < 0.5 * area else 'frame-right') if area else ''


def _clipped(polygon: list) -> list:
    """The part of a convex polygon inside the unit frame (Sutherland–Hodgman)."""
    for axis, bound, sign in ((0, 0.0, 1), (0, 1.0, -1), (1, 0.0, 1), (1, 1.0, -1)):
        out = []
        for p, q in zip(polygon, polygon[1:] + polygon[:1]):
            dp, dq = sign * (p[axis] - bound), sign * (q[axis] - bound)
            if dp >= 0:
                out.append(p)
            if dp * dq < 0:
                t = dp / (dp - dq)
                out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
        if not (polygon := out):
            break
    return polygon


def _area(polygon: list) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(polygon, polygon[1:] + polygon[:1]))) / 2
