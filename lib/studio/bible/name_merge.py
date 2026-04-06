"""Merges the names of one entity across chapters."""
import logging
import re
from difflib import SequenceMatcher
from pathlib import Path

from lib.core.prompts import OPEN_FRONT
from lib.core.schemas import BIBLE_RESOLVE_SCHEMA
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import Progress, _ask, _cached, _hash
from lib.studio.bible.ref_names import ref_key
from lib.studio.bible.source_text import Chunk, _ambiguous, _detours, _locate, _passage, _sentence, _words
from lib.studio.geometry.rooms.room_models import animal_size_m

logger = logging.getLogger(__name__)

RESOLVE_BATCH = 150     # candidate rows per resolve call

# ── pass 2: references + resolve ────────────────────────────────────────────────
_NULL_FACT = re.compile(r"\s*((none|n/?a|nothing|unknown)\b|not (described|given|mentioned|specified|stated)\b"
                        r"|no\b.*\b(given|described|mentioned|specified|stated)\b)", re.I)
_PLACEHOLDERS = {'', 'none', 'null', 'n-a', 'na', 'unknown', 'unnamed', 'nobody', 'nothing', 'no-one'}


def _copied(c: Chunk, entities: list[dict]) -> set[tuple[str, str, str]]:
    """(key, fact, quote) a reply copied from another entity of the chunk: the same fact on the same quote, where
    the quoted sentences name the other one and never this one. A weak model handed Meta Yason's whole spacesuit
    list, quotes and all ("Керк и Ясон … надели боевые скафандры", while Meta stayed at the console); grounding
    passes it, every quote being in the text. Judged per pair: one shared sentence naming this one keeps all it shares
    with that other. People only: a room shares its furniture's facts by design (_RULES 2), and the sentence names
    the desk, not the office."""
    if c.setup:
        return set()
    people = [e for e in entities if e.get('type') == 'Character']
    names = {ref_key(e.get('ref_name', '')): {s for n in e.get('names') or [] if (s := _stem(n))} for e in people}
    citing: dict[tuple[str, str], set[str]] = {}
    for e in people:
        for f in e.get('facts') or []:
            citing.setdefault((_words(f.get('fact', '')), _words(f.get('quote', ''))), set()).add(
                ref_key(e.get('ref_name', '')))
    said: dict[str, str] = {}   # quote → its sentence, stemmed and padded; '' when not in the text
    for _, q in citing:
        if q not in said:
            pos = _locate(c.text, q)
            said[q] = '' if pos is None else f" {_stem(_sentence(c.text, pos))} "
    named = lambda key, q: any(f" {n} " in said[q] for n in names.get(key, ()))
    out = set()
    for a in names:
        for b in names.keys() - {a}:
            shared = [(f, q) for (f, q), keys in citing.items() if {a, b} <= keys and said[q]]
            if any(named(b, q) for _, q in shared) and not any(named(a, q) for _, q in shared):
                out.update((a, f, q) for f, q in shared)
    return out


def _references(chunks: list[Chunk], extracted: dict, assign: dict) -> tuple[list[dict], dict[str, dict]]:
    """Every fact becomes a reference (a call site) with a stable id <chunk>/<n>, so an edit in one chunk
    leaves every other reference id — and the enrich caches keyed by them — unchanged.
    → (references in reading order, key → candidate)."""
    refs, cands, home = [], {}, {}  # home: story key → (chapter, period) of the first story chunk naming it
    for c in (c for c in chunks if not c.setup):
        for e in (extracted.get(c.id) or {}).get('entities') or []:
            home.setdefault(ref_key(e.get('ref_name', '')), (c.chapter, assign[c.id]))
    for c in chunks:
        demoted, n, said = 0, 0, f" {_stem(c.text)} "
        spans = _detours(c, extracted)
        entities = (extracted.get(c.id) or {}).get('entities') or []
        copied = _copied(c, entities)
        for e in entities:
            key = ref_key(e.get('ref_name', ''))
            if key in _PLACEHOLDERS:
                logger.debug(f"  {c.id}: placeholder entity {e.get('ref_name')!r} dropped")
                continue
            if c.setup and key not in home:  # "the hero", "the son": a setup note never adds an entity
                logger.debug(f"  {c.id}: setup-only entity {e.get('ref_name')!r} dropped")
                continue
            cand = cands.setdefault(key, {'ref_name': e['ref_name'], 'types': {}, 'names': set(), 'roles': [],
                                          'refs': []})
            cand['types'][e.get('type')] = cand['types'].get(e.get('type'), 0) + 1
            # a name the fragment does not contain is made up: 'Ivamoto-Mother', 'Фудзимото +3'; a setup note's
            # are its own Russian case forms and crew words ('отца', 'актёра'), never the text's
            if not c.setup:
                cand['names'].update(nm for nm in e.get('names') or []
                                     if (s := _stem(nm)) and f" {s} " in said and not _not_name(nm, e['ref_name']))
            if e.get('role') and e['role'] not in cand['roles']:
                cand['roles'].append(e['role'])
            for f in e.get('facts') or []:
                if _NULL_FACT.match(f.get('fact', '')) and not f.get('quote', '').strip():
                    continue  # "none", "no details given": a placeholder, not a fact
                if (key, _words(f.get('fact', '')), _words(f.get('quote', ''))) in copied:
                    n += 1    # the other references keep their ids, and so their enrich caches
                    logger.debug(f"  {c.id}: {e.get('ref_name')}: copied fact {f.get('fact')!r} dropped")
                    continue
                pos = None if c.setup else _locate(c.text, f.get('quote', ''))
                explicit = bool(f.get('explicit')) and pos is not None
                demoted += bool(f.get('explicit')) and pos is None and not c.setup
                if pos is not None and _ambiguous(c.text, f['quote'], pos):
                    pos = None  # read, but no place: no excerpt, no detour, the chunk's period
                n += 1
                # canon is timeless and chapterless: it joins the entity where the story first shows it
                chapter, period = home[key] if c.canon else (c.chapter, assign[_passage(spans, pos) or c.id])
                ref = {'id': f'{c.id}/{n}', 'key': key, 'chunk': c.id, 'chapter': chapter, 'period': period,
                       'kind': f.get('kind', ''), 'fact': f.get('fact', ''),
                       'quote': f.get('quote', ''), 'explicit': explicit,
                       'origin': 'canon' if c.canon else 'setup' if c.setup else 'story',
                       'offset': None if pos is None else c.start + pos}
                refs.append(ref)
                cand['refs'].append(ref['id'])
        if demoted:
            logger.warning(f"  ⚠️  {c.id}: {demoted} quote(s) not found in the text → deduced")
    _setup_periods(refs)
    return refs, cands


def _setup_periods(refs: list[dict]) -> None:
    """A setup reference takes the period of its entity's story references in its chapter when they share one: a
    note is timeless, and one staging a flashback's room gave it the chapter's later period."""
    seen: dict[tuple[str, str], set[str]] = {}
    for r in refs:
        if r['origin'] == 'story':
            seen.setdefault((r['key'], r['chapter']), set()).add(r['period'])
    for r in refs:
        if r['origin'] == 'setup' and len(only := seen.get((r['key'], r['chapter']), ())) == 1:
            r['period'] = next(iter(only))


def _type_of(cand: dict) -> str:
    return max(cand['types'], key=cand['types'].get)


_ENDING = re.compile(r'(ами|ями|ого|его|ому|ему|ой|ей|ий|ый|ая|яя|ое|ее|ам|ям|ах|ях|ом|ем|ов|ев|[аяуюеоыиьй])$')


def _stem(name: str) -> str:
    """A name without Russian case endings: «дознавателя» and «Дознаватель» meet."""
    return ' '.join(_ENDING.sub('', w) if len(w) > 4 else w for w in re.findall(r'\w+', name.casefold().replace('ё', 'е')))


_PRONOUNS = frozenset('he him his she her hers it its they them their theirs он она оно они его её ее ему ей им ими '
                      'него неё нее нему ней них ним нём нем'.split())
_CREW = frozenset(map(_stem, 'актёр персонаж герой героя actor character'.split()))  # 'главного героя', 'актёра'
_ANYONE = frozenset(_stem(f'{article}{noun}') for article in ('', 'a ', 'the ') for noun in (
    'man men woman women boy girl guy person people человек люди мужчина женщина девушка парень парня'.split()))


def _not_name(name: str, ref_name: str) -> bool:
    """A pronoun, a crew word or a bare 'the man': 'he' in Martin's aliases named every man of his scenes. 'The man' is
    the name of The-Man, and so is a script's cue 'МУЖЧИНА' (WWIMF)."""
    stem = _stem(name)
    return name.strip().casefold() in _PRONOUNS or any(w in _CREW for w in stem.split()) \
        or stem in _ANYONE and _stem(ref_name) not in _ANYONE and not name.isupper()


def _shared_names(keys: list[str], cands: dict[str, dict]) -> dict[str, list[str]]:
    """key → the other keys that use one of its names, inflection aside."""
    by_stem: dict[str, set[str]] = {}
    for k in keys:
        for n in cands[k]['names']:
            by_stem.setdefault(_stem(n), set()).add(k)
    return {k: sorted({o for n in cands[k]['names'] for o in by_stem[_stem(n)]} - {k}) for k in keys}


_PLACES = ('Room', 'Outdoor')  # a yard or porch is a room in one chapter, outdoors in the next: resolved together


def _resolve_type(cand: dict) -> str:
    return 'place (room or outdoor area)' if _type_of(cand) in _PLACES else _type_of(cand)


def _spelling_variants(keys: list[str]) -> dict[str, list[str]]:
    """key → the other keys that differ from it only in how a word is spelled (toryumon / toryomon)."""
    canon: dict[str, str] = {}
    for t in sorted({t for k in keys for t in k.split('-')}):
        canon[t] = next((c for c in dict.fromkeys(canon.values()) if min(len(t), len(c)) >= 5 and t[0] == c[0]
                         and SequenceMatcher(None, t, c).ratio() >= 0.8), t)
    form = {k: '-'.join(canon[t] for t in k.split('-')) for k in keys}
    return {k: [o for o in keys if o != k and form[o] == form[k]] for k in keys}


def _production_name(name) -> bool:
    """A Title-Case name, not a bare lowercase key ('sad') or an empty one."""
    return isinstance(name, str) and bool(re.search(r'\w', name)) and name.strip()[0].isupper()


def _resolve_prompt(rows: list[str], etype: str, previous: list[list[str]] = ()) -> str:
    before = ("\nThe previous build merged (keep a group unless these rows show it is wrong):\n"
              + "\n".join(f"  {' + '.join(g)}" for g in previous) + "\n") if previous else ''
    return f"""You are a script supervisor merging a novel's {etype} list after a fragment-by-fragment read.
Each row: key | name | names used in the text | role | references | other keys using one of its names or spelling it differently (a hint, not proof: different rooms share a word like "hall").

{chr(10).join(rows)}
{before}
Return merges: groups of keys that denote the SAME entity — one person under first name, surname, nickname, title or rank; one room or car under different names. Different rooms of one house, a person and their outfit, a person and their horse or dog ("Ned's roan" is a horse, not Ned) stay separate. {OPEN_FRONT} An open-front business and the street or square it stands on merge, under the street's name. List only groups of two or more keys, each key at most once; ref_name is the canonical Title-Case-Kebab name: proper names copied from the members' names in the text's own script, in the nominative; everything else English.

Return names: each key whose name is not a production name yet — a common noun in Russian or another language, a bare lowercase key, a vague word — with its production name: Title-Case-Kebab; a place by owner and function (<Owner>-House-Garden, <Owner>-Office); common words in English; proper names exactly as the text writes them. Leave out keys whose name is already right."""


def _mounts(members: list[str], name: str) -> list[str]:
    """Members that are another member's animal ('ned-horse' beside 'ned') in a group not named as one: merged, the man
    took his horse's name and facts."""
    return [] if animal_size_m(name) else [k for k in members if animal_size_m(k) and any(
        k.startswith((f'{o}-', f'{o}s-')) for o in members if o != k)]


def _resolve(cands: dict[str, dict], llm: BaseLLM, cache: Path, force: bool,
             previous: list[list[str]] = ()) -> dict[str, dict]:
    """canonical key → {ref_name, keys}; per type (rooms and outdoor places together), in batches. Every key
    lands in exactly one group. The same call names each group: a common noun or a bare key the reads left
    becomes a production name, unless it would take another group's name; keys never change.
    previous: the last build's merge groups, shown as a hint (not a cache-key input) so merges stay stable."""
    groups: dict[str, dict] = {}
    taken: set[str] = set()
    renames: dict[str, str] = {}
    by_type: dict[str, list[str]] = {}
    for k, cand in sorted(cands.items()):
        by_type.setdefault(_resolve_type(cand), []).append(k)
    progress = Progress('resolve', sum(-(-len(keys) // RESOLVE_BATCH) for keys in by_type.values() if len(keys) > 1))
    for etype, keys in by_type.items():
        for b in range(0, len(keys), RESOLVE_BATCH):
            batch = keys[b:b + RESOLVE_BATCH]
            if len(batch) < 2:
                continue
            shared, variants = _shared_names(batch, cands), _spelling_variants(batch)
            before = [m for g in previous if len(m := [k for k in g if k in batch]) > 1]
            rows = [f"  {k} | {cands[k]['ref_name']} | {', '.join(sorted(cands[k]['names']))} | "
                    f"{' / '.join(cands[k]['roles'][:2])} | {len(cands[k]['refs'])} | "
                    f"{', '.join(sorted({*shared[k], *variants[k]}))}" for k in batch]
            result = progress.run(lambda: _cached(
                cache / 'resolve' / f'{ref_key(etype)}-{b // RESOLVE_BATCH:03d}.json',
                _hash(rows, _resolve_prompt([], etype)),
                lambda: _ask(llm, _resolve_prompt(rows, etype, before), BIBLE_RESOLVE_SCHEMA), force),
                lambda r: f"{etype}: {len(batch)} name(s), "
                          + ("❌ failed" if r is None else f"{len(r.get('merges') or [])} merge group(s), "
                                                           f"{len(r.get('names') or [])} renamed"))
            if result is None:
                logger.warning(f"  ⚠️  resolve {etype} batch {b // RESOLVE_BATCH}: failed — names stay separate")
            for n in (result or {}).get('names') or []:
                if isinstance(n, dict) and n.get('key') in batch and _production_name(n.get('ref_name')):
                    renames[n['key']] = n['ref_name'].strip()
            for g in (result or {}).get('merges') or []:
                if unknown := set(g.get('keys') or []) - set(batch):
                    logger.warning(f"  ⚠️  resolve: keys outside the batch ignored: {sorted(unknown)}")
                members = [k for k in dict.fromkeys(g.get('keys') or []) if k in batch and k not in taken]
                if mounts := _mounts(members, g.get('ref_name') or ''):
                    logger.warning(f"  ⚠️  resolve: {', '.join(mounts)} kept apart from {g['ref_name']}, their owner")
                    members = [k for k in members if k not in mounts]
                if len(members) < 2:
                    continue
                canon = ref_key(g.get('ref_name', ''))
                # A canonical key must not steal another entity's key or an earlier group's.
                if not canon or (canon in cands and canon not in members) or canon in groups:
                    canon = members[0]
                groups[canon] = {'ref_name': g.get('ref_name') or cands[members[0]]['ref_name'], 'keys': members}
                taken.update(members)
                logger.info(f"  🔗 {groups[canon]['ref_name']} ← {', '.join(members)}")
    groups.update({k: {'ref_name': c['ref_name'], 'keys': [k]} for k, c in cands.items() if k not in taken})
    _name_groups(groups, cands, renames)
    _absorb_bare(groups, cands)  # after naming: an absorbed spelling never names its owner
    return groups


def _absorb_bare(groups: dict[str, dict], cands: dict[str, dict]) -> None:
    """A group with no facts whose every name is part of a name of exactly one other group of its kind, one with
    facts, is that entity under another spelling the resolve call left apart ('toriiomon-hideo' with
    'Торюмон Хидео', 'Хидео-сан' → 'hideo'): its keys join that group. An unmatched or ambiguous one stays."""
    words = {k: [set(_stem(n).split()) for c in g['keys'] for n in cands[c]['names']] for k, g in groups.items()}
    facts = {k: any(cands[c]['refs'] for c in g['keys']) for k, g in groups.items()}
    kind = {k: _resolve_type(cands[g['keys'][0]]) for k, g in groups.items()}
    for k in [k for k in groups if not facts[k] and words[k]]:
        owners = [o for o in groups if o != k and facts[o] and kind[o] == kind[k]
                  and all(any(w <= m for m in words[o]) for w in words[k])]
        if len(owners) == 1:
            bare = groups.pop(k)
            groups[owners[0]]['keys'] += bare['keys']
            logger.debug(f"  {bare['ref_name']} (no facts) → {groups[owners[0]]['ref_name']}")


def _name_groups(groups: dict[str, dict], cands: dict[str, dict], renames: dict[str, str]) -> None:
    """Each group's production name: a member's rename, else its merge name, else the best-read member's own
    name — the first that is a production name (a rename is the model's explicit fix of a name). Biggest groups choose first; a name another group already took
    falls back to the group's read name, so ref names stay unique."""
    taken: set[str] = set()
    for g in sorted(groups.values(), key=lambda g: -sum(len(cands[k]['refs']) for k in g['keys'])):
        read = max((cands[k]['ref_name'] for k in g['keys']), key=lambda n: (_production_name(n), len(n)))
        options = [*(renames.get(k, '') for k in g['keys']), g['ref_name'] if len(g['keys']) > 1 else '', read]
        name = next((n for n in options if _production_name(n) and ref_key(n) not in taken), g['ref_name'])
        if name != g['ref_name']:
            logger.debug(f"  ✏️  {g['ref_name']} → {name}")
        g['ref_name'] = name
        taken.add(ref_key(name))
