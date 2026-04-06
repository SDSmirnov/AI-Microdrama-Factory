"""Who holds, wears or looks at a thing."""
import re

from lib.studio.geometry.blocking.blocking import SCREEN_DEVICE
from lib.studio.geometry.positions.people_names import _name_ref, persons_named

_WORN_ON = (r"wrists?|neck|finger|hair|updo|bun|braid|head|ears?|earlobes?|lapels?"
            # carried on the body: a radio in a breast pocket, a pouch on a vest (CRAB S1P4 framed Lin's face, not the radio)
            r"|(?:\w+\s+)?pockets?|pouch(?:es)?|vest|belt|holster|chest|breast|jacket|shirt|coat|harness|shoulders?")
BODY_WORDS = r"pockets?|pouch(?:es)?|vest|belt|holster|chest|breast|jacket|shirt|coat|harness"
BODY_WORN = re.compile(rf"\b(?:{BODY_WORDS})\b", re.I)

# "beside X's limp hand", "10cm from X's hands": near the hand, not in it; "hangs from X's hand" is held
NEAR_HAND = ''.join(f'(?<!{w} )(?<!{w} the )' for w in ('beside', 'near', 'next to', 'close to', 'inches from', 'm from', 'away from', 'below', 'toward'))


def prop_holder(state: dict, prop: str, field: str = 'position') -> str | None:
    """The actor who holds or wears this prop by its state position ('in the Bride's left fist', 'gripped by Max',
    "worn on Evelin's frame", "on Max's left wrist", "in Lin's breast pocket"): a look at a dress someone wears is a
    look at them (WWIMF S1P8 faced away from her)."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    text = str((item or {}).get(field) or '').lower()
    return next((a['name'] for a in state.get('actors') or [] if a.get('name') and re.search(
        # 'in Janet's extended right hand' (Sevens S7P14: two words between, read as held by nobody)
        rf"{NEAR_HAND}{_name_ref(a['name'])}'s\s+(?:\w+\s+){{0,2}}(?:hands?|fists?|grip|fingers|arms|palms?)\b"
        # no possessive: 'in Stanton-Frelaine right hand' (Sevens S1P2)
        rf"|\bin\s+(?:the\s+)?{_name_ref(a['name'])}\s+(?:left\s+|right\s+|both\s+)?(?:hands?|fists?|grip|palms?)\b"
        # worn: "on The-Man's left wrist", "set in Evelin's pinned updo" (not "beside Evelin's shoulder": a blade there)
        rf"|\b(?:on|in|around)\s+(?:the[- ])?{_name_ref(a['name'])}'s\s+(?:\w+\s+)?(?:{_WORN_ON})\b"
        rf"|\b(?:held|gripped|clutched|grasped|worn)\s+(?:\w+\s+)?(?:by|on)\s+(?:the\s+)?{_name_ref(a['name'])}(?![\w-])",
        text)), None)


def worn_by(state: dict, prop: str) -> str | None:
    """The actor who carries this prop on the body (a pocket, pouch, vest, belt, holster), not in a hand."""
    item = next((p for p in state.get('props') or [] if p.get('name') == prop), None)
    text = str((item or {}).get('position') or '')
    return holder if (holder := prop_holder(state, prop)) and BODY_WORN.search(text) and not re.search(
        r"\b(?:hands?|fists?|grip|fingers|palms?)\b", text, re.I) else None


def _device_words(text: str) -> set[str]:
    return {w.lower() for w in SCREEN_DEVICE.findall(text)}


def holder_of(state: dict, device: str, names) -> str | None:
    """Who among `names` holds a prop the text names, or one sharing its device word ('Phone' for "her phone")."""
    text, words = device.lower(), _device_words(device)
    return next((holder for prop in state.get('props') or [] if (name := (prop.get('name') or '').lower())
                 and (re.search(rf'\b{re.escape(name)}\b', text) or words & _device_words(name))
                 and (holder := prop_holder(state, prop['name'])) in names), None)


def screen_viewer(state: dict, device: str, names) -> str | None:
    """Who among `names` reads the device: its holder, else whom its prop stands in front of ('on [tutor-desk] in
    front of Philosophy-Tutor': Learning S1P3, Martin's gaze across the room named the terminal too), else whoever's
    gaze names it."""
    text, words = device.lower(), _device_words(device)
    item = next((p for p in state.get('props') or [] if p.get('name') and p['name'].lower() in text), None)
    owner = next(iter(persons_named(str((item or {}).get('position') or ''), names)), None)
    return holder_of(state, device, names) or owner or next(
        (a['name'] for a in state.get('actors') or [] if a.get('name') in names
         and (gaze := (a.get('gaze_target') or '').lower()) and (text in gaze or words & _device_words(gaze))), None)
