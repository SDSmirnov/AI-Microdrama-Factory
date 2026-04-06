"""Reads the story bible: load it, find an entity, its block for a prompt, who needs a ref."""
import hashlib
import json
import logging
import re
from pathlib import Path

from lib.core.source_reader import read_source
from lib.core.utils import detour
from lib.studio.bible.bible_llm import VERSION
from lib.studio.bible.ref_names import ref_key
from lib.studio.continuity.ledger import area_of
from lib.studio.geometry.rooms.room_models import classify_object

logger = logging.getLogger(__name__)

MENTIONS = {'Character': 2, 'Object': 5}  # named this often, it gets a ref even when the text barely describes it


# ── consumers ───────────────────────────────────────────────────────────────────
def _rank(bible: dict) -> dict[str, int]:
    return {p['id']: i for i, p in enumerate(bible['periods'])}


def foreshadowed(entity: dict, rank: dict[str, int]) -> list[dict]:
    """Features drawn before the text names them: the reason this tool exists."""
    return [f for f in entity.get('features') or []
            if rank.get(f['applies_from'], 0) < rank.get(f['first_stated'], 0)]


def render_markdown(bible: dict) -> str:
    rank = _rank(bible)
    chapters_of = {}
    for ch in bible['chapters']:
        for p in ch['periods']:
            chapters_of.setdefault(p, []).append(ch['id'])
    out = ["# Story bible", "", "| period | label | setting | season | month | time of day | weather | chapters |",
           "|---|---|---|---|---|---|---|---|"]
    out += [f"| {p['id']}{f' ↩ {detour(p)}' if detour(p) else ''} | {p['label']} | {p.get('setting', '')} | {p['season']} | {p['month']} | "
            f"{p.get('time_of_day', '')} | {p['weather']} | {', '.join(chapters_of.get(p['id'], []))} |"
            for p in bible['periods']]
    if bible.get('detours'):
        out += ["", "## Detours", "", "| detour | period | what | where | who |", "|---|---|---|---|---|"]
        out += [f"| {d['id']} | {d['period']} | {d['what']} | {', '.join(d['where']) or '**no place**'} | "
                f"{', '.join(d['who'])} |" for d in bible['detours']]
    if bible.get('complexes'):
        out += ["", "## Complexes", "", "| complex | kind | anchor | members | design |", "|---|---|---|---|---|"]
        out += [f"| {c['name']} | {c['kind']} | {c['anchor']} | {', '.join(c['members'])} | {c['design'].replace('|', '/')} |"
                for c in bible['complexes'].values()]
    if bible.get('duplicates'):
        out += ["", "Suspected duplicates (one place under two names: merge by hand or rebuild):", ""]
        out += [f"- ⚠️ {' = '.join(d['keys'])}: {d['reason']}" for d in bible['duplicates']]
    for e in bible['entities'].values():
        early = {f['id'] for f in foreshadowed(e, rank)}
        out += ["", f"## {e['ref_name']} ({e['type']})", "",
                f"key `{e['key']}` · {len(e['refs'])} reference(s) · periods {', '.join(e['periods'])} · "
                f"aliases: {', '.join(e['aliases'])}", "", e['role'], "", e['visual_desc']]
        if e.get('features'):
            out += ["", "| feature | from | until | first named | source | description | refs |",
                    "|---|---|---|---|---|---|---|"]
            out += [f"| {'⏪ ' if f['id'] in early else ''}`{f['id']}` | {f['applies_from']} | {f['until']} | "
                    f"{f['first_stated']} | {f['source']} | {f['description']}"
                    f"{' — ' + f['reason'] if f.get('reason') else ''} | {' '.join(f['refs'])} |"
                    for f in e['features']]
        if e.get('variants'):
            out += ["", "| variant | time | context | variance | refs |", "|---|---|---|---|---|"]
            out += [f"| `{v['label']}` | {v['time_context']['from']}–{v['time_context']['to']} | {v['context']} | "
                    f"{v['variance']} | {' '.join(v['refs'])} |" for v in e['variants']]
        out += [f"- ⚠️ {c['description']} ({' '.join(c['refs'])})" for c in e.get('conflicts') or []]
    return "\n".join(out) + "\n"


def load_bible(bible_dir: Path) -> dict | None:
    path = bible_dir / 'story_bible.json'
    if not path.exists():
        return None
    bible = json.loads(path.read_text(encoding='utf-8'))
    if bible.get('version') != VERSION:
        logger.warning(f"  ⚠️  {path}: version {bible.get('version')} ≠ {VERSION} — ignored; re-run `make bible`")
        return None
    return bible


def find_entity(bible: dict | None, name: str) -> dict | None:
    """By key, ref_name or any alias the text used; a ref's view suffix is ignored."""
    if not bible:
        return None
    k = ref_key(area_of(name))
    return bible['entities'].get(k) or next(
        (e for e in bible['entities'].values() if k in {ref_key(a) for a in e['aliases']} | {ref_key(e['ref_name'])}),
        None)


def in_window(window: frozenset[int] | None, lo: int, hi: int) -> bool:
    """A period-rank range [lo, hi] meets one of a chapter's periods (every range does when window is None)."""
    return window is None or any(lo <= r <= hi for r in window)


def entity_block(bible: dict, entity: dict, window: frozenset[int] | None = None) -> str:
    """Features and variants in force in a chapter's periods (all when None)."""
    rank, label = _rank(bible), {p['id']: p['label'] for p in bible['periods']}
    lines = [f"- {entity['ref_name']} ({entity['type']}): {entity['visual_desc']}"]
    for f in entity.get('features') or []:
        if not in_window(window, rank[f['applies_from']], rank[f['until']] - 1 if f['until'] else len(rank)):
            continue
        early = f" — first named later ({label[f['first_stated']]}), must already be visible" \
            if rank[f['first_stated']] > rank[f['applies_from']] else ''
        gone = f" — gone from {label[f['until']]}" if f['until'] else ''
        lines.append(f"    [{f['id']}] {f['description']}{early}{gone}")
    for v in entity.get('variants') or []:
        if in_window(window, rank[v['time_context']['from']], rank[v['time_context']['to']]):
            lines.append(f"    variant {v['label']} ({label[v['time_context']['from']]} – "
                         f"{label[v['time_context']['to']]}; {v['context']}): {v['description']}")
    return "\n".join(lines)


def chapter_window(bible: dict, chapter: str) -> frozenset[int] | None:
    """Ranks of the periods a chapter shows, its detours included: a set, not a range, so a childhood memory in
    chapter 10 does not pull in every look between; None when the bible does not have the chapter."""
    ch = next((c for c in bible['chapters'] if c['id'] == chapter), None)
    if not ch:
        return None
    return frozenset(_rank(bible)[p] for p in ch['periods']) or frozenset({0})


def chapter_texts(bible: dict) -> dict[str, str]:
    """Chapter id → text for chapters whose file is unchanged since the bible was built (offsets hold). A file not at
    its bible path is looked for by name in the working dir: a series dir that copied one episode next to the bible
    (`s01e002.txt`, the bible's `book-split/s01e002.txt`) lost its excerpts and mention counts without a word."""
    out = {}
    for ch in bible['chapters']:
        path = Path(ch.get('path') or '')
        if not path.is_file() and path.name and Path(path.name).is_file():
            path = Path(path.name)
        if not path.is_file():
            continue
        text = read_source(path)
        if hashlib.sha256(text.encode()).hexdigest() == ch.get('sha'):
            out[ch['id']] = text
        else:
            logger.warning(f"  ⚠️  {path} changed since the bible was built — its excerpts are skipped; re-run `make bible`")
    return out


def _alias_pattern(entity: dict) -> re.Pattern | None:
    if not entity['aliases']:
        return None
    names = '|'.join(map(re.escape, sorted(entity['aliases'], key=len, reverse=True)))
    return re.compile(rf'(?<!\w)(?:{names})(?!\w)', re.IGNORECASE)


def mentioned_chapters(entity: dict, texts: dict[str, str], order: list[str]) -> list[str]:
    """The chapters whose text names the entity: those of one the extraction named but gave no fact ('Водитель
    Михаил', who only nods), whose chapters, taken from its facts, were none, so casting and the screenplay never saw
    him and every car in Billionaire drove itself."""
    pattern = _alias_pattern(entity)
    return [ch for ch in order if pattern and pattern.search(texts.get(ch, ''))]


def mentions(entity: dict, texts: dict[str, str]) -> int:
    """Whole-word occurrences of the entity's aliases (inflected forms included) in its chapters' texts."""
    if not (pattern := _alias_pattern(entity)):
        return 0
    return sum(len(pattern.findall(texts.get(ch, ''))) for ch in entity['chapters'])


def needs_ref(entity: dict, texts: dict[str, str] | None = None) -> bool:
    """Anything the book shows more than in passing: 3+ references or 2+ chapters, or a character
    or object named MENTIONS times (a lead the text barely describes still needs a face: Doppelganger's Kolya, named
    twice in a short chapter, is half of every two-shot on the train; Evelin's cane, named six times with two facts,
    is in every panel of hers). A one-off extra (a messenger, a corridor) gets no ref; the
    screenplay stages it as background."""
    return not part_of_another(entity) and (
        bool(entity.get('gang')) or len(entity['refs']) >= 3 or len(entity['chapters']) >= 2
        or entity['type'] in MENTIONS and mentions(entity, texts or {}) >= MENTIONS[entity['type']])


_WORN = re.compile(r'\b(?:suit|jacket|coat|overcoat|raincoat|dress|gown|uniform|armou?r|vest|shirt|blouse|trousers|'
                   r'skirt|robe|cloak|cape|hat|cap|helmet|mask|gloves?|boots?|shoes?|scarf|tie|belt)s?\b')
_FURNITURE = frozenset({'bed', 'bench', 'cabinet', 'chair', 'counter', 'shelf', 'sofa', 'table', 'door', 'window',
                        'staircase', 'column', 'balustrade'})


def all_cast(entity: dict) -> bool:
    """A gang whose every member is a character of their own: nobody is left for a card of the group (GANG)."""
    return bool(entity.get('members')) and not entity.get('crowd')


def part_of_another(entity: dict) -> bool:
    """An Object that is a garment (its wearer's look: AGENTS) or a place's furniture (the place's anchors and views),
    or a gang all of whose members are cast: no ref of its own. Sevens: a Protec-Suit jacket card in charcoal fought
    Frelaine's forest-green suit look, and the couch and coffee table had cards beside the room's views."""
    if entity.get('type') != 'Object':
        return all_cast(entity)
    words = ' '.join(re.split(r'[-_ ]+', f"{entity.get('key', '')} {entity.get('name', '')}".lower()))
    return bool(_WORN.search(words)) or classify_object({'id': entity.get('key', ''), 'label': words}) in _FURNITURE


def complex_of(bible: dict | None, entity: dict | None) -> dict | None:
    """The complex (pass 4) a place entity belongs to, else None."""
    return (bible or {}).get('complexes', {}).get((entity or {}).get('complex', ''))


def shared_design(c: dict | None) -> str:
    """The text every stage gives a member place of a complex: casting, detail-rooms, renders and QA read it alike."""
    return (f"SHARED DESIGN — {c['name']} ({c['kind']}): every place of it shares this look; this one differs only "
            f"in function, furniture and the wear of its use:\n{c['design']}") if c and c.get('design') else ''


def place_design(bible: dict | None, entity: dict | None) -> str:
    """The design of the complex a place is part of, then of each one it only shows (`seen_from`): a church must look
    the same from the woods as from its own steps."""
    seen = [f"SEEN FROM HERE — {c['name']} ({c['kind']}), drawn exactly so wherever this place shows it:\n{c['design']}"
            for c in (bible or {}).get('complexes', {}).values()
            if c.get('design') and (entity or {}).get('key') in c.get('seen_from', [])]
    return '\n\n## '.join(filter(None, [shared_design(complex_of(bible, entity)), *seen]))


def place_block(bible: dict | None, base: str) -> str:
    """detail-rooms context: the place's whole-book features and its complex's shared design."""
    entity = find_entity(bible, base)
    if not entity:
        if bible:
            logger.warning(f"  ⚠️  {base}: not in the story bible")
        return ''
    design = place_design(bible, entity)
    return ("## STORY BIBLE — every feature the whole book uses in this place (each needs an entry; "
            "variants are later states, not extra objects):\n" + entity_block(bible, entity)
            + (f"\n\n## {design}" if design else ''))
