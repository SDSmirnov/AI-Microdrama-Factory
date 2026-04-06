"""Names of refs and entities: transliterated, normalised, matched."""
import re
import unicodedata

from lib.core.utils import CYR_TO_LAT


def _unaccent(text: str) -> str:
    """Latin diacritics dropped: 'Kennō' → 'Kenno'. Run after CYR_TO_LAT, or 'й'/'ё' lose their marks too."""
    return ''.join(c for c in unicodedata.normalize('NFKD', text.replace('ı', 'i')) if not unicodedata.combining(c))


def ref_key(name: str) -> str:
    """Name → ASCII kebab key; 'Detective-Office', 'detective office' and 'Detective-Officé' meet."""
    return re.sub(r'[^a-z0-9]+', '-', _unaccent(name.lower().translate(CYR_TO_LAT))).strip('-')


def ref_name(name: str) -> str:
    """Name → a ref's Title-Kebab name in Latin letters: "Martin and Daphne's Apartment" → 'Martin-And-Daphnes-Apartment'
    (a plan's place name became a card, a file and views with spaces and an apostrophe)."""
    return '-'.join(w.capitalize() for w in ref_key(re.sub(r"['’`]", '', name)).split('-') if w)


def match_ref(name: str, names) -> str | None:
    """The name in `names` that `name` means, or None: exact, else by ref_key, also without a group index
    ('Bodyguard-2' → 'Bodyguard') and with or without a plural s ('Blind-Musician-1' → 'Blind-Musicians')."""
    if not name or name in names:
        return name or None
    keys = {ref_key(n): n for n in names}
    key = ref_key(name)
    for k in dict.fromkeys((key, re.sub(r'-\d+$', '', key))):
        for v in (k, f'{k}s', k.removesuffix('s')):
            if v in keys:
                return keys[v]
    return None


def latin_name(name: str) -> str:
    """Display name: Cyrillic words romanized by the same table as ref_key, Latin words kept without accents.
    'Торюмон-House-Garden' → 'Toryumon-House-Garden'; ref_key(latin_name(n)) == ref_key(n)."""
    roman = re.sub(r'[а-яёіїєґў]+', lambda m: m[0].lower().translate(CYR_TO_LAT).capitalize(), name, flags=re.I)
    return re.sub(r'[^A-Za-z0-9]+', '-', _unaccent(roman)).strip('-')
