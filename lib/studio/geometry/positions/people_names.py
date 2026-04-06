"""Who a text names: a person by full name or a part of it."""
import re


_ANCHOR_ID = re.compile(r'\[[^\]]*\]')


def without_ids(text: str) -> str:
    """The text less its [anchor-ids]: a man prone 'before [dead-oak-snag]' is not dead."""
    return _ANCHOR_ID.sub('', text)


def _own_words(actor: dict, names: list[str]) -> str:
    """Position and pose minus clauses naming someone else ('…, Bride on the lower treads')."""
    text = f"{actor.get('position') or ''}, {actor.get('pose') or ''}"
    others = [n for n in names if n != actor.get('name')]
    return ', '.join(c for c in re.split(r'[,;]', text) if not any(names_person(n, c.lower()) for n in others))


# a word after one of these is a common noun, not a name: 'the arena sand' (no Arena-Attendant), 'his bull'
_COMMON = ''.join(rf'(?<!\b{w} )' for w in ('the', 'a', 'an', 'its', 'his', 'her', 'their', 'this', 'that'))


def names_person(name: str, text: str) -> bool:
    """'Frelaine' or 'Stanton' names Stanton Frelaine; 'Kidnapper' names The-Kidnapper. A word before the name's
    last one names them only as a name, never after an article (Sevens S6P1: 'on the arena sand' put
    Arena-Attendant in the frame); the last one ('attendant', 'boy') names them as before. A hyphenated word names
    them when all of it is their name ('janet-marie') or it starts with all of it (a variation, 'martin-age-6'),
    never as part of an anchor id ('arena-chalk-circle')."""
    words = re.split(r'[- ]+', name.lower())
    own = set(words)
    *first, last = [t for t in words if len(t) > 2 and t != 'the'] or ['']

    def said(t: str, common: str = '') -> bool:
        return any(set(parts := m[1].split('-')) <= own or parts[:len(words)] == words for m in
                   re.finditer(rf'{common}(?<![\w-])((?:\w+-)*{re.escape(t)}(?:-\w+)*)(?![\w-])', text))
    return any(said(t, _COMMON) for t in first) or bool(last and said(last))


def _whole(name: str, text: str) -> bool:
    return bool(re.search(rf'(?<![\w-]){re.escape(name.lower())}(?![\w-])', text))


def persons_named(text: str, names) -> list[str]:
    """The names the text names (names_person), less one matched by a word it shares with a name the text gives
    whole: 'Gang-Boy' names Gang-Boy, not the Gang, and 'the gang' the Gang, not Gang-Boy (Learning S2P1 turned
    Martin to the gang behind him, away from the boy he faced)."""
    text = text.lower()
    hit = [n for n in names if names_person(n, text)]
    whole = {n for n in hit if _whole(n, text)}
    words = {n: set(re.split(r'[- ]+', n.lower())) for n in hit}
    return [n for n in hit if n in whole or not any(words[n] & words[m] for m in whole)]


def person_named(text: str, names) -> str | None:
    return next(iter(persons_named(text, names)), None)


def _name_words(name: str) -> str:
    return '|'.join(re.escape(t) for t in re.split(r'[- ]+', name.lower()) if len(t) > 2 and t != 'the') or '$^'


def _name_ref(name: str) -> str:
    """A mention of the person: one of their name words, alone or as a segment of a hyphenated ref name
    ('L-N-Vey-M-N's vest' names L-N-Vey-M-N by 'vey')."""
    return rf"(?<![\w-])(?:[a-z0-9]+-)*(?:{_name_words(name)})(?:-[a-z0-9]+)*"
