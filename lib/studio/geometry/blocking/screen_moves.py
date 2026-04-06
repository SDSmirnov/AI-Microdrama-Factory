"""Movement as the frame shows it: enters, exits, crosses, comes nearer."""
import math
import re

from lib.studio.continuity.ledger import area_of, street_turns
from lib.studio.geometry.blocking.blocking import _LEVEL_DEG, Camera, on_frame, project
from lib.studio.geometry.blocking.mannequins import _head, gaze_target, head_pitch
from lib.studio.geometry.blocking.people_lines import _framing
from lib.studio.geometry.blocking.room_model import RoomBlocking, _MOVED_M, _cam_xz
from lib.studio.geometry.positions.people_names import names_person
from lib.studio.geometry.rooms.street_links import mouth

_PAST_LENS_M = 0.5  # nearer along the lens axis: beside or behind the camera
_DEEPER_M = 1.0  # depth change that reads as into the background or the foreground
_ENTER = {'past': 'the {} foreground, past the camera', 'deeper': 'off-screen {}, deeper in the background',
          'nearer': 'off-screen {}, in the foreground', 'level': 'off-screen {}'}
_EXIT = {'past': 'past the camera on the {}', 'deeper': 'deeper into the background and off-screen {}',
         'nearer': 'toward the {} foreground and off-screen', 'level': 'off-screen {}'}


def _off_frame(cam: Camera, point, inside) -> tuple[str, str]:
    """(depth kind, side) of an off-frame point, depth against an in-frame one."""
    x, z = _cam_xz(cam, point)
    side = 'right' if x > 0 else 'left'
    if z < _PAST_LENS_M:
        return 'past', side
    dz = z - _cam_xz(cam, inside)[1]
    return ('deeper' if dz > _DEEPER_M else 'nearer' if dz < -_DEEPER_M else 'level'), side


def _frame_third(cam: Camera, point) -> str:
    u = project(cam, point)[0]
    return 'the left of the frame' if u < 1 / 3 else 'the right of the frame' if u > 2 / 3 else 'the center of the frame'


_PAST_M = 6.0  # how far out of the street round the corner is
_LEAVES = re.compile(r'\b(?:corner|turn(?:s|ing)? (?:left|right|into|onto|off)|out of (?:frame|sight|view)|leav\w+'
                     r'|disappear\w*|vanish\w*|exits?)\b', re.I)
_GOES = re.compile(r'\b(?:walk|ran\b|run|hurr|strid|jog|sprint|dash|rush|com(?:es|ing)|stroll|march|chas|limp|race)\w*', re.I)


def _corner(b: RoomBlocking, other: str, scene: dict | None) -> tuple[float, float] | None:
    """Where a route's people go out of this street into `other`, or come in from it, in metres."""
    here = area_of(b.location)
    for came, went, turn in street_turns(scene):
        if (came, went) == (here, other):
            (x, y), (dx, dy) = mouth(b.anchors, turn), {'left': (-1, 0), 'right': (1, 0)}.get(turn, (0, 1))
            return x + dx * _PAST_M, y + dy * _PAST_M
        if (went, came) == (here, other):
            return b.room_m[0] / 2, -_PAST_M
    return None


def corner_moves(panels: list[dict], shots: list, i: int, scene: dict | None) -> list[str]:
    """In panel i of a route: who goes round the corner into the street of their next panel, and who comes from the one
    of their last, as the frame shows it. Only a move the panel's text has them make."""
    b, lines = shots[i], []
    actions = {a.get('name'): '. '.join([a.get('motion_action') or '', *(
        c for c in re.split(r'[.;]', panels[i].get('motion_action') or '') if names_person(a.get('name') or '', c.lower()))])
        for a in panels[i]['state']['actors']}
    for name, pose in b.poses.items() if street_turns(scene) else ():
        head = _head(pose, b.room_m)

        def corner(others) -> tuple[float, float, float] | None:
            there = next((s for s in others if s and name in s.poses), None)
            spot = there and there.location != b.location and _corner(b, area_of(there.location), scene)
            return (*spot, head[2]) if spot else None

        if _LEAVES.search(actions.get(name, '')) and (out := corner(shots[i + 1:])):
            path = [tuple(p + (q - p) * k / 10 for p, q in zip(head, out)) for k in range(11)]
            seen = [on_frame(project(b.camera, p)) for p in path]
            if all(seen):
                lines.append(f'{name} goes ' + ('on down the street, smaller and smaller, at ' if 0 <= out[0] <= b.room_m[0]
                                                else 'round the corner and out of sight at ')
                             + f'{_frame_third(b.camera, out)}.')
            elif seen[0]:
                kind, side = _off_frame(b.camera, out, path[seen.index(False) - 1])
                lines.append(f'{name} goes out of frame {_EXIT[kind].format(side)}; the camera holds and does not follow.')
        elif _GOES.search(actions.get(name, '')) and name not in b.hidden and (back := corner(reversed(shots[:i]))):
            kind, side = _off_frame(b.camera, back, head)
            where = (_frame_third(b.camera, back) if on_frame(project(b.camera, back)) else
                     'behind the camera' if kind == 'past' else f'off-screen {side}')
            lines.append(f'{name} comes on from the corner, {where}.')
    return lines


def screen_directions(panel: dict, b: RoomBlocking, nxt: 'RoomBlocking | None') -> list[str]:
    """For the video model, which sees only the first frame: where each walk to the actor's spot in the next panel
    crosses the frame edge, and where a look at something off-frame goes, as screen side and depth."""
    lines = []
    for name, pose in b.poses.items():
        if nxt and (end := nxt.poses.get(name)) and math.dist(pose.metres(b.room_m), end.metres(b.room_m)) > _MOVED_M:
            a, e = _head(pose, b.room_m), _head(end, b.room_m)
            path = [tuple(p + (q - p) * i / 10 for p, q in zip(a, e)) for i in range(11)]
            # head or chest: a camera tilted down to seated people cut a standing walker's head off the top, and
            # Yason's walk into S1P6 got no entrance line (Lincor)
            seen = [i for i, (x, y, z) in enumerate(path)
                    if on_frame(project(b.camera, (x, y, z))) or on_frame(project(b.camera, (x, y, max(0.3, z - 0.45))))]
            if seen and seen[0]:
                kind, side = _off_frame(b.camera, a, path[seen[0]])
                lines.append(f'{name} enters from {_ENTER[kind].format(side)} and moves toward '
                             f'{_frame_third(b.camera, path[seen[-1]])}.')
            if seen and seen[-1] < 10:
                kind, side = _off_frame(b.camera, e, path[seen[-1]])
                lines.append(f'{name} walks out of frame {_EXIT[kind].format(side)}; the camera holds and does not follow.')
        _, _, head_on, head = _framing(b, pose)
        other = gaze_target(name, b.poses, b.room_m)
        target = (_head(b.poses[other], b.room_m) if other else
                  (pose.landmark[0] * b.room_m[0], pose.landmark[1] * b.room_m[1], head[2]) if pose.landmark else None)
        if name in b.hidden or not head_on or target is None or on_frame(project(b.camera, target)):
            continue
        x, depth = _cam_xz(b.camera, target)
        side, pitch = 'right' if x > 0 else 'left', head_pitch(name, b.poses, b.room_m)
        lines.append(f'{name} looks toward the {side} foreground, just past the camera.' if depth < _PAST_LENS_M else
                     f'{name} looks down and off-screen to the lower {side}.' if pitch < -_LEVEL_DEG else
                     f'{name} looks up and off-screen to the upper {side}.' if pitch > _LEVEL_DEG else
                     f'{name} looks off-screen to the {side}.')
    return lines
