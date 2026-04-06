"""Bible-driven casting: the story bible decides which refs exist and how they are named; the model
only writes their content, one entity per call, from the bible entry and its source excerpts.

Slots come from code: a character's base look plus one variation per variant in the chapter's story
time, a room's ten views, a vehicle's three, an outdoor place's four, a recurring object. Every ref
carries bible_key / bible_variant / bible_view (its slot) and bible_hash. A ref whose hash is not its
entity's — the bible changed, or a pre-bible ref matched by name — is rewritten unless update=False;
a rewrite drops what was derived from the old text (room vocabulary, anchors, floor plan, QA) and
marks an existing PNG for re-render.
"""
import hashlib
import json
import logging
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from lib.core.project import Project
from lib.core.prompts import DOOR_HANDEDNESS, DRESSED, GROUP_CARD, INTIMACY, MEDIA, OWN_FACE, cast_look
from lib.core.schemas import CHARACTER_SCHEMA, TERRAIN_SCHEMA
from lib.core.utils import REQUESTED_DIR, atomic_write, safe_name
from lib.llm.base import BaseLLM
from lib.studio.bible.enrichment import ENRICH_BUDGET, stated_age
from lib.studio.bible.source_text import EXCERPT_RADIUS, _excerpts
from lib.studio.bible.bible_llm import Progress
from lib.studio.bible.bible_query import (
    chapter_texts, chapter_window, complex_of, entity_block, find_entity, in_window, mentions, needs_ref,
    part_of_another, place_design, render_markdown, shared_design,
)
from lib.studio.bible.ref_names import ref_key
from lib.studio.refs.ref_store import load_character_refs
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEWS, _ROOM_VIEWS, _VEHICLE_VIEWS, outdoor_views
from lib.studio.continuity.ledger import area_of
from lib.studio.geometry.rooms.room_models import animal_size_m
from lib.studio.geometry.rooms.street_rules import CROSSROAD, LANDMARKS, OUTDOOR_SIZE, STATION_LEVEL
from lib.studio.geometry.rooms.view_rules import view_rule
from lib.studio.geometry import vehicle_templates
from lib.studio.geometry.vehicles.seats import vehicle_kind

logger = logging.getLogger(__name__)

VIEWS = {'Room': _ROOM_VIEWS, 'Vehicle': _VEHICLE_VIEWS, 'Outdoor': _OUTDOOR_VIEWS}
STYLE_VIEW = {'Room': 'View-From-Entrance', 'Vehicle': 'Exterior', 'Outdoor': 'View-Primary'}
# Derived from a ref's old text: stale once the text is rewritten.
DERIVED = ('details_applied', 'room_vocabulary', 'anchor_points', 'floor_plan', 'qa', 'qa_corrections', 'template',
           'portrait_missing')
_CONTENT = ('logline_subject_info', 'visual_desc', 'video_visual_desc', 'voice', 'behavioral_signature', 'physical_vocabulary')
# Visible items casting used to invent (a watch on every man, a keycard on every office worker: Lincor, Doppelganger):
# item → (English in the ref and the bible, Russian in the source). Evidence is either.
ITEMS = {
    'watch': (r'(?:wrist|smart|pocket)?watch(?:es)?', r'час(?:ы|ов|ам|ами|ах|ики)'),
    'ring': (r'rings?|wedding bands?', r'кольц\w*|перст\w*'),
    'earring': (r'earrings?|ear studs?', r'серьг\w*|серёж\w*|сереж\w*'),
    'necklace': (r'necklaces?|pendants?|lockets?', r'ожерель\w*|кулон\w*|цепочк\w*|медальон\w*'),
    'bracelet': (r'bracelets?|bangles?', r'браслет\w*'),
    'glasses': (r'(?:eye|sun)?glasses|spectacles', r'очк(?:и|ов|ах|ами)|пенсне'),
    'lanyard': (r'lanyards?', r'шнур\w*|бейдж\w*'),
    'keycard': (r'key ?cards?|(?:access|ID|security|work)[- ](?:cards?|pass(?:es)?|tags?)',
                r'пропуск\w*|карт\w*|удостоверени\w*'),
    'badge': (r'badges?', r'бейдж\w*|знач\w*|жетон\w*|удостоверени\w*'),
    'bag': (r'(?:hand|shoulder|messenger)?bags?(?! under)|totes?|clutch(?:es)?|backpacks?|briefcases?|satchels?',
            r'сумк\w*|сумоч\w*|рюкзак\w*|портфел\w*|дипломат\w*|кейс\w*'),
    'wallet': (r'wallets?|billfolds?|bifolds?|cardholders?|money clips?', r'кошел\w*|кошёл\w*|бумажник\w*|портмоне'),
    'keys': (r'keys|keyrings?|key ?fobs?', r'ключ\w*|брел\w*'),
    'belt': (r'belts?', r'рем(?:ень|н)\w*|пояс\w*'),
    'stubble': (r'stubble', r'щетин\w*|небрит\w*'),
    'tattoo': (r'tattoos?', r'татуир\w*|тату|наколк\w*'),
    'scarf': (r'scarf|scarves', r'шарф\w*|плат(?:ок|к)\w*'),
    'gloves': (r'gloves?', r'перчат\w*'),
    'phone': (r'(?:smart|mobile |cell )?phones?', r'телефон\w*|смартфон\w*|мобильн\w*'),
    'holster': (r'holsters?', r'кобур\w*'),
}


def unsourced_items(desc: str, evidence: str) -> list[str]:
    """Items desc draws that neither the bible nor the source gives: invented by the casting model."""
    return [item for item, (en, ru) in ITEMS.items()
            if re.search(rf'\b(?:{en})\b', desc, re.I) and not re.search(rf'\b(?:{en})\b|\b(?:{ru})', evidence, re.I)]


# An item in a hand: a hold verb and a hand word in one sentence, not a reflexive 'holding himself upright'.
_HOLD = re.compile(r"\b(?:holds?|holding|held|grips?|gripping|gripped|clutch(?:es|ing|ed)?|clasps?|clasping|clasped|"
                   r"brandish\w*|wields?|wielding|dangl\w*)\b(?!\s+(?:him|her|them|it|one)sel(?:f|ves)\b)", re.I)
_HAND = re.compile(r"\b(?:hands?|fists?|fingers|palms?|grasp)\b", re.I)


def empty_hands(desc: str) -> tuple[str, list[str]]:
    """(desc without its sentences that put an item in a hand, those sentences). A ref's held item sticks to the hand
    in every panel (Amontillado: Montresor's mask in his right hand while he shook Fortunato's); a panel holds it."""
    kept, dropped = [], []
    for sentence in re.split(r'(?<=[.!?])\s+', desc or ''):
        (dropped if _HOLD.search(sentence) and _HAND.search(sentence) else kept).append(sentence)
    return ' '.join(kept), dropped


_HUMAN = re.compile(r"\b(?:(?:wo)?m[ae]n|girl|boy|lady|gentleman|child|kid|teenager)\b(?![-'’])", re.I)
_CREATURE = re.compile(r'\b(?:alien|android|beast|creature|demon|ghost|golem|monster|robot|spirit)s?\b', re.I)
_UNDRESSED = re.compile(r'\b(?:naked(?! (?:blade|bulb|eye|flame))|nude(?! (?:heel|lip|shade|tone))|unclothed|undressed|topless'
                        r'|(?:no|without) cloth(?:es|ing))\b', re.I)


def is_animal(entity: dict) -> bool:
    """A Character its name's last word calls an animal, and its look the same or no person: Megan-Fox is a woman."""
    look = (entity.get('visual_desc') or '').lower()
    return (entity['type'] == 'Character' and animal_size_m(entity['ref_name']) is not None
            and (entity['ref_name'].lower().split('-')[-1] in re.findall(r'\w+', look) or not _HUMAN.search(look)))


def undressed(entity: dict, look: str) -> bool:
    """A person's look drawn without clothes (DRESSED); an animal or a creature wears none."""
    called = f"{entity['ref_name'].replace('-', ' ')} {entity.get('role') or ''}"
    return (entity['type'] == 'Character' and bool(_UNDRESSED.search(look)) and not is_animal(entity)
            and not (_CREATURE.search(called) and not _HUMAN.search(f"{called} {entity.get('visual_desc') or ''}")))


@dataclass(frozen=True)
class Slot:
    key: str           # bible entity key
    variant: str       # '' = the base look
    view: str          # '' for characters and objects
    name: str          # ref name (an adopted pre-bible ref keeps its own)
    camera: str = ''   # view instruction
    context: str = ''  # when a variation applies
    setting: str = ''  # its world when not the book's (era, technology, dress): a T-800 of 2029 vs of 1984
    type: str = ''     # the ref's type when not its entity's: a walk-in vehicle's inside is a Room
    template: str = '' # a vehicle template's fixed layout (lib/studio/geometry/vehicle_templates) for a passenger space
    climate: str = ''  # its period's season, month, time of day and weather: a carnival coat in a February rain


# Looks code deals to every character so co-cast faces differ: cast one per call from a bible that gives no face,
# two night-shift coworkers both came out "~30, stocky, short dark hair, hazel eyes, stubble, charcoal zip jacket"
# (Doppelganger: Dima and Kolya). Each axis is one recognisable trait; no age, sex or ethnicity: the story owns those.
FACE_AXES = {
    'face shape': ('long narrow face', 'round full face', 'square heavy-jawed face', 'heart-shaped face, pointed chin',
                   'broad flat-cheeked face', 'gaunt hollow-cheeked face', 'oval face, soft jaw'),
    'nose': ('long straight nose', 'short upturned nose', 'prominent hooked nose', 'broad flat nose',
             'nose with a crooked, once-broken bridge', 'small narrow nose', 'fleshy bulbous nose tip'),
    'eyes': ('pale grey-blue deep-set eyes', 'dark brown wide-set eyes', 'green hooded eyes', 'light blue round eyes',
             'amber narrow eyes', 'grey close-set eyes', 'black almond eyes'),
    'brows': ('thick straight dark brows', 'thin arched brows', 'sparse pale brows', 'heavy brows nearly meeting',
              'high-set curved brows', 'low brows with a deep frown line between them'),
    'hair': ('jet-black hair', 'ash-blond hair', 'copper-red hair', 'chestnut-brown wavy hair', 'salt-and-pepper hair',
             'dark blond curly hair', 'mousy light-brown thin hair', 'thick black curly hair'),
    'build': ('lean and wiry, ~185 cm', 'heavyset and broad, ~180 cm', 'slight and narrow-shouldered, ~168 cm',
              'lanky and long-limbed, ~190 cm', 'compact and muscular, ~172 cm', 'soft-bellied, rounded, ~175 cm'),
    'mark': ('a small dark mole on one cheekbone', 'a thin pale scar through one eyebrow',
             'a dusting of freckles across the nose', 'a deep cleft chin', 'ears that stick out',
             'a faint scar on the upper lip', 'a small natural gap between the two front teeth, no tooth missing',
             'a birthmark on the side of the neck below the ear',
             'one eyelid slightly drooping', 'deep dimples'),
    'clothing colour': ('olive green', 'navy blue', 'burgundy', 'mustard yellow', 'rust brown', 'black',
                        'light grey', 'denim blue', 'forest green', 'beige'),
    'mouth': ('thin straight lips', 'full lips', 'a wide mouth', 'a small tight mouth', 'downturned mouth corners',
              'a full lower lip under a thin upper one', 'a slightly crooked mouth', 'a long upper lip'),
    'skin': ('clear even skin', 'ruddy cheeks', 'faint acne scars on the cheeks', 'fine lines around the eyes',
             'dark circles under the eyes', 'large visible pores', 'dry, wind-worn skin', 'deep smile lines'),
}
# Refs cast before these axes and wordings keep the face, and the hash, they were dealt. Image models mirror a sided mark
# and drew 'a visible gap' as a missing tooth (Doppelganger).
_NEW_AXES = ('mouth', 'skin')
_REWORDED = {'a small dark mole on the left cheekbone': 'a small dark mole on one cheekbone',
             'a thin pale scar through the right eyebrow': 'a thin pale scar through one eyebrow',
             'a visible gap between the front teeth': 'a small natural gap between the two front teeth, no tooth missing',
             'a birthmark on the neck below the left ear': 'a birthmark on the side of the neck below the ear'}
_OLD_WORDS = {new: old for old, new in _REWORDED.items()}
_LEGACY_AXES = {a: tuple(_OLD_WORDS.get(o, o) for o in options) for a, options in FACE_AXES.items() if a not in _NEW_AXES}


_HEAVY = re.compile(r"\b(?:plump\w*|fat|stout|chubby|portly|overweight|paunch\w*|pot-?bell\w*|heavy-?set|soft[- ]bellied|rounded)\b", re.I)
_THIN = re.compile(r"\b(?:thin|skinny|gaunt|lean|wiry|scrawny|emaciated|bony|slender)\b", re.I)
_OLD_HAIR = ('salt-and-pepper hair',)
_THIN_LOOKS = ('gaunt hollow-cheeked face', 'lean and wiry, ~185 cm', 'slight and narrow-shouldered, ~168 cm',
               'lanky and long-limbed, ~190 cm')
_HEAVY_LOOKS = ('round full face', 'heavyset and broad, ~180 cm', 'soft-bellied, rounded, ~175 cm')


# Where most people have dark hair and eyes: a dealt light colour there drew Chen (Taiwan) blue-eyed, Lin dark blond
# (CRAB S01E01); the casting prompt's "replace it" alone did not hold on a weak model.
_DARK_REGION = re.compile(
    r"\b(?:taiwan\w*|china|chinese|hong ?kong|macau|japan\w*|korea\w*|mongolia\w*|vietnam\w*|thai\w*|laos|cambodia\w*|"
    r"myanmar|burm\w*|philippin\w*|filipino|indonesia\w*|malaysia\w*|singapore\w*|india\b|pakistan\w*|bangladesh\w*|"
    r"nepal\w*|sri ?lanka\w*|africa\w*|nigeria\w*|kenya\w*|ethiopia\w*|congo\w*|ghana\w*|"
    r"тайван\w*|кита\w*|гонконг\w*|япон\w*|коре[яюие]\b|корейс?к\w*|корейц\w*|монгол\w*|вьетнам\w*|таиланд\w*|тайск\w*|филиппин\w*|индонез\w*|"
    r"малайз\w*|сингапур\w*|инди[яюие]\b|индийск\w*|индус\w*|пакистан\w*|африк\w*|нигери\w*|кени[яюие]\b|кенийск\w*|эфиоп\w*)", re.I)
# A character the story gives another origin keeps every colour: an American officer in Taiwan.
_OTHER_ORIGIN = re.compile(
    r"\b(?:americans?|european|russian|british|english|irish|scottish|german|french|dutch|swed\w*|norw\w*|danish|"
    r"polish|ukrainian|italian|spanish|western\w*|caucasian|foreigner|blond\w*|red-haired|redhead|blue-eyed|"
    r"американ\w*|европ\w*|русск\w*|британ\w*|англич\w*|немец\w*|немк\w*|француз\w*|иностран\w*|блондин\w*|рыж\w*)", re.I)
_LIGHT_LOOKS = ('pale grey-blue deep-set eyes', 'green hooded eyes', 'light blue round eyes', 'amber narrow eyes',
                'grey close-set eyes', 'sparse pale brows', 'ash-blond hair', 'copper-red hair', 'chestnut-brown wavy hair',
                'dark blond curly hair', 'mousy light-brown thin hair')


def region_text(setting: str) -> str:
    """Where the book is set, from setting.md: its Setting section and real-world anchor, else all of it."""
    parts = [m[1] for m in re.finditer(r'^## (?:Setting|Real-world anchor)[^\n]*\n(.*?)(?=^## |\Z)', setting or '', re.M | re.S)]
    return '\n'.join(parts) or setting or ''


def _said(entity: dict) -> str:
    """All the bible says of a character."""
    return ' '.join([str(entity.get('visual_desc') or ''), entity.get('role') or '', *(entity.get('aliases') or []),
                     *(str(r.get('fact') or '') for r in entity.get('refs') or [])])


def _misfits(entity: dict, region: str = '') -> set[str]:
    """Dealt looks the bible's own facts contradict: grey hair on a 26-year-old, a gaunt face and a 190 cm lanky
    frame on an office-plump 34-year-old (CRAB: the ref kept both, and the renders drew a skinny youth); light hair and
    eyes on a character of a dark-haired region (the book's `region`, else the entity's own setting) whose own text
    names no other origin."""
    text = _said(entity)
    out = set()
    if (age := stated_age(text)) is not None and age < 40:
        out.update(_OLD_HAIR)
    if _HEAVY.search(text):
        out.update(_THIN_LOOKS)
    elif _THIN.search(text):
        out.update(_HEAVY_LOOKS)
    if _DARK_REGION.search(f"{entity.get('setting') or ''} {region}") and not _OTHER_ORIGIN.search(text):
        out.update(_LIGHT_LOOKS)
    return out


def face_seed() -> int:
    return int(os.getenv('AI_FACE_SEED', '0'))


def _axes(face: str) -> dict[str, str]:
    """'face shape: round full face; nose: …' → {axis: value}."""
    return dict(part.partition(': ')[::2] for part in face.split('; ') if ': ' in part)


# dealt apart, Sniper's brothers had unlike faces and the twist none to land on
HERITABLE = ('face shape', 'nose', 'eyes', 'brows', 'hair')
_KIN = r"(?:twin|brother|sister|sibling|father|mother|parent|son|daughter)s?(?!-in-law)"


def kin(bible: dict) -> dict[str, set[str]]:
    """Character key → the characters its role, look or facts name as blood kin ("X's brother", "brother of X")."""
    chars = [e for e in bible['entities'].values() if e['type'] == 'Character']
    said = {o['key']: re.compile(rf"\b(?:{n})['’]s\s+(?:[\w-]+\s+)?{_KIN}\b|\b{_KIN}\s+(?:of|to)\s+(?:{n})\b"
                                 rf"|\b{_KIN}\s+(?:{n})\b", re.I)
            for o in chars if (n := '|'.join(map(re.escape, _names(o))))}
    out: dict[str, set[str]] = {}
    for e in chars:
        text = ' '.join([e.get('role') or '', e.get('visual_desc') or '', *(str(r.get('fact') or '') for r in e['refs'])])
        for key in (k for k, pattern in said.items() if k != e['key'] and pattern.search(text)):
            out.setdefault(e['key'], set()).add(key)
            out.setdefault(key, set()).add(e['key'])
    return out


def face_traits(bible: dict, seed: int | None = None, kept: dict[str, str] | None = None,
                region: str = '', fit: bool = True, legacy: bool = False) -> dict[str, str]:
    """Character key → its dealt look, one value per FACE_AXES axis. Characters are dealt in order of first appearance,
    each avoiding the values of those already dealt who share a chapter while any are left, so a later chapter's
    newcomer never changes an earlier face. A face in `kept` (the one a ref was cast with) is kept as it is, whatever
    the dealing rules became since: a re-dealt face rewrote every cast character (CRAB: `_misfits` re-dealt four).
    Kin are the exception: the later relative in story text takes the earlier one's HERITABLE traits, kept look or
    not. `region`: where the book is set (region_text), for _misfits; fit=False deals without
    _misfits, as refs cast before it were; legacy=True deals from _LEGACY_AXES, grey hair at an unstated age included.
    AI_FACE_SEED re-deals everyone."""
    axes = _LEGACY_AXES if legacy else FACE_AXES

    def unfit(e: dict) -> set[str]:
        unaged = set() if legacy or stated_age(_said(e)) is not None else set(_OLD_HAIR)
        return (_misfits(e, region) if fit else set()) | unaged

    seed = face_seed() if seed is None else seed
    order = {c['id']: i for i, c in enumerate(bible['chapters'])}

    def first(e: dict, told: bool = False) -> tuple:
        refs = [r for r in e['refs'] if not told or r['offset'] is not None] or e['refs']
        return min((order.get(r['chapter'], len(order)), r['offset'] or 0) for r in refs) if refs else (len(order), 0)

    chars = sorted((e for e in bible['entities'].values() if e['type'] == 'Character' and not is_animal(e)), key=lambda e: (first(e), e['key']))
    dealt = {e['key']: face for e in chars if set(face := _axes((kept or {}).get(e['key'], ''))) >= set(_LEGACY_AXES)}
    for e in chars:
        if e['key'] in dealt:
            continue
        rng, peers = random.Random(f"{seed}:{e['key']}"), [dealt[p['key']] for p in chars
                                                         if p['key'] in dealt and set(p['chapters']) & set(e['chapters'])]
        dealt[e['key']] = {}
        misfit = unfit(e)
        for axis, options in axes.items():
            taken = {v if legacy else _REWORDED.get(v, v) for d in peers if (v := d.get(axis))}
            shuffled = rng.sample(options, len(options))
            fits = [o for o in shuffled if o not in misfit] or shuffled
            dealt[e['key']][axis] = next((o for o in fits if o not in taken), rng.choice(options) if not misfit else fits[0])
    # in story-text order: a setup note (no offset) put Sniper's enemy first
    relatives, told = kin(bible), sorted(chars, key=lambda e: (first(e, told=True), e['key']))
    for i, e in enumerate(told):
        if elder := next((p['key'] for p in told[:i] if p['key'] in relatives.get(e['key'], ())), None):
            misfit = unfit(e)
            dealt[e['key']] |= {a: v for a in HERITABLE if (v := dealt[elder][a]) not in misfit}
    return {k: '; '.join(f"{a}: {v}" for a, v in d.items()) for k, d in dealt.items()}


def _face_block(face: str) -> str:
    return (f"\n## LOOK (dealt by code so this character is told apart from the others at a glance)\n{face}\n"
            "Draw each trait the bible and the excerpts leave open, in the base look and every variation; where they state "
            "it (age, hair, build, a mark), theirs wins; a height or hair colour that does not fit the age is scaled to it (a child is shorter, an old man greyer), and a hair or eye colour that does not fit the character's origin or ethnicity in the story (a Taiwanese or Chinese name, a setting in East Asia, Africa…) is replaced by one that does, keeping the trait's shape and texture. The mark is permanent, visible in every look. The clothing colour "
            "is the main garment's, unless the story dresses this character in a uniform or a named colour. "
            "Ignore what does not fit a non-human being.\n") if face else ''


def _cast_look_block(entity: dict, prompts: dict) -> str:
    if entity['type'] != 'Character':
        return ''
    look = cast_look(prompts.get('style', ''))
    return f"\n## CAST LOOK (the style's)\n{look or 'As the source describes each person.'}\n{OWN_FACE}\n{GROUP_CARD}\n{INTIMACY}\n{DRESSED}\n"


# The camera each view was cast with before refs stored theirs (bible_camera); a ref without it was cast with this
# text, the catalog's for every other view. The car interiors were 'from the door' and 'toward it from the back seat'.
_LEGACY_CAMERA = {
    'Interior-From-Entrance': 'Interior cabin view looking IN from the driver/main door. Dashboard, steering wheel, '
                              'front seats, controls, cabin materials. No people.',
    'Interior-To-Entrance': 'Interior cabin view looking TOWARD the entrance door from the back seat. Rear cabin, '
                            'headrests, door panels, details not visible from entrance side. No people.',
}


def cast_camera(info: dict, s: Slot) -> str:
    """The view camera a ref was cast with: a changed one makes it stale (the car interiors turned to the
    mirror-back and behind-the-rear-seat cameras the car shots use)."""
    return info.get('bible_camera') or (_LEGACY_CAMERA.get(s.view, s.camera) if s.view else '')


def entity_hash(entity: dict, face: str = '') -> str:
    content = {k: entity.get(k) for k in ('ref_name', 'type', 'role', 'aliases', 'visual_desc', 'features', 'variants',
                                          'setting')} | ({'face': face} if face else {})
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _title(label: str) -> str:
    return '-'.join(w.capitalize() for w in label.split('-'))


def walk_in(entity: dict) -> bool:
    """A bus, train carriage, tram or airliner: people walk an aisle between rows of seats, so its inside is a room
    with anchors, not a car cabin of eight seats (Doppelganger: a commuter train seated as a sedan)."""
    return vehicle_kind(f"{entity['ref_name'].replace('-', ' ')} {entity.get('visual_desc') or ''}") == 'walk-in'


_SALOON = re.compile(r'\b(?:carriage|car|coach|wagon|saloon|salon|cabin)s?\b', re.I)


def _entity_text(e: dict) -> str:
    return ' '.join([e['ref_name'].replace('-', ' '), *(e.get('aliases') or []), e.get('visual_desc') or ''])


def _names(e: dict) -> list[str]:
    return [n.lower() for n in (e['ref_name'].replace('-', ' '), *(e.get('aliases') or [])) if len(n) > 3]


def vehicle_of(bible: dict, room: dict) -> dict | None:
    """The Vehicle a Room is inside: the one it is named under ('Pirrus-Odin-Control-Room'), else, for a passenger
    saloon, the one vehicle its own text names ('Suburban-Train-Carriage', alias 'Вагон пригородной электрички', of
    'Elektrichka') or, among several, the one walk-in vehicle of its template's kind. A bible before VERSION 7, or a
    model that ignored the naming rule, made such a carriage a second place beside its vehicle's own inside."""
    if room['type'] != 'Room':
        return None
    vehicles = [e for e in bible['entities'].values() if e['type'] == 'Vehicle']
    name = room['ref_name'].lower()
    if under := next((e for e in vehicles if name.startswith(e['ref_name'].lower() + '-')), None):
        return under
    if not _SALOON.search(name.replace('-', ' ')):
        return None
    text = _entity_text(room).lower()
    named = [e for e in vehicles if any(re.search(rf'(?<!\w){re.escape(n)}(?!\w)', text) for n in _names(e))]
    if len(named) == 1:
        return named[0]
    kind = vehicle_templates.match(text)
    same = [e for e in named or vehicles if kind and walk_in(e) and vehicle_templates.match(_entity_text(e)) == kind]
    return same[0] if len(same) == 1 else None


def _has_rooms(bible: dict, vehicle: dict) -> bool:
    """A ship or a train whose insides are rooms of their own ('Pirrus-Odin-Control-Room'): its interior is those
    rooms, not a car cabin with driver and passenger seats (Lincor EP2 seated the crew as in a car)."""
    return any(vehicle_of(bible, e) is vehicle for e in bible['entities'].values())


def vehicle_interior(bible: dict, entity: dict) -> bool:
    """A place inside a vehicle: a walk-in vehicle's own room views, or a Room inside a Vehicle entity."""
    if entity['type'] == 'Vehicle':
        return walk_in(entity)
    return vehicle_of(bible, entity) is not None


def template_for(bible: dict, entity: dict) -> str:
    """The template of a passenger space: a walk-in vehicle's own inside, or a Room whose own name is a passenger saloon
    ('Elektrichka-Carriage', 'Suburban-Train-Carriage'; not '-Vestibule' or a cockpit), read with its vehicle's text;
    a building's stairwell by its names ('Podezd', 'Back-Stairs'); '' for anything else."""
    if entity['type'] == 'Vehicle':
        return vehicle_templates.match(_entity_text(entity)) if walk_in(entity) else ''
    if entity['type'] != 'Room':
        return ''
    vehicle = vehicle_of(bible, entity)
    if not vehicle and (kind := vehicle_templates.match(' '.join(_names(entity)), 'building')):
        return kind  # by its own names: a hall whose looks mention a staircase is no stairwell
    name = entity['ref_name'].lower()
    own = name[len(vehicle['ref_name']):] if vehicle and name.startswith(vehicle['ref_name'].lower() + '-') else name
    if not _SALOON.search(own.replace('-', ' ')):
        return ''
    return vehicle_templates.match(f"{_entity_text(vehicle) if vehicle else ''} {_entity_text(entity)}")


def plan(bible: dict, entity: dict, window: frozenset[int] | None) -> list[Slot]:
    """The refs one entity needs: views for places (a walk-in vehicle: its Exterior and its inside as a room's views
    under its own name, one place), base + in-window variants for characters and objects (CRAB: Krab-04471 lost a leg,
    and with no card for it the count drifted 7 → 6 → 5 across S02)."""
    base, etype, key, world = entity['ref_name'], entity['type'], entity['key'], entity.get('setting', '')
    rank = {p['id']: i for i, p in enumerate(bible.get('periods') or [])}
    weather = climate(bible, min(entity.get('periods') or [''], key=lambda pid: rank.get(pid, len(rank))))
    if etype == 'Vehicle' and not _has_rooms(bible, entity) and walk_in(entity):
        t = template_for(bible, entity)
        return [Slot(key, '', view, f'{base}-{view}', camera, setting=world, type=kind, template=t if kind == 'Room' else '',
                     climate=weather)
                for kind, views in (('Vehicle', VIEWS['Vehicle'][:1]), ('Room', VIEWS['Room'])) for view, camera in views]
    if etype in VIEWS:
        t = template_for(bible, entity)
        views = outdoor_views(base) if etype == 'Outdoor' else VIEWS[etype]  # a rooftop: aerial and edges
        return [Slot(key, '', view, f'{base}-{view}', camera, setting=world, template=t, climate=weather)
                for view, camera in views
                if etype != 'Vehicle' or view == 'Exterior' or not _has_rooms(bible, entity)]
    slots = [Slot(key, '', '', base, setting=world, climate=weather)]
    if etype in ('Character', 'Object'):
        label = {p['id']: p['label'] for p in bible['periods']}
        for v in entity.get('variants') or []:
            lo, hi = v['time_context']['from'], v['time_context']['to']
            if in_window(window, rank[lo], rank[hi]) and not undressed(entity, f"{v['label']} {v.get('description')}"):
                slots.append(Slot(key, v['label'], '', f"{base}-{_title(v['label']).removeprefix(f'{base}-')}",
                                  context=f"{v['context']} ({label[lo]} – {label[hi]})", setting=v.get('setting', ''),
                                  climate=climate(bible, lo)))
    return slots


def climate(bible: dict, period_id: str) -> str:
    """The period's season, month, time of day and weather that are known, ', '-joined."""
    period = next((p for p in bible.get('periods') or [] if p['id'] == period_id), {})
    return ', '.join(v for k in ('season', 'month', 'time_of_day', 'weather') if (v := (period.get(k) or '').strip()))


def index_refs(bible: dict, character_info: dict) -> tuple[dict, list[str]]:
    """(key, variant, view) → existing ref name, and orphans (linked to a key the bible no longer has).
    A pre-bible ref is adopted by name/alias: a base character, or a place view by its suffix."""
    slots, orphans = {}, []
    for name, info in character_info.items():
        if key := info.get('bible_key'):
            if key in bible['entities']:
                slots[(key, info.get('bible_variant', ''), info.get('bible_view', ''))] = name
            else:
                orphans.append(name)
    for name, info in character_info.items():
        if info.get('bible_key') or info.get('character_ref') or not (e := find_entity(bible, name)):
            continue
        view = name[len(area_of(name)):].lstrip('-')
        slots.setdefault((e['key'], '', view), name)
    return slots, orphans


def _excerpt_lines(entity: dict, texts: dict[str, str]) -> list[str]:
    """Source excerpts around the entity's references, in story order, within half the enrich budget."""
    picked, cost = [], 0
    for r in entity['refs']:
        if r['offset'] is None or r['chapter'] not in texts:
            continue
        cost += 2 * EXCERPT_RADIUS + len(r['quote'])
        if cost > ENRICH_BUDGET // 2:
            break
        picked.append(r)
    return _excerpts(picked, texts)


def _slot_line(entity: dict, s: Slot) -> str:
    return (_slot_text(entity, s) + (f" SETTING: {s.setting}." if s.setting else '')
            + (f" CLIMATE: {s.climate}." if s.climate else ''))


def _slot_text(entity: dict, s: Slot) -> str:
    if s.view:
        t = s.type or entity['type']
        rule = f" {view_rule(s.view)}" if t in ('Room', 'Outdoor') else ''
        rule += f" {OUTDOOR_SIZE} {STATION_LEVEL} {LANDMARKS} {CROSSROAD}" if t == 'Outdoor' and s.view == 'View-Primary' else ''  # the truth view fixes the place
        inside = ' (the inside of this vehicle: its passenger cabin as a room)' if t != entity['type'] else ''
        layout = (f" LAYOUT (fixed: keep its sizes, seats, rows and openings as written and where written; write only "
                  f"the looks — materials, colours, wear, era, light): {vehicle_templates.templates()[s.template]['description']}"
                  if s.template else '')
        return f"- {s.name} — {t} view {s.view}{inside}. Camera: {s.camera}{rule}{layout}"
    if s.variant:
        v = next(v for v in entity['variants'] if v['label'] == s.variant)
        return (f"- {s.name} — variation of {entity['ref_name']}: {v['variance']}. Context: {s.context}. "
                f"Look: {v['description']}")
    return f"- {s.name} — {entity['type']}, base look at first appearance"


def _cast_names(bible: dict, entity: dict) -> str:
    """The spelling every ref uses for the characters around this entity: code romanizes names, a model respells
    them ("Нарсизо" is Narsizo, not Narziso), and a respelled name reads as another person."""
    chapters = set(entity['chapters'])
    return ', '.join(sorted(e['ref_name'].replace('-', ' ') for e in bible['entities'].values()
                            if e['type'] == 'Character' and chapters & set(e['chapters'])))


def entry_prompt(bible: dict, entity: dict, todo: list[Slot], prompts: dict, excerpts: list[str], face: str = '') -> str:
    excerpt_block = "\n".join(excerpts) or "(none)"
    names = _cast_names(bible, entity)
    return f"""{prompts.get('casting', '')}

{prompts.get('setting', '')}

You are writing reference entries for ONE entity of the story bible. The bible was built from the whole book: it is the truth for what this entity is and what is in it. The setting's real-world anchor, when given, is the truth for how it looks in its era: a thing the bible gives it that the anchor lists as not in this world, and that no source excerpt names, is a bible error — leave it out and draw the era's own counterpart.

## ENTITY (story bible)
Role: {entity['role']}
{entity_block(bible, entity)}
{_design_block(bible, entity)}{_guide_block(entity, prompts)}{_face_block(face)}{_cast_look_block(entity, prompts)}
## SOURCE EXCERPTS (what the novel says around this entity)
{excerpt_block}

## RETURN EXACTLY THESE ENTRIES — names verbatim, no others:
{chr(10).join(_slot_line(entity, s) for s in todo)}

RULES
1. visual_desc: detailed, for image generation. Every bible feature visible in the entry is drawn, including those first named later in the book — they are already there.
2. A view entry describes ONE camera angle (its Camera line) in strict 1-point rectilinear perspective perpendicular to the facing wall, with image-left/right for that camera. CLOSED INVENTORY across views: every view of one place shares the EXACT same set of doors, windows, furniture and wall decor — never invent casual props (coat racks, side consoles, clipboards, extra doors) in one view that are absent from the primary view, and omit visual details of objects behind the camera. No multi-panel layouts.
3. A variation copies the base look's face, hair, skin and eyes verbatim (aged to its own age, with that age's build, when it is another age) and describes only what changes. Its clothing is its own: what its context gives it, in its own colours and fabrics — nothing of the base outfit, its colour included, unless the bible says the same garment is worn.
4. video_visual_desc: concise; for characters keep build, clothing, face and what is worn or carried on the body with its placement. A prop taken out and used in one scene has its own ref: not part of a look.
5. behavioral_signature and physical_vocabulary: characters only, from the excerpts (observable behaviour, together within 60 words); empty for everything else. voice: characters only, from what the excerpts say of their speech and age; a variation keeps its base's voice.
6. logline_subject_info: one sentence, who/what this is in the story.
7. DOORS: {DOOR_HANDEDNESS}
8. Nothing that contradicts the bible.
9. Names: write characters exactly as {names or 'the bible names them'} — never respelled or translated.
10. No aspect ratio or frame format in any description: the renderer sets the frame.
11. An entry with a SETTING is drawn in that world — its era, technology, materials, dress and rules of reality — which overrides the setting above for that entry only; every other entry is in the setting above.
12. An entry with a CLIMATE: a view shows its ground, sky and light that way; a character is dressed for its season and weather (a coat and hat in a winter rain). A character or an object is drawn dry and in plain light, with no snow, rain, visible breath, moonlight or ground of its scene: the card serves every scene and the panel adds the weather. Only a look the bible itself gives as soaked, muddy or snowed over keeps that.{_INTERIOR_RULE if vehicle_interior(bible, entity) else ''}{_TERRAIN_RULE if entity['type'] == 'Outdoor' else ''}"""


def guide_looks(guide: str) -> str:
    """The `spirit` guide's Essential looks section: a look the text never gives (Egan's narrator) is the guide's."""
    m = re.search(r'(?ms)^##\s*Essential looks\b.*?(?=^##\s|\Z)', guide or '')
    return m[0].strip() if m else ''


def _guide_block(entity: dict, prompts: dict) -> str:
    if entity['type'] != 'Character' or not (looks := guide_looks(prompts.get('archivist_guide', ''))):
        return ''
    return (f"\n## STORY GUIDE (the showrunner's, from the whole book)\n{looks}\nWhere the bible and the excerpts "
            f"leave this character's look open (face, hair, eyes, build, age, clothes), take it from the guide; the "
            f"bible wins where they differ.\n")


def _design_block(bible: dict, entity: dict) -> str:
    design = place_design(bible, entity)
    return f"\n## {design}\n" if design else ''


# a 30 m airliner hull as one room: the action's seats became dots in a tube
_INTERIOR_RULE = ("\n12. A room inside a vehicle is the section where the action happens, about 4-8 m of its length "
                  "with its real width and height, not the whole hull; state those sizes in metres. An entry with a "
                  "LAYOUT is that layout, at its sizes.")


_TERRAIN_RULE = ("\n12. TERRAIN: ground false when nobody can stand there (open sky, open space, open water with no "
                 "bottom in reach), else true; medium air, water (under water) or vacuum (space, an airless moon). "
                 "The same in every entry: they are one place.")
TERRAIN = ('ground', 'medium')


def terrain_of(*cards: dict) -> dict:
    """One place, one terrain: the first card that states `ground`, else ground under air."""
    for c in cards:
        if isinstance(c.get('ground'), bool):
            return {'ground': c['ground'], 'medium': c['medium'] if c.get('medium') in MEDIA else 'air'}
    return {'ground': True, 'medium': 'air'}


def _entries(reply) -> list[dict]:
    """The entry list from a reply: the array itself, a bare entry, or an object wrapping the array."""
    if isinstance(reply, dict) and 'name' not in reply:
        reply = next((v for v in reply.values() if isinstance(v, list)), [])
    if isinstance(reply, dict):
        reply = [reply]
    return [e for e in reply if isinstance(e, dict)] if isinstance(reply, list) else []


def _match(reply, todo: list[Slot]) -> dict[str, dict]:
    """Slot name → returned entry, by the same key; a lone slot takes a lone entry whatever its name."""
    entries = _entries(reply)
    by_key = {ref_key(e.get('name') or ''): e for e in entries}
    got = {s.name: by_key[ref_key(s.name)] for s in todo if ref_key(s.name) in by_key}
    if not got and len(todo) == 1 and len(entries) == 1:
        got = {todo[0].name: entries[0]}
    if missing := [s.name for s in todo if s.name not in got]:
        logger.warning(f"  ⚠️  reply lacks {', '.join(missing)}; got {type(reply).__name__} with names "
                       f"{[e.get('name') for e in entries]}")
    return got


def _headcount(entry: dict) -> int:
    n = entry.get('headcount')
    return n if isinstance(n, int) and n > 0 else 1


def _forced(entity: dict, s: Slot, slots: list[Slot], entry: dict, old: dict, h: str, refs: dict, face: str = '') -> dict:
    """Fields code owns: name, type, links between refs, provenance. A base keeps the hand-made
    variations it lists that still exist; bible variations come from the slots only."""
    style_view = STYLE_VIEW.get(s.type or entity['type'])
    base = next((x.name for x in slots if not x.variant and not x.view), '')
    if s.view:  # every view takes the truth view as its style reference
        style = '' if s.view == style_view else next((x.name for x in slots if x.view == style_view), '')
    else:       # a variation takes the base look
        style = base if s.variant else ''
    manual = [v for v in old.get('variations') or [] if v in refs and not refs[v].get('bible_key')]
    variations = manual + [x.name for x in slots if x.variant]
    return {
        **{k: entry.get(k, '') for k in _CONTENT},
        'logline_subject_info': entry.get('logline_subject_info') or entity['role'],
        'name': s.name,
        'type': s.type or entity['type'],
        'style_reference': style,
        'character_ref': base if s.variant else '',
        'context': s.context,
        'setting': s.setting,
        'variations': [] if s.variant or s.view else list(dict.fromkeys(variations)),
        'bible_key': s.key, 'bible_variant': s.variant, 'bible_view': s.view, 'bible_hash': h,
        **({'bible_camera': s.camera} if s.view else {}),
        **({'template': s.template} if s.template else {}),
        **({'headcount': _headcount(entry)} if entity['type'] == 'Character' else {}),
        **_face_fields(face),
    }


def _face_fields(face: str) -> dict:
    """The dealt look a character ref was cast with and its seed: kept on later runs (face_traits(kept=…))."""
    return {'bible_face': face, 'bible_face_seed': face_seed()} if face else {}


def _kept(bible: dict, project: Project) -> dict[str, str]:
    """kept_faces, plus the faces of refs cast before refs stored theirs, by the older dealing rule that still gives
    their hash (no region; before that, no _misfits): a new dealing rule does not rewrite them."""
    kept = kept_faces(project)
    legacy = [face_traits(bible, kept=kept, legacy=True), face_traits(bible, kept=kept, fit=False, legacy=True)]
    out = dict(kept)
    for i in project.character_info.values():
        k = i.get('bible_key')
        if k in bible['entities'] and k not in out and not i.get('bible_face'):
            out |= {k: f for old in legacy if (f := old.get(k))
                    and i.get('bible_hash') == entity_hash(bible['entities'][k], f)}
    return out


def kept_faces(project: Project) -> dict[str, str]:
    """Bible key → the look its refs were cast with under the current AI_FACE_SEED."""
    return {i['bible_key']: i['bible_face'] for i in project.character_info.values()
            if i.get('bible_key') and i.get('bible_face') and i.get('bible_face_seed') == face_seed()}


LINK = ('complex', 'complex_design', 'style_anchor')  # a place card's complex link: written by casting, never stale


def complex_link(bible: dict, entity: dict, s: Slot, truth_name) -> dict:
    """A view card's link to its complex: key, the SHARED DESIGN text renders and QA prepend, and the anchor place's
    truth view (truth_name(entity) → its ref name) whose passed image styles this card's truth view. Only a place of
    the anchor's own type takes the image: an interior is no style reference for a yard or a hull."""
    c = complex_of(bible, entity)
    if not c or not s.view:
        return dict.fromkeys(LINK, '')
    anchor = bible['entities'].get(c['anchor'])
    styled = anchor and anchor['key'] != entity['key'] and anchor['type'] == (s.type or entity['type'])
    return {'complex': entity['complex'], 'complex_design': shared_design(c),
            'style_anchor': truth_name(anchor) if styled else ''}


def _save(project: Project, data: dict, rewritten: bool = True) -> None:
    """A rewritten ref drops what was derived from its old text and re-renders an existing PNG."""
    name = data['name']
    old = project.character_info.get(name) or {}
    # the same place recast for a new camera (a rooftop's aerial) keeps its anchors: the screenplay is placed on them
    kept = {'anchor_points'} if old.get('bible_hash') and old.get('bible_hash') == data.get('bible_hash') else set()
    merged = ({k: v for k, v in old.items() if k not in DERIVED or k in kept} if rewritten else old) | data
    if rewritten and old and (project.ref_dir / f"{safe_name(name)}.png").exists():
        merged['needs_regenerate'] = True
    atomic_write(project.ref_dir / f"{safe_name(name)}.json", json.dumps(merged, indent=2, ensure_ascii=False))
    project.character_info[name] = merged


def _cast_entity(bible: dict, entity: dict, slots: list[Slot], todo: list[Slot], h: str, face: str, prompts: dict,
                 texts: dict, llm: BaseLLM, project: Project) -> dict:
    """One call for the entity's stale/new slots, one retry for any it left out or drew undressed. → {written, failed}."""
    excerpts = _excerpt_lines(entity, texts)

    def ask(slots: list[Slot]) -> dict[str, dict]:
        got = _match(llm.make_json(entry_prompt(bible, entity, slots, prompts, excerpts, face), CHARACTER_SCHEMA), slots)
        for name in [n for n, e in got.items() if undressed(entity, f"{e.get('visual_desc')} {e.get('video_visual_desc')}")]:
            logger.warning(f"⚠️  {name}: drawn undressed — not written")
            del got[name]
        return got

    got = ask(todo)
    if missing := [s for s in todo if s.name not in got]:
        got |= ask(missing)
    evidence = '\n'.join([entity_block(bible, entity), *(r['quote'] for r in entity['refs']), *excerpts])
    truth = next((s.name for s in slots if s.view == STYLE_VIEW.get(entity['type'])), '')
    terrain = terrain_of(got.get(truth) or {}, project.character_info.get(truth) or {}, *got.values()) \
        if entity['type'] == 'Outdoor' else {}
    for s in todo:
        if not (entry := got.get(s.name)):
            continue
        if entity['type'] == 'Character':
            if items := unsourced_items(f"{entry.get('visual_desc', '')} {entry.get('video_visual_desc', '')}", evidence):
                logger.warning(f"⚠️  {s.name}: {', '.join(items)} not in the bible or source — invented by casting?")
            for field in ('visual_desc', 'video_visual_desc'):
                entry[field], held = empty_hands(entry.get(field) or '')
                for sentence in held:
                    logger.warning(f"⚠️  {s.name}: {field} drops a held item — the panel puts it in the hand: {sentence}")
        _save(project, _forced(entity, s, slots, entry, project.character_info.get(s.name) or {}, h,
                               project.character_info, face) | terrain)
    return {'entity': entity['ref_name'], 'written': [s.name for s in todo if s.name in got],
            'failed': [s.name for s in todo if s.name not in got]}


ENTITY_TYPES = ('Character', 'Object', *VIEWS)


def requested_cards(project: Project) -> dict[Path, dict]:
    """The screenplay's blank cards (`screenplay._cast_gate`), by path."""
    return {p: json.loads(p.read_text(encoding='utf-8'))
            for p in sorted((project.ref_dir / REQUESTED_DIR).glob('*.json'))}


def requested_keys(bible: dict, cards: dict[Path, dict], texts: dict[str, str], project: Project) -> dict[str, Path]:
    """The bible key each card asks for. A name the bible lacks enters it as an entity of origin 'screenplay' with the
    plan's quote as its one ref; one it has gains the asking chapter, so the chapter's next plan sees its ref (Learning
    E02 re-requested every room under a new name). A garment's or furniture's card is dropped.
    The bible is saved: it stays the one source casting and later stages read."""
    keys, added = {}, False
    chapters = {c['id'] for c in bible.get('chapters', [])}
    for path, card in cards.items():
        chapter = card['chapter'] if card.get('chapter') in chapters else ''
        e = bible['entities'].get(card.get('bible_key') or '') or find_entity(bible, card.get('name', ''))
        if part_of_another(e or {'key': ref_key(card.get('name', '')), 'type': card.get('type')}):
            logger.info(f"  ⏭️  {card['name']}: worn, a place's furniture or a gang cast by its members, no ref of its own — request dropped")
            path.unlink(missing_ok=True)
            continue
        if e:
            keys[e['key']] = path
            if chapter and chapter not in e['chapters']:
                e['chapters'], added = [*e['chapters'], chapter], True
            continue
        if card.get('type') not in ENTITY_TYPES or not card.get('name'):
            logger.error(f"  ❌ {path.name}: requested card needs a name and a type of {ENTITY_TYPES} — not cast")
            continue
        key, quote = ref_key(card['name']), card.get('source_quote', '')
        period = [card['period']] if card.get('period') else next(
            iter(c['periods'] for c in bible.get('chapters', []) if c['id'] == chapter), [''])[:1] or ['']
        at = (texts.get(chapter) or '').find(quote) if quote else -1
        bible['entities'][key] = {
            'key': key, 'ref_name': card['name'], 'type': card['type'], 'aliases': [], 'origin': 'screenplay',
            'role': '; '.join(filter(None, [card.get('description'), card.get('reason'),
                                            f"requested by the screenplay ({', '.join(card.get('requested_by', []))})"])),
            'chapters': [chapter] if chapter else [], 'periods': period,
            'refs': [{'id': f"screenplay/{key}", 'key': key, 'chunk': '', 'chapter': chapter, 'period': period[0],
                      'kind': 'appearance', 'fact': quote, 'quote': quote, 'explicit': True, 'origin': 'screenplay',
                      'offset': at if at >= 0 else None}] if quote else [],
            'visual_desc': '', 'features': [], 'variants': [], 'conflicts': [], 'parts': 1, 'setting': ''}
        keys[key], added = path, True
        logger.info(f"  📝 {card['name']}: not in the bible — added from the screenplay's request")
    if added:  # a new entity, or a known one in one more chapter
        atomic_write(project.bible_dir / 'story_bible.json', json.dumps(bible, ensure_ascii=False, indent=1))
        atomic_write(project.bible_dir / 'story_bible.md', render_markdown(bible))
    return keys


def cast_from_bible(bible: dict, chapter: str | None, prompts: dict, llm: BaseLLM, project: Project,
                    update: bool = True) -> dict:
    """Refs for the chapter's bible entities (all entities when chapter is None).
    → {written, failed, linked, current, orphans}."""
    load_character_refs(project)
    window = None if chapter is None else chapter_window(bible, chapter)
    texts = chapter_texts(bible)
    if chapter and chapter not in texts:
        logger.warning(f"  ⚠️  no text of {chapter} as the bible read it: refs get no excerpts and characters "
                       f"named but barely described no ref (needs_ref's mention count)")
    requested = requested_keys(bible, requested_cards(project), texts, project)
    scoped = [e for e in bible['entities'].values()
              if chapter is None or chapter in e['chapters'] or e['key'] in requested]
    entities = [e for e in scoped if needs_ref(e, texts) or e['key'] in requested]
    if skipped := [f"{e['ref_name']} ({len(e['refs'])} refs, {mentions(e, texts)} mentions)"
                   for e in scoped if e['type'] == 'Character' and e not in entities]:
        logger.info(f"  ⏭️  no ref, background only: {', '.join(skipped)}")
    existing, orphans = index_refs(bible, project.character_info)
    faces = face_traits(bible, kept=_kept(bible, project), region=region_text(prompts.get('setting', '')))

    jobs, linked, conflicts, current, planned_slots = [], [], [], 0, []
    for e in entities:
        face = faces.get(e['key'], '')
        h = entity_hash(e, face)
        slots = [replace(s, name=existing.get((s.key, s.variant, s.view), s.name)) for s in plan(bible, e, window)]
        planned_slots += [(e, s) for s in slots]
        planned = {(s.key, s.variant, s.view) for s in slots}
        orphans += [name for slot, name in existing.items() if slot[0] == e['key'] and slot[2] and slot not in planned]
        todo = []
        for s in slots:
            info = project.character_info.get(s.name)
            if info and info.get('bible_key') not in (None, s.key):  # the name belongs to another entity
                logger.error(f"  ❌ {s.name}: already a ref of {info['bible_key']!r}, not {s.key!r} — not written")
                conflicts.append(s.name)
            elif (info and info.get('bible_hash') == h and info.get('template', '') == s.template
                  and cast_camera(info, s) == s.camera):
                current += 1
                if face and info.get('bible_face') != face:  # cast before refs stored their look: stamp it, no rewrite
                    _save(project, {'name': s.name, **_face_fields(face)}, rewritten=False)
            elif info and not update:
                if not info.get('bible_key'):  # link only: content kept as it is
                    _save(project, {'name': s.name, 'bible_key': s.key, 'bible_variant': s.variant,
                                    'bible_view': s.view}, rewritten=False)
                    linked.append(s.name)
            else:
                todo.append(s)
        if todo:
            jobs.append((e, slots, todo, h, face))

    scope = f"chapter {chapter}" if chapter else "the whole book"
    logger.info(f"🎭 Bible casting for {scope}: {len(entities)} entit(ies), {current} ref(s) current, "
                f"{sum(len(j[2]) for j in jobs)} to write in {len(jobs)} call(s)")
    progress = Progress('cast', len(jobs))

    def describe(r: dict) -> str:
        failed = f" · ❌ missing: {', '.join(r['failed'])}" if r['failed'] else ''
        return f"{r['entity']}: {len(r['written'])} ref(s){failed}"

    with ThreadPoolExecutor(max_workers=project.max_workers) as ex:
        results = list(ex.map(lambda j: progress.run(
            lambda: _cast_entity(bible, *j, prompts, texts, llm, project), describe), jobs))
    complex_links = _link_complexes(bible, planned_slots, existing, project)
    _backfill_terrain(bible, planned_slots, llm, project)
    for name in orphans:
        logger.warning(f"  ⚠️  {name}: no bible entity or view needs it any more — left as is; delete it to drop it")
    for key, path in requested.items():  # a card is done once its entity has every ref it plans
        if (names := [s.name for e, s in planned_slots if e['key'] == key]) and all(
                n in project.character_info for n in names):
            path.unlink(missing_ok=True)
    return {'written': [n for r in results for n in r['written']],
            'failed': [n for r in results for n in r['failed']] + conflicts,
            'linked': linked, 'current': current, 'orphans': orphans, 'complex_links': complex_links}


def _link_complexes(bible: dict, planned: list[tuple[dict, Slot]], existing: dict, project: Project) -> list[str]:
    """Every place card of the run gets its complex link (`complex_link`), current or not, without a rewrite: its
    description and derived data stay. A card that moved to another complex keeps its image until restyled by hand.
    → the cards whose link changed."""
    def truth_name(anchor: dict) -> str:
        view = STYLE_VIEW[anchor['type']]
        return existing.get((anchor['key'], '', view), f"{anchor['ref_name']}-{view}")

    changed, restyle = [], {}
    for e, s in planned:
        info = project.character_info.get(s.name)
        if not info or not s.view or info.get('bible_key') not in (None, s.key):
            continue
        link = complex_link(bible, e, s, truth_name)
        if all(info.get(k, '') == v for k, v in link.items()):
            continue
        if info.get('complex') != link['complex'] and (project.ref_dir / f"{safe_name(s.name)}.png").exists():
            restyle.setdefault(link['complex'] or '(none)', set()).add(e['ref_name'])
        _save(project, {'name': s.name, **link}, rewritten=False)
        changed.append(s.name)
    if changed:
        logger.info(f"  🏛️  {len(changed)} place card(s) linked to their complex")
    for c, places in restyle.items():
        logger.warning(f"  ⚠️  complex {c}: {', '.join(sorted(places))} rendered before the link — restyle with "
                       f"`make room-views ROOMS={','.join(sorted(places))} FORCE=1`")
    return changed


def _backfill_terrain(bible: dict, planned: list[tuple[dict, Slot]], llm: BaseLLM, project: Project) -> list[str]:
    """Outdoor cards cast before `ground`/`medium` existed take them from a sibling view that has them, else from one
    batched call; saved without a rewrite. A failed call leaves them to the next run (read as ground under air).
    → the places filled."""
    places: dict[str, tuple[dict, list[dict]]] = {}
    for e, s in planned:
        if e['type'] == 'Outdoor' and s.name in project.character_info:
            places.setdefault(e['ref_name'], (e, []))[1].append(project.character_info[s.name] | {'name': s.name})
    places = {n: (e, cards) for n, (e, cards) in places.items() if any('ground' not in c for c in cards)}
    if not places:
        return []
    ask = {n: e for n, (e, cards) in places.items() if all('ground' not in c for c in cards)}
    got = {}
    if ask:
        listing = '\n\n'.join(f"### {name}\n{entity_block(bible, e)}" for name, e in ask.items())
        try:
            reply = llm.make_json(
                "For each outdoor place below, by its name verbatim: ground false when nobody can stand there (open "
                "sky, open space, open water with no bottom in reach), else true; medium air, water (under water) or "
                f"vacuum (space, an airless moon or asteroid).\n\n{listing}", TERRAIN_SCHEMA)
        except Exception as exc:
            logger.warning(f"  ⚠️  terrain call failed ({exc}); {', '.join(ask)} read as ground under air until re-cast")
            reply = {}
        got = {ref_key(p.get('name') or ''): p for p in (reply or {}).get('places') or [] if isinstance(p, dict)}
        if missing := [n for n in ask if ref_key(n) not in got]:
            logger.warning(f"  ⚠️  no terrain for {', '.join(missing)}; read as ground under air until re-cast")
    filled = []
    for name, (_, cards) in places.items():
        sources = [*cards] if name not in ask else [got[ref_key(name)]] if ref_key(name) in got else []
        if not sources:
            continue
        terrain = terrain_of(*sources)
        for card in cards:
            if any(card.get(k) != v for k, v in terrain.items()):
                _save(project, {'name': card['name'], **terrain}, rewritten=False)
        filled.append(name)
    if filled:
        logger.info(f"  🌍 terrain for {len(filled)} outdoor place(s) cast before it: {', '.join(filled)}")
    return filled
