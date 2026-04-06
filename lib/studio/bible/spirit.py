"""`spirit`: reads the whole novel once and writes the story-specific guides the generic prompts lack.

custom_prompts/screenwriter_guide.md joins the screenwriter's system prompt (`prompts.load_prompts`), and
custom_prompts/archivist_guide.md the bible's extraction and look prompts (`archivist.build_bible`). Both address an
LLM that sees one chunk or one scene and fills every gap with the generic: they name what makes this story itself —
the beats, lines, motifs, objects and looks an adaptation must keep — so nothing is left to guess.
"""
import logging
import re
from pathlib import Path

from lib.llm.base import BaseLLM

logger = logging.getLogger(__name__)

GUIDES = {'screenwriter': 'screenwriter_guide.md', 'archivist': 'archivist_guide.md'}
# One call reads the whole text up to here (≈150k tokens of Russian); a longer book is read in parts to notes first
PART_CHARS = 400_000

SPIRIT_SCHEMA = {
    "type": "object",
    "properties": {
        "screenwriter": {"type": "string", "description": "The screenwriter guide, markdown."},
        "archivist": {"type": "string", "description": "The archivist guide, markdown."},
    },
    "required": ["screenwriter", "archivist"],
}

_TASK = """You are the showrunner of a film adaptation made by LLM models: a screenwriter model that sees one scene at a time and an archivist model that sees one fragment at a time and writes every person's, place's and object's looks for the image and video models. Neither has read the whole book. Wherever the text leaves them room they fall back on the generic, condense away what makes this story itself, and guess the rest. Write two guides that stop that: concrete, story-specific, imperative, in English; quote the source verbatim in its own language where the words matter. Never generic film-making advice, never a plot summary for its own sake. Plain markdown: quote with double quotes, never backticks or code spans.

SCREENWRITER GUIDE (markdown, these sections):
## Spine — the story in three sentences: what it is about beneath the plot, and the one effect the ending must land.
## Tone and voice — the narrator's stance (irony, dread, confession…), how it must sound and look on screen; what would betray it.
## Beats that must survive — the 5-9 story nodes without which it is another story, in order, each with why it matters; then the beats safe to drop whole when time is short.
## Lines that carry meaning — verbatim quotes in the source language that must be spoken whole (setups and their payoffs together, each irony's double meaning), each with what it means beneath the surface and which earlier line it answers.
## Motifs and objects — each recurring object, sound or image (a costume detail, a tool, a bell, a refrain), what it signals, where it must appear and how its state changes through the story.
## Characters — for each main character: what they want, what they hide, how they speak (rhythm, pet words), the one physical detail that must never be lost.
## Do not — the concrete mistakes an adaptation of this story would make (explaining the subtext, softening the ending, a joke without its setup, a modern detail).

ARCHIVIST GUIDE (markdown, these sections):
## Essential looks — per character, place and object: the details the story depends on and that must be drawn every time (quote the text).
## Looks that are variants — every state the story shows that an image or video model cannot derive reliably from the base look by editing a frame, so each must be its own reference variant drawn once and reused: a worn item off or on (a hat, a mask, a cloak), restraints (chains, ropes), injury, dirt or wet, a costume for one occasion; an object or place built, filled, broken or destroyed in stages, one variant per stage shown (a wall laid course by course: knee-high, chest-high, sealed). Name each as <Entity> - <state>, with when it starts and what it keeps from the base.
## Period and material culture — era, dress, materials, light sources and technology the text implies, and the anachronisms to avoid.
## Do not — merged looks that must stay apart, details a generic reading would invent."""

_NOTES = """You are reading part {n} of {total} of a novel for its film adaptation. Write dense notes for the showrunner who will write the adaptation guides from all parts: the beats of this part, verbatim key lines in the source language (with their setups), recurring objects and motifs and how their states change, each character's look, speech and hidden aim, every change of look (worn items on or off, restraints, injuries, stages of a thing being built or destroyed), period details. No commentary.

<PART n="{n}">
{text}
</PART>"""


# each guide's '## <heading> —' lines in _TASK; a guide that lacks one was cut off: gemini-4-hydrogen closed the
# archivist guide's string at its third line, on a backtick, with finish_reason stop
SECTIONS = {k: re.findall(r'(?m)^## (.+?) —', part) for k, part in zip(GUIDES, _TASK.split('ARCHIVIST GUIDE'))}
ASK_ATTEMPTS = 2


def missing_sections(reply) -> list[str]:
    """'<guide>: <heading>' for each section heading a guide of the reply lacks."""
    return [f'{k}: {h}' for k, heads in SECTIONS.items() for h in heads
            if not re.search(rf'(?m)^#+\s*{re.escape(h)}\b', g if isinstance(g := (reply or {}).get(k), str) else '')]


def parts(text: str, size: int = PART_CHARS) -> list[str]:
    """The text cut at paragraph ends into pieces of at most `size` characters (a longer paragraph alone)."""
    out, cur = [], ''
    for para in text.split('\n\n'):
        if cur and len(cur) + len(para) + 2 > size:
            out.append(cur)
            cur = ''
        cur = f'{cur}\n\n{para}' if cur else para
    return out + [cur] if cur else out


def write_spirit(text: str, llm: BaseLLM, out_dir: Path) -> dict[str, Path]:
    """Writes the guides into out_dir from the novel `text`; returns {reader: path}."""
    pieces = parts(text, PART_CHARS)
    if len(pieces) > 1:
        logger.info(f"📚 spirit: {len(text)} chars in {len(pieces)} parts — notes first")
        source = '\n\n'.join(f'<NOTES part="{i}">\n{llm.make_text(_NOTES.format(n=i, total=len(pieces), text=p))}\n'
                             f'</NOTES>' for i, p in enumerate(pieces, 1))
    else:
        source = f'<NOVEL>\n{text}\n</NOVEL>'
    for attempt in range(1, ASK_ATTEMPTS + 1):
        reply = llm.make_json(f'{_TASK}\n\n{source}', schema=SPIRIT_SCHEMA)
        if not (missing := missing_sections(reply)):
            break
        logger.warning(f"⚠️  spirit: cut-off guides, no {'; '.join(missing)} ({attempt}/{ASK_ATTEMPTS})")
    else:
        raise RuntimeError(f"spirit: the guides lack {'; '.join(missing)}: {str(reply)[:500]}")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for reader, name in GUIDES.items():
        (path := out_dir / name).write_text(reply[reader].strip() + '\n', encoding='utf-8')
        written[reader] = path
        logger.info(f"✍️  {path}")
    return written
