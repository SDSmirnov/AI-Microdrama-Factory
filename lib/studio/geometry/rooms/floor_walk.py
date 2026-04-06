"""Floor people can reach: what stands in their way on a plan, and the cells walked to from an opening."""
import math
from collections import deque

from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.room_models import WALL_TOL_M


BODY_M = 0.2          # half a person's width: aisles narrower than 0.4 m are walls
REACH_M = 0.4         # a spot counts as reached from a free cell this close
CELL_M = 0.1
NOT_OBSTACLES = {'door', 'window', 'patch', 'panel', 'artwork', 'rake', 'sidewalk', 'curb'}  # a rake is floor, walked up its aisles; ground strips are walked on


def _footprint(o: dict) -> tuple[float, float, float, float]:
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    a = math.radians(o.get('yaw_degrees') or 0)
    hx = (abs(sx * math.cos(a)) + abs(sy * math.sin(a))) / 2
    hy = (abs(sx * math.sin(a)) + abs(sy * math.cos(a))) / 2
    return cx - hx, cy - hy, cx + hx, cy + hy


def _obstacles(spec: dict) -> list[dict]:
    """What stands in people's way on the floor: not openings, flat patches, overhead things or a deck on posts."""
    return [o for o in spec['objects'] if o['category'] not in NOT_OBSTACLES
            and o['size_m'][2] >= 0.3 and o['center_m'][2] - o['size_m'][2] / 2 < 1.0
            and not (o['category'] == 'platform' and o['size_m'][2] > HEADROOM_M)]


def _on_wall(x: float, y: float, w: float, d: float) -> tuple[str, float]:
    return min((x, 'left'), (w - x, 'right'), (y, 'entrance'), (d - y, 'far'), key=lambda t: t[0])[::-1]


def _inside_point(x: float, y: float, w: float, d: float) -> tuple[float, float]:
    """The floor spot just inside an opening; an interior doorway's own floor."""
    wall, gap = _on_wall(x, y, w, d)
    if gap > WALL_TOL_M:
        return x, y
    step = BODY_M + CELL_M
    return {'left': (step, y), 'right': (w - step, y), 'entrance': (x, step), 'far': (x, d - step)}[wall]


def _reachable(obstacles: list[dict], w: float, d: float, start: tuple[float, float]) -> set[tuple[int, int]]:
    nx, ny = int(w / CELL_M), int(d / CELL_M)
    boxes = [_footprint(o) for o in obstacles]

    def free(i, j):
        x, y = (i + 0.5) * CELL_M, (j + 0.5) * CELL_M
        return BODY_M - CELL_M / 2 <= x <= w - BODY_M + CELL_M / 2 and BODY_M - CELL_M / 2 <= y <= d - BODY_M + CELL_M / 2 \
            and not any(x0 - BODY_M < x < x1 + BODY_M and y0 - BODY_M < y < y1 + BODY_M for x0, y0, x1, y1 in boxes)

    first = (min(nx - 1, int(start[0] / CELL_M)), min(ny - 1, int(start[1] / CELL_M)))
    if not free(*first):
        return set()
    seen, todo = {first}, deque([first])
    while todo:
        i, j = todo.popleft()
        for c in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if c not in seen and 0 <= c[0] < nx and 0 <= c[1] < ny and free(*c):
                seen.add(c)
                todo.append(c)
    return seen
