"""
Shared pipeline utilities.
"""
import json
import logging
import math
import os
import re
import tempfile
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

DEFAULT_OUTPUT_DIR = Path("cinematic_render")
# Override per project: export AI_REF_DIR=ref_my_novel
DEFAULT_REF_DIR = Path(os.getenv('AI_REF_DIR', 'ref_thriller'))


# derived view → the location's canonical view (the one carrying anchor_points)
VIEW_CANONICAL = {
    'View-To-Entrance':        'View-From-Entrance',
    'View-From-Left-Wall':     'View-From-Entrance',
    'View-From-Right-Wall':    'View-From-Entrance',
    'View-Center-To-Far':      'View-From-Entrance',
    'View-Center-To-Entrance': 'View-From-Entrance',
    'View-Center-To-Left':     'View-From-Entrance',
    'View-Center-To-Right':    'View-From-Entrance',
    'View-By-Far-Wall':        'View-From-Entrance',
    'View-By-Entrance':        'View-From-Entrance',
    'View-Opposite':           'View-Primary',
    'View-Ortho-Primary':      'View-Primary',
    'View-Ortho-Opposite':     'View-Primary',
    'View-Primary-Ortho-Wide': 'View-Primary',
    'View-Primary-Opposite-Ortho-Wide': 'View-Primary',
    'View-Primary-Zoom-2x':    'View-Primary',
    'View-Opposite-Zoom-2x':   'View-Primary',
    'View-Ortho-Primary-Zoom-2x': 'View-Primary',
    'View-Ortho-Opposite-Zoom-2x': 'View-Primary',
    'View-Primary-Ortho-Wide-Zoom-2x': 'View-Primary',
    'View-Primary-Opposite-Ortho-Wide-Zoom-2x': 'View-Primary',
    'Interior-To-Entrance':    'Interior-From-Entrance',
}
# A rooftop's edges by outward heading (+y the edge its station looks at), each with a view from inside it looking
# out and one from outside it looking onto the roof (view_catalog.ROOFTOP_EDGE_VIEWS).
ROOFTOP_EDGES = {'Front': (0, 1), 'Rear': (0, -1), 'Left': (-1, 0), 'Right': (1, 0)}
VIEW_CANONICAL.update({f'View-{e}-Edge-{way}': 'View-Primary' for e in ROOFTOP_EDGES for way in ('Out', 'In')})
_ROOF = re.compile(r'\broof(?:top)?s?\b')


def rooftop(name: str) -> bool:
    """A place named for a roof: filmed from above and from its edges, not turning on a station."""
    return bool(_ROOF.search(name.lower().replace('-', ' ').replace('_', ' ')))

CANONICAL_VIEWS = frozenset({'View-From-Entrance', 'View-Primary', 'Interior-From-Entrance', 'Exterior'})
_VIEW_SUFFIXES = sorted(VIEW_CANONICAL.keys() | CANONICAL_VIEWS, key=len, reverse=True)
# a view ref's own suffix, exactly, in any case a model writes it: '-Interior-.*' cut the room
# 'Montresor-Catacombs-Interior-Crypt' to the gallery 'Montresor-Catacombs', whose anchors placed nobody (Amontillado S6-S7)
VIEW_SUFFIX = re.compile(rf"-(?:{'|'.join(_VIEW_SUFFIXES)})$", re.I)

# Anchor references in panel text: one pattern source for every module.
# ANCHOR: a bracketed id, one word allowed ('[couch]', '[kitchenette-doorway]').
# ANCHOR_ID: a bare id in prose, hyphen required (a single word is prose).
# BRACKETED: anything in brackets; match_anchor resolves labels ('[Janet's table]') fuzzily.
ANCHOR_BODY = r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*'
ANCHOR = re.compile(rf'\[({ANCHOR_BODY})\]')
ANCHOR_ID_BODY = r'[a-z0-9]+(?:-[a-z0-9]+)+'
ANCHOR_ID = re.compile(ANCHOR_ID_BODY)
BRACKETED_BODY = r'[^\]]+'
BRACKETED = re.compile(rf'\[({BRACKETED_BODY})\]')


def bracketed_refs(text: str) -> list[str]:
    """The text inside each bracket reference, in order ('[Janet's table]' kept whole)."""
    return BRACKETED.findall(text or '')


def anchor_token_spans(text: str) -> list[tuple[str, tuple[int, int]]]:
    """(id, (start, end)) for each anchor-shaped token: a bracketed ANCHOR id (span covers the brackets) or a bare
    ANCHOR_ID, in text order, each occurrence once."""
    text = text or ''
    spans = [(m[1], (m.start(), m.end())) for m in ANCHOR.finditer(text)]
    inside = [(s, e) for _, (s, e) in spans]
    spans += [(m[0], (m.start(), m.end())) for m in ANCHOR_ID.finditer(text)
              if not any(s <= m.start() < e for s, e in inside)]
    return sorted(spans, key=lambda t: t[1][0])


def normalize_name_token(name: str | None) -> str:
    """Normalize a door/prop name for matching against anchor ids ('Double-Doors' → 'double-doors')."""
    return re.sub(r'[^a-z0-9]+', '-', (name or '').lower()).strip('-')


def view_suffix(slug: str) -> str | None:
    return next((s for s in _VIEW_SUFFIXES if slug.endswith(f'-{s}')), None)


def canonical_ref_name(slug: str) -> str:
    """The canonical view of the same location (`x-View-Opposite` → `x-View-Primary`); other slugs unchanged."""
    suffix = view_suffix(slug)
    if suffix not in VIEW_CANONICAL:
        return slug
    return f'{slug[:-len(suffix)]}{VIEW_CANONICAL[suffix]}'


def is_portrait(aspect_ratio: str) -> bool:
    """Return True if aspect ratio is portrait (height > width), e.g. '9:16', '2:3'."""
    try:
        w, h = (int(x) for x in aspect_ratio.split(':'))
        return h > w
    except (ValueError, AttributeError):
        return True  # assume portrait on parse failure


# GOST-16876 style Latin transliteration: ref-slug matching, ASCII ids.
CYR_TO_LAT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    # Ukrainian and Belarusian letters a model slips into Russian names ('Лінь' gave the key 'l-n': CRAB S01E01)
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g", "ў": "u",
})


def cyrillic(text: str) -> bool:
    """Whether most of the text's letters are Russian."""
    letters = [c for c in text.lower() if c.isalpha()]
    return sum('а' <= c <= 'я' or c == 'ё' for c in letters) * 2 > len(letters)


def safe_name(name: str) -> str:
    """Canonical filesystem-safe name: lowercase, underscored, no quotes or slashes."""
    return name.replace("/", "-").replace("'", " ").replace('"', '').replace(" ", "_").lower()


REQUESTED_DIR = '.requested'  # screenplay's blank cards for casting: out of ref_jsons' glob, so no stage loads one
ROOM_QA_SUMMARY = 'room_view_qa.json'  # room-views' report, written into the ref dir


def ref_jsons(ref_dir: Path) -> list[Path]:
    """The ref JSONs in ref_dir: not the room-view QA summary nor the 3D sketches' .scene.json viewer sidecars."""
    return sorted(p for p in ref_dir.glob('*.json') if p.name != ROOM_QA_SUMMARY and not p.name.endswith('.scene.json'))


def load_metadata(path: Path) -> dict:
    """Load animation_metadata.json; raises FileNotFoundError if missing."""
    if not path.exists():
        raise FileNotFoundError(f"Metadata not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


_UMASK = os.umask(0)
os.umask(_UMASK)  # read once at import (single-threaded): os.umask can only be read by setting it


def atomic_write(path: Path, content: str | bytes, encoding: str = 'utf-8'):
    """Write text or bytes to path atomically via tmp-file + rename (POSIX-safe).

    The tmp file is unique (mkstemp) and in path's dir, so concurrent writers of
    `x.json` and `x.md` (or of one path) never share it and the rename stays on one filesystem.
    """
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    tmp = Path(name)
    try:
        binary = isinstance(content, bytes)
        with os.fdopen(fd, 'wb' if binary else 'w', encoding=None if binary else encoding) as f:
            f.write(content)
        # mkstemp creates 0600; keep the target's mode, else what write_text would give
        tmp.chmod(path.stat().st_mode & 0o7777 if path.exists() else 0o666 & ~_UMASK)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def panel_boxes(w: int, h: int, cols: int, rows: int, panels_count: int) -> list[tuple]:
    """
    Compute (left, top, right, bottom) crop boxes for a grid image.
    Applies a 1% inset per edge to drop artifact borders.
    Returns at most `panels_count` boxes in row-major order.
    Warns if image dimensions are not evenly divisible by the grid.
    """
    if w % cols != 0 or h % rows != 0:
        logger.warning(
            f"Grid {w}x{h} not evenly divisible by {cols}x{rows} — "
            f"panels will have 1px drift on right/bottom edges"
        )
    pw, ph = w // cols, h // rows
    cx, cy = max(1, pw // 100), max(1, ph // 100)
    boxes: list[tuple] = []
    for r in range(rows):
        for c in range(cols):
            if len(boxes) >= panels_count:
                return boxes
            boxes.append((c * pw + cx, r * ph + cy, (c + 1) * pw - cx, (r + 1) * ph - cy))
    return boxes


# (cols, rows, grid_ar) — grid_ar is the T2I API aspect ratio for a grid of 9:16 panels.
# Derivation: grid_ar = (cols×9):(rows×16), snapped to nearest supported T2I AR.
# 4→2×2=9:16(exact), 6→3×2=4:5(5.2% off), 9→3×3=9:16(exact),
# 10→5×2=4:3(5.2% off), 12→4×3=3:4(exact). 8 dropped (11% error).
_GRID_TABLE: dict[int, tuple[int, int, str]] = {
    4:  (2, 2, "9:16"),
    6:  (3, 2, "4:5"),
    9:  (3, 3, "9:16"),
    10: (5, 2, "4:3"),
    12: (4, 3, "3:4"),
}
PANEL_COUNT_OPTIONS: list[int] = sorted(_GRID_TABLE)
DETOUR_PANEL_COUNTS: list[int] = [2, 3, 4]  # a detour scene is a short insert; 2-3 have no grid: panel by panel


def panel_counts(config: dict) -> list[int]:
    """A scene's allowed panel counts: every count of format.panel_count_range [lo, hi] (panel-by-panel render: a
    count without a grid layout needs none), else format.panel_count_options (grid styles)."""
    fmt = config.get('format') or {}
    if span := fmt.get('panel_count_range'):
        lo, hi = span
        return list(range(lo, hi + 1))
    return fmt.get('panel_count_options', PANEL_COUNT_OPTIONS)


def panel_counts_text(config: dict) -> str:
    """The allowed counts as the prompts state them: '2–15, any number' or '[4, 9, 12]'."""
    span = (config.get('format') or {}).get('panel_count_range')
    return f"{span[0]}–{span[1]}, any number" if span else str(panel_counts(config))
# a second speaker inside one line, after the first one's sentence: '… товаров. Менеджер (м): А сейчас …'
# (Doppelganger S1P6 voiced both lines in one voice); the gender tag tells a head from a colon in speech
_INLINE_SPEAKER = re.compile(r"(?<=[.!?…»\"])\s+(?=[^\W\d][\w'-]*(?: [\w'-]+){0,2} \([^()\n]{1,60}\)\s*:)")


def speaker_lines(dialogue: str) -> list[tuple[str, str]]:
    """[(head, text)] one per spoken line, a line holding two speakers split in two; ('', text) continues one."""
    out = []
    for raw in _INLINE_SPEAKER.sub("\n", dialogue or "").splitlines():
        if raw := raw.strip():
            head, text = raw.split(':', 1) if ':' in raw else ('', raw)
            out.append((head.strip(), text.strip().strip('"')))
    return out


_OFF_SCREEN = re.compile(r"\(([^()]*?)\W*\b(?:off[- ]?(?:screen|frame|camera)|за\s+кадром)\b\W*([^()]*)\)", re.I)


def off_screen_source(head: str) -> str | None:
    """Where a voice marked off-screen comes from (prompts.OFF_SCREEN_VOICE): 'Voice (male, off-screen, from the
    roof)' → 'from the roof', '' when the mark names no source; None for a head without the mark."""
    m = _OFF_SCREEN.search(head or '')
    return m[2].strip() if m else None


# Written laughter and stage marks, read aloud as words by the video model and TTS: Poe's "Ha! ha! ha! — he! he!
# he!" (Amontillado) was spoken as "he, he". A run is one token repeated (a lone 'Ha!' or 'he' stays speech).
_LAUGH_SEP = r"[\s,!.?…\-—–]*"
NONVERBAL = re.compile(
    rf"(?<!\w)(?P<laugh>ха|хе|хи|хо|ha|he|hi|ho)(?:{_LAUGH_SEP}(?P=laugh))+(?!\w){_LAUGH_SEP}"
    r"|\s*(?:\((?P<paren>[^()\n]+)\)|\[(?P<square>[^\[\]\n]+)\]|\*(?P<star>[^*\n]+)\*)\s*", re.I)
_LAUGH_CUES = {"ha": "laughs", "ха": "laughs", "ho": "laughs", "хо": "laughs",
               "he": "chuckles", "хе": "chuckles", "hi": "giggles", "хи": "giggles"}
_CUE_ING = {"laughs": "laughing", "chuckles": "chuckling", "giggles": "giggling"}


def delivery(line: str) -> tuple[str, list[str]]:
    """(spoken text, delivery cues) of a dialogue or voiceover line: laughter runs give 'laughs' ('chuckles' for
    he/хе, 'giggles' for hi/хи), a (…), […] or *…* stage mark its own words; neither stays in the text."""
    cues = []

    def cut(m: re.Match) -> str:
        cues.append(_LAUGH_CUES[m['laugh'].lower()] if m['laugh'] else (m['paren'] or m['square'] or m['star']).strip())
        return " "

    text = re.sub(r"\s+", " ", NONVERBAL.sub(cut, line or "")).strip(" ,;:—–-")
    return (text.lstrip("!?.… ") if re.search(r"\w", text) else ""), list(dict.fromkeys(cues))


def cue_words(cues: list[str]) -> str:
    """'laughing, sighs': delivery cues as a manner note."""
    return ", ".join(_CUE_ING.get(c, c) for c in cues)


DETOURS = ('flashback', 'foresight', 'vision')  # scenes outside the story's present: past, future, unreal
TIME_JUMP = 'time jump'  # a bible passage where the present itself moves on: a later period, no detour


def detour(scene: dict) -> str:
    """A scene's detour kind, '' for the present ('flashback': true is the older form)."""
    return scene.get('detour') if scene.get('detour') in DETOURS else 'flashback' if scene.get('flashback') else ''


def timeline(scene: dict) -> str:
    """The time a scene runs in: '' for the story's present, else its detour ('flashback:s01e002#001~2'). Scenes of
    one timeline chain and are checked against each other; the present resumes from its own last scene."""
    return f"{kind}:{scene.get('detour_id') or ''}" if (kind := detour(scene)) else ''

# Landscape (16:9) panels: only the counts with an exact grid AR.
_GRID_TABLE_LANDSCAPE: dict[int, tuple[int, int, str]] = {
    4:  (2, 2, "16:9"),
    9:  (3, 3, "16:9"),
    12: (3, 4, "4:3"),
}


def has_grid(panel_count: int, panel_ar: str = "9:16") -> bool:
    """A grid layout exists for this count; a scene without one (a short detour) is rendered panel by panel."""
    return panel_count in (_GRID_TABLE if is_portrait(panel_ar) else _GRID_TABLE_LANDSCAPE)


def grid_dims(panel_count: int, panel_ar: str = "9:16") -> tuple[int, int, str]:
    """Return (cols, rows, grid_ar) for the given panel count.

    grid_ar is the T2I API aspect ratio to request for the composite grid image.
    Raises ValueError for unsupported counts.
    """
    table = _GRID_TABLE if is_portrait(panel_ar) else _GRID_TABLE_LANDSCAPE
    if panel_count not in table:
        raise ValueError(
            f"Unsupported panel_count={panel_count} for {panel_ar} panels. Allowed: {sorted(table)}"
        )
    return table[panel_count]


_EMPTY_CELL = 0.1  # sheet_dims: one empty cell weighs as much as a sheet 10% off square


def sheet_dims(panel_count: int, panel_ar: str = "9:16") -> tuple[int, int]:
    """(cols, rows) to paste any number of panels into one sheet: the grid's layout where one exists, else the
    sheet nearest to square, each empty cell counted as _EMPTY_CELL of log-aspect error (5 portrait panels: 3x2, not
    4x2)."""
    if has_grid(panel_count, panel_ar):
        return grid_dims(panel_count, panel_ar)[:2]
    try:
        w, h = (float(x) for x in panel_ar.split(':'))
    except (ValueError, AttributeError):
        w, h = 9.0, 16.0
    return min(((c, -(-panel_count // c)) for c in range(1, panel_count + 1)),
               key=lambda cr: abs(math.log(cr[0] * w / (cr[1] * h))) + _EMPTY_CELL * (cr[0] * cr[1] - panel_count))


def orientation(aspect_ratio: str) -> str:
    return 'portrait' if is_portrait(aspect_ratio) else 'landscape'


def pad_to_ar(img: Image.Image, target_ar: str = "9:16") -> Image.Image:
    """Letterbox or pillarbox img to exact target_ar with black fill.

    Returns the original image object unchanged if already at the correct ratio.
    Returns a new RGB image otherwise.
    """
    tw, th = (int(x) for x in target_ar.split(":"))
    w, h = img.size
    if w * th == h * tw:
        return img
    if w / h > tw / th:  # too wide → add top/bottom bars
        new_h = round(w * th / tw)
        out = Image.new("RGB", (w, new_h), (0, 0, 0))
        out.paste(img, (0, (new_h - h) // 2))
    else:                # too tall → add left/right bars
        new_w = round(h * tw / th)
        out = Image.new("RGB", (new_w, h), (0, 0, 0))
        out.paste(img, ((new_w - w) // 2, 0))
    return out
