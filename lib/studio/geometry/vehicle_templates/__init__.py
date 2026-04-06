"""Fixed, checked floor plans of well-known walk-in vehicles (a suburban train carriage, a metro car) and of a
building's stairwell (`kind` building), one storey of it.

A model asked for a carriage's plan turned it sideways and invented partitions (Doppelganger); a template's anchors and
vocabulary are written once by hand, pass plan_issues.validate_plan (tests/test_vehicle_templates.py), and stand for
every story's carriage of that kind. Casting picks one by its `match` words and stores its name as the room ref's
`template`; casting then writes only the looks, detail-rooms takes the vocabulary and room-plan the anchors from it.
"""
import copy
import functools
import json
import re
from pathlib import Path

DIR = Path(__file__).parent
_ENDING = '(?:s|es)?'  # English plural
_CASE = r'\w*'  # Russian match words are stems: aliases keep their case ('электрички', 'в метро')


@functools.cache
def templates() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding='utf-8')) for p in sorted(DIR.glob('*.json'))}


def match(text: str, kind: str = 'vehicle') -> str:
    """The template of that kind whose match words come first in text ('' for none): 'suburban train carriage' →
    commuter."""
    hits = [(m.start(), name) for name, t in templates().items() if t.get('kind', 'vehicle') == kind for word in t['match']
            if (m := re.search(rf'(?<!\w){re.escape(word)}{_ENDING if word.isascii() else _CASE}(?!\w)', text or '', re.I))]
    return min(hits)[1] if hits else ''


def template(ref: dict) -> dict | None:
    """The template a room ref names, if it exists."""
    return templates().get(ref.get('template') or '')


def anchors(ref: dict) -> dict | None:
    """A fresh copy of the template's anchor_points for a ref that names one."""
    return copy.deepcopy(t['anchor_points']) if (t := template(ref)) else None


def vocabulary(ref: dict) -> list[dict] | None:
    return copy.deepcopy(t['room_vocabulary']) if (t := template(ref)) else None
