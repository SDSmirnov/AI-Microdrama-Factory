"""Reads entities out of each chunk, grounded in its quotes."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from lib.core.prompts import AGENTS
from lib.core.schemas import BIBLE_CHUNK_SCHEMA, BIBLE_GLEAN_SCHEMA, BIBLE_SETUP_BATCH_SCHEMA
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import (
    ASK_ATTEMPTS, MAX_REPLY_TOKENS, Progress, _MISS, _ask, _cache_get, _cache_put, _cached, _fresh_calls, _hash,
    _local,
)
from lib.studio.bible.ref_names import ref_key
from lib.studio.bible.source_text import CHUNK_CHARS, Chunk, _locate, _names, _words
from lib.studio.geometry.rooms.street_rules import OUTDOOR_SIZE

logger = logging.getLogger(__name__)

SETUP_BATCH = 4         # setup notes read per call, together within chunk_chars
GROUNDED = 0.5          # a story chunk's reply with fewer of its quotes in the text is a loop or copied examples
GROUNDED_MIN = 30       # ... judged only from this many facts: a short reply may paraphrase
SETUP_REPLY_TOKENS = 12_000  # per setup note: they reply in ≤7.5k (2026-11-26); a loop on one cost 36k and 4 min

# ── pass 1: map + gleaning ──────────────────────────────────────────────────────
_RULES = """RULES
1. A fact is visual and physical: face, build, hair, clothing, carried items, built-in fixtures, furniture and where it stands, props, materials, colours, damage, light sources.
2. Facts hidden in actions count: "he took X from the Y in the wall" gives the room a Y set in the wall (fixture) and the man X (carried); "he sat on the Z by the W" gives the room a Z standing by a W, and the W.
3. A fact that compares entities belongs to each: "an A the colour of his B" gives the A that colour and the man a B of that colour.
X, Y, Z, W, A, B stand for whatever the fragment names: rules 2-3 show the form of a fact, never a fact of this text.
4. quote: the shortest verbatim span of the fragment, in its original language, that the fact rests on. Copy it once and move on: code locates every quote, do not re-check them. explicit=false when the fact is deduced rather than read.
5. A place is the room or area where action happens, named by function and owner (Detective-Office, Mansion-Living-Room, Mansion-Driveway); a house the text walks through gives one entity per room, and one walkable level is one room: an attic, a loft, a mezzanine, a gallery or a theatre balcony is its own place (Theatre-Hall and Theatre-Balcony; Stairwell and Stairwell-Attic), the stairs between them part of the lower one. Never a camera view. A vehicle people move about inside (an airliner, a ship, a train, a bus) is a Vehicle entity for its outside, and every compartment where action happens is its own Room entity named with the vehicle's ref_name first (Boeing-777-Cockpit, Boeing-777-Business-Cabin, Elektrichka-Carriage); a car's or taxi's seats are the Vehicle itself. Open air or water where people act, or that a vehicle the story shows from outside moves through, is an Outdoor place, open space and the deep sea too (a bathyscaphe over the vents of a trench: Trench-Vent-Field): people flying in suits through a meteor stream to a ship are in an Outdoor place such as Battleship-Approach-Space, not in the ship's rooms they are headed for.
6. ref_name: Title-Case-Kebab, letters, digits, hyphens. Proper names (people, families, temples, towns, ships) are copied in the text's own script and spelling, in the nominative, never transliterated or translated; code romanizes them. Everything else is English: Торюмон-Рэйден, Хонган-дзи-Ruins, Торюмон-House-Garden. A character by the name the text uses most; a named first-person narrator by that name, never Narrator. A place a named person or family owns starts with that name. Minor figures count (a waiter, a guard), and so does every object a character handles.
7. Only what a camera could film in this fragment's scenes, a detour included: a memory, a foresight or a vision told as events (a boy running across a courtyard, a messenger reading a decree at a gate) shows its people, places and objects like any scene. The place a detour is set in is a place entity even when it is named once (a memory of years on a coast: that coast). Not an entity: a place only named outside a detour (a province, a far-off city), a being only mentioned or prayed to, the sky or weather as a backdrop (a sky or space people move through is a place, rule 5), an abstraction, an illustration marker such as [Картинка: …].
8. No fact the text neither states nor implies.
9. Report only what is there: leave out any kind the fragment says nothing about. Never write a fact such as "none", "not described" or "no details given", and never repeat a fact. Each thing once: never list synonyms, alternatives or numbered variants of one item. An entity with nothing visual still gets its names and role, with an empty facts list."""

_RULES += f"\n10. type: {AGENTS}\n11. {OUTDOOR_SIZE}"

_SETUP_NOTE = """This fragment is NOT story text: it is the production consultant's setup note for chapter {chapter} — room sizes, distances, required objects and their places, the state of things before a scene. Extract its facts the same way (explicit=false: they are planned, not narrated); leave every time field empty. Its staging (who stands, sits, walks or does what) is no fact: only things, sizes, places and what someone wears or carries. Of alternatives ("A or B", "optional") take the first, never both. Production words are the thing itself in the story's world: prop blood is blood, makeup or a prosthetic is the wound or scar it makes, an actor is the character; a fact about filming is no fact."""

_SETUP_CAST = """Attach every fact to one of the chapter's story entities below, under its exact ref_name; a role word (the hero, the son, the father, the teacher) means the named character it stands for. Leave out whatever is none of them: the note may fill in the story, never add to it. A place is one closed room with one size: a fact of a room the list lacks (the corridor beside a ward, the bedroom next to an office) is none of them, never its neighbour's.
STORY ENTITIES:
{known}"""

_CANON_NOTE = """This fragment is NOT story text: it is the story's canon — what is known of its world and people from outside the text (the series' other books, the author's world, the real era and its material culture). Extract its facts the same way (explicit=false: they are known, not narrated); leave every time field empty. Only looks — faces, builds, hair, dress, gear, vehicles, buildings, materials — never events, deeds or temperament. Of alternatives take the first."""

_CANON_CAST = """Attach every fact to one of the story's entities below, under its exact ref_name; a canon name in another script or spelling means the entity it names. A fact of the world as a whole (its dress, its building, its technology) goes to each listed entity it shows on. Leave out whatever is none of them: the canon may fill in the story, never add to it.
STORY ENTITIES:
{known}"""


def _note(c: Chunk) -> str:
    """A setup chunk's preamble: what the note is and the entities its facts may attach to."""
    note, cast = (_CANON_NOTE, _CANON_CAST) if c.canon else (_SETUP_NOTE.format(chapter=c.chapter), _SETUP_CAST)
    return f"{note}\n{cast.format(known=chr(10).join(c.known))}"


def _world_block(world: str, rule: str) -> str:
    return f"\nSTORY WORLD — the real place and time this novel builds on:\n{world}\n{rule}\n" if world else ''


def _guide_block(guide: str) -> str:
    """The `spirit` guide: which details and looks matter; it steers what is listed, never adds an unquoted fact."""
    return (f"\nSTORY GUIDE — the showrunner's notes from the whole novel: the details and looks this story depends "
            f"on. Follow it wherever these references bear it out; it never adds a fact they lack.\n{guide}\n"
            if guide else '')


_WORLD_READ = ("Read every fact in this world's material culture. A thing it lists as not in this world is a "
               "misreading unless the fragment names it verbatim: then it is the novel's own departure, keep it.")


def _chunk_prompt(c: Chunk) -> str:
    setup = f"\n{_note(c)}\n" if c.setup else ''
    return f"""You are a script supervisor building a novel's continuity bible before any frame is drawn.
List every character, room, vehicle, outdoor place and object fragment {c.id} shows, with every visual fact.
{setup}{_world_block(c.world, _WORLD_READ)}{_guide_block(c.guide)}
{_RULES}

TIME: cues = verbatim phrases that place the fragment in story time ("на следующее утро", "через неделю", "двадцать лет назад", a date, a weekday); label = when this is relative to the story so far ("same evening", "a week later", "flashback: childhood"); season, month, time_of_day, weather as stated or clearly implied (a carnival in Venice is February: winter, early dark; a harvest is autumn), else empty; detour = flashback / foresight / vision when the whole fragment is one (an earlier time; a future — a premonition, prophecy, a war to come; a dream, fantasy, hallucination), else none; setting = the fragment's world when it is not the book's own (era or year, place, technology, dress, rules of reality), else empty.
DETOURS: first, every passage inside the fragment shown as events outside the story's present, one entry each in reading order: kind (flashback, foresight, vision), starts_at and ends_at = its verbatim first and last words, then its own time cues, fields and setting. A passing reference to another time ("he had been a soldier", "he would die young") is no detour; a recalled scene given in images is one, however short ("he remembered the years on the coast, the narrow cold eyes of his teacher": a place, a person, a look). Second, every point inside the fragment where the present itself jumps forward a day or more ("Some months later", "the next morning", a title card with a later date): kind = time jump, starts_at = the first words after the jump (its scene heading when it has one), ends_at empty (it runs to the next jump or the fragment's end), with the season, month, time_of_day and weather of that later time, never those before the jump; TIME above is then the fragment's opening. [] when there is none or the whole fragment is one.

<FRAGMENT id="{c.id}">
{c.text}
</FRAGMENT>"""


def _found_list(entities: list[dict]) -> str:
    return "\n".join(f"- {e['ref_name']} ({e.get('type')}): " + "; ".join(f['fact'] for f in e.get('facts') or [])
                     for e in entities) or "(nothing)"


def _glean_prompt(c: Chunk, found: list[dict]) -> str:
    return f"""You are re-reading fragment {c.id} for a novel's continuity bible. The reads so far found:
{_found_list(found)}

First reads often miss minor characters, furniture, fixtures, carried items, clothing details, colours, objects handled in actions, things only implied by what people do. Re-read sentence by sentence and return ONLY what is missing and on screen — new entities, or new facts for listed ones under the same ref_name. An empty list is a good answer when nothing is missing.
{_world_block(c.world, _WORLD_READ)}
{_RULES}

<FRAGMENT id="{c.id}">
{c.text}
</FRAGMENT>"""


def _merge_entities(entities: list[dict]) -> list[dict]:
    """Same ref_name → one entity; same fact (by words) once."""
    out: dict[str, dict] = {}
    for e in entities:
        k = ref_key(e.get('ref_name', ''))
        if not k:
            if re.search(r'\w', e.get('ref_name') or ''):
                logger.warning(f"  ⚠️  {e['ref_name']!r}: no Latin or Cyrillic letters to key — dropped")
            continue
        m = out.setdefault(k, {**e, 'names': [], 'facts': []})
        m['names'] = list(dict.fromkeys(m['names'] + (e.get('names') or [])))
        seen = {_words(f['fact']) for f in m['facts']}
        for f in e.get('facts') or []:
            if f.get('fact') and _words(f['fact']) not in seen:
                seen.add(_words(f['fact']))
                m['facts'].append(f)
    return list(out.values())


def _size(entities: list[dict]) -> int:
    return len(entities) + sum(len(e['facts']) for e in entities)


def _ungrounded(c: Chunk, reply) -> str:
    """Why a story chunk's reply is not the text's (most of its many quotes are not in it: the model looped on
    a list or copied the prompt's examples), else ''. Setup notes are paraphrased, never judged."""
    if c.setup or not isinstance(reply, dict):
        return ''
    quotes = [f.get('quote') or '' for e in reply.get('entities') or [] if isinstance(e, dict)
              for f in e.get('facts') or [] if isinstance(f, dict)]
    found = sum(_locate(c.text, q) is not None for q in quotes)
    return f"{found}/{len(quotes)} quotes in the text" if len(quotes) >= GROUNDED_MIN and found < GROUNDED * len(
        quotes) else ''


def _ask_grounded(llm: BaseLLM, prompt: str, schema: dict, c: Chunk) -> dict | None:
    """_ask, drawn again when the reply is not grounded in the chunk; still ungrounded → None, logged."""
    for attempt in range(1, ASK_ATTEMPTS + 1):
        reply = _ask(llm, prompt, schema, SETUP_REPLY_TOKENS if c.setup else MAX_REPLY_TOKENS)
        if not (why := _ungrounded(c, reply)):
            return reply
        logger.error(f"  ❌ {c.id}: ungrounded reply {attempt}/{ASK_ATTEMPTS} ({why}) — a loop or copied examples")
    return None


def _chunk_entry(c: Chunk, gleanings: int, cache: Path) -> tuple[Path, str]:
    """The chunk's cache path and key; a setup note's are the same whether it is read alone or in a batch."""
    blank = replace(c, text='')
    return (cache / 'chunks' / f'{c.id.replace("#", "_").replace("@", "_")}.json',
            _hash(c.text, gleanings, c.setup, _RULES, _chunk_prompt(blank), _glean_prompt(blank, [])))


def _setup_batch_prompt(notes: list[Chunk]) -> str:
    blocks = "\n\n".join(f"""{_note(c)}
<FRAGMENT id="{c.id}">
{c.text}
</FRAGMENT>""" for c in notes)
    return f"""You are a script supervisor building a novel's continuity bible before any frame is drawn.
Read each of the {len(notes)} setup notes below on its own: list the entities it shows, with every visual fact, under its fragment id. A fact of one note never goes to another.
{_world_block(notes[0].world, _WORLD_READ)}
{_RULES}

{blocks}"""


def _extract_setup_batches(notes: list[Chunk], llm: BaseLLM, cache: Path, force: bool, workers: int) -> set[str]:
    """Setup notes not yet cached, read SETUP_BATCH per call within CHUNK_CHARS (a note is a short list, a call
    each is mostly prompt). Each answer is stored as that note's own chunk entry, where the solo read finds it;
    a note the reply drops stays uncached and is read alone. → chunk ids stored."""
    todo = [c for c in notes if force or _cache_get(*_chunk_entry(c, 0, cache)) is _MISS]
    packs, cur = [], []
    for c in todo:
        if cur and (len(cur) >= SETUP_BATCH or sum(len(n.text) for n in cur) + len(c.text) > CHUNK_CHARS):
            packs.append(cur)
            cur = []
        cur.append(c)
    packs = [p for p in packs + [cur] if len(p) > 1]
    if not packs:
        return set()
    logger.info(f"📖 Pass 1a: {sum(map(len, packs))} setup note(s) in {len(packs)} batch(es)...")

    def run(pack: list[Chunk]) -> list[str]:
        _local.misses = _fresh_calls() + 1
        reply = _ask(llm, _setup_batch_prompt(pack), BIBLE_SETUP_BATCH_SCHEMA,
                     min(MAX_REPLY_TOKENS, SETUP_REPLY_TOKENS * len(pack)))
        notes_by_id = {}
        for n in (reply or {}).get('notes') or []:
            if isinstance(n, dict) and isinstance(n.get('entities'), list):
                notes_by_id.setdefault(str(n.get('id') or ''), n)
        stored = []
        for c in pack:
            if (n := notes_by_id.get(c.id)) is not None:
                _cache_put(*_chunk_entry(c, 0, cache), {'time': {}, 'entities': _merge_entities(n['entities']),
                                                        'gleaned': []})
                stored.append(c.id)
        return stored

    progress, stored = Progress('setup batches', len(packs)), set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for done in ex.map(lambda pack: progress.run(lambda: run(pack), lambda r: f"{len(r)}/{len(pack)} read"
                                                     + ('' if len(r) == len(pack) else '; the rest alone next')),
                           packs):
            stored.update(done)
    return stored


def _extract(c: Chunk, llm: BaseLLM, gleanings: int, cache: Path, force: bool) -> dict | None:
    def run():
        first = _ask_grounded(llm, _chunk_prompt(c), BIBLE_CHUNK_SCHEMA, c)
        if not isinstance(first, dict):
            return None
        found, gleaned = _merge_entities(first.get('entities') or []), []
        for i in range(gleanings):
            more = _ask_grounded(llm, _glean_prompt(c, found), BIBLE_GLEAN_SCHEMA, c)
            if more is None:  # a failed re-read is not "nothing missing": use what we have, cache nothing
                return {'time': first.get('time') or {}, 'detours': first.get('detours') or [], 'entities': found,
                        'gleaned': gleaned, 'partial': True}
            merged = _merge_entities(found + (more.get('entities') or []))
            gained = _size(merged) - _size(found)
            logger.debug(f"  🔍 {c.id}: re-read {i + 1} +{gained}")
            gleaned.append(max(gained, 0))
            if gained <= 0:
                break
            found = merged
        return {'time': first.get('time') or {}, 'detours': first.get('detours') or [], 'entities': found,
                'gleaned': gleaned}

    return _cached(*_chunk_entry(c, gleanings, cache), run, force)


def _chunk_status(c: Chunk, seen: set[str]):
    """Status line of a finished chunk; names entities no earlier chunk had."""
    def describe(r):
        if r is None:
            return f"{c.id}: ❌ extraction failed"
        ents = r['entities']
        new = [e['ref_name'] for e in ents if ref_key(e['ref_name']) not in seen]
        seen.update(ref_key(e['ref_name']) for e in ents)
        reads = ' '.join(f'+{g}' for g in r.get('gleaned') or []) + (' ❌' if r.get('partial') else '') or '-'
        when = (r.get('time') or {}).get('label', '')
        return (f"{c.id}: {len(ents)} entities, {sum(len(e['facts']) for e in ents)} facts (re-reads {reads})"
                + (f" · {when}" if when else '') + (f" · new: {_names(new)}" if new else ''))
    return describe
