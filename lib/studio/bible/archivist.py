"""Story bible: a multi-pass collector of every character, place, vehicle and object of a book,
versioned by story time — reverse-engineering versioned API docs from every call site.

One call over a long text misses things (casting finds 10 items, the next run 12 more), and a look
in week 1 need not hold in week 2. So:

  1  map      chunk by chunk (paragraph-aligned, ~chunk_chars): entities with facts and verbatim
              quotes (the call sites), then up to `gleanings` re-reads of the same chunk that ask only
              for what was missed, stopping when nothing new comes back. Quotes are located in code;
              a quote that is not in the text demotes its fact to deduced.
  1b time     a sequential pass over every chunk's time cues: story periods (new day, stated jump, a detour —
              flashback, foresight, vision) in story order, one per chunk, each with its setting when it is not the
              book's (era, world: a T-800 in 1984 and in 2029 are two settings, so two looks).
  2  resolve  per type, in batches: names of one entity merged; each reference lands on one entity. Code keeps
              only names the fragment contains, joins a factless entity to the one entity holding all its names,
              and drops an alias two entities share.
  3  enrich   per entity: its references + the source excerpts around them → base description, features
              (from which period), variants (item, variance, time_context, context, description),
              conflicts; every claim cites reference ids, checked in code. Entities that fit one call are
              described up to ENRICH_BATCH per call (grouped by chapter, within ENRICH_BUDGET), each answer
              cached as that entity's own; a bigger one goes alone, in budget-sized parts merged hierarchically.

Every call is cached by content hash under <bible_dir>/.cache. Output: story_bible.json + .md.
"""
import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from lib.core.source_reader import read_source
from lib.core.utils import TIME_JUMP, atomic_write, detour
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import Progress, VERSION
from lib.studio.bible.bible_query import foreshadowed, mentioned_chapters, render_markdown
from lib.studio.bible.complexes import _complexes
from lib.studio.bible.enrichment import _drop_bleed, _enrich, _enrich_batches, _subject, carry_gaps
from lib.studio.bible.extraction import _chunk_status, _extract, _extract_setup_batches
from lib.studio.bible.gangs import _gangs, known_gangs
from lib.studio.bible.name_merge import _PLACEHOLDERS, _references, _resolve, _stem
from lib.studio.bible.ref_names import ref_key
from lib.studio.bible.source_text import CHUNK_CHARS, Chunk, _detours, _units, chunk_chapter
from lib.studio.bible.story_timeline import _timeline
from lib.studio.continuity.ledger import PLACE_TYPES

logger = logging.getLogger(__name__)

GLEANINGS = 2           # "what did you miss" re-reads per chunk; stop early when nothing new

SYSTEM_PROMPT = ("You read a novel for its continuity bible: what every character, place and object looks like, "
                 "by story time. Report what the text gives, nothing more. Reply with the JSON the schema asks for.")


def _entity_status(e: dict, rank: dict[str, int]) -> str:
    raw = ' ❌ not consolidated' if e.get('consolidated') is False else ''
    parts = f" · {e['parts']} parts" if e.get('parts', 1) > 1 else ''
    return (f"{e['ref_name']} ({e['type']}): {len(e['refs'])} refs → {len(e['features'])} features "
            f"({len(foreshadowed(e, rank))} ⏪), {len(e['variants'])} variants, {len(e['conflicts'])} conflicts"
            f"{parts}{raw}")


# ── build ───────────────────────────────────────────────────────────────────────
def _previous_build(bible_dir: Path) -> dict:
    """The last build's periods and merge groups (member keys of each entity), as hints that keep ids and merges
    stable across rebuilds; none when there is no readable bible."""
    try:
        bible = json.loads((bible_dir / 'story_bible.json').read_text(encoding='utf-8'))
        merges = [sorted({r['key'] for r in e.get('refs') or []}) for e in bible['entities'].values()
                  if e.get('origin') != 'gang']  # its refs are its group's
        return {'periods': [p for p in bible.get('periods') or [] if isinstance(p, dict) and p.get('id')],
                'merges': [m for m in merges if len(m) > 1], 'gangs': known_gangs(bible['entities'])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {'periods': [], 'merges': [], 'gangs': []}


def _settings(entities: dict[str, dict], first: dict[str, str], periods: list[dict]) -> None:
    """Each entity's setting is its base period's, each variant's its first period's ('' = the book's): set by code
    from the timeline, so casting draws a T-800 of 2029 and one of 1984 in their own worlds."""
    world = {p['id']: p.get('setting', '') for p in periods}
    for k, e in entities.items():
        e['setting'] = world.get(first.get(k, ''), '')
        for v in e.get('variants') or []:
            v['setting'] = world.get(v['time_context']['from'], '')


def _drop_shared_aliases(entities: dict[str, dict]) -> None:
    """An alias two entities hold ('я', 'мать', a misread merge) names neither: find_entity would pick by dict
    order and mentions() would count it for both."""
    holders: dict[str, set[str]] = {}
    for k, e in entities.items():
        for a in e['aliases']:
            holders.setdefault(_stem(a), set()).add(k)
    for e in entities.values():
        e['aliases'] = [a for a in e['aliases'] if len(holders[_stem(a)]) == 1]


def build_bible(chapter_paths: list[Path], llm: BaseLLM, bible_dir: Path, workers: int, force: bool = False,
                chunk_chars: int = CHUNK_CHARS, gleanings: int = GLEANINGS, world: str = '',
                complexes: dict | None = None, guide: str = '', canon: str = '') -> tuple[dict, list[str]]:
    """Map → timeline → resolve → enrich → gangs → complexes. Returns (bible, failed story chunk ids; a setup note that fails only
    warns: not cached, the next run reads it again). Writes story_bible.json/.md.
    world: setting.md's real-world anchor; extraction and descriptions read the book in its era (part of the keys).
    guide: custom_prompts/archivist_guide.md (`spirit`), read by extraction and descriptions (part of the keys).
    complexes: custom_prompts/config.json's hand-set groups of places (`_fixed_complexes`), which win over the model.
    A chapter's setup appendix (<dir>/appendix/<id>.md, written by `logic`) is read as setup references:
    no time cues, the chapter's first period, outranked by story references.
    canon: custom_prompts/canon.md, read like a setup note of the whole story: its facts attach to story entities
    only, at the chapter and period of the first story chunk naming each."""
    order = [p.stem for p in chapter_paths]
    if len(set(order)) != len(order):
        raise ValueError(f"duplicate chapter ids: {sorted({c for c in order if order.count(c) > 1})}")
    texts = {p.stem: read_source(p) for p in chapter_paths}
    story = [replace(c, world=world, guide=guide) for ch in order for c in chunk_chapter(ch, texts[ch], chunk_chars)]
    setup = [replace(c, chapter=p.stem, setup=True, world=world, guide=guide) for p in chapter_paths
             if (a := p.parent / 'appendix' / f'{p.stem}.md').is_file()
             for c in chunk_chapter(f'{p.stem}@setup', a.read_text(encoding='utf-8'), chunk_chars)]
    if not story:
        raise ValueError("the chapter files hold no text")
    cache = bible_dir / '.cache'
    previous = _previous_build(bible_dir)

    logger.info(f"📖 Pass 1: {len(story)} story + {len(setup)} setup chunk(s) of {len(order)} chapter(s), "
                f"up to {gleanings} re-read(s) each story chunk...")
    progress, seen = Progress('chunks', len(story) + len(setup)), set()

    def read(batch: list[Chunk], rereads: int, stored: set[str] = frozenset()) -> dict:
        with ThreadPoolExecutor(max_workers=workers) as ex:  # a batch answer stored this run is read back, even forced
            return dict(zip((c.id for c in batch), ex.map(lambda c: progress.run(
                lambda: _extract(c, llm, rereads, cache, force and c.id not in stored), _chunk_status(c, seen)),
                batch)))

    results = read(story, gleanings)
    cast: dict[str, dict[str, str]] = {}  # chapter → its story entities, what its setup note may attach to
    for c in story:
        for e in (results[c.id] or {}).get('entities') or []:
            if (k := ref_key(e.get('ref_name', ''))) not in _PLACEHOLDERS:
                cast.setdefault(c.chapter, {}).setdefault(
                    k, f"- {e['ref_name']} ({e.get('type')}): {', '.join(e.get('names') or [])}")
    if skipped := sorted({c.chapter for c in setup if c.chapter not in cast}):
        logger.warning(f"  ⚠️  setup notes of {', '.join(skipped)} wait for their story chunks — re-run")
    setup = [replace(c, known=tuple(cast[c.chapter].values())) for c in setup if c.chapter in cast]
    everyone = tuple({k: v for ch in order for k, v in cast.get(ch, {}).items()}.values())
    canon_chunks = [replace(c, setup=True, canon=True, known=everyone, world=world, guide=guide)
                    for c in chunk_chapter('canon', canon, chunk_chars)] if canon.strip() and everyone else []
    if canon_chunks:
        logger.info(f"📖 canon: {len(canon_chunks)} chunk(s) for {len(everyone)} story entit(ies)")
    progress.total = len(story) + len(setup) + len(canon_chunks)
    notes_batched = _extract_setup_batches(setup, llm, cache, force, workers)  # canon lists every entity: alone
    setup += canon_chunks
    results |= read(setup, 0, notes_batched)  # a note is a list: one read; re-reads only made up entities
    chunks = story + setup
    notes = {c.id for c in setup}
    unread = [cid for cid, r in results.items() if r is None or r.get('partial')]
    for cid in unread:
        if cid in notes:  # a setup note only fills gaps: the bible is whole without it, the chain goes on
            logger.warning(f"  ⚠️  {cid}: setup note not read — its planned sizes and objects, or canon looks, are missing; "
                           f"not cached, the next run reads it again")
        else:
            logger.error(f"  ❌ {cid}: " + ("a re-read failed — its first-read facts are used, not cached" if results[cid]
                                           else "extraction failed — its facts are missing from the bible"))
    failed = [cid for cid in unread if cid not in notes]
    extracted = {cid: r for cid, r in results.items() if r is not None}

    logger.info("📖 Pass 1b: story timeline...")
    periods, assign = _timeline(story, extracted, llm, cache, force, previous['periods'])
    first = {}
    for c in story:
        first.setdefault(c.chapter, assign[c.id])
    assign |= {c.id: first.get(c.chapter, periods[0]['id']) for c in setup}  # setup notes are timeless
    refs, cands = _references(chunks, extracted, assign)

    logger.info(f"📖 Pass 1 found {len(cands)} name(s), {len(refs)} reference(s) over {len(periods)} period(s). "
                f"Pass 2: resolving names...")
    groups = _resolve(cands, llm, cache, force, previous['merges'])

    subjects = {k: replace(_subject(k, g, cands, refs, periods), world=world, guide=guide) for k, g in groups.items()}
    batched = _enrich_batches(list(subjects.values()), periods, order, texts, llm, cache, force, workers)
    logger.info(f"📖 Pass 3: enriching {len(groups)} entit(ies), biggest first...")
    rank = {p['id']: i for i, p in enumerate(periods)}
    progress = Progress('enrich', len(groups))
    # stored by a batch first (instant, so the ETA rate sees only real calls), then the rest biggest first
    biggest = sorted(groups, key=lambda k: (k not in batched, -len(subjects[k].refs)))
    with ThreadPoolExecutor(max_workers=workers) as ex:  # a batch answer stored this run is read back, even forced
        entities = dict(zip(biggest, ex.map(
            lambda k: progress.run(lambda: _enrich(subjects[k], periods, texts, llm, cache, force and k not in batched),
                                   lambda e: _entity_status(e, rank)), biggest)))
    _settings(entities, {k: s.first for k, s in subjects.items()}, periods)
    _drop_shared_aliases(entities)
    _drop_bleed(entities)
    if gaps := carry_gaps(entities):
        logger.warning(f"  ⚠️  nothing carried (EVERYDAY_CARRY): {', '.join(gaps)}")
    for e in entities.values():
        e['chapters'] = e['chapters'] or mentioned_chapters(e, texts, order)

    logger.info("📖 Pass 3b: gangs — groups that act, cast as people told apart...")
    _gangs(entities, order, llm, cache, force, world, previous['gangs'])

    logger.info("📖 Pass 4: complexes — places that are parts of one structure...")
    groups, duplicates = _complexes(entities, order, llm, cache, force, world, complexes)
    for k, c in groups.items():
        for m in c['members']:
            entities[m]['complex'] = k

    bible = {
        'version': VERSION,
        'periods': periods,
        'chapters': [{'id': ch, 'path': str(path), 'sha': hashlib.sha256(texts[ch].encode()).hexdigest(),
                      'chunks': [c.id for c in story if c.chapter == ch],
                      'periods': list(dict.fromkeys(assign[u] for c in story if c.chapter == ch
                                                    for u in _units(c, extracted)))}
                     for ch, path in zip(order, chapter_paths)],
        'entities': dict(sorted(entities.items(), key=lambda kv: (kv[1]['type'], kv[0]))),
        'conflicts_by_chapter': conflicts_by_chapter(entities, order),
        'complexes': groups,
        'duplicates': duplicates,
        'detours': detour_envs(story, extracted, assign, entities),
    }
    bible_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(bible_dir / 'story_bible.json', json.dumps(bible, ensure_ascii=False, indent=1))
    atomic_write(bible_dir / 'story_bible.md', render_markdown(bible))
    return bible, failed


def detour_envs(story: list[Chunk], extracted: dict, assign: dict[str, str], entities: dict) -> list[dict]:
    """Each detour (a fragment that is one, or a passage inside one) with what it shows, when, and who and where are
    in it: the entities with a story reference inside its span (ref offsets are chapter-absolute, spans chunk-relative).
    The screenplay builds a detour scene only from one of these, on these places and people."""
    def spans(c: Chunk):
        time = (extracted.get(c.id) or {}).get('time') or {}
        if detour(time):
            yield c.id, 0, len(c.text), time
        yield from (d for d in _detours(c, extracted) if d[3].get('kind') != TIME_JUMP)

    out = []
    for c in story:
        for uid, start, end, f in spans(c):
            lo, hi = c.start + start, c.start + end
            inside = [e for e in entities.values() if any(
                r.get('origin', 'story') == 'story' and r['chapter'] == c.chapter and r['offset'] is not None
                and lo <= r['offset'] < hi for r in e['refs'])]
            env = {'id': uid, 'period': assign.get(uid, ''), 'chapter': c.chapter,
                   'starts_at': f.get('starts_at') or c.text[:60], 'ends_at': f.get('ends_at') or c.text[-60:],
                   'what': f.get('label', ''),
                   'where': [e['key'] for e in inside if e['type'].lower() in PLACE_TYPES],
                   'who': [e['key'] for e in inside if e['type'].lower() not in PLACE_TYPES]}
            if not env['where']:
                logger.warning(f"  ⚠️  detour {uid} ({env['what'] or 'no label'}): no place found in it")
            out.append(env)
    return out


def conflicts_by_chapter(entities: dict, order: list[str]) -> dict[str, list[dict]]:
    """Each conflict goes to the chapters that must change: every cited story chapter but the earliest, which
    is canon. A conflict inside one chapter has no canon to align with: it stays in the entity's conflicts for a
    human, never goes to the fixer. Setup references never count."""
    rank, out = {c: i for i, c in enumerate(order)}, {}
    for e in entities.values():
        by_id = {r['id']: r for r in e['refs'] if r.get('origin', 'story') == 'story'}
        for c in e.get('conflicts') or []:
            cited = [by_id[i] for i in c['refs'] if i in by_id]
            chapters = sorted({r['chapter'] for r in cited}, key=rank.get)
            for ch in chapters[1:]:
                out.setdefault(ch, []).append({
                    'entity': e['ref_name'], 'description': c['description'],
                    'canon': [{k: r[k] for k in ('chapter', 'quote', 'fact')} for r in cited if r['chapter'] != ch],
                    'fix': [{k: r[k] for k in ('chapter', 'quote', 'fact')} for r in cited if r['chapter'] == ch]})
    return dict(sorted(out.items(), key=lambda kv: rank[kv[0]]))
