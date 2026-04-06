"""The refs every screenwriter pass reads: who and what each ref is in the story, under which names the text calls
it, and the one ref name every name field must use — scoped to the chapter, and for scene passes to the scene.

A bare list of 100+ ref slugs from a multi-episode casting left the model to map 'Рэйден', 'чайная' or 'катана' to
'Toryumon-Reyden', 'Tea-House' or 'Muramasa-Sword' on its own; weak models invented names, took another person's
variation or another chapter's room, and every later episode inherited the drift.

A unit is what the story names: a person (base ref + variations), a place (its views) or a thing (one ref).
Scoping only narrows prompts; checks and canonicalization see every ref, so a unit the scope missed still resolves.
"""
import json
import logging
import re

from lib.core.prompts import TARGET_LANGUAGE
from lib.studio.bible.bible_query import all_cast, find_entity, part_of_another
from lib.studio.bible.ref_names import match_ref, ref_key
from lib.studio.continuity.ledger import PLACE_TYPES, area_of, end_look, environment_kind, street_turns

logger = logging.getLogger(__name__)

ALIASES = 6  # other names shown per unit: enough to recognise it, short enough for a big cast
TRUTH_VIEWS = ('-View-From-Entrance', '-View-Primary', '-Interior-From-Entrance', '-Exterior')
KINDS = ('person', 'place', 'thing')
# a place card describes the empty plate its views render ('EMPTY LOCATION — no people …; the street stands deserted',
# 'Empty room, no people, architectural photography.'); read as story, it emptied Amontillado's carnival street
_EMPTY_PLATE = re.compile(r'(?:[^.]|\.\d)*\b(?:no people|without people|empty (?:room|location|space|street))\b'
                          r'(?:[^.]|\.\d)*\.\s*', re.I)
EMPTY_PLATES = ("Place descriptions are the empty set as its reference views are rendered: who is there — revellers, "
                "patrons, passers-by — comes from the story and the scene's background_activity, never from them.")


def kind(info: dict) -> str:
    t = (info.get('type') or '').lower()  # text casting writes the type in any case
    return 'person' if t == 'character' else 'place' if t in PLACE_TYPES else 'thing'


def is_person(info: dict) -> bool:
    """A base character ref."""
    return kind(info) == 'person' and not info.get('character_ref')


def unit(name: str, info: dict) -> str:
    """The unit a ref belongs to: a variation's base, a view's place, else the ref itself."""
    return info.get('character_ref') or (area_of(name) if kind(info) == 'place' else name)


def units(refs: dict) -> dict[str, list[str]]:
    """unit → its refs: a person's base first, a place's truth view first."""
    out: dict[str, list[str]] = {}
    for n, i in refs.items():
        out.setdefault(unit(n, i), []).append(n)
    for u, members in out.items():
        # a walk-in vehicle is its room's views and its Exterior: the room's truth view first
        members.sort(key=lambda n: (n != u, next((i for i, v in enumerate(TRUTH_VIEWS) if n.endswith(v)),
                                                 len(TRUTH_VIEWS))))
    return out


def chapter_of(bible: dict | None, stem: str = '', sha: str | None = None) -> str | None:
    """The bible chapter a screenplay source is: by file stem (as casting finds it), else by text hash."""
    chapters = (bible or {}).get('chapters') or []
    return next((c['id'] for c in chapters if c['id'] == stem), None) or \
        next((c['id'] for c in chapters if sha and c.get('sha') == sha), None)


def annotate(refs: dict, bible: dict | None, chapter: str | None = None) -> None:
    """Each ref gets, in memory only, its entity's name in the text's script, aliases and story role; with a chapter,
    in_chapter marks whether the bible sees the entity in it (a ref the bible lacks stays in scope)."""
    for name, info in refs.items():
        e = (bible or {}).get('entities', {}).get(info.get('bible_key') or '') or find_entity(bible, name)
        if not e:
            continue
        own = ref_key(e['ref_name'])
        native = next((a for a in e['aliases'] if ref_key(a) == own), '')
        info.update(display_name=native, aliases=[a for a in e['aliases'] if a != native], role=e.get('role', ''))
        if g := (bible or {}).get('entities', {}).get(e.get('gang') or ''):
            info['gang'] = {'names': [g['ref_name'], *g['aliases']], 'crowd': g['crowd']}
        if chapter:
            info['in_chapter'] = chapter in e.get('chapters', [])
        if all_cast(e):  # its card from before its members were cast
            info.update(in_chapter=False, replaced=True)
    if chapter:
        out = {unit(n, i) for n, i in refs.items() if i.get('in_chapter') is False}
        logger.info(f"🎭 Refs scoped to {chapter}: {len(units(visible(refs)))} unit(s) kept, "
                    f"{len(out)} of other chapters left out")


def story_scope(bible: dict | None, chapter: str | None, refs: dict) -> dict:
    """What a plan may stage beyond its refs. episodics: the chapter's bible entities with no ref (below the casting
    threshold: background, unless a detour scene features one); detours: the chapter's bible detours, the only ones a
    scene may show — None for a bible built before detours were listed (no check then)."""
    if not bible:
        return {}
    entities = bible.get('entities', {})
    carded = {e['key'] for name, info in refs.items()
              if (e := entities.get(info.get('bible_key') or '') or find_entity(bible, name))}
    detours = None if 'detours' not in bible else [
        d for d in bible['detours'] if chapter is None or d.get('chapter') == chapter]

    def names(keys: list[str]) -> list[str]:
        return [entities[k]['ref_name'] for k in keys if k in entities and not all_cast(entities[k])]

    episodics = [{'ref_name': e['ref_name'], 'kind': kind(e), 'aliases': e.get('aliases', [])[:ALIASES],
                  'role': e.get('role', ''),
                  'detours': [d['id'] for d in detours or [] if e['key'] in (*d['where'], *d['who'])]}
                 for e in entities.values()
                 if e['key'] not in carded and not all_cast(e) and (chapter is None or chapter in e.get('chapters', []))]
    return {'episodics': episodics,
            'detours': None if detours is None else [{'id': d['id'], 'what': d['what'], 'where': names(d['where']),
                                                      'who': names(d['who'])} for d in detours]}


def place_type(name: str, outdoor: bool = False) -> str:
    """The ref type a scene's place gets when no card or bible entity names it: casting skips a card without one
    (Learning: every requested room came out type '', never cast)."""
    return 'Vehicle' if re.search(r'-Exterior$', name or '') else 'Outdoor' if outdoor else 'Room'


def requested_casting(episodes: dict, bible: dict | None, refs: dict, chapter: str | None = None) -> dict[str, dict]:
    """The blank cards a plan needs before its scenes can be written: each scene's cast_requests and each place it
    is set in, when no ref resolves the name. A garment or a place's furniture gets none: casting refuses it
    (`part_of_another`), so its card would stop every run. A name the bible knows takes its entity's ref_name,
    type and key; one it does not keeps the plan's type, source quote and, from a detour scene, the detour's period.
    Each card names the bible chapter asking (`chapter_of`; the plan's own chapter_id is a number), which keeps its
    ref in scope when the chapter is planned again.
    → {ref_name: card}."""
    cards = {}
    periods = {d['id']: d.get('period', '') for d in (bible or {}).get('detours') or []}
    for ep in episodes.get('episodes', []):
        for scene in ep.get('scenes', []):
            at = f"ep{ep.get('episode_id')}/s{scene.get('scene_local_id')}"
            period = periods.get(scene.get('detour_id') or '', '')  # a flashback's place is of its time
            outdoor = {p for a, b, _ in street_turns(scene) for p in (a, b)}
            places = [{'name': area_of(p) if kind == 'Vehicle' else p, 'type': kind}  # a vehicle, not its view
                      for p in [scene.get('location'), *(scene.get('environment') or {}).get('places', [])]
                      for kind in [place_type(p or '', environment_kind(scene) == 'area' or p in outdoor)]]
            for req in [*scene.get('cast_requests', []), *places]:
                name = (req.get('name') or '').strip()
                if not name or resolve(name, refs) or resolve(area_of(name), refs):
                    continue
                e = find_entity(bible, name)
                if part_of_another(e or {'key': ref_key(name), 'type': req.get('type')}):
                    continue
                card = cards.setdefault(e['ref_name'] if e else name, {
                    'name': e['ref_name'] if e else name, 'type': e['type'] if e else req.get('type', ''),
                    'bible_key': e['key'] if e else '', 'needs_cast': True, 'requested_by': [],
                    'chapter': chapter or ''})
                if not e and req.get('quote') and 'source_quote' not in card:
                    card |= {'source_quote': req['quote']} | ({'period': period} if period else {})
                if not e:  # what casting has to go on without a bible entity
                    card |= {k: req[k] for k in ('description', 'reason') if req.get(k) and not card.get(k)}
                card['type'] = card['type'] or req.get('type', '')  # a place listed before its cast_request
                card['requested_by'] += [at] if at not in card['requested_by'] else []
    return cards


def story_block(scope: dict) -> str:
    """The plan's PREVIOUS CHAPTER (`previously.load`), EPISODICS and BIBLE DETOURS blocks, '' without a scope."""
    out = [scope['previously']] if scope.get('previously') else []
    if scope.get('episodics'):
        out.append("EPISODICS — people, places and things of this chapter with NO reference card. One may be seen in "
                   "the background (a role word in name fields, never its ref_name). Only a scene built on a bible "
                   "detour may feature one: set in its place, or with its person acting. List every one a scene "
                   "features in its cast_requests: the screenplay stops for them to be cast.\n"
                   + json.dumps(scope['episodics'], ensure_ascii=False, indent=1))
    if scope.get('detours') is not None:
        out.append("BIBLE DETOURS — the only flashbacks, foresights and visions a scene may show. A detour scene "
                   "names its detour's id in detour_id, is set in its `where` and shows its `who`; a memory the "
                   "list lacks stays in the present scene, as voiceover.\n"
                   + json.dumps(scope['detours'], ensure_ascii=False, indent=1))
    return '\n\n'.join(out)


def visible(refs: dict) -> dict:
    """The refs in the chapter's scope."""
    return {n: i for n, i in refs.items() if i.get('in_chapter') is not False}


def _plate(info: dict, desc: str) -> str:
    return _EMPTY_PLATE.sub(' ', desc).strip() if kind(info) == 'place' else desc


def baseline(info: dict) -> str:
    """A ref's full description for the scene passes: a place's without its empty-plate sentences."""
    return _plate(info, info.get('visual_desc') or info.get('video_visual_desc', ''))


def look(info: dict) -> str:
    """A ref's look in the REFS roster: its short description, not visual_desc, the image prompt its card renders
    from (backdrop, camera, product lighting: 58k of a 135k-character plan prompt)."""
    return _plate(info, info.get('video_visual_desc') or info.get('visual_desc', ''))


def _common(info: dict) -> dict:
    return {'name': info.get('display_name', ''), 'aliases': (info.get('aliases') or [])[:ALIASES],
            'who': info.get('role') or info.get('logline_subject_info', ''), 'look': look(info)}


def _variations(refs: dict, members: list[str]) -> list[dict]:
    return [{k: x for k, x in (('ref_name', v), ('when', refs[v].get('context', '')), ('setting', refs[v].get('setting', '')))
             if x} for v in members[1:]]


def entries(refs: dict, behaviour: bool = False) -> dict[str, list[dict]]:
    """Visible units by kind: people with variations, places, things."""
    out: dict[str, list[dict]] = {k: [] for k in KINDS}
    for u, members in units(visible(refs)).items():
        head = refs[members[0]]
        k = kind(head)
        if k != 'place' and u not in refs:  # variations whose base has no ref
            continue
        if k == 'person':
            e = {'ref_name': u, **_common(head), 'gang': (head.get('gang') or {'names': ['']})['names'][0],
                 'setting': head.get('setting', ''), 'variations': _variations(refs, members)}
            if behaviour:
                e['behaviour'] = ' | '.join(filter(None, (head.get('behavioral_signature'),
                                                          head.get('physical_vocabulary'))))
        elif k == 'place':
            e = {'place': u, 'type': head.get('type', ''), **_common(head), 'setting': head.get('setting', ''),
                 'views': [m for m in members if '-View-' not in m]}  # a vehicle's; code picks a place's
        else:  # a thing's variations: its later states (a robot after it lost a leg)
            e = {'ref_name': u, **_common(head), 'setting': head.get('setting', ''), 'variations': _variations(refs, members)}
        out[k].append({key: v for key, v in e.items() if v})
    return {k: v for k, v in out.items() if v}


def block(refs: dict, behaviour: bool = False) -> str:
    """The REFS prompt block, or '' when there are none."""
    roster = entries(refs, behaviour)
    if not roster:
        return ''
    return f"""REFS — every person, place and thing with a reference card. The text calls each by `name` or an alias (inflected forms too).
- People: every name field you write (characters, pov_character, actor name, character, visual_ref, targets) is a person's ref_name, copied exactly. A look of another time or setting takes that person's variation ref_name in visual_ref (its `when` and `setting` say which), else the base ref_name; never another person's variation.
- A ref with a `setting` belongs to that world (era, technology, dress): a scene in it uses those refs, a scene in the book's own setting the refs without one. Anyone else: the name the text gives them, else a role word ('Waiter', 'Guard-2'); visual_ref '' — never an invented name.
- Places: a scene's location names its place; code picks the view each panel is seen from. A listed place is never renamed or re-invented.
- Things: a prop or reference with a card is its ref_name, copied exactly — in a state one of its variations shows (its `when` says which), that variation's ref_name; any other object is a short noun.
- `look` is a hint of how it appears; its reference image shows the rest, so what you write describes only what differs from it. {EMPTY_PLATES}
- Dialogue, voiceover and captions call people by `name` in {TARGET_LANGUAGE}.
{json.dumps(roster, ensure_ascii=False, indent=1)}"""


def _names(u: str, info: dict) -> list[str]:
    """Every spelling of a unit, longest first: its name with and without hyphens, bible name, aliases."""
    return sorted({u, u.replace('-', ' '), info.get('display_name') or '', *(info.get('aliases') or [])} - {''},
                  key=len, reverse=True)


_ENDING = re.compile(r'[аяоеёыийьую]{1,2}$', re.I)  # a Russian nominative ending: 'Чайная' → 'Чайн'
STEM = 4  # shortest stem kept: 'Хидео' stays whole rather than match every 'Хид…'

# Case endings alone where that stem is too long: 'Анна' → 'Анну', 'Павел' → 'Павла', 'отец' → 'отца'.
# The feminine ones keep the spelling's case: 'любой' is no Люба, 'в раю' no Рая
_FEMININE = re.compile(r'^([а-яё]{2,})[ая]$', re.I), r'(?-i:\1(?:а|я|ы|и|е|у|ю|ой|ою|ей|ею))'
_FLEETING = re.compile(r'^([а-яё]{2,})е([лц])$', re.I), r'\1\2(?:а|у|ом|ем|е)'


def _word(word: str) -> str:
    """A pattern of the word's inflected forms, 'е' and 'ё' alike ('Пётр' → 'Петра')."""
    if word.casefold() == 'лев':  # 'левый', 'левой рукой' are no Лев
        return '(?:лев|льва|льву|льве|львом)'
    stem, word = _ENDING.sub('', word), re.escape(word)
    forms = [(re.escape(stem) if len(stem) >= STEM else word) + r'\w{0,3}',
             *(rule.sub(cases, word) for rule, cases in (_FEMININE, _FLEETING))]
    return re.sub('[её]', '[её]', f"(?:{'|'.join(forms)})", flags=re.I)


def _mention(spelling: str) -> str:
    """A whole-word mention of an inflected form: each word's nominative ending dropped, then up to 3 letters
    ('Рэйдена', 'в чайной', 'меча Мурамасы')."""
    return rf'(?<!\w){r"[\s-]+".join(map(_word, spelling.split()))}(?!\w)'


def named_in(text: str, refs: dict) -> set[str]:
    """Units a text mentions by any of their spellings."""
    return {u for u, members in units(refs).items()
            if any(re.search(_mention(a), text or '', re.I) for a in _names(u, refs[members[0]]))}


def resolve(name: str, refs: dict) -> str | None:
    """The ref `name` means: match_ref first, else the unit whose bible name or alias it is — a person's base,
    a place's truth view, a thing."""
    if hit := match_ref(name, refs):
        return hit
    if not (key := ref_key(name or '')):
        return None
    return next((members[0] for u, members in units(refs).items()
                 if key in {ref_key(a) for a in _names(u, refs[members[0]])}), None)


def seen_from(name: str, refs: dict, places: list[str]) -> str | None:
    """The ref `name` means in a scene set in `places`: a vehicle the scene is not set in is seen from outside, its
    Exterior, not its unit's head, an interior view."""
    hit = resolve(name, refs)
    if not hit or (refs[hit].get('type') or '').lower() != 'vehicle' \
            or (u := unit(hit, refs[hit])) in {area_of(p) for p in places}:
        return hit
    return next((m for m in units(refs).get(u, []) if m.endswith('-Exterior')), hit)


def person(name: str, refs: dict) -> str | None:
    """The base character ref `name` means (a variation gives its base), or None for an extra or a non-person."""
    hit = resolve(name, refs)
    return unit(hit, refs[hit]) if hit and kind(refs[hit]) == 'person' else None


def actor_name(name: str, refs: dict) -> str:
    """An actor's name as the ledger and blocking key it: the person's base ref, but a group member keeps its index
    ('Arena-Attendant-2' is the second attendant, drawn from the Arena-Attendant card: merged, the two were one
    person in one spot, Sevens.07 S6), and an extra keeps its name."""
    hit = person(name, refs)
    return name if not hit or (re.search(r'-\d+$', name) and not re.search(r'-\d+$', hit)) else hit


def thing(name: str, refs: dict) -> str | None:
    """The object ref `name` means, or None."""
    hit = resolve(name, refs)
    return hit if hit and kind(refs[hit]) == 'thing' else None


def split_gang(name: str, refs: dict) -> list[str]:
    """The members `name` stands for when it is a whole gang with no card of its own, else []."""
    return [n for n, i in refs.items() if is_person(i) and (g := i.get('gang')) and not g['crowd']
            and ref_key(name or '') in map(ref_key, g['names'])]


def scoped(refs: dict, scene_spec: dict, prev_exit: dict | None = None) -> dict:
    """The refs this scene's prompts show, per kind: the units its contract lists, its location, environment places,
    disposition and instructions mention, or the previous scene ended with — they outrank the chapter scope; a kind with none of
    them keeps the chapter's units."""
    text = ' '.join([*(scene_spec.get(k) or '' for k in ('location', 'initial_disposition', 'scene_instructions')),
                     *(((scene_spec.get('environment') or {}).get('places')) or [])])  # every place of its environment
    state = (prev_exit or {}).get('state') or {}
    listed = [i.get('character', '') for k in ('entry_state', 'exit_state') for i in scene_spec.get(k) or []] + \
        [a.get('name', '') for a in state.get('actors', [])] + [p.get('name', '') for p in state.get('props', [])]
    us = units(refs)
    kinds = {u: kind(refs[m[0]]) for u, m in us.items()}
    keep = named_in(text, refs) | {unit(h, refs[h]) for n in listed if (h := resolve(n, refs))}
    said = ' '.join([text, *listed])
    keep |= {unit(n, i) for n, i in refs.items()  # 'the gang' is each of its people
             if any(re.search(_mention(a), said, re.I) for a in (i.get('gang') or {}).get('names', ()))}
    refs = {n: i for n, i in refs.items() if not i.get('replaced')}
    chapter = {unit(n, i) for n, i in visible(refs).items()}
    chosen = set().union(*({u for u in keep if kinds[u] == k} or {u for u in chapter if kinds[u] == k}
                           for k in KINDS))
    if keep:
        logger.info(f"      🎭 Scene refs: {', '.join(sorted(keep))}")
    return {n: {**i, 'in_chapter': True} if u in keep else i for n, i in refs.items() if (u := unit(n, i)) in chosen}


def with_used(scene_refs: dict, refs: dict, p1a: dict | None) -> dict:
    """scene_refs plus every ref Pass 1A put on an actor (and its base), so Pass 2 describes who is actually there."""
    used = {n for p in (p1a or {}).get('panels', []) for a in p.get('state', {}).get('actors', [])
            for n in (a.get('visual_ref'), end_look(p, a))}
    used |= {refs[n].get('character_ref') for n in used if n in refs}
    return {**scene_refs, **{n: refs[n] for n in used if n in refs and n not in scene_refs}}


def name_people(text: str, refs: dict) -> str:
    """Free text with every person's other spellings replaced by their ref_name, so code that finds people by name in
    a gaze_target ('смотрит на Рэйдена') finds the actor canonical_refs renamed. An [anchor-id] is kept: 'Janet' in
    [f-janets-table] made [f-Janet-Marie-Patzig-table] (Sevens.07 S1P1); so is a part of a hyphenated name: the alias
    'man' made Portly-Man Portly-Bathroom-Window-Man (Prize-v2)."""
    parts = re.split(r'(\[[^\]]*\])', text)
    for n, i in refs.items():
        if is_person(i) and (others := [a for a in _names(n, i) if a != n]):
            said = re.compile(rf"(?<!\w-)(?:{'|'.join(_mention(a) for a in others)})(?!-(?-i:[A-ZА-ЯЁ\d]))", re.I)
            parts[::2] = [said.sub(n, p) for p in parts[::2]]
    return ''.join(parts)
