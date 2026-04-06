"""The source text of a run. Prose is read as written; a screenplay (INT./EXT. headings, speaker cues) becomes prose
the pipeline reads: one paragraph per line, a scene heading as '# INT. …', a speech as '“Line.” Frank says (quietly).'"""
import logging
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

logger = logging.getLogger(__name__)

_HEADING = re.compile(r"(?:[A-Z][A-Z' ]+ - )?(?:INT|EXT|I/E)\b\.?(?:\s*/\s*(?:INT|EXT)\b\.?)?\s*[^\sa-z][^a-z]*")
# what a page adds to the story: its number, scene numbers, revision marks, a speech or scene going over the page
_FURNITURE = re.compile(r"\(?CONTINUED\)?:?(?:\s*\(\d+\))?|\(MORE\)|[A-Z]{0,2}\d+[A-Z]{0,2}\.?|OMITTED|"
                        r"(?:.*\W)?Rev\. \d+/\d+/\d+(?:\s+\d+\.)?")
_SCENE_NUMBER = re.compile(r'\s*([A-Z]{0,2}\d+[A-Z]{0,2})\s{2,}(\S.*?)(?:\s{2,}\1)?\s*')
_TRANSITION = re.compile(r'(?:(?:SMASH |MATCH |JUMP |HARD )?CUT TO|FADE (?:IN|OUT))[.:]?')
_CAMERA = re.compile(r"(?:(?:NEW |ANOTHER |WIDER? |REVERSE |CLOSE )?ANGLE|CLOSE(?:R|UP)?\b|WIDEN|PULL BACK|BACK TO|INTERCUT|"
                     r"INSERT|SERIES OF|MONTAGE|FLASHBACK|DISSOLVE|THE END|END )|.*\bPOV\b")
_NOTE = r'\([^()]*\)'
_CUE = re.compile(rf"([A-ZÀ-Þ](?:[A-ZÀ-Þ.'’#&/\d -]|(?<=M)c(?=[A-Z])){{1,34}}?)((?:\s*{_NOTE})*)")
_TYPO = re.compile(rf'({_NOTE})\.?\)')  # '(quickly).)'
_CONTINUED = re.compile(r"\((?:CONT['’]?D|continuing)\.?\)", re.I)
_UNSEEN = {'(O.S.)': ', off-screen', '(O.C.)': ', off-screen', '(V.O.)': ', unseen'}
_ENDED = re.compile(r'(?:[.!?…:]|--|—)["”\')]*$')

_CUE_SHARE = 0.05  # of a script's lines; a screenplay's is about 0.2, a novel's odd capital line far under
_LONG = 45  # characters: longer than a speech line, so action
_SPEECH_INDENT, _CUE_INDENT = 4, 14  # columns right of the action
_SPEECH_WIDTH = 38


@dataclass
class _Line:
    text: str
    indent: int
    kind: str  # blank | furniture | heading | transition | cue | text


@dataclass
class _Block:
    cue: str = ''  # '' for a heading or an action paragraph
    lines: list[str] = field(default_factory=list)
    heading: bool = False


def read_source(path: Path | str) -> str:
    """The story text of a .txt or .pdf file; a screenplay as prose."""
    path = Path(path)
    return as_prose(_pdf_text(path) if path.suffix.lower() == '.pdf' else path.read_text(encoding='utf-8'), path.name)


def _pdf_text(path: Path) -> str:
    try:
        return subprocess.run(['pdftotext', '-layout', str(path), '-'], check=True, capture_output=True,
                              text=True, encoding='utf-8').stdout
    except FileNotFoundError:
        raise RuntimeError(f'{path}: reading a PDF needs pdftotext (package poppler-utils)') from None
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f'{path}: pdftotext failed: {e.stderr.strip()}') from None


def as_prose(text: str, name: str = 'source') -> str:
    """A screenplay as prose; any other text, prose made from a screenplay too, unchanged."""
    lines = [_line(raw) for raw in text.replace('\f', '\n').expandtabs().splitlines()]
    cues = [a for a, b in zip(lines, lines[1:]) if a.kind == 'cue' and b.kind == 'text' and b.text != b.text.upper()]
    if len(cues) < max(2, _CUE_SHARE * sum(line.kind != 'blank' for line in lines)) \
            or not any(line.kind == 'heading' for line in lines):
        return text
    action = median([line.indent for line in lines if line.kind == 'text' and len(line.text) > _LONG] or [0])
    if median(cue.indent for cue in cues) >= action + _CUE_INDENT:
        for line in lines:
            if line.text[:1].isdigit() and action + _SPEECH_INDENT <= line.indent < action + _CUE_INDENT:
                line.kind = 'text'  # '42.' in the speech column is said, no page number
        blocks = _blocks(lines, action + _CUE_INDENT, lambda _, line: line.indent >= action + _SPEECH_INDENT)
    else:
        logger.warning(f'  ⚠️  {name}: a screenplay that lost its columns; where a speech ends is a guess. Give the '
                       '.pdf itself, or the text of `pdftotext -layout`')
        blocks = _blocks(lines, 0, _fits)
    logger.info(f"🎬 {name}: screenplay of {sum(b.heading for b in blocks)} scene heading(s) and "
                f"{sum(bool(b.cue) for b in blocks)} speech(es), read as prose")
    return '\n\n'.join(filter(None, map(_prose, blocks))) + '\n'


def _line(raw: str) -> _Line:
    numbered = _SCENE_NUMBER.fullmatch(raw)
    if numbered and numbered[2] == numbered[2].upper():
        raw = ' ' * numbered.start(2) + numbered[2]
    text = raw.strip()
    kind = ('blank' if not text else 'furniture' if _FURNITURE.fullmatch(text) else
            'heading' if _HEADING.fullmatch(text) else 'transition' if _TRANSITION.fullmatch(text) else
            'cue' if _CUE.fullmatch(text) and not _CAMERA.match(text) else 'text')
    return _Line(text, len(raw) - len(raw.lstrip()), kind)


def _blocks(lines: list[_Line], cue_indent: float, spoken: Callable[[_Block, _Line], bool]) -> list[_Block]:
    """spoken: whether a text line under a cue is still its speech, by the layout. A blank line ends a paragraph,
    but not where the page turned inside it."""
    blocks, gap, page = [_Block()], False, False
    for line in lines:
        block = blocks[-1]
        if line.kind in ('blank', 'furniture'):
            gap, page = gap or line.kind == 'blank', page or line.kind == 'furniture'
            continue
        if line.kind in ('heading', 'transition'):
            heading = line.kind == 'heading'
            blocks.append(_Block(lines=[line.text] if heading else [], heading=heading))
        elif line.kind == 'cue' and line.indent >= cue_indent:
            if not (_CONTINUED.search(line.text) and _speaker(line.text) == _speaker(block.cue)):
                blocks.append(_Block(line.text))
        elif (not gap and line.text.isupper() if block.heading else  # a heading over two lines
              (not gap or page or not block.lines) and spoken(block, line) if block.cue else
              block.lines and (not gap or page and not _ENDED.search(block.lines[-1]))):
            block.lines.append(line.text)
        else:
            blocks.append(_Block(lines=[line.text]))
        gap = page = False
    return blocks


def _fits(block: _Block, line: _Line) -> bool:
    """Columns gone: a speech runs to a line too long for it, or past a sentence that ended with room for the next word."""
    if len(line.text) > _SPEECH_WIDTH + 2:
        return False
    last = block.lines[-1] if block.lines else '('
    return last[0] == '(' or not _ENDED.search(last) or len(f'{last} {line.text.split()[0]}') > _SPEECH_WIDTH - 2


def _speaker(cue: str) -> str:
    """'McCARDLE (O.S.)' → 'McCardle'."""
    return re.sub('[A-ZÀ-Þ]{2,}', lambda m: m[0].capitalize(), cue.partition('(')[0].strip())


def _prose(block: _Block) -> str:
    text = re.sub(r'(?<=\w-) (?=\w)', '', ' '.join(' '.join(block.lines).split()))  # 'open-' / 'mouthed'
    if not block.cue:
        return f'# {text}' if block.heading else text
    note, words = re.fullmatch(rf'((?:{_NOTE}\s*)*)(.*)', _CONTINUED.sub('', _TYPO.sub(r'\1', text)).strip()).groups()
    if ')' not in words:
        words = words.lstrip('(')  # a direction never closed
    if not words:
        return ''
    words = re.sub(rf'\s*({_NOTE})\s*', r'” \1 “', re.sub('["“”]', "'", words)).removesuffix(' “')
    unseen = next((v for k, v in _UNSEEN.items() if k in block.cue), '')
    return f"“{words}{'' if words[-1] == ')' else '”'} {_speaker(block.cue)} says{unseen}{f' {note.strip()}' if note else ''}."
