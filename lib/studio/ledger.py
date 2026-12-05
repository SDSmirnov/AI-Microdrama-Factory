"""Story state ledger: where each character is, panel to panel and scene to scene, checked in code.

The LLM decides what changes; this module flags what changed without a reason.
A place is an area (location ref without its view suffix), a vehicle seat and/or a [room-anchor].
"""
import math
import re
from dataclasses import dataclass

from lib.core.utils import detour
from lib.studio.vehicle_geometry import SEATS, infer_seat, vehicle_kind

_CABIN = (*SEATS, 'cargo', 'trunk', 'outside')

PLACE_TYPES = frozenset({'room', 'vehicle', 'outdoor', 'location'})  # ref types, any case (text casting)
_VIEW_SUFFIX = re.compile(r'-(View-.*|Interior-.*|Exterior)$')
# 'P4 [narrative | WS | Dzhukich-Office]': the place a scene_instructions panel beat is in
_BEAT_PLACE = re.compile(r'\bP\d+\s*\[[^\]|]*\|[^\]|]*\|\s*([^\]|]+?)\s*\]')
# 'ride inside the suburban train carriage streaking along …': what follows names the vehicle people are in
_RIDING = re.compile(r'\b(?:inside|aboard|riding in|rides? in|seated in|sits? in|in the moving'
                     r'|(?:behind|through|at) (?:the |a |its )?(?:[\w-]+ )?windows? of)\b([^.;,|]{1,60})', re.I)
_CARRYING = re.compile(r'([^.;,|]{1,60}?)\s+carrying\s+(?=[A-Z])')  # 'the tram carrying Dima pulls past'
ANCHOR = re.compile(r'\[([a-z0-9]+(?:-[a-z0-9]+)+)\]')
_MOVE = re.compile(
    r'\b(?:mov|walk|step|cross|climb|scrambl|slid|lung|enter|exit|crawl|jump|approach|retreat|return|leav|arriv|'
    r'switch|scoot|shift|yank|shov|dash|rush|kneel|duck|drag|pull|push|throw)\w*'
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
    return _VIEW_SUFFIX.sub('', location_ref or '')


def location_anchors(location_ref: str, lookup) -> dict | None:
    """anchor_points shared by every view of the location (rooms: entrance view, outdoor: primary view)."""
    base = area_of(location_ref)
    for suffix in ('-View-From-Entrance', '-View-Primary'):
        info = lookup(f'{base}{suffix}') or {}
        anchors = info.get('anchor_points')
        if anchors and _room_m(anchors):
            return anchors
    return None


def _room_m(anchors: dict):
    room = anchors.get('room_m')
    return room if isinstance(room, (list, tuple)) and len(room) == 2 and min(room) > 0 else None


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


def places(panel: dict, scene: dict | None = None) -> dict[str, Place]:
    """Character name → place in this panel."""
    refs = panel.get('location_references') or [(scene or {}).get('location', '')]
    area = area_of(refs[0] if refs else '')
    out = {}
    for a in panel.get('state', {}).get('actors', []):
        explicit = a.get('vehicle_position')
        position = a.get('position') or ''
        anchor = ANCHOR.search(position)
        seat = explicit if explicit in _CABIN else infer_seat(explicit if explicit else position)
        pos = a.get('pos') or {}
        xy = (pos['x_m'], pos['y_m']) if 'x_m' in pos else None
        out[a.get('name', '')] = Place(area, seat, pos.get('anchor') or (anchor[1] if anchor else None),
                                       a.get('visual_ref') or '', xy)
    return out


def _actor_text(panel: dict, name: str) -> str:
    actor = next((a for a in panel.get('state', {}).get('actors', []) if a.get('name') == name), {})
    return f"{panel.get('motion_action', '')} {actor.get('motion_action', '')} {actor.get('pose', '')}"


MOVE_M = 0.6  # a resolved position shift beyond this is a move


def _moved(a: Place, b: Place, anchors: dict | None = None) -> str | None:
    if a.seat and b.seat and a.seat != b.seat:
        return f'seat {a.seat} → {b.seat}'
    if a.area == b.area and a.xy and b.xy:
        dist = math.dist(a.xy, b.xy)
        return f'{dist:.1f} m' if dist > MOVE_M else None
    if a.area == b.area and a.anchor and b.anchor and not same_spot(a.anchor, b, anchors):
        return f'[{a.anchor}] → [{b.anchor}]'
    return None


def _changed_look(a: Place, b: Place) -> bool:
    return bool(a.look and b.look and a.look != b.look)


def _changes_look(panel: dict, name: str) -> bool:
    """The panel's action changes their look: visual_ref is its opening frame, the new look shows after it."""
    return bool(_WARDROBE.search(_actor_text(panel, name)))


def panel_issues(panels: list[dict], scene: dict, lookup=None) -> list[Issue]:
    """Consecutive panels: a move or a wardrobe change needs a reason in motion_action/pose; with `lookup` (ref name →
    JSON), a zone and the seat at it are one place (same_spot)."""
    anchors = location_anchors(scene.get('location', ''), lookup) if lookup else None
    issues = []
    sid = scene.get('scene_id', scene.get('scene_local_id'))
    ordered = sorted(panels, key=lambda p: p.get('panel_index', 0))
    for prev, cur in zip(ordered, ordered[1:]):
        before, after = places(prev, scene), places(cur, scene)
        for name in before.keys() & after.keys():
            why = _actor_text(prev, name) + _actor_text(cur, name)
            move = _moved(before[name], after[name], anchors)
            if move and not _MOVE.search(why):
                issues.append(Issue(sid, cur.get('panel_index'), name, f'moves {move} with no move in motion_action'))
            if _changed_look(before[name], after[name]) and not _WARDROBE.search(why):
                issues.append(Issue(sid, cur.get('panel_index'), name,
                                    f'wardrobe {before[name].look} → {after[name].look} with no change in the action'))
    return issues


def _vehicle_in_play(panel: dict, scene: dict | None, vehicle: str) -> bool:
    text = ' '.join(a.get('position') or '' for a in panel.get('state', {}).get('actors', []))
    return vehicle.lower() in f"{area_of((panel.get('location_references') or [''])[0])} {text}".lower() or \
        any(p.seat in SEATS for p in places(panel, scene).values())


def boundary_issues(prev_last: dict, prev_scene: dict | None, first: dict, scene: dict,
                    vehicles: set[str] = frozenset()) -> list[Issue]:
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
            elif not (was.seat or now.seat) and (move := _moved(was, now)):
                issues.append(Issue(sid, pid, name, f'moves {move} across a continuous cut'))
            if _changed_look(was, now) and not _changes_look(prev_last, name):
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
    prev = None
    for scene in scenes:
        panels = sorted(scene.get('panels', []), key=lambda p: p.get('panel_index', 0))
        if not panels:
            continue
        issues += panel_issues(panels, scene)
        if detour(scene):
            continue  # its own time: the next scene resumes from the present one before it
        if prev:
            issues += boundary_issues(prev[1], prev[0], panels[0], scene, vehicles)
        prev = (scene, panels[-1])
    return issues


def declared_issues(panels: list[dict], scene_spec: dict, lookup=None) -> list[Issue]:
    """Generated panels against the screenplay's entry_state (first panel) and exit_state (last panel); with `lookup`
    (ref name → JSON), a place is matched in metres (same_spot)."""
    if not panels:
        return []
    anchors = location_anchors(scene_spec.get('location', ''), lookup) if lookup else None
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
            if ANCHOR.fullmatch(f'[{place}]') and have.anchor and not same_spot(place, have, anchors):
                issues.append(Issue(sid, panel.get('panel_index'), item['character'],
                                    f'{key} declares place {place}, panel has {have.anchor}'))
            if item.get('visual_ref') and have.look and have.look != item['visual_ref'] \
                    and not (key == 'exit_state' and _changes_look(panel, item['character'])):
                issues.append(Issue(sid, panel.get('panel_index'), item['character'],
                                    f"{key} declares wardrobe {item['visual_ref']}, panel has {have.look}"))
    return issues


def _setting_issue(scene: dict, kinds: dict[str, str]) -> str | None:
    """A scene whose panel beats leave its place: two places that are no vehicle (a car intercuts with the street it
    drives), or a scene in a vehicle cutting to a room (Lincor EP2: the ship in orbit, landing, then the admiral's
    office, one scene)."""
    tags = _BEAT_PLACE.findall(scene.get('scene_instructions') or '')
    beats = [p for p in dict.fromkeys(area_of(t).lower() for t in tags) if p in kinds]
    grounds = [p for p in beats if kinds[p] != 'vehicle']
    in_vehicle = kinds.get(area_of(scene.get('location') or '').lower()) == 'vehicle'
    if len(grounds) > 1 or in_vehicle and any(kinds[p] == 'room' for p in grounds):
        return (f"one scene spans {', '.join(beats)}: a scene is one place and one time; start a new scene "
                "(transition_in new_location or time_skip) at each change of place")
    return None


def _rider_issue(scene: dict, kinds: dict[str, str]) -> str | None:
    """An outdoor scene whose opening disposition puts people inside a vehicle (Doppelganger EP2: Dima and Kolya
    seated in the carriage, the scene set in the tunnel it enters; the blocking sat them on the rails), or behind its
    window (the platform scene before it: a drunk shouting at 'Dima … behind the side window of the moving
    carriage', the story told from inside)."""
    if kinds.get(area_of(scene.get('location') or '').lower()) != 'outdoor':
        return None
    opening = f"{scene.get('initial_disposition') or ''} {(scene.get('scene_instructions') or '').split('||')[0]}"
    rides = [m.group(0).rsplit(' ', 1)[0] for m in _RIDING.finditer(opening) if vehicle_kind(m.group(1))]
    rides += [m.group(0).strip() for m in _CARRYING.finditer(opening) if vehicle_kind(m.group(1))]
    if rides:
        return (f"{scene['location']} is outdoors, but its people are '{rides[0]} …': a scene is set where its people "
                "are — set it in that vehicle's interior, the passing place seen through its windows")
    return None


def screenplay_issues(screenplay: dict, refs: dict | None = None) -> list[Issue]:
    """Declared exit_state of each scene → entry_state of the next continuous scene; a detour is skipped, the
    present resumes from the scene before it. A pov episode names its pov_character; visual_continuity_rules are not
    cut off before their CHARACTER STATE LEDGER. With refs, a scene stays in one place (_setting_issue)."""
    scenes = [(ep.get('episode_id'), s) for ep in screenplay.get('episodes', []) for s in ep.get('scenes', [])
              if not detour(s)]
    issues = []
    for ep in screenplay.get('episodes', []):
        if ep.get('episode_type') == 'pov' and not (ep.get('pov_character') or '').strip():
            issues.append(Issue(ep.get('episode_id'), 'episode', '', 'episode_type pov names no pov_character'))
        rules = ep.get('visual_continuity_rules') or ''
        if 'ACTIVE LIGHTING:' in rules and 'CHARACTER STATE LEDGER:' not in rules:
            issues.append(Issue(ep.get('episode_id'), 'episode', '', 'visual_continuity_rules is cut off before its '
                                                                     'CHARACTER STATE LEDGER: write every section'))
    kinds = {}
    for name, info in (refs or {}).items():
        if (t := (info.get('type') or '').lower()) in PLACE_TYPES and kinds.get(area := area_of(name).lower()) != 'vehicle':
            kinds[area] = t  # a walk-in vehicle's room views share its place: it stays a vehicle
    for ep in screenplay.get('episodes', []) if kinds else ():
        for scene in ep.get('scenes', []):
            for message in filter(None, (_setting_issue(scene, kinds), _rider_issue(scene, kinds))):
                issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", 'scene',
                                    scene.get('location', ''), message))
    for (_, prev), (ep_id, cur) in zip(scenes, scenes[1:]):
        sid = f"{ep_id}.{cur.get('scene_local_id')}"
        if cur.get('transition_in') == 'new_location' and _same_place(prev, cur):
            issues.append(Issue(sid, 'entry', cur['location'], 'transition_in new_location, but the previous '
                                'present-day scene is in the same place: continuous, or time_skip if time passed'))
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
