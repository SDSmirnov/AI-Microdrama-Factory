"""Bible-driven casting: the story bible decides which refs exist and how they are named; the model
only writes their content, one entity per call, from the bible entry and its source excerpts.

Slots come from code: a character's base look plus one variation per variant in the chapter's story
time, a room's eight views, a vehicle's three, an outdoor place's four, a recurring object. Every ref
carries bible_key / bible_variant / bible_view (its slot) and bible_hash. A ref whose hash is not its
entity's — the bible changed, or a pre-bible ref matched by name — is rewritten unless update=False;
a rewrite drops what was derived from the old text (room vocabulary, anchors, floor plan, QA) and
marks an existing PNG for re-render.
"""
import hashlib
import json
import logging
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

from lib.core.project import Project
from lib.core.prompts import DOOR_HANDEDNESS
from lib.core.schemas import CHARACTER_SCHEMA
from lib.core.utils import atomic_write, safe_name
from lib.llm.base import BaseLLM
from lib.studio.archivist import (
    ENRICH_BUDGET, EXCERPT_RADIUS, Progress, _excerpts, chapter_texts, chapter_window, entity_block, find_entity,
    in_window, mentions, needs_ref, ref_key,
)
from lib.studio.artist.catalog import load_character_refs
from lib.studio.artist.view_catalog import _OUTDOOR_VIEWS, _ROOM_VIEWS, _VEHICLE_VIEWS
from lib.studio.ledger import area_of
from lib.studio.room_geometry import behind_camera_rule
from lib.studio import vehicle_templates
from lib.studio.vehicle_geometry import vehicle_kind

logger = logging.getLogger(__name__)

VIEWS = {'Room': _ROOM_VIEWS, 'Vehicle': _VEHICLE_VIEWS, 'Outdoor': _OUTDOOR_VIEWS}
STYLE_VIEW = {'Room': 'View-From-Entrance', 'Vehicle': 'Exterior', 'Outdoor': 'View-Primary'}
# Derived from a ref's old text: stale once the text is rewritten.
DERIVED = ('details_applied', 'room_vocabulary', 'anchor_points', 'floor_plan', 'qa', 'qa_corrections', 'template')
_CONTENT = ('logline_subject_info', 'visual_desc', 'video_visual_desc', 'voice', 'behavioral_signature', 'physical_vocabulary')
# Visible items casting used to invent (a watch on every man, a keycard on every office worker: Lincor, Doppelganger):
# item → (English in the ref and the bible, Russian in the source). Evidence is either.
ITEMS = {
    'watch': (r'(?:wrist|smart|pocket)?watch(?:es)?', r'час(?:ы|ов|ам|ами|ах|ики)'),
    'ring': (r'rings?|wedding bands?', r'кольц\w*|перст\w*'),
    'earring': (r'earrings?|ear studs?', r'серьг\w*|серёж\w*|сереж\w*'),
    'necklace': (r'necklaces?|pendants?|lockets?', r'ожерель\w*|кулон\w*|цепочк\w*|медальон\w*'),
    'bracelet': (r'bracelets?|bangles?', r'браслет\w*'),
    'glasses': (r'(?:eye|sun)?glasses|spectacles', r'очк(?:и|ов|ах|ами)|пенсне'),
    'lanyard': (r'lanyards?', r'шнур\w*|бейдж\w*'),
    'keycard': (r'key ?cards?|(?:access|ID|security|work)[- ](?:cards?|pass(?:es)?|tags?)',
                r'пропуск\w*|карт\w*|удостоверени\w*'),
    'badge': (r'badges?', r'бейдж\w*|знач\w*|жетон\w*|удостоверени\w*'),
    'bag': (r'(?:hand|shoulder|messenger)?bags?(?! under)|totes?|clutch(?:es)?|backpacks?|briefcases?|satchels?',
            r'сумк\w*|сумоч\w*|рюкзак\w*|портфел\w*|дипломат\w*|кейс\w*'),
    'wallet': (r'wallets?|billfolds?|bifolds?|cardholders?|money clips?', r'кошел\w*|кошёл\w*|бумажник\w*|портмоне'),
    'keys': (r'keys|keyrings?|key ?fobs?', r'ключ\w*|брел\w*'),
    'belt': (r'belts?', r'рем(?:ень|н)\w*|пояс\w*'),
    'stubble': (r'stubble', r'щетин\w*|небрит\w*'),
    'tattoo': (r'tattoos?', r'татуир\w*|тату|наколк\w*'),
    'scarf': (r'scarf|scarves', r'шарф\w*|плат(?:ок|к)\w*'),
    'gloves': (r'gloves?', r'перчат\w*'),
    'phone': (r'(?:smart|mobile |cell )?phones?', r'телефон\w*|смартфон\w*|мобильн\w*'),
    'holster': (r'holsters?', r'кобур\w*'),
}


def unsourced_items(desc: str, evidence: str) -> list[str]:
    """Items desc draws that neither the bible nor the source gives: invented by the casting model."""
    return [item for item, (en, ru) in ITEMS.items()
            if re.search(rf'\b(?:{en})\b', desc, re.I) and not re.search(rf'\b(?:{en})\b|\b(?:{ru})', evidence, re.I)]


@dataclass(frozen=True)
class Slot:
    key: str           # bible entity key
    variant: str       # '' = the base look
    view: str          # '' for characters and objects
    name: str          # ref name (an adopted pre-bible ref keeps its own)
    camera: str = ''   # view instruction
    context: str = ''  # when a variation applies
    setting: str = ''  # its world when not the book's (era, technology, dress): a T-800 of 2029 vs of 1984
    type: str = ''     # the ref's type when not its entity's: a walk-in vehicle's inside is a Room
    template: str = '' # a vehicle template's fixed layout (lib/studio/vehicle_templates) for a passenger space


# Looks code deals to every character so co-cast faces differ: cast one per call from a bible that gives no face,
# two night-shift coworkers both came out "~30, stocky, short dark hair, hazel eyes, stubble, charcoal zip jacket"
# (Doppelganger: Dima and Kolya). Each axis is one recognisable trait; no age, sex or ethnicity: the story owns those.
FACE_AXES = {
    'face shape': ('long narrow face', 'round full face', 'square heavy-jawed face', 'heart-shaped face, pointed chin',
                   'broad flat-cheeked face', 'gaunt hollow-cheeked face', 'oval face, soft jaw'),
    'nose': ('long straight nose', 'short upturned nose', 'prominent hooked nose', 'broad flat nose',
             'nose with a crooked, once-broken bridge', 'small narrow nose', 'fleshy bulbous nose tip'),
    'eyes': ('pale grey-blue deep-set eyes', 'dark brown wide-set eyes', 'green hooded eyes', 'light blue round eyes',
             'amber narrow eyes', 'grey close-set eyes', 'black almond eyes'),
    'brows': ('thick straight dark brows', 'thin arched brows', 'sparse pale brows', 'heavy brows nearly meeting',
              'high-set curved brows', 'low brows with a deep frown line between them'),
    'hair': ('jet-black hair', 'ash-blond hair', 'copper-red hair', 'chestnut-brown wavy hair', 'salt-and-pepper hair',
             'dark blond curly hair', 'mousy light-brown thin hair', 'thick black curly hair'),
    'build': ('lean and wiry, ~185 cm', 'heavyset and broad, ~180 cm', 'slight and narrow-shouldered, ~168 cm',
              'lanky and long-limbed, ~190 cm', 'compact and muscular, ~172 cm', 'soft-bellied, rounded, ~175 cm'),
    'mark': ('a small dark mole on the left cheekbone', 'a thin pale scar through the right eyebrow',
             'a dusting of freckles across the nose', 'a deep cleft chin', 'ears that stick out',
             'a faint scar on the upper lip', 'a visible gap between the front teeth', 'a birthmark on the neck below the left ear',
             'one eyelid slightly drooping', 'deep dimples'),
    'clothing colour': ('olive green', 'navy blue', 'burgundy', 'mustard yellow', 'rust brown', 'black',
                        'light grey', 'denim blue', 'forest green', 'beige'),
}


def face_traits(bible: dict, seed: int | None = None) -> dict[str, str]:
    """Character key → its dealt look, one value per FACE_AXES axis. Characters are dealt in order of first appearance,
    each avoiding the values of those already dealt who share a chapter while any are left, so a later chapter's
    newcomer never changes an earlier face. AI_FACE_SEED re-deals everyone."""
    seed = int(os.getenv('AI_FACE_SEED', '0')) if seed is None else seed
    order = {c['id']: i for i, c in enumerate(bible['chapters'])}

    def first(e: dict) -> tuple:
        return min((order.get(r['chapter'], len(order)), r['offset'] or 0) for r in e['refs']) if e['refs'] else (len(order), 0)

    dealt: dict[str, dict[str, str]] = {}
    chars = sorted((e for e in bible['entities'].values() if e['type'] == 'Character'), key=lambda e: (first(e), e['key']))
    for e in chars:
        rng, peers = random.Random(f"{seed}:{e['key']}"), [dealt[p['key']] for p in chars
                                                         if p['key'] in dealt and set(p['chapters']) & set(e['chapters'])]
        dealt[e['key']] = {}
        for axis, options in FACE_AXES.items():
            taken = {d[axis] for d in peers}
            dealt[e['key']][axis] = next((o for o in rng.sample(options, len(options)) if o not in taken),
                                         rng.choice(options))
    return {k: '; '.join(f"{a}: {v}" for a, v in d.items()) for k, d in dealt.items()}


def _face_block(face: str) -> str:
    return (f"\n## LOOK (dealt by code so this character is told apart from the others at a glance)\n{face}\n"
            "Draw each trait the bible and the excerpts leave open, in the base look and every variation; where they state "
            "it (age, hair, build, a mark), theirs wins; a height or hair colour that does not fit the age is scaled to it (a child is shorter, an old man greyer). The mark is permanent, visible in every look. The clothing colour "
            "is the main garment's, unless the story dresses this character in a uniform or a named colour. "
            "Ignore what does not fit a non-human being.\n") if face else ''


# The camera each view was cast with before refs stored theirs (bible_camera); a ref without it was cast with this
# text, the catalog's for every other view. The car interiors were 'from the door' and 'toward it from the back seat'.
_LEGACY_CAMERA = {
    'Interior-From-Entrance': 'Interior cabin view looking IN from the driver/main door. Dashboard, steering wheel, '
                              'front seats, controls, cabin materials. No people.',
    'Interior-To-Entrance': 'Interior cabin view looking TOWARD the entrance door from the back seat. Rear cabin, '
                            'headrests, door panels, details not visible from entrance side. No people.',
}


def cast_camera(info: dict, s: Slot) -> str:
    """The view camera a ref was cast with: a changed one makes it stale (the car interiors turned to the
    mirror-back and behind-the-rear-seat cameras the car shots use)."""
    return info.get('bible_camera') or (_LEGACY_CAMERA.get(s.view, s.camera) if s.view else '')


def entity_hash(entity: dict, face: str = '') -> str:
    content = {k: entity.get(k) for k in ('ref_name', 'type', 'role', 'aliases', 'visual_desc', 'features', 'variants',
                                          'setting')} | ({'face': face} if face else {})
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _title(label: str) -> str:
    return '-'.join(w.capitalize() for w in label.split('-'))


def walk_in(entity: dict) -> bool:
    """A bus, train carriage, tram or airliner: people walk an aisle between rows of seats, so its inside is a room
    with anchors, not a car cabin of eight seats (Doppelganger: a commuter train seated as a sedan)."""
    return vehicle_kind(f"{entity['ref_name'].replace('-', ' ')} {entity.get('visual_desc') or ''}") == 'walk-in'


_SALOON = re.compile(r'\b(?:carriage|car|coach|wagon|saloon|salon|cabin)s?\b', re.I)


def _entity_text(e: dict) -> str:
    return ' '.join([e['ref_name'].replace('-', ' '), *(e.get('aliases') or []), e.get('visual_desc') or ''])


def _names(e: dict) -> list[str]:
    return [n.lower() for n in (e['ref_name'].replace('-', ' '), *(e.get('aliases') or [])) if len(n) > 3]


def vehicle_of(bible: dict, room: dict) -> dict | None:
    """The Vehicle a Room is inside: the one it is named under ('Pirrus-Odin-Control-Room'), else, for a passenger
    saloon, the one vehicle its own text names ('Suburban-Train-Carriage', alias 'Вагон пригородной электрички', of
    'Elektrichka') or, among several, the one walk-in vehicle of its template's kind. A bible before VERSION 7, or a
    model that ignored the naming rule, made such a carriage a second place beside its vehicle's own inside."""
    if room['type'] != 'Room':
        return None
    vehicles = [e for e in bible['entities'].values() if e['type'] == 'Vehicle']
    name = room['ref_name'].lower()
    if under := next((e for e in vehicles if name.startswith(e['ref_name'].lower() + '-')), None):
        return under
    if not _SALOON.search(name.replace('-', ' ')):
        return None
    text = _entity_text(room).lower()
    named = [e for e in vehicles if any(re.search(rf'(?<!\w){re.escape(n)}(?!\w)', text) for n in _names(e))]
    if len(named) == 1:
        return named[0]
    kind = vehicle_templates.match(text)
    same = [e for e in named or vehicles if kind and walk_in(e) and vehicle_templates.match(_entity_text(e)) == kind]
    return same[0] if len(same) == 1 else None


def _has_rooms(bible: dict, vehicle: dict) -> bool:
    """A ship or a train whose insides are rooms of their own ('Pirrus-Odin-Control-Room'): its interior is those
    rooms, not a car cabin with driver and passenger seats (Lincor EP2 seated the crew as in a car)."""
    return any(vehicle_of(bible, e) is vehicle for e in bible['entities'].values())


def vehicle_interior(bible: dict, entity: dict) -> bool:
    """A place inside a vehicle: a walk-in vehicle's own room views, or a Room inside a Vehicle entity."""
    if entity['type'] == 'Vehicle':
        return walk_in(entity)
    return vehicle_of(bible, entity) is not None


def template_for(bible: dict, entity: dict) -> str:
    """The vehicle template of a passenger space: a walk-in vehicle's own inside, or a Room whose own name is a
    passenger saloon ('Elektrichka-Carriage', 'Suburban-Train-Carriage'; not '-Vestibule' or a cockpit), read with its
    vehicle's text; '' for anything else."""
    if entity['type'] == 'Vehicle':
        return vehicle_templates.match(_entity_text(entity)) if walk_in(entity) else ''
    if entity['type'] != 'Room':
        return ''
    vehicle = vehicle_of(bible, entity)
    name = entity['ref_name'].lower()
    own = name[len(vehicle['ref_name']):] if vehicle and name.startswith(vehicle['ref_name'].lower() + '-') else name
    if not _SALOON.search(own.replace('-', ' ')):
        return ''
    return vehicle_templates.match(f"{_entity_text(vehicle) if vehicle else ''} {_entity_text(entity)}")


def plan(bible: dict, entity: dict, window: frozenset[int] | None) -> list[Slot]:
    """The refs one entity needs: views for places (a walk-in vehicle: its Exterior and its inside as a room's views
    under its own name, one place), base + in-window variants for characters."""
    base, etype, key, world = entity['ref_name'], entity['type'], entity['key'], entity.get('setting', '')
    if etype == 'Vehicle' and not _has_rooms(bible, entity) and walk_in(entity):
        t = template_for(bible, entity)
        return [Slot(key, '', view, f'{base}-{view}', camera, setting=world, type=kind, template=t if kind == 'Room' else '')
                for kind, views in (('Vehicle', VIEWS['Vehicle'][:1]), ('Room', VIEWS['Room'])) for view, camera in views]
    if etype in VIEWS:
        t = template_for(bible, entity)
        return [Slot(key, '', view, f'{base}-{view}', camera, setting=world, template=t) for view, camera in VIEWS[etype]
                if etype != 'Vehicle' or view == 'Exterior' or not _has_rooms(bible, entity)]
    slots = [Slot(key, '', '', base, setting=world)]
    if etype == 'Character':
        rank = {p['id']: i for i, p in enumerate(bible['periods'])}
        label = {p['id']: p['label'] for p in bible['periods']}
        for v in entity.get('variants') or []:
            lo, hi = v['time_context']['from'], v['time_context']['to']
            if in_window(window, rank[lo], rank[hi]):
                slots.append(Slot(key, v['label'], '', f"{base}-{_title(v['label'])}",
                                  context=f"{v['context']} ({label[lo]} – {label[hi]})", setting=v.get('setting', '')))
    return slots


def index_refs(bible: dict, character_info: dict) -> tuple[dict, list[str]]:
    """(key, variant, view) → existing ref name, and orphans (linked to a key the bible no longer has).
    A pre-bible ref is adopted by name/alias: a base character, or a place view by its suffix."""
    slots, orphans = {}, []
    for name, info in character_info.items():
        if key := info.get('bible_key'):
            if key in bible['entities']:
                slots[(key, info.get('bible_variant', ''), info.get('bible_view', ''))] = name
            else:
                orphans.append(name)
    for name, info in character_info.items():
        if info.get('bible_key') or info.get('character_ref') or not (e := find_entity(bible, name)):
            continue
        view = name[len(area_of(name)):].lstrip('-')
        slots.setdefault((e['key'], '', view), name)
    return slots, orphans


def _excerpt_lines(entity: dict, texts: dict[str, str]) -> list[str]:
    """Source excerpts around the entity's references, in story order, within half the enrich budget."""
    picked, cost = [], 0
    for r in entity['refs']:
        if r['offset'] is None or r['chapter'] not in texts:
            continue
        cost += 2 * EXCERPT_RADIUS + len(r['quote'])
        if cost > ENRICH_BUDGET // 2:
            break
        picked.append(r)
    return _excerpts(picked, texts)


def _slot_line(entity: dict, s: Slot) -> str:
    return _slot_text(entity, s) + (f" SETTING: {s.setting}." if s.setting else '')


def _slot_text(entity: dict, s: Slot) -> str:
    if s.view:
        t = s.type or entity['type']
        rule = f" {behind_camera_rule(s.view)}" if t in ('Room', 'Outdoor') else ''
        inside = ' (the inside of this vehicle: its passenger cabin as a room)' if t != entity['type'] else ''
        layout = (f" LAYOUT (fixed: keep its sizes, seats, rows and openings as written and where written; write only "
                  f"the looks — materials, colours, wear, era, light): {vehicle_templates.templates()[s.template]['description']}"
                  if s.template else '')
        return f"- {s.name} — {t} view {s.view}{inside}. Camera: {s.camera}{rule}{layout}"
    if s.variant:
        v = next(v for v in entity['variants'] if v['label'] == s.variant)
        return (f"- {s.name} — variation of {entity['ref_name']}: {v['variance']}. Context: {s.context}. "
                f"Look: {v['description']}")
    return f"- {s.name} — {entity['type']}, base look at first appearance"


def _cast_names(bible: dict, entity: dict) -> str:
    """The spelling every ref uses for the characters around this entity: code romanizes names, a model respells
    them ("Нарсизо" is Narsizo, not Narziso), and a respelled name reads as another person."""
    chapters = set(entity['chapters'])
    return ', '.join(sorted(e['ref_name'].replace('-', ' ') for e in bible['entities'].values()
                            if e['type'] == 'Character' and chapters & set(e['chapters'])))


def entry_prompt(bible: dict, entity: dict, todo: list[Slot], prompts: dict, excerpts: list[str], face: str = '') -> str:
    excerpt_block = "\n".join(excerpts) or "(none)"
    names = _cast_names(bible, entity)
    return f"""{prompts.get('casting', '')}

{prompts.get('setting', '')}

You are writing reference entries for ONE entity of the story bible. The bible was built from the whole book: it is the truth for what this entity is and what is in it. The setting's real-world anchor, when given, is the truth for how it looks in its era: a thing the bible gives it that the anchor lists as not in this world, and that no source excerpt names, is a bible error — leave it out and draw the era's own counterpart.

## ENTITY (story bible)
Role: {entity['role']}
{entity_block(bible, entity)}
{_face_block(face)}
## SOURCE EXCERPTS (what the novel says around this entity)
{excerpt_block}

## RETURN EXACTLY THESE ENTRIES — names verbatim, no others:
{chr(10).join(_slot_line(entity, s) for s in todo)}

RULES
1. visual_desc: detailed, for image generation. Every bible feature visible in the entry is drawn, including those first named later in the book — they are already there.
2. A view entry describes ONE camera angle (its Camera line), with image-left/right for that camera; what is behind the camera is not in frame. No multi-panel layouts.
3. A variation copies the base look's physical traits verbatim (face, hair, build, age, skin, eyes) and describes only what changes.
4. video_visual_desc: concise; for characters keep build, clothing, face and what is worn or carried on the body with its placement. A prop taken out and used in one scene has its own ref: not part of a look.
5. behavioral_signature and physical_vocabulary: characters only, from the excerpts (observable behaviour, together within 60 words); empty for everything else. voice: characters only, from what the excerpts say of their speech and age; a variation keeps its base's voice.
6. logline_subject_info: one sentence, who/what this is in the story.
7. DOORS: {DOOR_HANDEDNESS}
8. Nothing that contradicts the bible.
9. Names: write characters exactly as {names or 'the bible names them'} — never respelled or translated.
10. No aspect ratio or frame format in any description: the renderer sets the frame.
11. An entry with a SETTING is drawn in that world — its era, technology, materials, dress and rules of reality — which overrides the setting above for that entry only; every other entry is in the setting above.{_INTERIOR_RULE if vehicle_interior(bible, entity) else ''}"""


# a 30 m airliner hull as one room: the action's seats became dots in a tube
_INTERIOR_RULE = ("\n12. A room inside a vehicle is the section where the action happens, about 4-8 m of its length "
                  "with its real width and height, not the whole hull; state those sizes in metres. An entry with a "
                  "LAYOUT is that layout, at its sizes.")


def _entries(reply) -> list[dict]:
    """The entry list from a reply: the array itself, a bare entry, or an object wrapping the array."""
    if isinstance(reply, dict) and 'name' not in reply:
        reply = next((v for v in reply.values() if isinstance(v, list)), [])
    if isinstance(reply, dict):
        reply = [reply]
    return [e for e in reply if isinstance(e, dict)] if isinstance(reply, list) else []


def _match(reply, todo: list[Slot]) -> dict[str, dict]:
    """Slot name → returned entry, by the same key; a lone slot takes a lone entry whatever its name."""
    entries = _entries(reply)
    by_key = {ref_key(e.get('name') or ''): e for e in entries}
    got = {s.name: by_key[ref_key(s.name)] for s in todo if ref_key(s.name) in by_key}
    if not got and len(todo) == 1 and len(entries) == 1:
        got = {todo[0].name: entries[0]}
    if missing := [s.name for s in todo if s.name not in got]:
        logger.warning(f"  ⚠️  reply lacks {', '.join(missing)}; got {type(reply).__name__} with names "
                       f"{[e.get('name') for e in entries]}")
    return got


def _forced(entity: dict, s: Slot, slots: list[Slot], entry: dict, old: dict, h: str, refs: dict) -> dict:
    """Fields code owns: name, type, links between refs, provenance. A base keeps the hand-made
    variations it lists that still exist; bible variations come from the slots only."""
    style_view = STYLE_VIEW.get(s.type or entity['type'])
    base = next((x.name for x in slots if not x.variant and not x.view), '')
    if s.view:  # every view takes the truth view as its style reference
        style = '' if s.view == style_view else next((x.name for x in slots if x.view == style_view), '')
    else:       # a variation takes the base look
        style = base if s.variant else ''
    manual = [v for v in old.get('variations') or [] if v in refs and not refs[v].get('bible_key')]
    variations = manual + [x.name for x in slots if x.variant]
    return {
        **{k: entry.get(k, '') for k in _CONTENT},
        'logline_subject_info': entry.get('logline_subject_info') or entity['role'],
        'name': s.name,
        'type': s.type or entity['type'],
        'style_reference': style,
        'character_ref': base if s.variant else '',
        'context': s.context,
        'setting': s.setting,
        'variations': [] if s.variant or s.view else list(dict.fromkeys(variations)),
        'bible_key': s.key, 'bible_variant': s.variant, 'bible_view': s.view, 'bible_hash': h,
        **({'bible_camera': s.camera} if s.view else {}),
        **({'template': s.template} if s.template else {}),
    }


def _save(project: Project, data: dict, rewritten: bool = True) -> None:
    """A rewritten ref drops what was derived from its old text and re-renders an existing PNG."""
    name = data['name']
    old = project.character_info.get(name) or {}
    merged = ({k: v for k, v in old.items() if k not in DERIVED} if rewritten else old) | data
    if rewritten and old and (project.ref_dir / f"{safe_name(name)}.png").exists():
        merged['needs_regenerate'] = True
    atomic_write(project.ref_dir / f"{safe_name(name)}.json", json.dumps(merged, indent=2, ensure_ascii=False))
    project.character_info[name] = merged


def _cast_entity(bible: dict, entity: dict, slots: list[Slot], todo: list[Slot], h: str, face: str, prompts: dict,
                 texts: dict, llm: BaseLLM, project: Project) -> dict:
    """One call for the entity's stale/new slots, one retry for any it left out. → {written, failed}."""
    excerpts = _excerpt_lines(entity, texts)
    got = _match(llm.make_json(entry_prompt(bible, entity, todo, prompts, excerpts, face), CHARACTER_SCHEMA), todo)
    if missing := [s for s in todo if s.name not in got]:
        got |= _match(llm.make_json(entry_prompt(bible, entity, missing, prompts, excerpts, face), CHARACTER_SCHEMA),
                      missing)
    evidence = '\n'.join([entity_block(bible, entity), *(r['quote'] for r in entity['refs']), *excerpts])
    for s in todo:
        if not (entry := got.get(s.name)):
            continue
        if entity['type'] == 'Character' and (
                items := unsourced_items(f"{entry.get('visual_desc', '')} {entry.get('video_visual_desc', '')}", evidence)):
            logger.warning(f"⚠️  {s.name}: {', '.join(items)} not in the bible or source — invented by casting?")
        _save(project, _forced(entity, s, slots, entry, project.character_info.get(s.name) or {}, h,
                               project.character_info))
    return {'entity': entity['ref_name'], 'written': [s.name for s in todo if s.name in got],
            'failed': [s.name for s in todo if s.name not in got]}


def cast_from_bible(bible: dict, chapter: str | None, prompts: dict, llm: BaseLLM, project: Project,
                    update: bool = True) -> dict:
    """Refs for the chapter's bible entities (all entities when chapter is None).
    → {written, failed, linked, current, orphans}."""
    load_character_refs(project)
    window = None if chapter is None else chapter_window(bible, chapter)
    texts = chapter_texts(bible)
    scoped = [e for e in bible['entities'].values() if chapter is None or chapter in e['chapters']]
    entities = [e for e in scoped if needs_ref(e, texts)]
    if skipped := [f"{e['ref_name']} ({len(e['refs'])} refs, {mentions(e, texts)} mentions)"
                   for e in scoped if e['type'] == 'Character' and not needs_ref(e, texts)]:
        logger.info(f"  ⏭️  no ref, background only: {', '.join(skipped)}")
    existing, orphans = index_refs(bible, project.character_info)
    faces = face_traits(bible)

    jobs, linked, conflicts, current = [], [], [], 0
    for e in entities:
        face = faces.get(e['key'], '')
        h = entity_hash(e, face)
        slots = [replace(s, name=existing.get((s.key, s.variant, s.view), s.name)) for s in plan(bible, e, window)]
        planned = {(s.key, s.variant, s.view) for s in slots}
        orphans += [name for slot, name in existing.items() if slot[0] == e['key'] and slot[2] and slot not in planned]
        todo = []
        for s in slots:
            info = project.character_info.get(s.name)
            if info and info.get('bible_key') not in (None, s.key):  # the name belongs to another entity
                logger.error(f"  ❌ {s.name}: already a ref of {info['bible_key']!r}, not {s.key!r} — not written")
                conflicts.append(s.name)
            elif (info and info.get('bible_hash') == h and info.get('template', '') == s.template
                  and cast_camera(info, s) == s.camera):
                current += 1
            elif info and not update:
                if not info.get('bible_key'):  # link only: content kept as it is
                    _save(project, {'name': s.name, 'bible_key': s.key, 'bible_variant': s.variant,
                                    'bible_view': s.view}, rewritten=False)
                    linked.append(s.name)
            else:
                todo.append(s)
        if todo:
            jobs.append((e, slots, todo, h, face))

    scope = f"chapter {chapter}" if chapter else "the whole book"
    logger.info(f"🎭 Bible casting for {scope}: {len(entities)} entit(ies), {current} ref(s) current, "
                f"{sum(len(j[2]) for j in jobs)} to write in {len(jobs)} call(s)")
    progress = Progress('cast', len(jobs))

    def describe(r: dict) -> str:
        failed = f" · ❌ missing: {', '.join(r['failed'])}" if r['failed'] else ''
        return f"{r['entity']}: {len(r['written'])} ref(s){failed}"

    with ThreadPoolExecutor(max_workers=project.max_workers) as ex:
        results = list(ex.map(lambda j: progress.run(
            lambda: _cast_entity(bible, *j, prompts, texts, llm, project), describe), jobs))
    for name in orphans:
        logger.warning(f"  ⚠️  {name}: no bible entity or view needs it any more — left as is; delete it to drop it")
    return {'written': [n for r in results for n in r['written']],
            'failed': [n for r in results for n in r['failed']] + conflicts,
            'linked': linked, 'current': current, 'orphans': orphans}
