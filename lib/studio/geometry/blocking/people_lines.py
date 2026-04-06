"""Prompt lines of the people: place in frame, facing, order, sides, table."""
import math

from lib.core.prompts import NEAR_SIDE
from lib.studio.geometry.blocking.blocking import PART_SCALES, Camera, eyeline, facing, placement, project
from lib.studio.geometry.blocking.camera_rig import _line_side
from lib.studio.geometry.blocking.in_frame import _edge_of_frame
from lib.studio.geometry.blocking.mannequins import (
    _CROWN_ABOVE_EYE_M, _FACING_REACH_M, _face_up, _head, _part_z, gaze_target, head_pitch,
)
from lib.studio.geometry.blocking.place_lines import landmark_clause
from lib.studio.geometry.blocking.resting_spots import _DEPTH_BANDS
from lib.studio.geometry.blocking.room_model import RoomBlocking, _RAISED_GROUP_M, _cam_xz
from lib.studio.geometry.positions import seating
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.room_solids import SILL_M, match_anchor, mound_at, top_m, within
from lib.studio.geometry.rooms.flights import LEVEL_M
from lib.studio.geometry.rooms.raked_floor import tier_of
from lib.studio.geometry.rooms.room_models import classify_object, is_aerial as aerial_anchor, is_perch, is_sunken, tiers
from lib.studio.geometry.rooms.room_sketch import build_sketch_spec
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES

_FOCUS_BANDS = (0.5, 1.5)  # the same as shares of the distance to the point the camera aims at, past it


def depth_bands(cam) -> tuple[float, float]:
    """Foreground / mid-ground limits scaled to the shot: what the camera aims at is mid-ground (Sevens S6P11: the
    duelists of a medium shot 5.4 m off were 'background', the same word as the stands 34 m off)."""
    focus = math.dist(cam.position, cam.target)
    return tuple(max(fixed, share * focus) for fixed, share in zip(_DEPTH_BANDS, _FOCUS_BANDS))


_FACING_COS = math.cos(math.radians(30))  # a person or object within 30° of the facing direction is what they face


def _framing(b: RoomBlocking, pose: Pose) -> tuple[str, bool, bool, tuple]:
    """(placement text, visible, head on frame, head point) of one person in the panel camera."""
    sx, sy = pose.metres(b.room_m)
    feet = b.scale in PART_SCALES  # framed by the part, not the head
    head_z = pose.floor_m + _part_z(b.scale, pose) if feet else pose.head_z
    head, chest = (sx, sy, head_z), (sx, sy, head_z if feet else max(0.3, head_z - 0.45))
    return *placement(b.camera, head, chest, depth_bands(b.camera)), head


def _turn(b: RoomBlocking, pose: Pose, head: tuple) -> str:
    if _face_up(pose):
        return 'face up, seen from above'
    return _turned(b, head, pose.facing_deg)


def _turned(b: RoomBlocking, head: tuple, deg: float) -> str:
    rad = math.radians(deg)
    return facing(b.camera, head, (math.sin(rad), -math.cos(rad)))


def _body_turn(b: RoomBlocking, pose: Pose, head: tuple) -> str:
    """'; body: in profile, facing frame-left' of someone up whose head is turned from it."""
    if pose.body_deg is None or pose.posture in ('lying', 'seated'):
        return ''
    return '; body: ' + _turned(b, head, pose.body_deg).replace('face toward', 'chest toward').replace('back of the head', 'back')


def frame_facings(panel: dict, b: RoomBlocking) -> dict[str, str]:
    """Name → how each drawn face turns in this camera ('in profile, facing frame-left'), as its block line says."""
    return {name: _turn(b, pose, head) for name, pose in b.poses.items()
            if name not in b.hidden and b.scale not in PART_SCALES and not pose.face_down
            for _, visible, head_on, head in [_framing(b, pose)] if visible and head_on}


# nearer the lens than this share of the subject's depth: foreground, out of focus. The Director at 0.69 of the
# Manager's depth, behind the table's near edge, read 'foreground edge, back or shoulder' and was drawn at the near
# long side facing him, not at the table's head (Doppelganger S1P6)
_NEAR_SHARE = 0.5
_SAME_DEPTH = 0.85  # this share of the subject's depth or more: 'as far as' the subject


def _edge_text(b: RoomBlocking, name: str, head: tuple, edge: str) -> str:
    """Someone the frame edge cuts: the over-the-shoulder partner and a passer-by near the lens are foreground; a
    neighbour as far as the subject is cut at the subject's size (Lincor S1P3: 'foreground edge, out of focus' drew
    Meta, seated beside Kerk, twice his size in front of him, and the judge passed it)."""
    if name == b.ots:
        return f'over-the-shoulder foreground at {edge}: part of the back or shoulder, out of focus'
    depth = project(b.camera, head)[2]
    # the subject is whom the frame shows by the head, never the cut person: the Director, 1 cm nearer the aim
    # point than the Manager, was measured against himself (Doppelganger S1P6)
    framed = {n: p for n, p in b.poses.items() if n != name and n not in b.hidden and all(_framing(b, p)[1:3])}
    near = min(framed, key=lambda n: math.dist(framed[n].metres(b.room_m), b.camera.target[:2]), default=None)
    ref = near and project(b.camera, _head(framed[near], b.room_m))[2]
    if not near or depth < _NEAR_SHARE * ref:
        return f'foreground edge at {edge}, {depth:.1f} m from the lens: part of the back or shoulder, out of focus'
    how = (f'as far as {near}: drawn at {near}\'s size, no larger and no nearer' if depth >= _SAME_DEPTH * ref else
           f'{ref - depth:.1f} m nearer than {near}: a little larger than {near}, no nearer')
    return (f'cut by the {edge} edge, {depth:.1f} m from the lens, {how}; only the side toward the frame centre, a '
            f'shoulder and arm, is in frame')


_STACK_U = 0.12  # heads this near across the frame ...
_STACK_DEPTH_M = 0.6  # ... and this much deeper: one stands behind the other


def _in_front_of(b: RoomBlocking, name: str, head: tuple) -> str | None:
    """Whom this person stands right behind in the frame: Yason 1.6 m behind Meta read 'frame-center' to her
    'frame-left' (0.39 to 0.29 across), and the render moved her to the next chair (Lincor S1P9)."""
    u, _, z = project(b.camera, head)
    near = [(abs(u - v), other) for other, pose in b.poses.items() if other != name and other not in b.hidden
            for v, w, d in [project(b.camera, _head(pose, b.room_m))]
            if d > 0 and 0 <= v <= 1 and 0 <= w <= 1 and z - d >= _STACK_DEPTH_M and abs(u - v) <= _STACK_U]
    return min(near)[1] if near else None


_LINTEL_LONG_ROOM_M = 6.0
_LINTEL_MIN_DEPTH_M = 3.8
_LINTEL_REACH_M = 2.2
_LINTEL_CATEGORIES = ('door', 'window', 'shelf', 'cabinet', 'column', 'panel')


def _lintel_scale_clause(b: RoomBlocking, name: str, pose: Pose, head: tuple,
                         spec_objs: list[dict]) -> str:
    """Projective vertical & floor-contact lock for distant actors in long rooms/corridors (Doppelganger corridor):
    stops T2I from planting feet mid-corridor while sizing the head to a distant door, or towering over a 2.1m lintel."""
    if pose.past or b.suffix in _OUTDOOR_VIEW_SUFFIXES or b.scale in ('ECU', 'CU', 'MCU', *PART_SCALES):
        return ''
    _, _, depth = project(b.camera, head)
    if max(b.room_m) < _LINTEL_LONG_ROOM_M or depth < _LINTEL_MIN_DEPTH_M:
        return ''
    px, py = pose.metres(b.room_m)
    crown_z = pose.head_z + _CROWN_ABOVE_EYE_M
    candidates = []
    for o in spec_objs:
        cat = o.get('category')
        (cx, cy, cz), (sx, sy, sz) = o['center_m'], o['size_m']
        top_z, base_z = cz + sz / 2, cz - sz / 2
        if (cat not in _LINTEL_CATEGORIES or top_z - pose.floor_m < 1.5
                or (sx >= 0.9 * b.room_m[0] and sy >= 0.9 * b.room_m[1])):
            continue
        gap = math.hypot(max(0.0, abs(px - cx) - sx / 2), max(0.0, abs(py - cy) - sy / 2))
        if gap <= _LINTEL_REACH_M and project(b.camera, (cx, cy, min(top_z, b.room_h - 0.05)))[2] > 0:
            candidates.append((_LINTEL_CATEGORIES.index(cat), gap, o['id'], base_z, top_z))
    parts = []
    if candidates:
        _, _, oid, base_z, top_z = min(candidates)
        diff = top_z - crown_z
        foot_ref = (f"at [{oid}]'s base/threshold" if base_z <= pose.floor_m + 0.15
                    else f"on the floor directly below [{oid}] (sill {base_z:.1f} m)")
        head_ref = (f"top of head {diff:.2f} m BELOW [{oid}]'s {top_z:.1f} m top lintel ([{oid}] frame rises above them)"
                    if diff >= 0.08 else f"top of head level with [{oid}]'s {top_z:.1f} m top edge")
        parts.append(f"perspective scale lock: feet planted {foot_ref} at {depth:.1f} m depth (never mid-room), {head_ref}")
    fg = [
        (d, other) for other, op in b.poses.items()
        if other != name and other not in b.hidden and op.posture == pose.posture
        for u, v, d in [project(b.camera, _head(op, b.room_m))]
        if d > 0.4 and 0 <= u <= 1 and 0 <= v <= 1 and d <= 0.65 * depth
    ]
    if fg:
        fg_d, fg_name = min(fg)
        parts.append(f"apparent screen height ~{fg_d / depth:.2f}x {fg_name}'s")
    return '; ' + '; '.join(parts) if parts else ''


def actor_lines(b: RoomBlocking, with_sketch: bool = False, colors: dict[str, str] | None = None) -> list[str]:
    spec_objs = build_sketch_spec(b.anchors, [], {})['objects'] if max(b.room_m) >= _LINTEL_LONG_ROOM_M else []
    lines = []
    for name, pose in b.poses.items():
        feet = b.scale in PART_SCALES
        text, visible, head_on, head = _framing(b, pose)
        where = (f"{f'{n} people, ' if (n := b.heads(name)) > 1 else ''}{_stance(pose)}{_at(pose, ', ')}"
                 f"{landmark_clause(b, *pose.metres(b.room_m), pose.anchor)}{_aloft(b, pose)}{_relief(b, pose)}")
        if name in b.hidden:
            if b.mentioned is None or name in b.mentioned | b.unseen:
                lines.append(f'- {name} ({where}): out of frame in this shot — do not draw this person.')
            continue
        edge = None if visible else _edge_of_frame(b.camera, pose, b.room_m)
        tag = f' [{colors[name]} mannequin]' if with_sketch and (visible or edge) and colors and name in colors else ''
        act = dict(b.actions).get(name)
        if edge:  # head and chest off frame, body in it: the near shoulder of an over-the-shoulder, or a passer-by
            doing = f'; only what the part in frame shows of: {act}' if act else ''
            lines.append(f'- {name}{tag} ({where}): {_edge_text(b, name, head, edge)}; the face is not visible{doing}.')
            continue
        if not visible:
            lines.append(f'- {name} ({where}): {text} — do not draw this person.')
            continue
        if feet:
            lines.append(f'- {name}{tag} ({where}): {text}; only '
                         + ('the feet and shoes.' if b.scale == 'FEET' else 'the hands and what they touch; no face.'))
            continue
        turn = ('; face down, the face not visible' if pose.face_down else
                f'; {_turn(b, pose, head)}{_body_turn(b, pose, head)}' if head_on else '')
        if head_on and not pose.past and (front := _in_front_of(b, name, head)):  # on the frame side of whom they stand behind
            text = _framing(b, b.poses[front])[0].split(',')[0] + text[text.index(','):]
            turn += f'; directly behind {front}, deeper in the frame: in line with {front}, not beside them'
        if head_on and not pose.face_down and (other := gaze_target(name, b.poses, b.room_m)):
            look = eyeline(b.camera, head, _head(b.poses[other], b.room_m), head_pitch(name, b.poses, b.room_m), other,
                           _line_side(name, other, b.poses, b.room_m))
            turn += f'; {look}'
        if name == b.ots:  # a deep-focus partner walking out toward the lens shows the face (WWIMF S2P4 drew his back)
            seen = 'face' if 'toward the camera' in _turn(b, pose, head) else 'back'
            turn += f'; over-the-shoulder foreground: their {seen} and shoulder, out of focus'
        turn += _lintel_scale_clause(b, name, pose, head, spec_objs)
        if act:
            turn += f'; meanwhile: {act}'
        lines.append(f'- {name}{tag} ({where}): {text}{turn}.')
    return lines


_AT_TABLE_M = 0.8  # a seated person this near a table's edge sits at it
_TABLES = frozenset({'table', 'counter'})


def _table_place(b: RoomBlocking, o: dict, point: tuple[float, float]) -> tuple[str, tuple] | None:
    """('end' | 'side', (local axis, sign)) of the table edge a seated person sits at, or None when not at it."""
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    a = math.radians(o.get('yaw_degrees') or 0)
    dx, dy = point[0] - cx, point[1] - cy
    lx, ly = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
    if max(abs(lx) - sx / 2, abs(ly) - sy / 2) > _AT_TABLE_M:
        return None
    on_x = abs(lx) / sx > abs(ly) / sy  # nearer an edge across local x than across local y
    return ('end' if on_x == (sx >= sy) else 'side'), (on_x, 1 if (lx if on_x else ly) > 0 else -1)


def _edge_point(o: dict, key: tuple, z: float) -> tuple[float, float, float]:
    (cx, cy, _), (sx, sy, _), a = o['center_m'], o['size_m'], math.radians(o.get('yaw_degrees') or 0)
    on_x, sign = key
    half = sign * (sx if on_x else sy) / 2
    ux, uy = (math.cos(a), math.sin(a)) if on_x else (-math.sin(a), math.cos(a))
    return cx + half * ux, cy + half * uy, z


def _cam_side(cam: Camera, point, centre) -> str:
    """Where a point lies from the table centre in this frame: left or right across it, near or far in depth."""
    (x, z), (tx, tz) = _cam_xz(cam, point), _cam_xz(cam, centre)
    return ('frame-right' if x > tx else 'frame-left') if abs(x - tx) >= abs(z - tz) else ('far' if z > tz else 'near')


_TABLE_RELATION = {
    ('end', 'side'): 'at right angles across a corner, not facing each other across it',
    ('side', 'side'): 'facing each other across its width',
    ('end', 'end'): 'facing each other down its length',
}


def table_line(b: RoomBlocking) -> str | None:
    """How the table two drawn people sit at lies in frame and which edge each sits at: the sketch's corner seating
    read as two men facing across the width, and the render sat General-Director in Chief-Accountant's place
    (Doppelganger S1P5). The table's centre may be off the frame, so the frame inventory need not list it."""
    seated = {n: p.metres(b.room_m) for n, p in b.poses.items() if p.posture == 'seated' and n not in b.hidden}
    for o in build_sketch_spec(b.anchors, [], {})['objects'] if len(seated) > 1 else ():
        at = {n: place for n, q in seated.items() if o['category'] in _TABLES and (place := _table_place(b, o, q))}
        if len(at) < 2:
            continue
        (cx, cy, cz), (sx, sy, sz) = o['center_m'], o['size_m']
        top, long_key = cz + sz / 2, (sx >= sy, 1)
        run = _cam_side(b.camera, _edge_point(o, long_key, top), (cx, cy, top))
        runs = 'across the frame, frame-left to frame-right' if run.startswith('frame') else 'away from the lens, into depth'
        where = [f"{n} at its {_cam_side(b.camera, _edge_point(o, key, top), (cx, cy, top))} "
                 f"{'end' if edge == 'end' else 'long side'}" for n, (edge, key) in at.items()]
        relation = ''
        if len(at) == 2:
            (e1, k1), (e2, k2) = at.values()
            relation = ('side by side along one edge' if k1 == k2 else
                        _TABLE_RELATION[tuple(sorted((e1, e2)))] if e1 != e2 or k1[1] != k2[1] else '')
        return (f"Table: [{o['id']}] runs {runs}; {', '.join(where)}" + (f" — {relation}" if relation else '') +
                '. Seat each person at that edge, as in the sketch.')
    return None


def order_line(b: RoomBlocking) -> str | None:
    """The faces in frame, left to right: two people in one third both read 'frame-right', and an image model
    then picks their order itself (S1P8: Groom and Evelin swapped)."""
    heads = []
    for name, pose in b.poses.items():
        if name in b.hidden or b.scale in PART_SCALES:
            continue
        sx, sy = pose.metres(b.room_m)
        if (p := project(b.camera, (sx, sy, pose.head_z)))[2] > 0 and 0 <= p[0] <= 1 and 0 <= p[1] <= 1:
            heads.append((p[0], name))
    return f"Left to right in frame: {', '.join(n for _, n in sorted(heads))}." if len(heads) > 1 else None


_SIDE_BY_SIDE_M = 1.2  # two people this near, each to the other's side, are side by side


def _side(pose: Pose, other: Pose, room_m) -> int:
    """-1/+1: `other` is on pose's own left/right, more beside than ahead or behind; 0 otherwise."""
    face = math.sin(math.radians(pose.axis_deg)), -math.cos(math.radians(pose.axis_deg))
    (ax, ay), (bx, by) = pose.metres(room_m), other.metres(room_m)
    v = bx - ax, by - ay
    if math.hypot(*v) > _SIDE_BY_SIDE_M:
        return 0
    right = seating.right_of(face)
    lateral, ahead = right[0] * v[0] + right[1] * v[1], face[0] * v[0] + face[1] * v[1]
    return (lateral > 0) - (lateral < 0) if abs(lateral) > abs(ahead) else 0


def side_line(b: RoomBlocking) -> str | None:
    """Who sits or stands on whose left, from the resolved places: the render, its QA and the hands the panel text
    names agree on one side (prompts.NEAR_SIDE; Learning S7: an arm around her back from the wrong side)."""
    people = [(n, p) for n, p in b.poses.items() if n not in b.hidden and p.posture != 'lying' and not p.past]
    pairs = []
    for i, (a, pa) in enumerate(people):
        for c, pc in people[i + 1:]:
            if (ab := _side(pa, pc, b.room_m)) and (ba := _side(pc, pa, b.room_m)) and ab != ba:
                word = {-1: 'left', 1: 'right'}
                pairs.append(f"{c} is on {a}'s {word[ab]}, {a} on {c}'s {word[ba]}")
    return f"Side by side: {'; '.join(pairs)}. {NEAR_SIDE}" if pairs else None


def _aloft(b: RoomBlocking, pose: Pose) -> str:
    """Standing on a wire high up: the cable under the feet and the drop below are drawn (Sevens S6P11 stood the
    duelists on the stands behind them, no wire)."""
    if pose.aloft:
        return {'window': f', in the open window [{pose.anchor}], its sill {pose.floor_m + SILL_M:.0f} m above the ground: '
                          'the wall hides them below the waist',
                'hanging': f', hanging by both hands from the sill of [{pose.anchor}], feet {pose.floor_m:.0f} m above '
                           'the ground, nothing under them',
                'air': f', {pose.floor_m:.1f} m above the ground, nothing under them'}[pose.aloft]
    wire = next((o for o in b.anchors.get('objects', []) if o.get('id') == pose.anchor), None)
    return (f', {pose.floor_m:.0f} m above the ground: feet on the [{pose.anchor}] cable, drawn taut under their '
            'feet and across the frame, open air and the drop below them, nothing else under them') \
        if wire and aerial_anchor(wire) and pose.floor_m > _RAISED_GROUP_M else ''


def _relief(b: RoomBlocking, pose: Pose) -> str:
    """Up on raised ground, or down in a pit, grave or ravine: the sketch draws its hollow flat (Prize S8P6-P12: a man
    in a grave)."""
    height, mound = mound_at(*pose.metres(b.room_m), b.anchors, b.room_m)
    if abs(pose.floor_m - height) < LEVEL_M < height:
        return f', up on [{mound}], {height:.1f} m above its foot'
    held = match_anchor(pose.anchor, b.anchors, strict=True) if pose.anchor and pose.floor_m > LEVEL_M else None
    if held and classify_object(held) == 'ladder':
        return f', on the rungs of [{pose.anchor}], feet {pose.floor_m:.1f} m up'
    if held and is_perch(held) and within(held, pose.x, pose.y):
        return f', up on top of [{pose.anchor}], {top_m(held, b.anchors):.1f} m above the ground'
    pit = next((o['id'] for o in b.anchors.get('objects', []) if is_sunken(o) and within(o, pose.x, pose.y)), None)
    return f', down inside [{pit}], below the ground: its earth walls around them, its rim above them' \
        if pit and pose.floor_m < LEVEL_M else ''


def _at(pose: Pose, sep: str = ' ') -> str:
    if pose.past:
        return (f'{sep}outside, beyond the glass of [{pose.past.id}]: seen only through that window, cut by its frame, '
                'no part of them on this side of it')
    return f'{sep}at [{pose.anchor}]' if pose.anchor else ''


def _stance(pose: Pose) -> str:
    if pose.mount:
        return f'seated astride {pose.mount}, on its back, a leg down each side, facing the way it faces'
    return f"carried in {pose.carried_by}'s arms" if pose.carried_by else f'{pose.posture} {pose.rides}' if pose.rides \
        else pose.posture


def world_disposition(b: RoomBlocking, actors: list[dict]) -> str:
    """Where everyone is, independent of the camera: one sentence per placed actor naming their [anchor], whom or
    what they face and the nearest other person. Frame sides, depth and visibility are camera facts: blocking_block."""
    w, d = b.room_m
    spots = {n: p.metres(b.room_m) for n, p in b.poses.items()}
    objects = [(o['id'], float(o.get('x', 0.5)) * w, float(o.get('y', 0.5)) * d)
               for o in b.anchors.get('objects', []) if o.get('id')]
    places = objects + [(z['id'], float(z.get('x', 0.5)) * w, float(z.get('y', 0.5)) * d)
                        for z in b.anchors.get('zones', []) if z.get('id')]
    sentences = []
    for actor in actors:
        name = actor.get('name')
        pose = b.poses.get(name)
        if not pose:
            continue
        x, y = spots[name]
        rad = math.radians(pose.facing_deg)
        fx, fy = math.sin(rad), -math.cos(rad)

        def ahead(items):
            """Nearest item within the facing cone, as (distance, label)."""
            hits = [(dist, label) for label, px, py in items
                    if (dist := math.hypot(px - x, py - y)) > 0.1 and ((px - x) * fx + (py - y) * fy) / dist >= _FACING_COS]
            return min(hits, default=None)

        others = [(n, *spots[n]) for n in spots if n != name]
        if pose.anchor:
            where = _at(pose)
        else:
            near = min(((math.hypot(px - x, py - y), i) for i, px, py in places), default=None)
            where = f' near [{near[1]}]' if near else ''
        clauses = [f'{name} {_stance(pose)}{where}{landmark_clause(b, x, y, pose.anchor)}']
        gazed = gaze_target(name, b.poses, b.room_m) if pose.looks_at is not None else None
        person = next(((math.hypot(px - x, py - y), n) for n, px, py in others if n == gazed), None) or (
            None if pose.looks_at == '' else ahead(others))  # whom they look at; a stated gaze at no one: no one
        thing = None if person else ahead([o for o in objects if o[0] != pose.anchor])
        if not person and pose.landmark:  # the landmark their gaze names, however far ('Evelin' into the mirror)
            lx, ly = pose.landmark[0] * w, pose.landmark[1] * d
            mark = min(((math.hypot(px - lx, py - ly), i) for i, px, py in objects), default=None)
            thing = (0.0, mark[1]) if mark and mark[0] < 0.5 else thing
        if person:
            clauses.append(f'facing {person[1]}')
        elif thing and thing[0] <= _FACING_REACH_M:
            clauses.append(f'facing [{thing[1]}]')
        nearest = min(((math.dist((x, y, pose.floor_m), (px, py, b.poses[n].floor_m)), n) for n, px, py in others),
                      default=None)
        if nearest:
            clauses.append(f'{nearest[0]:.1f} m ' + ('away' if person and person[1] == nearest[1] else f'from {nearest[1]}'))
        sentences.append(', '.join(clauses) + ('' if actor.get('in_frame') else ' (out of frame)') + '.')
    return ' '.join(sentences)


def neighbour_line(b: RoomBlocking) -> str | None:
    """Who sits beside each seated actor in the raked rows: the same extras, the same empty seats, every panel."""
    if not b.audience:
        return None
    word = {'taken': 'an audience member', 'empty': 'an empty seat', 'aisle': 'the aisle'}
    blocks = [o for o in b.anchors.get('objects', []) if tiers(o)[0]]

    def inside(x: float, y: float) -> bool:
        return any(tier_of(o, x, y, b.room_m) is not None for o in blocks)

    lines = [f"{n} has {word[near[-1]]} on {n}'s left and {word[near[1]]} on {n}'s right"
             for n, p in b.poses.items() if p.posture == 'seated' and n not in b.hidden and inside(*p.metres(b.room_m))
             for near in [seating.neighbours(p.metres(b.room_m), seating.facing({'facing_degrees_y': p.facing_deg}),
                                             b.audience, inside)]]
    return f"Rows: the audience keeps its seats every panel; {'; '.join(lines)}." if lines else None
