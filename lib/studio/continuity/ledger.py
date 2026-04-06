"""Story state ledger: where each character is, panel to panel and scene to scene, checked in code.

The LLM decides what changes; this module flags what changed without a reason.
A place is an area (location ref without its view suffix), a vehicle seat and/or a [room-anchor].
"""
import logging
import math
import re
from dataclasses import dataclass

from lib.core.prompts import MEDIA
from lib.core.utils import ANCHOR, VIEW_SUFFIX, detour, timeline  # ANCHOR re-exported for callers
from lib.studio.geometry.positions import seating
from lib.studio.geometry.rooms.raised_stations import raised_name
from lib.studio.geometry.rooms.room_geometry import rebased
from lib.studio.geometry.vehicles.seats import SEATS, infer_seat, vehicle_kind

logger = logging.getLogger(__name__)
_WARNED_RAISED: set[str] = set()

_CABIN = (*SEATS, 'cargo', 'trunk', 'outside')

PLACE_TYPES = frozenset({'room', 'vehicle', 'outdoor', 'location'})  # ref types, any case (text casting)
# 'P4 [narrative | WS | Dzhukich-Office]': the place a scene_instructions panel beat is in
BEAT_PLACE = re.compile(r'\bP\d+\s*\[[^\]|]*\|[^\]|]*\|\s*([^\]|]+?)\s*\]')
# 'ride inside the suburban train carriage streaking along …': what follows names the vehicle people are in
_RIDING = re.compile(r'\b(?:inside|aboard|riding in|rides? in|seated in|sits? in|in the moving'
                     r'|(?:behind|through|at) (?:the |a |its )?(?:[\w-]+ )?windows? of)\b([^.;,|]{1,60})', re.I)
_CARRYING = re.compile(r'([^.;,|]{1,60}?)\s+carrying\s+(?=[A-Z])')  # 'the tram carrying Dima pulls past'
# where a scene's opening ends: its second panel beat, or the old '||' beat separator (Sevens S4.1 P4 'Janet is half
# inside the cab' at the curb is the scene's last beat, not where its people are)
_AFTER_OPENING = re.compile(r'\|\||^\s*P(?!1\b)\d+\s*\[', re.M)
_MOVE = re.compile(
    r'\b(?:mov|walk|step|cross|climb|scrambl|slid|lung|enter|exit|crawl|jump|approach|retreat|return|leav|arriv|'
    r'switch|scoot|shift|yank|shov|dash|rush|kneel|duck|drag|pull|push|throw|descend|ascend)\w*'
    r'|\b(?:go|goes|going|went) (?:down|up)\b'
    r'|\b(?:get|gets|got|sit|sits|sat|stand|stands|stood|rise|rises|rose|run|runs|ran|fall|falls|fell|thrown|knelt)\b',
    re.I)
_WARDROBE = re.compile(r'\b(?:puts? on|takes? off|took off|remov\w*|chang\w*|dress\w*|undress\w*|wrap\w*|strip\w*'
                       r'|unpin\w*|hairpins?|loosen\w*|untie\w*|undo\w*|undid|cuts?\b|cutting|slic\w*|rips?\b|ripped|ripping)', re.I)


@dataclass(frozen=True)
class Place:
    area: str
    seat: str | None
    anchor: str | None
    look: str
    xy: tuple[float, float] | None = None   # metres, from a resolved pos
    end: str | None = None  # the anchor the end of their seat is toward ('the end toward [entrance-door]')
    storey: int | None = None  # a stairwell's storey (prompts.STOREYS)


@dataclass(frozen=True)
class Issue:
    scene_id: object
    panel_index: object
    character: str
    message: str

    def __str__(self) -> str:
        where = f'P{self.panel_index}' if isinstance(self.panel_index, int) else self.panel_index
        return f'S{self.scene_id} {where} {self.character}: {self.message}'


def vehicle_names(character_info: dict) -> set[str]:
    return {area_of(name) for name, info in character_info.items() if info.get('type') == 'Vehicle'}


def area_of(location_ref: str) -> str:
    return VIEW_SUFFIX.sub('', location_ref or '')


ENVIRONMENTS = ('single', 'complex', 'area', 'crosscut', 'route')


def environment_kind(scene: dict | None) -> str:
    """The scene's environment kind; a scene without one (old metadata) is single."""
    kind = ((scene or {}).get('environment') or {}).get('kind') or 'single'
    return kind if kind in ENVIRONMENTS else 'single'


def scene_places(scene: dict | None) -> list[str]:
    """The places a scene may cut between: its location, then its environment's places; [location] when single."""
    location = (scene or {}).get('location') or ''
    if environment_kind(scene) == 'single':
        return [location] if location else []
    listed = ((scene or {}).get('environment') or {}).get('places') or []
    return list(dict.fromkeys(p for p in [location, *listed] if p))


def street_turns(scene: dict | None) -> list[tuple[str, str, str]]:
    """A route's corners, (from, to, turn): the far end of `from` meets the near end of `to`, `turn` taken on the way."""
    env = (scene or {}).get('environment') or {}
    return list(dict.fromkeys((area_of(t.get('from')), area_of(t.get('to')), t.get('turn') or '')
                              for t in env.get('turns') or [])) if environment_kind(scene) == 'route' else []


def panel_place(panel: dict, scene: dict | None = None) -> str:
    """The panel's place ref: its first location_references, else Pass 1A's state.place, else the scene's location."""
    refs = panel.get('location_references') or []
    return refs[0] if refs else ((panel.get('state') or {}).get('place') or (scene or {}).get('location') or '')


def location_anchors(location_ref: str, lookup) -> dict | None:
    """anchor_points shared by every view of the location (rooms: entrance view, outdoor: primary view), rebased; a
    room's say `indoor`."""
    base = area_of(location_ref)
    for suffix in ('-View-From-Entrance', '-View-Primary'):
        info = lookup(f'{base}{suffix}') or {}
        anchors = info.get('anchor_points')
        if anchors and _room_m(anchors):
            if base not in _WARNED_RAISED and raised_name(base, anchors):
                _WARNED_RAISED.add(base)
                logger.warning(f'  ⚠️  {base}: raised station without station_level_m, drawn level with the ground; '
                               f're-run room-plan ROOMS={base} FORCE=1')
            return {**rebased(anchors), **({'indoor': True} if suffix == '-View-From-Entrance' else {})}
    return None


def anchor_ids(refs: dict) -> dict[str, set[str]]:
    """{place: its anchor ids} for every room and outdoor place among refs."""
    return {p: {i['id'] for i in (*a.get('objects', []), *a.get('zones', [])) if i.get('id')}
            for p in {area_of(n) for n, info in refs.items() if (info.get('type') or '').lower() in PLACE_TYPES}
            if (a := location_anchors(p, refs.get))}


def _room_m(anchors: dict):
    room = anchors.get('room_m')
    return room if isinstance(room, (list, tuple)) and len(room) == 2 and min(room) > 0 else None


def terrain(ref: str, lookup) -> tuple[bool, str]:
    """(ground, medium) of the place a view ref or place name belongs to: its own card's, else its View-Primary's
    (casting copies them to every view); a street's (True, 'air') for any other place."""
    info = (lookup(ref) if ref else None) or lookup(f'{area_of(ref)}-View-Primary') or {}
    return info.get('ground') is not False, info.get('medium') if info.get('medium') in MEDIA else 'air'


SAME_PLACE_M = 1.0  # a declared spot and the seat or spot at it: Doppelganger S1 declared head-of-table-zone, the
                    # panel sat them in executive-chair-head 0.6 m off — one place, not a move


def _anchor_xy(anchors: dict | None, anchor_id: str | None) -> tuple[float, float] | None:
    if not (anchors and anchor_id and (room := _room_m(anchors))):
        return None
    items = (anchors.get('objects') or []) + (anchors.get('zones') or [])
    item = next((o for o in items if o.get('id') == anchor_id), None)
    return (float(item.get('x', 0.5)) * room[0], float(item.get('y', 0.5)) * room[1]) if item else None


def same_spot(declared: str, have: Place, anchors: dict | None) -> bool:
    """`have` is at the declared anchor: by id, or within SAME_PLACE_M of its point (their resolved position, else
    their own anchor's point)."""
    if have.anchor == declared:
        return True
    here = _anchor_xy(anchors, declared)
    there = have.xy or _anchor_xy(anchors, have.anchor)
    return bool(here and there) and math.dist(here, there) <= SAME_PLACE_M


def stairwell(place: str, lookup) -> bool:
    """A place cast from the stairwell template: one storey drawn for all of them (prompts.STOREYS)."""
    return (lookup(f'{area_of(place)}-View-From-Entrance') or {}).get('template') == 'stairwell'


def places(panel: dict, scene: dict | None = None) -> dict[str, Place]:
    """Character name → place in this panel."""
    area = area_of(panel_place(panel, scene))
    storey = s if isinstance(s := panel.get('state', {}).get('storey'), int) else None
    out = {}
    for a in panel.get('state', {}).get('actors', []):
        explicit = a.get('vehicle_position')
        position = a.get('position') or ''
        anchor = ANCHOR.search(position)
        seat = explicit if explicit in _CABIN else infer_seat(explicit if explicit else position)
        pos = a.get('pos') or {}
        xy = (pos['x_m'], pos['y_m']) if 'x_m' in pos else None
        out[a.get('name', '')] = Place(area, seat, pos.get('anchor') or (anchor[1] if anchor else None),
                                       a.get('visual_ref') or '', xy, seating.end_anchor(position), storey)
    return out


def _actor_text(panel: dict, name: str) -> str:
    actor = next((a for a in panel.get('state', {}).get('actors', []) if a.get('name') == name), {})
    return f"{panel.get('motion_action', '')} {actor.get('motion_action', '')} {actor.get('pose', '')}"


MOVE_M = 0.6  # a resolved position shift beyond this is a move


def _end(place: Place, anchors: dict | None) -> object:
    """The end of their seat they are at: its side along the seat when the anchors measure it, else the end's id."""
    items = {o.get('id'): o for o in (anchors or {}).get('objects') or []}
    item, end = items.get(place.anchor), items.get(place.end) or next(
        (z for z in (anchors or {}).get('zones') or [] if z.get('id') == place.end), None)
    if item and end and (front := seating.facing(item)) and (room := _room_m(anchors)):
        return seating.toward(seating.row(front), seating.point(item, room), seating.point(end, room)) or place.end
    return place.end


def _moved(a: Place, b: Place, anchors: dict | None = None) -> str | None:
    if a.seat and b.seat and a.seat != b.seat:
        return f'seat {a.seat} → {b.seat}'
    if a.area == b.area and a.anchor and a.anchor == b.anchor and a.end and b.end \
            and _end(a, anchors) != _end(b, anchors):  # Learning S5→S6: Martin and Daphne swapped sofa ends
        return f'from the [{a.end}] end of [{a.anchor}] to the [{b.end}] end'
    if a.area == b.area and a.xy and b.xy:
        dist = math.dist(a.xy, b.xy)
        return f'{dist:.1f} m' if dist > MOVE_M else None
    if a.area == b.area and a.anchor and b.anchor and not same_spot(a.anchor, b, anchors):
        return f'[{a.anchor}] → [{b.anchor}]'
    return None


def _changed_look(a: Place, b: Place) -> bool:
    return bool(a.look and b.look and a.look != b.look)


def end_look(panel: dict, actor: dict) -> str | None:
    """The look the panel's action leaves them in, when it changes (prompts.PANEL_MOMENTS): 'takes the wound into
    Frelaine-Wounded', 'transforms into Boris-Werewolf'. Back 'into Boris' counts in their own motion_action only: the
    panel's may crash someone into him. Another actor's name is no look ('Gang' runs into 'Gang-Boy')."""
    if not (name := actor.get('name')):
        return None
    own, opening = actor.get('motion_action') or '', actor.get('visual_ref') or name
    base = rf'\binto\s+({re.escape(name)}(?:-\w+)'
    looks = re.findall(rf'{base}*)', own) or re.findall(rf'{base}+)', panel.get('motion_action') or '')
    others = {a.get('name') for a in (panel.get('state') or {}).get('actors') or []} - {name}
    return looks[-1] if looks and looks[-1] not in {opening, *others} else None


def _end_look(panel: dict, name: str) -> str | None:
    return next((end_look(panel, a) for a in (panel.get('state') or {}).get('actors') or [] if a.get('name') == name), None)


def _changes_look(panel: dict, name: str, look: str) -> bool:
    """The panel's action changes their look to `look`, or by a wardrobe word: visual_ref is its opening frame, the
    new look shows after it."""
    return _end_look(panel, name) == look or bool(_WARDROBE.search(_actor_text(panel, name)))


def _anchors_of(scene: dict, lookup):
    """area → its anchor_points (the scene's location's for an area without its own), cached per call."""
    cache: dict[str, dict | None] = {}

    def get(area: str) -> dict | None:
        if lookup and area not in cache:
            cache[area] = location_anchors(area, lookup) or location_anchors(scene.get('location', ''), lookup)
        return cache.get(area)
    return get


def panel_issues(panels: list[dict], scene: dict, lookup=None) -> list[Issue]:
    """Consecutive panels: a move or a wardrobe change needs a reason in motion_action/pose; with `lookup` (ref name →
    JSON), a zone and the seat at it are one place (same_spot). In a scene of several places a person is compared with
    their last panel, in metres only within one place; going to another place needs a move too."""
    anchors = _anchors_of(scene, lookup)
    several = len(scene_places(scene)) > 1
    issues = []
    sid = scene.get('scene_id', scene.get('scene_local_id'))
    seen: dict[str, tuple[dict, Place]] = {}
    for cur in sorted(panels, key=lambda p: p.get('panel_index', 0)):
        after = places(cur, scene)
        skipped = (cur.get('state') or {}).get('time_cut')  # the next act of a show: moved off screen, no move owed
        for name, now in after.items():
            if name not in seen:
                continue
            prev, was = seen[name]
            why = _actor_text(prev, name) + _actor_text(cur, name)
            if skipped or _MOVE.search(why):
                pass
            elif several and was.area != now.area:
                issues.append(Issue(sid, cur.get('panel_index'), name,
                                    f'goes from {was.area} to {now.area} with no move in motion_action'))
            elif None not in (was.storey, now.storey) and was.storey != now.storey:
                issues.append(Issue(sid, cur.get('panel_index'), name,
                                    f'goes from storey {was.storey} to {now.storey} with no move in motion_action'))
            elif move := _moved(was, now, anchors(now.area)):
                issues.append(Issue(sid, cur.get('panel_index'), name, f'moves {move} with no move in motion_action'))
            turned = _end_look(prev, name)
            if turned and now.look and now.look != turned and not skipped:
                issues.append(Issue(sid, cur.get('panel_index'), name, f"panel {prev.get('panel_index')} turns them into "
                                    f'{turned}, but visual_ref is {now.look}: the new look stays until the action changes it'))
            elif _changed_look(was, now) and now.look != turned and not _WARDROBE.search(why):
                issues.append(Issue(sid, cur.get('panel_index'), name,
                                    f"wardrobe {was.look} → {now.look} with no change in the action: name it in panel "
                                    f"{prev.get('panel_index')}'s motion_action, 'into {now.look}'"))
        seen = (seen if several else {}) | {n: (cur, p) for n, p in after.items()}
    return issues


def _vehicle_in_play(panel: dict, scene: dict | None, vehicle: str) -> bool:
    text = ' '.join(a.get('position') or '' for a in panel.get('state', {}).get('actors', []))
    return vehicle.lower() in f"{area_of((panel.get('location_references') or [''])[0])} {text}".lower() or \
        any(p.seat in SEATS for p in places(panel, scene).values())


def boundary_issues(prev_last: dict, prev_scene: dict | None, first: dict, scene: dict,
                    vehicles: set[str] = frozenset(), lookup=None) -> list[Issue]:
    """Previous scene's last panel → this scene's first panel, unless the scene declares a cut in time or place."""
    if scene.get('transition_in', 'continuous') != 'continuous':
        return []
    sid, pid = scene.get('scene_id', scene.get('scene_local_id')), first.get('panel_index')
    before, after = places(prev_last, prev_scene), places(first, scene)
    issues = []
    for name, now in after.items():
        was = before.get(name)
        if was:
            if was.seat in SEATS and now.seat in SEATS and was.seat != now.seat:
                issues.append(Issue(sid, pid, name, f'previous scene ends in seat {was.seat}, this one starts in {now.seat}'))
            elif not (was.seat or now.seat) and (move := _moved(was, now, _anchors_of(scene, lookup)(now.area))):
                issues.append(Issue(sid, pid, name, f'moves {move} across a continuous cut'))
            if _changed_look(was, now) and not _changes_look(prev_last, name, now.look):
                issues.append(Issue(sid, pid, name, f'wardrobe {was.look} → {now.look} across a continuous cut'))
        elif now.seat in SEATS:
            position = next((a.get('position') or '' for a in first.get('state', {}).get('actors', [])
                             if a.get('name') == name), '')
            vehicle = next((v for v in vehicles if v.lower() in f'{now.area} {position}'.lower()), now.area)
            if _vehicle_in_play(prev_last, prev_scene, vehicle):
                issues.append(Issue(sid, pid, name, f'seated ({now.seat}) at scene start but absent when the '
                                                    f'previous scene ended with {vehicle} in play'))
    return issues


def check(scenes: list[dict], vehicles: set[str] = frozenset()) -> list[Issue]:
    issues = []
    last: dict[str, tuple] = {}  # timeline → its last scene and panel: a detour chains to itself, the present to it
    for scene in scenes:
        panels = sorted(scene.get('panels', []), key=lambda p: p.get('panel_index', 0))
        if not panels:
            continue
        issues += panel_issues(panels, scene)
        if prev := last.get(line := timeline(scene)):
            issues += boundary_issues(prev[1], prev[0], panels[0], scene, vehicles)
        last[line] = (scene, panels[-1])
    return issues


def declared_issues(panels: list[dict], scene_spec: dict, lookup=None) -> list[Issue]:
    """Generated panels against the screenplay's entry_state (first panel) and exit_state (last panel); with `lookup`
    (ref name → JSON), a place is matched in metres (same_spot)."""
    if not panels:
        return []
    anchors = _anchors_of(scene_spec, lookup)
    ordered = sorted(panels, key=lambda p: p.get('panel_index', 0))
    sid = scene_spec.get('scene_local_id')
    issues = []
    for key, panel in (('entry_state', ordered[0]), ('exit_state', ordered[-1])):
        got = places(panel, scene_spec)
        for item in scene_spec.get(key) or []:
            want = item.get('vehicle_position')
            have = got.get(item.get('character', ''))
            if not have:
                continue
            if want in SEATS and have.seat and have.seat != want:
                issues.append(Issue(sid, panel.get('panel_index'), item['character'],
                                    f'{key} declares seat {want}, panel has {have.seat}'))
            place = (item.get('place') or '').strip()
            if ANCHOR.fullmatch(f'[{place}]') and have.anchor and not same_spot(place, have, anchors(have.area)):
                issues.append(Issue(sid, panel.get('panel_index'), item['character'],
                                    f'{key} declares place {place}, panel has {have.anchor}'))
            if item.get('visual_ref') and have.look and have.look != item['visual_ref'] \
                    and not (key == 'exit_state' and _changes_look(panel, item['character'], item['visual_ref'])):
                issues.append(Issue(sid, panel.get('panel_index'), item['character'],
                                    f"{key} declares wardrobe {item['visual_ref']}, panel has {have.look}"))
    return issues


def _setting_issue(scene: dict, kinds: dict[str, str], complexes: dict[str, str] | None = None) -> str | None:
    """A scene whose panel beats leave its environment. A single-place scene: two places that are no vehicle (a car
    intercuts with the street it drives), or a scene in a vehicle cutting to a room (Lincor EP2: the ship in orbit,
    landing, then the admiral's office, one scene). A scene of several places names only them, and they fit its kind
    (_environment_issue)."""
    tags = BEAT_PLACE.findall(scene.get('scene_instructions') or '')
    beats = [p for p in dict.fromkeys(area_of(t).lower() for t in tags) if p in kinds]
    if environment_kind(scene) != 'single':
        own = {area_of(p).lower() for p in scene_places(scene)}
        if outside := [p for p in beats if p not in own]:
            return (f"panel beats name {', '.join(outside)}, outside the scene's environment places "
                    f"({', '.join(scene_places(scene))}): add them to environment.places or start a new scene")
        return _environment_issue(scene, kinds, complexes or {})
    home = area_of(scene.get('location') or '').lower()
    grounds = [p for p in beats if kinds[p] != 'vehicle']
    if len(grounds) > 1 or kinds.get(home) == 'vehicle' and any(kinds[p] == 'room' for p in grounds):
        return (f"one scene spans {', '.join(beats)}: a single-place scene is one place and one time; declare an "
                "environment (complex, area, crosscut or route) or start a new scene at each change of place")
    return None


def _story_car_issues(scene: dict, sid: str, cars: set[str]) -> list[Issue]:
    """A scene whose panel ACTION shows a story vehicle (one some scene is set in) that is no place of it: the sketch
    and the renders get no car (Sevens S5.2: 'a cab waits at the curb', Frelaine at its open door, a single street)."""
    own = {area_of(p).lower() for p in scene_places(scene)}
    actions = ' '.join(re.findall(r'ACTION:([^\n]*)', scene.get('scene_instructions') or ''))
    return [Issue(sid, 'scene', car, f"the panels show {car}, a vehicle of the story, but it is no place of this "
                                     f"scene: make the environment an area of {scene.get('location') or 'its place'} "
                                     f"and {car}")
            for car in sorted(cars) if car.lower() not in own and _named(car, actions)]


_THROUGH_GLASS = re.compile(r"\bthrough (?:the |its |his |her |a )?(?:[\w’'-]+ ){0,2}(?:window|windshield|windscreen|glass)",
                            re.I)


def _window_issues(scene: dict, sid: str, kinds: dict[str, str]) -> list[Issue]:
    """A scene in a car alone that shows the world through its glass (Sevens.07 S1.1: Janet at her cafe table through
    the cab's window, the cab single): the street is never built behind the glass (street_cars.with_street)."""
    places = scene_places(scene)
    text = ' '.join([scene.get('initial_disposition') or '',
                     *re.findall(r'ACTION:([^\n]*)', scene.get('scene_instructions') or '')])
    if len(places) == 1 and kinds.get(area_of(places[0]).lower()) == 'vehicle' and (seen := _THROUGH_GLASS.search(text)):
        return [Issue(sid, 'scene', places[0], f"the panels show what is seen '{seen[0]}', but {places[0]} is the "
                                               "scene's only place: make the environment an area of it and the place "
                                               "outside, by its reference name")]
    return []


def _named(name: str, text: str) -> bool:
    """A ref name in prose, its hyphens as hyphens or spaces: 'Cab' in 'a cab waits', 'Stanton-Frelaine' in 'Stanton
    Frelaine'."""
    return bool(re.search(rf"(?<![\w-]){'[- ]'.join(map(re.escape, name.split('-')))}s?(?![\w-])", text, re.I))


def _state_issues(scene: dict, sid: str, people: list[str]) -> list[Issue]:
    """An empty entry_state or exit_state of a scene whose disposition places a character of the cast: nothing
    carries their seat, place and look across the cut (Sevens.07: every scene's states empty). An empty street or
    ruin keeps empty states."""
    if not any(_named(n, scene.get('initial_disposition') or '') for n in people):
        return []
    return [Issue(sid, key.removesuffix('_state'), '', f"{key} is empty: list every character on screen at the "
                                                         f"scene's {'start' if key == 'entry_state' else 'end'}, "
                                                         "with place, vehicle_position and visual_ref")
            for key in ('entry_state', 'exit_state') if key in scene and not scene[key]]


def _spot_issues(scene: dict, sid: str, spots: dict[str, set[str]]) -> list[Issue]:
    """An entry spot that is an anchor of a place the scene has not got: the person stands elsewhere (Sevens S4.1:
    Janet at the cafe's f-janets-table in a Cab-only scene, seen through its window). An exit spot may be elsewhere:
    getting out of a taxi onto the sidewalk ends a car scene."""
    own = {area_of(p).lower() for p in scene_places(scene)}
    here = set().union(*(spots.get(p, set()) for p in own))
    issues = []
    for item in scene.get('entry_state') or []:
        spot = (item.get('place') or '').strip() if isinstance(item, dict) else ''
        if spot and spot not in here and (away := next((p for p, ids in spots.items() if spot in ids), None)):
            issues.append(Issue(sid, 'entry', item.get('character', ''),
                                f"starts at {spot}, a spot of {away}, which is no place of this scene: someone seen "
                                "from here in another place (through a window, across a street) makes the "
                                "environment an area of both places; else place them in this scene's place"))
    return issues


def _interior(place: str, kinds: dict[str, str]) -> bool:
    """A room, or a vehicle named bare (its cabin); a vehicle's Exterior and an outdoor place are no interior."""
    return not place.endswith('-Exterior') and kinds.get(area_of(place).lower()) in ('room', 'vehicle')


def _environment_issue(scene: dict, kinds: dict[str, str], complexes: dict[str, str]) -> str | None:
    """complex: every place is one building or vessel (one `complex` in their refs, or all named under one vehicle);
    area: at most one interior, the rest open places or Exteriors; crosscut: two places or more; route: each open place
    after the first is reached by a turn from another."""
    kind, places = environment_kind(scene), scene_places(scene)
    areas = [area_of(p).lower() for p in places]
    if kind == 'complex':
        shared = {complexes.get(a) for a in areas}
        vehicles = [v for v, k in kinds.items() if k == 'vehicle']
        under = any(all(a == v or a.startswith(f'{v}-') for a in areas) for v in vehicles)
        if len(places) < 2 or not (len(shared) == 1 and None not in shared or under):
            return (f"environment complex: {', '.join(places)} are not rooms of one building or vessel (their refs "
                    "share no complex): use area, crosscut, or one scene per place")
    elif kind == 'area':
        if len(inside := [p for p in places if _interior(p, kinds)]) > 1:
            return (f"environment area: {', '.join(inside)} are {len(inside)} interiors; an area is open places in "
                    "sight of each other plus at most one interior people watch from or ride in")
    elif kind == 'route':
        turns = [(a.lower(), b.lower()) for a, b, _ in street_turns(scene)]
        if strays := [p for pair in turns for p in pair if kinds.get(p, 'outdoor') != 'outdoor' or p not in areas]:
            return f"environment route: turns name {', '.join(strays)}, no Outdoor place among environment.places"
        streets = [a for a in dict.fromkeys(areas) if kinds.get(a, 'outdoor') == 'outdoor' and not a.endswith('-exterior')]
        joined = set(streets[:1])
        while more := {p for pair in turns if joined & {*pair} for p in pair} - joined:
            joined |= more
        if apart := [s for s in streets if s not in joined]:
            return (f"environment route: no turn leads to {', '.join(apart)}: give environment.turns the corner between "
                    "it and the street people come from")
    elif kind == 'crosscut' and len(places) < 2:
        return f"environment crosscut: only {', '.join(places)}; a cross-cut is two places or more"
    return None


def _rider_issue(scene: dict, kinds: dict[str, str]) -> str | None:
    """An outdoor scene whose opening disposition puts people inside a vehicle (Doppelganger EP2: Dima and Kolya
    seated in the carriage, the scene set in the tunnel it enters; the blocking sat them on the rails), or behind its
    window (the platform scene before it: a drunk shouting at 'Dima … behind the side window of the moving
    carriage', the story told from inside), or whose entry_state seats someone (Sevens S1: 'Cab-Driver' as driver in
    a street-only scene; the blocking sat him on the asphalt, no cab drawn)."""
    if kinds.get(area_of(scene.get('location') or '').lower()) != 'outdoor' \
            or any(_interior(p, kinds) for p in scene_places(scene)):  # an area scene with the cabin they ride in
        return None
    if seated := next((i for i in scene.get('entry_state') or [] if i.get('vehicle_position') in SEATS), None):
        return (f"{scene['location']} is outdoors, but entry_state seats {seated.get('character')} "
                f"({seated['vehicle_position']}) in a vehicle that is no place of the scene: a scene is set where its "
                "people are — set it in that vehicle's interior, the street an area with it, or seat no one")
    opening = f"{scene.get('initial_disposition') or ''} {_AFTER_OPENING.split(scene.get('scene_instructions') or '', 1)[0]}"
    rides = [m.group(0).rsplit(' ', 1)[0] for m in _RIDING.finditer(opening) if vehicle_kind(m.group(1))]
    rides += [m.group(0).strip() for m in _CARRYING.finditer(opening) if vehicle_kind(m.group(1))]
    if rides:
        return (f"{scene['location']} is outdoors, but its people are '{rides[0]} …': a scene is set where its people "
                "are — set it in that vehicle's interior, the passing place seen through its windows")
    return None


_PARAGRAPH_MIN = 120  # a paragraph this long found again in another episode was copied, not quoted


def _paragraphs(text: str) -> list[str]:
    """Runs of whole sentences at least _PARAGRAPH_MIN long, one starting at each sentence (whitespace folded):
    a copied paragraph shares them wherever the line breaks fell."""
    sentences = [x for x in re.split(r'(?<=[.!?…»])\s+', ' '.join((text or '').split())) if x]
    runs = []
    for i in range(len(sentences)):
        run = ''
        for x in sentences[i:]:
            run = f'{run} {x}'.strip()
            if len(run) >= _PARAGRAPH_MIN:
                runs.append(run)
                break
    return runs


def _repeated_narrative(episodes: list) -> list[Issue]:
    """An episode's raw_narrative holding a paragraph of an earlier episode's: each episode covers its own stretch of
    the source (CRAB EP5 opened its own text and ended with EP4's last paragraph, then wrote a finale on it)."""
    issues, seen = [], {}
    for ep in episodes:
        for para in _paragraphs(ep.get('raw_narrative') or ''):
            if (owner := seen.get(para)) is not None and owner != ep.get('episode_id'):
                issues.append(Issue(ep.get('episode_id'), 'episode', '',
                                    f"raw_narrative repeats a paragraph of episode {owner} ('{para[:60]}…'): copy only "
                                    "this episode's own stretch of the source, verbatim, no paragraph twice"))
                break
            seen.setdefault(para, ep.get('episode_id'))
    return issues


def screenplay_issues(screenplay: dict, refs: dict | None = None, detour_ids: set[str] | None = None) -> list[Issue]:
    """Declared exit_state of each scene → entry_state of the next continuous scene of its timeline
    (`utils.timeline`): a detour chains to its own earlier scenes, the present resumes from its own. A pov episode names its pov_character; visual_continuity_rules are not
    cut off before their CHARACTER STATE LEDGER. With refs, a scene stays in its environment (_setting_issue). With
    detour_ids (the bible's), a detour scene names one of them in detour_id: a flashback the book does not tell is
    invented."""
    lines: dict[str, list] = {}  # each timeline's scenes in order: a detour is checked against its own scenes
    for ep in screenplay.get('episodes', []):
        for s in ep.get('scenes', []):
            lines.setdefault(timeline(s), []).append((ep.get('episode_id'), s))
    issues = []
    for ep in screenplay.get('episodes', []):
        if ep.get('episode_type') == 'pov' and not (ep.get('pov_character') or '').strip():
            issues.append(Issue(ep.get('episode_id'), 'episode', '', 'episode_type pov names no pov_character'))
        rules = ep.get('visual_continuity_rules') or ''
        if 'ACTIVE LIGHTING:' in rules and 'CHARACTER STATE LEDGER:' not in rules:
            issues.append(Issue(ep.get('episode_id'), 'episode', '', 'visual_continuity_rules is cut off before its '
                                                                     'CHARACTER STATE LEDGER: write every section'))
    issues += _repeated_narrative(screenplay.get('episodes', []))
    for ep in screenplay.get('episodes', []):
        for scene in ep.get('scenes', []):
            listed = (scene.get('environment') or {}).get('places') or []
            if 'location' in scene and (not (scene['location'] or '').strip()
                                        or not all(str(p).strip() for p in listed)):
                issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", 'scene', '',
                                    "scene with an empty place: name where it happens, as the text does; a place "
                                    "without a reference card keeps its own name and is cast for it, never another "
                                    "place's card"))
    for ep in screenplay.get('episodes', []) if detour_ids is not None else ():
        for scene in ep.get('scenes', []):
            if detour(scene) and scene.get('detour_id') not in detour_ids:
                issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", 'scene',
                                    scene.get('location', ''),
                                    f"detour scene with detour_id {scene.get('detour_id')!r}: name one of the BIBLE "
                                    "DETOURS, or keep the memory in the present scene as voiceover"))
    kinds, complexes = {}, {}
    for name, info in (refs or {}).items():
        if (t := (info.get('type') or '').lower()) in PLACE_TYPES and kinds.get(area := area_of(name).lower()) != 'vehicle':
            kinds[area] = t  # a walk-in vehicle's room views share its place: it stays a vehicle
            if info.get('complex'):
                complexes[area] = info['complex']
    spots = {p.lower(): ids for p, ids in anchor_ids(refs).items()} if kinds else {}
    # the story's vehicles: those a scene is set in (Sevens: the Cab), not the traffic a street shows
    cars = {v.lower() for v in vehicle_names(refs or {})}
    story_cars = {area_of(p) for ep in screenplay.get('episodes', []) for sc in ep.get('scenes', [])
                  for p in scene_places(sc) if area_of(p).lower() in cars}
    people = [n for n, info in (refs or {}).items() if info.get('type') == 'Character' and not info.get('character_ref')]
    corners: dict[tuple[str, str], str] = {}
    for ep in screenplay.get('episodes', []) if kinds else ():
        for scene in ep.get('scenes', []):
            sid = f"{ep.get('episode_id')}.{scene.get('scene_local_id')}"
            issues += [Issue(sid, 'scene', a, f'turns {turn} into {b}, {was} in an earlier scene: streets keep their place')
                       for a, b, turn in street_turns(scene) if (was := corners.setdefault((a, b), turn)) != turn]
            for message in filter(None, (_setting_issue(scene, kinds, complexes), _rider_issue(scene, kinds))):
                issues.append(Issue(sid, 'scene', scene.get('location', ''), message))
            issues += (_spot_issues(scene, sid, spots) + _story_car_issues(scene, sid, story_cars)
                       + _window_issues(scene, sid, kinds) + _state_issues(scene, sid, people))
    for (_, prev), (ep_id, cur) in (pair for line in lines.values() for pair in zip(line, line[1:])):
        sid = f"{ep_id}.{cur.get('scene_local_id')}"
        if cur.get('transition_in') == 'new_location' and _same_place(prev, cur):
            issues.append(Issue(sid, 'entry', cur['location'], 'transition_in new_location, but the previous '
                                'scene of its time is in the same place: continuous, or time_skip if time passed'))
        if cur.get('transition_in', 'continuous') != 'continuous':
            continue
        exits = {i.get('character'): i for i in prev.get('exit_state') or []}
        anyone_seated = any(i.get('vehicle_position') in SEATS for i in exits.values())
        for item in cur.get('entry_state') or []:
            name, seat = item.get('character', ''), item.get('vehicle_position')
            was = exits.get(name)
            if was is None:
                if seat in SEATS and anyone_seated:
                    issues.append(Issue(sid, 'entry', name, f'enters seated ({seat}) but is not in the previous exit_state'))
                continue
            if seat in SEATS and was.get('vehicle_position') in SEATS and seat != was['vehicle_position']:
                issues.append(Issue(sid, 'entry', name, f"seat {was['vehicle_position']} → {seat} across a continuous cut"))
            a, b = (was.get('place') or '').strip(), (item.get('place') or '').strip()
            # anchors of two places never match (an office's entrance-zone, the corridor's entrance-threshold)
            anchors = location_anchors(cur.get('location', ''), (refs or {}).get)
            if not _other_place(prev, cur) and ANCHOR.fullmatch(f'[{a}]') and ANCHOR.fullmatch(f'[{b}]') \
                    and not same_spot(a, Place('', None, b, ''), anchors):
                issues.append(Issue(sid, 'entry', name, f'place {a} → {b} across a continuous cut'))
    return issues


def _location(scene: dict) -> str:
    return ' '.join(area_of(scene.get('location') or '').lower().split())


def _same_place(a: dict, b: dict) -> bool:
    """Scene `location` is free text (a ref name, usually): equal after case and spacing, never fuzzier."""
    return bool(here := _location(a)) and here == _location(b)


def _other_place(a: dict, b: dict) -> bool:
    """Both scenes name their place, and not the same one."""
    return bool(_location(a) and _location(b)) and not _same_place(a, b)


def issues_block(issues: list[Issue]) -> str:
    return ('CONTINUITY ERRORS in your previous answer — fix every one (a move needs a motion_action that '
            'performs it; a seat or place carried from the previous scene must not change silently):\n'
            + '\n'.join(f'- {i}' for i in issues))
