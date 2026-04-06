"""Story periods and the times of day of each chapter."""
import logging
from pathlib import Path

from lib.core.schemas import BIBLE_TIMELINE_SCHEMA
from lib.core.utils import DETOURS, TIME_JUMP, detour
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import Progress, _ask, _cached, _hash
from lib.studio.bible.source_text import Chunk, _detours, _names, _units

logger = logging.getLogger(__name__)

TIMELINE_WINDOW = 60    # chunks per timeline call; the periods found so far are carried over

# ── pass 1b: timeline ───────────────────────────────────────────────────────────
_PERIOD_FIELDS = ('label', 'season', 'month', 'weather', 'setting')


def _timeline_prompt(known: dict[str, dict], rows: list[str]) -> str:
    known_rows = "\n".join(f"  {p['id']} | {p['order']:g} | " + " | ".join(p.get(k, '') for k in _PERIOD_FIELDS)
                           + (f" | {detour(p)}" if detour(p) else '') for p in known.values()) or "  (none)"
    return f"""You are a script supervisor building the story timeline of a novel. Fragments are listed in reading order with their time cues.
A period is a stretch of story time with one continuous look: a new day, any stated time jump, the start or end of a detour (flashback, foresight, vision), a change of setting (era, world), or a change of season starts a new one. A detour period gets the story-time order of WHEN IT HAPPENS, not when it is read (a flashback before the present, a foresight after it; a vision where it is seen), and its detour kind; every other period has detour none. setting = the period's world when it is not the book's own (era or year, place, technology, dress, rules of reality), else empty; periods of one world share its wording. A fragment that continues a known period (also when the story returns from a detour) reuses its id. A row id ending in ~N is a detour passage inside the fragment above it: it gets the detour period of when it happens, the fragment keeps its own. One marked time jump is where the present moves on: it gets a later period of its own, detour none, with its own season and weather, and the fragments after it go on from there.

KNOWN PERIODS (id | order | label | season | month | weather | setting):
{known_rows}

FRAGMENTS (id | cues | label | season | month | time of day | weather | setting | detour):
{chr(10).join(rows)}

Return periods: every NEW period and known ones you refine — ids continue the numbering (T01, T02, …), order is the story-time position as a number (fractional to fall between known ones, e.g. 2.5), label like "Day 3, evening", "Week 2, Tuesday", "Flashback: summer 1975", "Foresight: 2029". Return chunks: every row id above (fragments and passages) with its period id."""


def _timeline(chunks: list[Chunk], extracted: dict, llm: BaseLLM, cache: Path, force: bool,
              seed: list[dict] = ()):
    """→ (periods in story order, chunk or detour passage id → period id). Gaps inherit the previous chunk's
    period; an unplaced passage its chunk's.
    seed: the previous bible's periods, shown as known so a recomputed timeline keeps their ids (every reference,
    and so every description cache key, carries one). A hint, not a cache-key input: an unchanged book stays cached;
    a seed period a reply reuses is stored with it, so the cache never needs the old bible."""
    seeds = {p['id']: p for p in seed if p.get('id')}
    def line(uid, t, kind):
        return (f"  {uid} | {' / '.join(t.get('cues') or [])} | " + " | ".join(
            t.get(k, '') for k in ('label', 'season', 'month', 'time_of_day', 'weather', 'setting'))
            + (f" | {kind}" if kind else ''))

    def rows_of(c):
        t = (extracted.get(c.id) or {}).get('time') or {}
        return [line(c.id, t, detour(t)),
                *(line(sid, f, f.get('kind') if f.get('kind') in (*DETOURS, TIME_JUMP) else 'flashback')
                  for sid, _, _, f in _detours(c, extracted))]

    periods: dict[str, dict] = {}
    assign: dict[str, str] = {}
    progress = Progress('time', -(-len(chunks) // TIMELINE_WINDOW))
    for w in range(0, len(chunks), TIMELINE_WINDOW):
        window = chunks[w:w + TIMELINE_WINDOW]
        rows, known = [r for c in window for r in rows_of(c)], dict(periods)

        def describe(r):
            if r is None:
                return f"{window[0].id}…{window[-1].id}: ❌ failed"
            new = [f"{p.get('id')} {p.get('label', '')}" for p in r.get('periods') or []
                   if p.get('id') not in known and p.get('id') not in seeds]
            return f"{window[0].id}…{window[-1].id}: {len(new)} new period(s)" + (f": {_names(new, 4)}" if new else '')

        def ask():
            r = _ask(llm, _timeline_prompt({**seeds, **known}, rows), BIBLE_TIMELINE_SCHEMA)
            if isinstance(r, dict):
                returned = {p.get('id') for p in r.get('periods') or [] if isinstance(p, dict)}
                reused = {a.get('period') for a in r.get('chunks') or [] if isinstance(a, dict)} - returned
                r['periods'] = (r.get('periods') or []) + [seeds[i] for i in sorted(reused) if i in seeds]
            return r

        result = progress.run(lambda: _cached(
            cache / 'timeline' / f'{w // TIMELINE_WINDOW:03d}.json', _hash(rows, known), ask, force), describe)
        if result is None:
            logger.error(f"  ❌ timeline window {w // TIMELINE_WINDOW}: failed — chunks inherit the previous period")
        for p in (result or {}).get('periods') or []:
            pid = (p.get('id') or '').strip()
            if not pid:
                continue
            try:
                order = float(p.get('order'))
            except (TypeError, ValueError):
                order = float(len(periods) + 1)
            periods[pid] = {**periods.get(pid, {}), **{k: p.get(k, '') for k in _PERIOD_FIELDS},
                            'id': pid, 'order': order, 'detour': detour(p) or 'none'}
        ids = {u for c in window for u in _units(c, extracted)}
        assign.update({a['chunk']: a['period'] for a in (result or {}).get('chunks') or []
                       if a.get('chunk') in ids and a.get('period') in periods})

    prev, gaps = None, 0
    for c in chunks:
        if c.id not in assign:
            gaps += 1
            if prev is None:
                periods.setdefault('T00', {'id': 'T00', 'order': -1.0, 'label': 'unknown time', 'season': '',
                                           'month': '', 'weather': '', 'setting': '', 'detour': 'none'})
                prev = 'T00'
            assign[c.id] = prev
        prev = assign[c.id]
        for sid, _, _, f in _detours(c, extracted):
            assign.setdefault(sid, prev)  # an unplaced passage stays in the time around it
            if f.get('kind') == TIME_JUMP:
                prev = assign[sid]
    if gaps:
        logger.warning(f"  ⚠️  timeline: {gaps} chunk(s) without a period → previous chunk's period")
    _times_of_day(periods, assign, chunks, extracted)
    first_read = {}
    for i, uid in enumerate(u for c in chunks for u in _units(c, extracted)):
        first_read.setdefault(assign[uid], i)
    used = sorted((p for p in periods.values() if p['id'] in first_read),
                  key=lambda p: (p['order'], first_read[p['id']]))
    return used, assign


def _times_of_day(periods: dict[str, dict], assign: dict[str, str], chunks: list[Chunk], extracted: dict) -> None:
    """Each period's time_of_day, from its fragments' own: the one they agree on, else ''. Worked out in code, not
    asked of the timeline: a new time of day must not start a period (periods drive look variants)."""
    said = {}
    for c in chunks:
        said[c.id] = ((extracted.get(c.id) or {}).get('time') or {}).get('time_of_day', '')
        said.update({sid: f.get('time_of_day', '') for sid, _, _, f in _detours(c, extracted)})
    for pid, period in periods.items():
        times = {said[u].strip().lower() for u, p in assign.items() if p == pid and (said.get(u) or '').strip()}
        period['time_of_day'] = times.pop() if len(times) == 1 else ''
