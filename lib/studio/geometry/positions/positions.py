"""Actor positions in a location's anchor frame (x: image-left→right of the entrance/primary view,
y: entrance→far), from a Pass 1B placement or, for legacy panels, the position text.

The LLM names an anchor and a relation; code computes the metres.
"""
import functools
import logging
import math
import re
from dataclasses import dataclass

from lib.studio.continuity.ledger import _room_m, area_of, location_anchors, panel_place
from lib.studio.geometry.positions.people_names import names_person, person_named, without_ids
from lib.studio.geometry.positions.prop_holders import holder_of
from lib.studio.geometry.positions.room_solids import Opening, _floor, _level, _unit, match_anchor
from lib.studio.geometry.positions.spatial_claims import (
    SpatialClaim, _DEPARTED, _chest_way, _enrich_claims, _faced, _gazed_anchor, _ground_claims, _is_offstage, extract_claims,
    stated_posture, ungrounded,
)
from lib.studio.geometry.positions.spots import _SEATED_HIP_M, _TRAIL_M, _Spot, _beside, _place, _settle, _way
from lib.studio.geometry.render3d.structure import HEADROOM_M
from lib.studio.geometry.rooms.room_models import BACK, animal_size_m, walkable_floor_m
from lib.studio.geometry.vehicles.seats import SEATS
from lib.studio.geometry.views.view_catalog import rooftop
from lib.studio.geometry.views.view_geometry import active_station

log = logging.getLogger(__name__)

POSTURES = ('standing', 'seated', 'lying', 'kneeling', 'crouching', 'crawling')
HEAD_Z = {'standing': 1.6, 'seated': 1.2, 'kneeling': 1.0, 'crouching': 0.9, 'crawling': 0.7,
          'lying': 0.35}
                     # parapet, half his body in the wall)
_ALONG_M = 3.0       # looking at what one stands on: the point this far ahead along one's facing
_SEAT_TURN_DEG = 60.0  # beyond it a seated person would sit sideways; the eyeline turns the rest
_GLANCE_DEG = 45.0  # a gaze this far off the stated chest_direction turns the head, not the body
_HEAD_TURN_DEG = 100.0  # ... and the body follows beyond it
_CARRY_REACH_M = 0.25  # a carried person lies this far in front of the carrier's body axis
_CROWN_M = 0.15  # the top of the head over the eyes
_CARRY_FLOOR_M = 0.85  # ... and this high: a lying head at 1.2 m, across the carrier's forearms
# Being carried, said of the one carried (the carrier is "cradling", "carrying"): "cradled in his arms", "the bridal carry"
_CARRIED = re.compile(r'\b(?:cradled|carried|in (?:his|her|their) arms|bridal carry|piggyback|'
                      r'slung over (?:his|her|their) shoulders?|held aloft)\b', re.I)
# '…, back to Groom', 'with her back turned to him', 'away from her', 'back to [front-brick-parapet]'; not 'walks back to Groom',
# not a distance ('20m away from Jim-Raeder')
_AWAY = r'(?<!\dm )(?<!\d m )(?<!met[er]{2}s )(?<!paces )(?<!feet )\baway'
_TURNED_AWAY = re.compile(r'(?:(?:^|[,;(])\s*|\bwith\s+(?:(?:his|her|their)\s+)?)backs?\s+(?:turned\s+)?to\s+\[?([\w-]+)'
                          rf'|(?:{_AWAY}|\bturn(?:s|ed|ing)?)\s+from\s+\[?([\w-]+)', re.I)
# "his reflection in [full-length-mirror]", "her eyes in the mirror": looking into the mirror, not at the person
_REFLECTION = re.compile(r'\breflect\w*|\bin (?:the |a )?\[?[\w-]*mirror', re.I)
# 'sprawled' alone is lounging ('sprawled indolently on [leather-sofa] with one leg crossed': seated, S2P2 laid the
# Groom inside the sofa); sprawled flat or on the floor is lying
# Sniper S4P1's corpse got 'face toward the camera; eyeline … at Republican-Sniper'
_FACE_DOWN = re.compile(r'\bface[- ]?down\b', re.I)
_PRONE = re.compile(rf'{_FACE_DOWN.pattern}|\bprone\b|\b(?:lying|still|flat|down|propped|rolled|sprawled|stretched) on(?:to)? '
                    r'(?:(?:his|her|their) )?(?:stomach|front|belly|chest|forearms)\b|\b(?:swims|swimming)\b(?! pool)', re.I)  # not a hand on his stomach
_ON_BACK = re.compile(r'(?:^|[;,]|\b(?:lying|lies|flat|still|sprawled|rolled|stretched|down))\s*(?:flat\s+)?on(?:to)?\s+'
                      r'(?:his|her|their|its)\s+back\b', re.I)  # not a hand on his back
_FACE_SHOWN = re.compile(r'\bon (?:(?:his|her|their) )?forearms\b|\bcheek\b|\b(?:head|face|chin)\s+(?:\w+\s+)?(?:lifted|raised|tilted|turned)\b', re.I)
_LIMP = re.compile(r'\b(?:dead|corpse|lifeless|unconscious|killed)\b', re.I)


@dataclass(frozen=True)
class Pose:
    x: float            # normalized, anchor frame
    y: float
    facing_deg: float   # anchor convention: 0 = toward the entrance (y=0), 90 = toward image-right (x=1)
    posture: str
    anchor: str | None
    source: str         # placement | text | None when guessed
    floor_m: float = 0.0       # standing on stairs, a landing, a stage: the height of what is underfoot
    looks_at: str | None = None  # the person resolve turned them toward; '' = a landmark; None = not resolved
    landmark: tuple[float, float] | None = None  # normalized point of the landmark they look at
    carried_by: str | None = None  # in someone's arms: lying across their front at carrying height
    face_down: bool = False  # no face to see
    prone: bool = False  # on the stomach, the head's way forward: filmed at eye height, not from above
    # where the body points when not where the face looks: lying, its head end (_beside); a car rider, the seat's way; a
    # glance aside, the chest's
    body_deg: float | None = None
    past: Opening | None = None  # outside the room, seen through this window only
    rides: str = ''  # in or at a car seen from the street: 'in Taksi's rear right seat' (street_cars.riders)
    mount: str = ''  # the animal actor they ride: on its back, facing its way
    animal: tuple[float, float, float] | None = None  # an animal's (width, length, height): animal_size_m
    car_at: tuple[float, float] | None = None  # normalized middle of the car they stand at: the line's far side (_line_side)
    aloft: str = ''  # off any floor: 'window', 'hanging' or 'air' (_Spot.aloft)

    @property
    def axis_deg(self) -> float:
        """Where the body points (a lying one's head end, from the hip spot): its own axis, else its facing."""
        return self.facing_deg if self.body_deg is None else self.body_deg

    def metres(self, room_m) -> tuple[float, float]:
        return self.x * room_m[0], self.y * room_m[1]

    @property
    def head_z(self) -> float:
        return (self.animal[2] if self.animal else HEAD_Z[self.posture]) + self.floor_m

    def as_dict(self, room_m) -> dict:
        xm, ym = self.metres(room_m)
        return {'x': round(self.x, 3), 'y': round(self.y, 3), 'x_m': round(xm, 2), 'y_m': round(ym, 2),
                'facing_deg': round(self.facing_deg), 'posture': self.posture, 'anchor': self.anchor, 'source': self.source,
                **({'floor_m': round(self.floor_m, 2)} if self.floor_m else {}),
                **({'carried_by': self.carried_by} if self.carried_by else {}),
                **({'mount': self.mount} if self.mount else {}),
                **({'past_window': self.past.id} if self.past else {}),
                **({'face_down': True} if self.face_down else {}),
                **({'body_deg': round(self.body_deg)} if self.body_deg is not None else {})}


def _deg(vx: float, vy: float) -> float:
    return math.degrees(math.atan2(vx, -vy)) % 360


_SIDE_BY_SIDE_M = 1.2  # two lying on the ground this near lie side by side, whatever they look at


def _apart(a: tuple[float, float], b: tuple[float, float]) -> float:
    return abs((_deg(*a) - _deg(*b) + 180) % 360 - 180)


def _turned_from(base: tuple[float, float], face: tuple[float, float], limit: float) -> tuple[float, float]:
    turn = (_deg(*face) - _deg(*base) + 180) % 360 - 180
    a = math.radians(_deg(*base) + max(-limit, min(limit, turn)))
    return math.sin(a), -math.cos(a)


@functools.cache
def _warn_seat(anchor: str) -> None:
    log.warning('[%s] faces away from whom its sitters look at: check its facing_degrees_y', anchor)


def _check_seat(spot: '_Spot') -> None:
    if not spot.edge and _apart(spot.face, spot.seat) > 2 * _SEAT_TURN_DEG:
        _warn_seat(spot.anchor)


def _resolve_core(panel: dict, anchors: dict) -> tuple[dict[str, Pose], dict]:
    """Multi-pass actor resolution: normalize/exclude, extract claims, ground anchors, resolve dependencies,
    settle/validate and emit poses. Returns poses plus claims/diagnostics for conflict reporting."""
    room_m = _room_m(anchors)
    if not room_m:
        return {}, {'claims': [], 'excluded': [], 'placed': set(), 'unresolved': [], 'carriers': {}}
    actors = (panel.get('state') or {}).get('actors') or []
    names = [a.get('name', '') for a in actors]
    claims, excluded = extract_claims(panel, anchors)
    _ground_claims(claims, anchors, names)
    _enrich_claims(claims, anchors, room_m, names)
    mounts = {c.key: mount for c in claims if (mount := _mount(c.actor, c.placement, names))}
    carriers = {c.key: carrier for c in claims if (carrier := _carrier(c.actor, c.placement, names))} | mounts

    # a floater's head stays under the cabin's ceiling; a spacewalk has none
    ceiling = (panel.get('state') or {}).get('gravity') == 'weightless' and anchors.get('room_height_m')
    float_max = max(0.0, ceiling - HEAD_Z['standing'] - _CROWN_M) if ceiling else math.inf
    placed: dict[int, _Spot] = {}
    placed_name: dict[str, int] = {}
    looks: dict[int, str | None] = {}
    landmarks: dict[int, tuple[float, float]] = {}

    def placed_map() -> dict[str, _Spot]:
        return {n: placed[k] for n, k in placed_name.items() if k in placed}

    def place_claim(c: SpatialClaim) -> bool:
        if c.conflicts:
            return False
        if spot := _place(c.placement, anchors, room_m, placed_map()):
            placed[c.key] = spot
            placed_name[c.subject] = c.key
            return True
        return False

    def carrier_spot(c: SpatialClaim) -> _Spot | None:
        key = placed_name.get(carriers.get(c.key) or '')
        return placed.get(key) if key is not None else None

    def place_carried(c: SpatialClaim, carrier: _Spot) -> None:
        placed_name[c.subject] = c.key
        if c.key in mounts:
            placed[c.key] = _Spot(carrier.x, carrier.y, None, carrier.face, True,
                                  carrier.floor_m + BACK * animal_size_m(mounts[c.key])[2] - _SEATED_HIP_M)
            return
        placed[c.key] = _Spot(carrier.x + carrier.face[0] * _CARRY_REACH_M,
                              carrier.y + carrier.face[1] * _CARRY_REACH_M, carrier.anchor,
                              (carrier.face[1], -carrier.face[0]), False, carrier.floor_m + _CARRY_FLOOR_M)

    def settle_and_face(group: list[SpatialClaim]) -> None:
        """Settle everyone placed so far (a carried person moves with their carrier, not apart from them), then turn
        this group to whom or what they look at."""
        points = {c.key: [placed[c.key].x, placed[c.key].y] for c in claims
                  if c.key in placed and c.key not in carriers and not placed[c.key].past
                  and placed[c.key].aloft in ('', 'air')}
        _settle(points, anchors, room_m,
                {c.key: placed[c.key].anchor for c in claims
                 if c.key in placed and c.key not in carriers and placed[c.key].sits},
                {c.key: _level(placed[c.key].anchor, anchors) for c in claims
                 if c.key in placed and c.key not in carriers},
                {k for k, s in placed.items() if _floor(s.x, s.y, s.anchor, anchors, room_m) > HEADROOM_M})
        for c in claims:
            if c.key not in points:
                continue
            x, y = points[c.key]
            placed[c.key].x, placed[c.key].y = x, y
            placed[c.key].floor_m = _floor(x, y, placed[c.key].anchor, anchors, room_m) + placed[c.key].up_m
            height = c.placement.get('height_m')
            if isinstance(height, (int, float)) and height > 0 and not placed[c.key].floor_m and not placed[c.key].sits:
                placed[c.key].floor_m, placed[c.key].aloft = min(height, float_max), 'air'
        for c in group:
            if c.key not in placed:
                continue
            a, name, here = c.actor, c.subject, placed[c.key]
            position = a.get('position') or ''
            gaze_text = a.get('gaze_target') or ''
            said = (gaze_text or _TURNED_AWAY.sub('', position)).lower()
            mirror = next((o['id'] for o in anchors.get('objects', []) if 'mirror' in o.get('id', '')), '')
            # a person looked at, else a landmark the gaze names: facing the anchor one stands at would face the floor;
            # a gaze at oneself ('Evelin' for Evelin) is at one's reflection when the place has a mirror
            mirrored = bool(_REFLECTION.search(gaze_text) or mirror and names_person(name, gaze_text.lower()))
            others = list(dict.fromkeys(o.subject for o in claims
                                        if o.key in placed and o.key != c.key and o.subject != name))
            person = None if mirrored else person_named(said, others) or (
                gaze_text and holder_of(panel.get('state', {}), said, others))
            # 'back turned to Evelin' in the position or pose: their back is to that person, whatever the gaze says
            away = ' '.join(m[1] or m[2] for m in _TURNED_AWAY.finditer(f"{position}; {a.get('pose') or ''}"))
            shunned = person_named(away, others)
            behind = None if shunned else _gazed_anchor(away, anchors, room_m)[0]
            if shunned and shunned == person:
                person, gaze_text = None, ''
            elif gaze_text:
                shunned = None
            gazed = f"{gaze_text} {mirror if mirrored else ''}"
            point, item = (None, None) if person else _gazed_anchor(gazed, anchors, room_m)
            if behind and point == behind:
                point, item, gaze_text = None, None, ''
            elif gaze_text:
                behind = None
            # a stated gaze at nothing placed ('the ceiling', a prop on no one): the body faces whom chest_direction
            # names (WWIMF S1P8 faced away from the woman he cut); the eyeline still names nobody
            chest = None if person or shunned or behind or point or not gaze_text else person_named(
                a.get('chest_direction') or '', others)
            if point and math.dist(point, (here.x, here.y)) <= 0.5 and (
                    item.get('id') == here.anchor or walkable_floor_m(item) is not None):
                # the thing they stand on ('the [grand-staircase] top landing' from its steps): they look along it
                point, gaze = (here.x + here.face[0] * _ALONG_M, here.y + here.face[1] * _ALONG_M), None
            else:
                toward = person or chest
                target_key = placed_name.get(toward) if toward else None
                gaze = (placed[target_key].x, placed[target_key].y) if target_key is not None else point
            if here.body and not (person or chest):  # in bed looking at the ceiling, the lamp: the head stays on the
                point, gaze = None, None                # pillow (Eagan S13 turned Martin's face to his feet)
            if point:
                landmarks[c.key] = point[0] / room_m[0], point[1] / room_m[1]
            if gaze:
                here.face = _unit(gaze[0] - here.x, gaze[1] - here.y)
            elif shunned or behind:
                if shunned:
                    skey = placed_name.get(shunned)
                    bx, by = (placed[skey].x, placed[skey].y) if skey is not None else (here.x, here.y)
                else:
                    bx, by = behind
                here.face = _unit(here.x - bx, here.y - by)
            elif faced := _faced(a, anchors, room_m):  # 'her own hands': the body as the text faces it, 'facing
                here.face = _unit(faced[0] - here.x, faced[1] - here.y)  # [sand-floor]' (Sevens.07 S5P4)
            chest = None if here.seat or here.body or c.key in carriers else _chest_way(a, anchors, room_m, here.x, here.y)
            here.chest = chest if chest and _apart(chest, here.face) > _GLANCE_DEG else None
            if here.seat:
                _check_seat(here)
                here.face = _turned_from(here.seat, here.face, _SEAT_TURN_DEG)
            # a stated gaze that is no placed person (a lens, a landmark) looks at nobody, not at whoever is in line
            looks[c.key] = person or ('' if gaze or a.get('gaze_target') else None)

    # Pass 2: anchored people first, settled and facing their gaze
    anchored = [c for c in claims if not c.placement.get('target') and c.key not in carriers]
    for c in anchored:
        place_claim(c)
    settle_and_face(anchored)

    # Pass 3: dependency-ordered relative and carried claims (bounded; cycles without an anchor stay unresolved)
    attempted = {c.key for c in anchored}
    pending = [c for c in claims if c.key not in attempted]
    by_name: dict[str, list[SpatialClaim]] = {}
    for c in claims:
        by_name.setdefault(c.subject, []).append(c)

    def deps(c: SpatialClaim) -> list[int]:
        ref = carriers[c.key] if c.key in carriers else c.placement.get('target')
        if not ref:
            return []
        return [o.key for o in by_name.get(ref, ()) if o.key != c.key]

    def ready(c: SpatialClaim) -> bool:
        keys = deps(c)
        return not keys or any(k in placed for k in keys)

    max_rounds = len(claims) + 1
    for _ in range(max_rounds):
        if not pending:
            break
        ready_claims = [c for c in pending if ready(c)]
        if not ready_claims:
            break
        placed_any = []
        for c in ready_claims:
            attempted.add(c.key)
            if c.key in carriers:
                if (carrier := carrier_spot(c)) is not None:
                    place_carried(c, carrier)
                    placed_any.append(c)
                    continue
            if place_claim(c):
                placed_any.append(c)
        pending = [c for c in pending if c.key not in placed and c.key not in attempted]
        if placed_any:
            settle_and_face([c for c in placed_any if c.key not in carriers])

    # fallback for unresolved carriers/targets: use the claim's own placeable anchor, bounded
    remaining = pending
    for _ in range(max_rounds):
        if not remaining:
            break
        placed_any, still = [], []
        for c in remaining:
            if c.key in placed:
                continue
            if c.key in carriers and (carrier := carrier_spot(c)) is not None:
                place_carried(c, carrier)
                placed_any.append(c)
            elif place_claim(c):
                placed_any.append(c)
            else:
                still.append(c)
        if placed_any:
            settle_and_face([c for c in placed_any if c.key not in carriers])
        if len(still) == len(remaining):
            remaining = still
            break
        remaining = still

    settle_and_face([c for c in claims if c.key in placed and c.key not in carriers])  # gazes at people placed later
    mounts = {k: name for k, name in mounts.items() if k in placed and name in placed_name}
    for c in claims:
        if c.key in mounts:  # the animal settled after its rider mounted it
            place_carried(c, carrier_spot(c))
    face_of = {k: s.face for k, s in placed.items()}
    carried_group = [c for c in claims if c.key in carriers and c.key in placed]
    settle_and_face(carried_group)  # whom they look at; the body stays across
    carried_by = {c.key: carriers[c.key] for c in carried_group if carriers[c.key] in placed_name and c.key not in mounts}

    def posture_of(c: SpatialClaim) -> str:
        stated = stated_posture(c.actor.get('pose') or '')
        return 'lying' if c.key in carried_by else 'seated' if c.key in mounts else stated or (
            c.placement.get('posture') if c.placement.get('posture') in POSTURES else 'standing')

    # lying on the ground, not on a seat or bed (those keep their own axis) and not in someone's arms
    ground = {c.key: placed[c.key] for c in claims if c.key in placed and c.key not in carried_by
              and not placed[c.key].sits and posture_of(c) == 'lying'}
    poses = {}
    for c in claims:
        name = c.subject
        if (spot := placed.get(c.key)) is None:
            continue
        carried = carried_by.get(c.key)
        posture = posture_of(c)
        face = face_of[c.key] if carried else spot.face
        words = without_ids(f"{c.actor.get('position') or ''}; {c.actor.get('pose') or ''}")
        prone = posture == 'lying' and bool(_PRONE.search(words))
        face_down = prone and not _FACE_SHOWN.search(words) and bool(
            _FACE_DOWN.search(words) or not c.actor.get('gaze_target'))
        blind = face_down or bool(_LIMP.search(words)) and not c.actor.get('gaze_target')
        looked = '' if blind else looks.get(c.key)
        body = None
        if c.key in mounts:  # the body faces the animal's way, the head turns
            body, face = _deg(*face_of[c.key]), _turned_from(face_of[c.key], spot.face, _HEAD_TURN_DEG)
        elif c.key in ground:
            near, mate = min(((math.hypot(s.x - spot.x, s.y - spot.y), s) for k, s in ground.items() if k != c.key),
                             key=lambda t: t[0], default=(math.inf, None))
            body = (_beside(_deg(mate.x - spot.x, mate.y - spot.y)) if near <= _SIDE_BY_SIDE_M
                    else _beside(_deg(*face)) if looked else _deg(*face) if _ON_BACK.search(words) else None)
        elif spot.body and posture == 'lying':  # on a bed or sofa: along it, whatever the face turns to
            body = _deg(*spot.body)
        elif spot.chest and posture not in ('lying', 'seated'):  # a runner looks aside: the head turns, the body runs on
            body = _deg(*_turned_from(spot.face, spot.chest, _HEAD_TURN_DEG))
        # looking at nobody (the sky, eyes shut): the head lies along the body
        facing = body if body is not None and not looked and not landmarks.get(c.key) else _deg(*face)
        poses[name] = Pose(spot.x / room_m[0], spot.y / room_m[1], facing, posture, spot.anchor, c.source,
                           spot.floor_m, looked, landmarks.get(c.key), carried, face_down, prone, body, spot.past,
                           mount=mounts.get(c.key, ''), animal=animal_size_m(name), aloft=spot.aloft)
    unresolved = [c.key for c in claims if c.key not in placed]
    meta = {'claims': claims, 'excluded': excluded, 'placed': set(placed), 'unresolved': unresolved,
            'carriers': carriers}
    return poses, meta


def resolve(panel: dict, anchors: dict) -> dict[str, Pose]:
    """Character name → pose for every actor whose placement resolves; others are left out, not guessed."""
    poses, _ = _resolve_core(panel, anchors)
    return poses


# '0.6 m from Janet', '0.5m to the left of Stanton-Frelaine'
_STATED_GAP = re.compile(r'(\d+(?:\.\d+)?)\s*m(?:et(?:er|re)s?)?\s+(?:to\s+the\s+(?:left|right)\s+of|in\s+front\s+of'
                         r'|away\s+from|from|beside|behind)\s+([A-Z][\w-]+)')
_GAP_SLACK_M = 0.5  # past what a chair, a table corner or turned knees add


def spatial_conflicts(panel: dict, anchors: dict, resolved: tuple | None = None) -> list[tuple[str, str]]:
    """(subject, message) for actor spatial claims that stay unresolved or contradict exclusion cues. `resolved` is
    the blocking's own _resolve_core result, so the report is about the placement that is drawn."""
    if not _room_m(anchors):
        return []
    poses, meta = resolved or _resolve_core(panel, anchors)
    out, seen = [], set()

    def add(name: str, message: str) -> None:
        if (name, message) not in seen:
            seen.add((name, message))
            out.append((name, message))

    for c in meta['claims']:
        if c.key in meta['placed']:
            continue
        if c.conflicts:
            for name, message in c.conflicts:
                add(name, message)
            continue
        target = c.placement.get('target')
        carrier = meta['carriers'].get(c.key)
        loose = f"placement {c.placement.get('anchor') or target!r} matches no ROOM ANCHOR id and no actor placed on one"
        if target:  # enforce._position_issues' wording: the retry lists a placement it also flags once
            message = loose
        elif carrier:
            message = f'unresolved carrier [{carrier}]: carrier does not resolve to a placed person'
        elif c.placement.get('anchor'):
            message = loose
        else:
            message = 'unresolved placement: no anchor or placed target'
        add(c.subject, message)
    room_m, said = _room_m(anchors), set()
    for a in (panel.get('state') or {}).get('actors') or []:
        name = a.get('name', '')
        for gap, whom in _STATED_GAP.findall(a.get('position') or ''):
            other = person_named(whom, [n for n in poses if n != name])
            if name not in poses or not other or {name, other} in said or poses[name].rides or poses[other].rides:
                continue
            apart = math.dist(poses[name].metres(room_m), poses[other].metres(room_m))
            if apart - float(gap) > _GAP_SLACK_M:
                said.add(frozenset((name, other)))
                add(name, f"position says {gap} m from {other}, the placements put them {apart:.1f} m apart: place one "
                          f"of them by the other (target, relation, distance_m), not each at an anchor of their own")
    for a in (panel.get('state') or {}).get('actors') or []:
        name = a.get('name', '')
        position = a.get('position') or ''
        offstage, departed = _is_offstage(a), bool(_DEPARTED.search(position))
        if not (offstage or departed):
            continue
        placed = name in poses
        if departed and (placed or a.get('in_frame') is not False):
            add(name, 'is departed from the place but still given a placement in this panel')
        elif offstage and placed and not poses[name].past:
            add(name, 'is offstage while still placed in the scene')
        elif offstage and not placed and name in ((panel.get('state') or {}).get('must_show') or ()):
            add(name, 'is in must_show but stands outside the place, where no camera in it shows them')
    return out


def _carrier(actor: dict, placement: dict, names: list[str]) -> str | None:
    """Whom this actor is carried by: their placement target, else the other person their pose names. A pose that
    puts another person in the carried phrase ('Bride cradled in both arms') says this actor carries them."""
    pose = actor.get('pose') or ''
    if not _CARRIED.search(pose):
        return None
    if any(re.search(rf'\b{re.escape(n)}\b[^.;]{{0,40}}?{_CARRIED.pattern}', pose, re.I)
           for n in names if n != actor['name']):
        return None
    if (target := placement.get('target')) in names and target != actor['name']:
        return target
    return person_named(pose, [n for n in names if n != actor['name']])


def _mount(actor: dict, placement: dict, names: list[str]) -> str | None:
    """The animal actor this one rides: placed `on` it, or in its saddle by the text; not one lying across its back."""
    words = f"{actor.get('position') or ''}; {actor.get('pose') or ''}"
    if stated_posture(words) == 'lying':
        return None
    return next((n for n in names if n != actor['name'] and animal_size_m(n) and (
        placement.get('target') == n and placement.get('relation') == 'on'
        or re.search(rf'\b(?:in the saddle of|astride|riding) {re.escape(n)}\b', words, re.I))), None)


def ground_rings(scenes: list[dict], lookup) -> list[tuple]:
    """Panels whose in-frame people are placed only on each other (Sevens.07 S3P2/P3: Frelaine left of Janet, Janet
    right of Frelaine, walking off the sidewalk, no anchor in either text): nobody has a spot, no blocking, a blank
    sketch. The first of them is set at the anchor one of them held in the scene's nearest earlier panel of that
    place, in place. (scene, panel, name, anchor) for each, to log."""
    grounded = []
    for scene in scenes:
        held: dict[str, dict[str, str]] = {}  # place → name → the anchor they last stood at
        for panel in scene.get('panels', []):
            place = area_of(panel_place(panel, scene))
            actors = [a for a in panel.get('state', {}).get('actors', []) if a.get('placement')
                      and a.get('vehicle_position') not in SEATS]
            anchors = location_anchors(panel_place(panel, scene), lookup) if actors else None
            last = held.setdefault(place, {})
            if anchors:
                loose = set(ungrounded({a['name']: a['placement'] for a in actors}, anchors))
                ring = [a for a in actors if a['name'] in loose and a.get('in_frame')]
                if ring and (a := next((a for a in ring if a['name'] in last), None)):
                    a['placement'] = {**a['placement'], 'anchor': last[a['name']], 'relation': 'at', 'target': '',
                                      'distance_m': 0}
                    grounded.append((scene.get('scene_id'), panel.get('panel_index'), a['name'], last[a['name']]))
            for a in actors:
                if (anchor := a['placement'].get('anchor')) and anchors and match_anchor(anchor, anchors):
                    last[a['name']] = anchor
    return grounded


def _going(pose: Pose, anchors: dict, room_m) -> float:
    """The way someone goes, in degrees: their path's, else their body's (_way), not a glance's."""
    chest = math.sin(math.radians(pose.axis_deg)), -math.cos(math.radians(pose.axis_deg))
    return _deg(*_way(_Spot(*pose.metres(room_m), None, chest, False), _TRAIL_M, anchors, room_m))


_SIDED = ('behind', 'in-front-of', 'beside')  # relations that leave the side open


def keep_sides(scenes: list[dict], lookup) -> None:
    """How far off someone's line people were stays so in the next panels, in place: `placement.aside`, the metres from
    the target to this person when the two were last placed, turned into another place with the way the target goes
    (`_going`). Each panel chose a side anew: Harry left of Boz on the woods' path, right of him by the house (Prize-v2
    S1P1, S1P3)."""
    last: dict[tuple[str, str], tuple[str, tuple[float, float], float]] = {}  # (who, of whom) → place, offset, way of whom
    for scene in scenes:
        for panel in scene.get('panels', []):
            ref = panel_place(panel, scene)
            placed = [a for a in panel.get('state', {}).get('actors', []) if a.get('placement')]
            for a in placed:
                a['placement'].pop('aside', None)
            sided = [a for a in placed if a['placement'].get('target') and a['placement'].get('relation') in _SIDED]
            if not (anchors := location_anchors(ref, lookup)):
                continue
            poses, place, room_m = resolve(panel, anchors), area_of(ref), _room_m(anchors)
            for a in sided:
                name, target = a.get('name'), a['placement']['target']
                if target in poses and (name, target) in last:
                    was, (dx, dy), went = last[name, target]
                    turn = 0.0 if was == place else math.radians(_going(poses[target], anchors, room_m) - went)
                    a['placement']['aside'] = [round(dx * math.cos(turn) - dy * math.sin(turn), 2),
                                               round(dx * math.sin(turn) + dy * math.cos(turn), 2)]
            if any('aside' in a['placement'] for a in sided):
                poses = resolve(panel, anchors)
            at = {n: p.metres(room_m) for n, p in poses.items() if not p.past}
            last |= {(n, m): (place, (x - at[m][0], y - at[m][1]), _going(poses[m], anchors, room_m))
                     for n, (x, y) in at.items() for m in at if m != n}


def coverage(scenes: list[dict], lookup) -> dict:
    """In-frame actors placed, by source, over panels whose location has anchors."""
    stats = {'panels': 0, 'in_frame': 0, 'placed': 0, 'placement': 0, 'text': 0, 'unresolved': []}
    for scene in scenes:
        for panel in scene.get('panels', []):
            anchors = location_anchors(panel_place(panel, scene), lookup)
            if not anchors:
                continue
            stats['panels'] += 1
            poses = resolve(panel, anchors)
            for a in panel.get('state', {}).get('actors', []):
                if not a.get('in_frame'):
                    continue
                stats['in_frame'] += 1
                pose = poses.get(a.get('name'))
                if pose:
                    stats['placed'] += 1
                    stats[pose.source] += 1
                else:
                    stats['unresolved'].append((scene.get('scene_id'), panel.get('panel_index'), a.get('name'),
                                                (a.get('position') or '')[:80]))
    return stats


ACTIVE_VIEWS = ('View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite')  # never View-Primary: it is truth


def active_stations(scenes: list[dict], lookup, rendered) -> dict[str, dict[str, list | None]]:
    """Per outdoor place on the ground, a station (view_geometry.active_station) for each derived view not yet
    rendered (rendered(name) False), framing where the story's panels there show people: each in-frame actor's
    resolved pos, else their placement anchor's middle (a 12 m counter's footprint would frame the whole frontage);
    None where the default station serves. A rendered view keeps its camera, so its image and the blocking agree."""
    spots: dict[str, list] = {}
    for scene in scenes:
        for panel in scene.get('panels', []):
            for actor in (panel.get('state') or {}).get('actors', []):
                if not actor.get('in_frame'):
                    continue
                pos, anchor = actor.get('pos'), (actor.get('placement') or {}).get('anchor')
                spots.setdefault(area_of(panel_place(panel, scene)), []).append(
                    (pos['x'], pos['y']) if isinstance(pos, dict) and {'x', 'y'} <= pos.keys() else anchor)
    out = {}
    for base, placed in spots.items():
        anchors = (lookup(f'{base}-View-Primary') or {}).get('anchor_points')
        if not anchors or not (room := _room_m(anchors)) or rooftop(base) or anchors.get('station_level_m'):
            continue
        by_id = {a.get('id'): a for a in [*anchors.get('objects', []), *anchors.get('zones', [])]}
        points = [(x * room[0], y * room[1]) for x, y in (
            spot if isinstance(spot, tuple) else (float(by_id[spot].get('x', 0.5)), float(by_id[spot].get('y', 0.5)))
            for spot in placed if isinstance(spot, tuple) or spot in by_id)]
        if not points:
            continue
        xs, ys = zip(*points)
        views = {s: active_station(s, anchors, (min(xs), min(ys), max(xs), max(ys))) for s in ACTIVE_VIEWS
                 if lookup(f'{base}-{s}') and not rendered(f'{base}-{s}')}
        if views:
            out[base] = {s: list(v) if v else None for s, v in views.items()}
    return out
