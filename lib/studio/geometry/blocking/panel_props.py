"""Props of a panel state: who holds each, where it rests, how it moves; door states."""
import dataclasses
import re
from dataclasses import dataclass

from lib.core.utils import ANCHOR, normalize_name_token
from lib.studio.geometry.blocking.blocking import insert_prop, screen_device
from lib.studio.geometry.positions.prop_holders import BODY_WORDS, NEAR_HAND, prop_holder, worn_by
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.rooms.room_models import classify_object


def _claim_named(panel: dict, name: str, anchors: dict | None = None) -> 'PropClaim | None':
    """The disposition claim for the prop whose own name is `name` (not a target phrase mentioning it)."""
    return next((c for c in prop_claims(panel, anchors) if c.name == name), None)


def _prop_claim_for_target(panel: dict, target: str, anchors: dict | None = None) -> 'PropClaim | None':
    """The disposition claim for the prop a focus target names: its exact name, else its name inside the phrase."""
    claims = prop_claims(panel, anchors)
    text = str(target or '').strip().lower()
    if not text:
        return None
    return next((c for c in claims if c.name.lower() == text), None) or next(
        (c for c in claims if _mentions_prop(c.name, text)), None)


# a prop worn against the body ('in her breast pocket'), not held in the hands
_ON_BODY = re.compile(rf"\b(?:his|her|their|[\w-]+'s)\s+(?:[\w-]+\s+){{0,3}}?(?:{BODY_WORDS})\b", re.I)

_DOOR_SHUT = re.compile(r'\b(?:closed|shut|sealed|slammed|locked|latched|bolted|barred)\b', re.I)
_DOOR_OPEN = re.compile(r'\b(?:open|opened|ajar|wide|flung|swung (?:open|in|out|back))\b', re.I)
# parked, abandoned, wrecked: a car or bike left at a place (lost_found carries it on)
_RESTING = re.compile(r'\b(?:lies|lying|rests?|resting|scattered|spread|fallen|dropped|heaped|pooled|flat on|parked|'
                      r'abandoned|wrecked|overturned|crashed|on(?:to)? \[)',
                      re.I)
# its own line has it in motion: idling while it rolls past an anchor is not parked at it (Shekley S2P2: the taxi the
# hero rode stood at the cafe facade in lost and found)
# 'worn in his pocket on [ground] as he lies there', "resting in Doctors' hand": the person is on the ground, not the thing
_CARRIED = re.compile(r"\b(?:held|worn|carried|fastened|clipped|strapped|tucked|gripped)\b|s' (?:\w+ ){0,2}(?:hands?|fists?|arms|grip)\b", re.I)
_MOVING = re.compile(r'\b(?:rolls|rolling|drives|driving|cruises|cruising|crawls|crawling|speeds|speeding|moving|'
                     r'passes|passing|in motion)\b', re.I)


def _stated_prop_state(prop: dict | None) -> str:
    """The prop's schema `state` field, lowered; '' when nothing is stated."""
    return str((prop or {}).get('state') or '').strip().lower()


def _door_state_cues(text: str) -> tuple[bool, bool]:
    """(shut, open) cues in a door prop's position prose; both is a conflict."""
    text = text or ''
    return bool(_DOOR_SHUT.search(text)), bool(_DOOR_OPEN.search(text))


def parse_door_state(text: str) -> str | None:
    """'closed' | 'open' from a door prop's position prose; conflict or absence is None (no state override)."""
    shut, opened = _door_state_cues(text)
    if shut == opened:
        return None
    return 'closed' if shut else 'open'


def door_state_conflict(text: str) -> bool:
    """The position prose states both open and closed cues."""
    shut, opened = _door_state_cues(text)
    return shut and opened


def prop_motion_cues(position: str, prop_change: str = '', parallel_action: str = '') -> tuple[bool, bool]:
    """(moving, resting) cues: movement in position/prop_change, resting in position/parallel_action; anchor ids
    are stripped so '[fallen-green-dress-zone]' is no verb."""
    position, prop_change, parallel_action = position or '', prop_change or '', parallel_action or ''
    moving = bool(_MOVING.search(ANCHOR.sub('[', f"{position} {prop_change}")))
    resting = bool(_RESTING.search(ANCHOR.sub('[', f"{position} {parallel_action}")))
    return moving, resting


def parse_prop_motion(position: str, prop_change: str = '', parallel_action: str = '') -> str:
    """'resting' | 'moving' | 'unknown' from a prop's text fields. Movement in position/prop_change wins over a
    resting cue in position/parallel_action; anchor ids are stripped so '[fallen-green-dress-zone]' is no verb."""
    moving, resting = prop_motion_cues(position, prop_change, parallel_action)
    if moving:
        return 'moving'
    return 'resting' if resting else 'unknown'


@dataclass(frozen=True)
class PropClaim:
    """Normalized disposition of one state prop: explicit state field above text cues, with holder/wear/rest anchor."""
    name: str
    state: str = ''
    holder: str | None = None
    holder_change: str | None = None
    wearer: str | None = None
    resting: bool = False
    on_body: bool = False
    motion_cue: str = 'unknown'
    anchor_item: dict | None = dataclasses.field(default=None, compare=False, repr=False)
    resting_anchor: str | None = None
    resting_anchor_item: dict | None = dataclasses.field(default=None, compare=False, repr=False)
    carried: bool = False
    spot: dict | None = dataclasses.field(default=None, compare=False, repr=False)
    screen: bool = False
    insert: bool = False


def _unwrap_state(source: dict | None) -> tuple[dict, dict | None]:
    """(state, panel) from either a panel record or its state mapping."""
    source = source or {}
    if isinstance(source.get('state'), dict):
        return source['state'], source
    return source, None


def _mentions_prop(name: str, text: str) -> bool:
    if not name or not text:
        return False
    low, text_low = name.lower(), text.lower()
    if re.search(rf'(?<![\w-]){re.escape(low)}(?![\w-])', text_low):
        return True
    words = [w for w in re.split(r'[- ]+', low) if len(w) > 2]
    return any(re.search(rf'(?<![\w-]){re.escape(w)}(?![\w-])', text_low) for w in words)


def _anchor_for_text(text: str, anchors: dict, zones_first: bool = False) -> dict | None:
    if not anchors:
        return None
    ids = ANCHOR.findall(str(text or ''))
    if zones_first:
        zones = {z.get('id') for z in anchors.get('zones', [])}
        ids = sorted(ids, key=lambda i: i not in zones)
    for token in ids:
        if found := match_anchor(token, anchors, strict=True):
            return found
    return None


_PROP_HOLDER_TEXT = (
    re.compile(rf"(?<![\w-]){NEAR_HAND}([A-Za-z][\w-]*)'s\s+(?:\w+\s+){{0,2}}(?:hands?|fists?|grip|fingers|arms|palms?|wrists?|neck|"
               r"finger|hair|updo|bun|braid|head|ears?|earlobes?|lapels?|frame|pockets?|pouch(?:es)?|vest|belt|"
               r"holster|chest|breast|jacket|shirt|coat|harness|shoulders?)\b", re.I),
    re.compile(r"\bin\s+(?:the\s+)?([A-Za-z][\w-]*)\s+(?:left\s+|right\s+|both\s+)?(?:hands?|fists?|grip|palms?)\b", re.I),
    re.compile(r"\b(?:held|gripped|clutched|grasped|worn)\s+(?:\w+\s+)?(?:by|on)\s+(?:the\s+)?([A-Za-z][\w-]*)",
               re.I),
)
_NOT_A_HOLDER = frozenset({'his', 'her', 'their', 'its', 'the', 'a', 'an', 'my', 'your', 'our', 'someone',
                           'one', 'both', 'each', 'other'})


def _text_holder(text: str) -> str | None:
    """A person named as holder/wearer in prop prose, even when that person is absent from the panel cast."""
    clean = ANCHOR.sub('', text or '')
    for pattern in _PROP_HOLDER_TEXT:
        for match in pattern.finditer(clean):
            name = match.group(1)
            if name.lower() not in _NOT_A_HOLDER:
                return name
    return None


def _prop_claim_from_prop(state: dict, prop: dict, anchors: dict | None = None, panel: dict | None = None) \
        -> PropClaim | None:
    name = prop.get('name')
    if not name:
        return None
    anchors = anchors or {}
    text = prop.get('position') or ''
    change = prop.get('prop_change') or ''
    parallel = prop.get('parallel_action') or ''
    stated = _stated_prop_state(prop)
    known_holder = prop_holder(state, name) or None
    holder = known_holder or _text_holder(text)
    holder_change = prop_holder(state, name, 'prop_change') or _text_holder(change)
    on_body = bool(_ON_BODY.search(text)) and not known_holder and not re.search(
        r'\b(?:hands?|fists?|grip|fingers|palms?)\b', text, re.I)
    wearer = worn_by(state, name) or (holder if on_body else None)
    motion_cue = parse_prop_motion(text, change, parallel)
    resting = stated == 'resting' if stated else motion_cue == 'resting' and not holder and not holder_change
    anchor_item = _anchor_for_text(text, anchors)
    resting_anchor_item = _anchor_for_text(text, anchors, zones_first=True)
    device, ins = (screen_device(panel) or '', insert_prop(panel) or '') if panel is not None else ('', '')
    return PropClaim(name=name, state=stated, holder=holder, holder_change=holder_change, wearer=wearer,
                     resting=resting, on_body=on_body, motion_cue=motion_cue, anchor_item=anchor_item,
                     resting_anchor=resting_anchor_item.get('id') if resting_anchor_item else None,
                     resting_anchor_item=resting_anchor_item, carried=bool(prop.get('lost_and_found')),
                     spot=prop.get('spot'), screen=bool(device and _mentions_prop(name, device)),
                     insert=bool(ins and _mentions_prop(name, ins)))


def prop_claim(state: dict, prop: dict | str | None, anchors: dict | None = None) -> PropClaim | None:
    """The normalized disposition claim for one prop (by record or name) in a state/panel."""
    state_dict, panel = _unwrap_state(state)
    if isinstance(prop, str):
        item = next((p for p in state_dict.get('props') or [] if p.get('name') == prop), None)
    elif isinstance(prop, dict):
        item = prop
    else:
        item = None
    if not item:
        return None
    return _prop_claim_from_prop(state_dict, item, anchors or {}, panel)


def prop_claims(state: dict, anchors: dict | None = None) -> tuple[PropClaim, ...]:
    """All state-prop disposition claims in source order, from the same resolver as prop_claim."""
    state_dict, panel = _unwrap_state(state)
    out = []
    for prop in state_dict.get('props') or []:
        if claim := _prop_claim_from_prop(state_dict, prop, anchors or {}, panel):
            out.append(claim)
    return tuple(out)


def prop_conflicts(panel: dict, anchors: dict | None = None) -> list[tuple[str, str]]:
    """(prop, message) for contradictory prop state/motion/door/holder cues in a panel."""
    state, panel_obj = _unwrap_state(panel)
    effective = panel_obj or panel
    anchors = anchors or {}
    out, seen = [], set()

    def add(name: str, message: str) -> None:
        if (name, message) not in seen:
            seen.add((name, message))
            out.append((name, message))

    actors = state.get('actors') or []
    actor_names = {a.get('name') for a in actors if a.get('name')}
    for prop in state.get('props') or []:
        claim = _prop_claim_from_prop(state, prop, anchors, effective)
        if claim is None:
            continue
        name, stated = claim.name, claim.state
        text = prop.get('position') or ''
        change = prop.get('prop_change') or ''
        parallel = prop.get('parallel_action') or ''
        doorish = stated in ('open', 'closed') or bool(re.search(r'\b(?:doors?|gates?)\b', name, re.I))
        parsed = parse_door_state(text)
        if doorish and stated in ('open', 'closed') and parsed and parsed != stated:
            add(name, f'door state is {stated} but its position says {parsed}')
        elif doorish and door_state_conflict(text):
            add(name, 'door position says both open and closed')
        motion = claim.motion_cue
        moving, resting = prop_motion_cues(text, change, parallel)
        if stated == 'moving' and motion == 'resting':
            add(name, 'prop state is moving but its position says resting')
        elif stated == 'resting' and motion == 'moving':
            add(name, 'prop state is resting but its position says moving')
        elif not stated and moving and resting:
            add(name, 'prop is described as both resting and moving')
        holder = claim.holder or claim.holder_change
        if stated == 'resting' and holder:
            add(name, f'prop state is resting but it is held by {holder}')
        if stated in ('held', 'worn') and motion == 'resting' and not holder and not _CARRIED.search(text):
            add(name, f'prop state is {stated} but its position says resting')
        targeted = claim.screen or claim.insert
        if targeted and holder:
            if holder not in actor_names:
                add(name, f'prop is held by {holder}, who is not in the panel')
            else:
                held_actor = next(a for a in actors if a.get('name') == holder)
                if held_actor.get('in_frame') is False:
                    add(name, f'prop is held by {holder}, who is not in frame')
        if claim.resting and not claim.resting_anchor and ANCHOR.search(text):
            token = ANCHOR.search(text)[1]
            add(name, f'rests at an anchor not in the place: [{token}]')
    return out


def door_states(panel: dict, anchors: dict) -> dict[str, str]:
    """{door id: 'closed' | 'open'} where a prop's `state` (wins) or position text puts a door other than its
    `leaf_state`. The prop names the door by [id] in its position or by its own name ('Double-Doors' →
    inner-double-doors)."""
    doors = [o for o in anchors.get('objects') or [] if (o.get('opens') or '') != 'none'
             and classify_object(o) in ('door', 'gate')]
    states = {}
    for prop in (panel.get('state') or {}).get('props') or []:
        text = prop.get('position') or ''
        stated = _stated_prop_state(prop)
        state = stated if stated in ('open', 'closed') else parse_door_state(text)
        if not state:
            continue
        name = normalize_name_token(prop.get('name'))
        for door in doors:
            shown = 'closed' if (door.get('leaf_state') or 'closed') == 'closed' else 'open'
            named = name and f"-{door['id']}".endswith(f'-{name}') or f"[{door['id']}]" in text
            if named and shown != state:
                states[door['id']] = state
    return states


def with_doors(anchors: dict, states: dict[str, str]) -> dict:
    """The anchors with these doors' leaves in the panel's state."""
    if not states:
        return anchors
    return {**anchors, 'objects': [{**o, 'leaf_state': states[o['id']]} if o.get('id') in states else o
                                   for o in anchors.get('objects') or []]}


def resting_props(state: dict, anchors: dict) -> tuple:
    """Props lying at an anchor (its zone first): renders drop what the panel text forgets, so the block names them.
    Resolved by the same prop-claim pass as every other disposition: explicit `state` field above text cues, and a
    moving cue or holder over a resting verb."""
    return tuple((claim.name, claim.resting_anchor) for claim in prop_claims(state, anchors)
                 if claim.resting and claim.resting_anchor)
