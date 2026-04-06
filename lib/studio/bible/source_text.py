"""The chapters as text: chunks, quotes found in them, detours, excerpts."""
import logging
import re
from dataclasses import dataclass

from lib.core.utils import TIME_JUMP

logger = logging.getLogger(__name__)

CHUNK_CHARS = 20_000    # ~6k tokens of Russian prose: a split-book chapter is one call
EXCERPT_RADIUS = 400    # source chars on each side of a reference shown to the enrich pass


def _names(names: list[str], limit: int = 6) -> str:
    return ', '.join(names[:limit]) + (f" +{len(names) - limit}" if len(names) > limit else '')


def _words(s: str) -> str:
    return ' '.join(re.findall(r'\w+', s.casefold().replace('ё', 'е')))


def _locate(text: str, quote: str) -> int | None:
    """Start of the quote in text, ignoring punctuation, spacing, case and ё/е; a quote shortened with
    "..." matches when its pieces occur in order."""
    start, pos = None, 0
    for piece in re.split(r'\.{3}|…', quote):
        words = re.findall(r'\w+', piece)
        if not words:
            continue
        pattern = re.sub('[еёЕЁ]', '[еёЕЁ]', r'\W+'.join(map(re.escape, words)))
        m = re.compile(pattern, re.I).search(text, pos)
        if not m:
            return None
        start, pos = m.start() if start is None else start, m.end()
    return start


QUOTE_WORDS = 3  # a shorter quote found twice in its chunk has no place: 'she' took another woman's offset


def _ambiguous(text: str, quote: str, pos: int) -> bool:
    return len(re.findall(r'\w+', quote)) < QUOTE_WORDS and _locate(text[pos + 1:], quote) is not None


# ── chunks ──────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Chunk:
    id: str
    chapter: str
    start: int   # offset in the chapter text
    text: str
    setup: bool = False  # the logic step's setup appendix for the chapter, not story text
    known: tuple[str, ...] = ()  # setup only: the chapter's story entities, the only ones its facts may attach to
    canon: bool = False  # a setup chunk of custom_prompts/canon.md: the whole story's, its known every story entity
    world: str = ''  # setting.md's real-world anchor: the era and material culture facts are read in
    guide: str = ''  # custom_prompts/archivist_guide.md (`spirit`): the details and looks this story depends on


def _pieces(text: str, size: int):
    """Paragraph spans; a paragraph longer than size is cut on whitespace."""
    for m in re.finditer(r'[^\n]*\S[^\n]*(?:\n[^\n]*\S[^\n]*)*', text):  # runs of non-blank lines
        s, e = m.span()
        while e - s > size:
            cut = text.rfind(' ', s + 1, s + size)
            cut = cut if cut > s else s + size
            yield s, cut
            s = cut
        if text[s:e].strip():
            yield s, e


def chunk_chapter(chapter: str, text: str, size: int = CHUNK_CHARS) -> list[Chunk]:
    """Paragraph-aligned chunks of about `size` chars; a short last paragraph is repeated as overlap."""
    groups, cur, fresh = [], [], 0  # fresh: pieces after the repeated one; a chunk never holds only the overlap
    for piece in _pieces(text, size):
        if fresh and piece[1] - cur[0][0] > size:
            groups.append(cur)
            cur = [cur[-1]] if cur[-1][1] - cur[-1][0] <= size // 4 else []
            fresh = 0
        cur.append(piece)
        fresh += 1
    if cur:
        groups.append(cur)
    return [Chunk(f'{chapter}#{i + 1:03d}', chapter, g[0][0], text[g[0][0]:g[-1][1]]) for i, g in enumerate(groups)]


def _detours(c: Chunk, extracted: dict) -> list[tuple[str, int, int, dict]]:
    """(id <chunk>~N, start, end, time) of each detour passage of the chunk, in reading order. A passage whose
    quotes are not in the text is dropped: its facts keep the chunk's period. A time jump runs to the chunk's end, so
    passages overlap: the last to start before a place holds it (`_passage`)."""
    spans = []
    for i, f in enumerate((extracted.get(c.id) or {}).get('detours') or [], 1):
        if not isinstance(f, dict):
            continue
        start = _locate(c.text, f.get('starts_at') or '')
        jump = f.get('kind') == TIME_JUMP
        end = None if start is None else len(c.text) if jump else _locate(c.text[start:], f.get('ends_at') or '')
        if end is None:
            logger.warning(f"  ⚠️  {c.id}: detour {f.get('label', '')!r} not found in the text — dropped")
            continue
        spans.append((f'{c.id}~{i}', start, end if jump else start + end + len(f['ends_at']), f))
    return sorted(spans, key=lambda s: s[1])


def _passage(spans: list[tuple[str, int, int, dict]], pos: int | None) -> str | None:
    """The id of the innermost of `_detours`' spans at pos."""
    return next((sid for sid, s, e, _ in reversed(spans) if pos is not None and s <= pos < e), None)


def _units(c: Chunk, extracted: dict) -> list[str]:
    """The chunk and its detour passages: the time pass gives each a period."""
    return [c.id, *(sid for sid, *_ in _detours(c, extracted))]


def _sentence(text: str, pos: int) -> str:
    """The sentence (or line) of text that starts at or runs through pos."""
    start = max(text.rfind(ch, 0, pos) for ch in '.!?\n') + 1
    end = min((i for ch in '.!?\n' if (i := text.find(ch, pos)) >= 0), default=len(text))
    return text[start:end]


# ── pass 3: enrich ──────────────────────────────────────────────────────────────
def _excerpts(refs: list[dict], texts: dict[str, str]) -> list[str]:
    """Source windows around located references; overlapping windows of one chapter are merged."""
    spans: dict[str, list[list]] = {}
    for r in sorted((r for r in refs if r['offset'] is not None), key=lambda r: (r['chapter'], r['offset'])):
        s = max(0, r['offset'] - EXCERPT_RADIUS)
        e = min(len(texts[r['chapter']]), r['offset'] + len(r['quote']) + EXCERPT_RADIUS)
        cur = spans.setdefault(r['chapter'], [])
        if cur and s <= cur[-1][1]:
            cur[-1][1] = max(cur[-1][1], e)
            cur[-1][2].append(r['id'])
        else:
            cur.append([s, e, [r['id']]])
    return [f"[{' '.join(ids)}] {chapter}: «{' '.join(texts[chapter][s:e].split())}»"
            for chapter, cur in spans.items() for s, e, ids in cur]
