"""Facts, looks and ages of each entity per period."""
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from lib.core.prompts import DRESSED, EVERYDAY_CARRY
from lib.core.schemas import BIBLE_ENRICH_BATCH_SCHEMA, BIBLE_ENRICH_SCHEMA
from lib.core.utils import detour
from lib.llm.base import BaseLLM
from lib.studio.bible.bible_llm import (
    Progress, _MISS, _ask, _cache_get, _cache_put, _cached, _fresh_calls, _hash, _local,
)
from lib.studio.bible.extraction import _guide_block, _world_block
from lib.studio.bible.name_merge import _NULL_FACT
from lib.studio.bible.ref_names import latin_name, ref_key
from lib.studio.bible.source_text import EXCERPT_RADIUS, _excerpts, _names, _words

logger = logging.getLogger(__name__)

ENRICH_BUDGET = 40_000  # prompt chars of references + excerpts per enrich call; bigger → hierarchical
ENRICH_BATCH = 8        # entities described per call when each fits ENRICH_BUDGET together
_WORLD_DESCRIBE = ("Describe everything in this world's material culture. A reference to a thing it lists as not in "
                   "this world, with no verbatim quote in the excerpts, is a misreading: leave it out.")


def _ref_row(r: dict) -> str:
    source = r['origin'] if r.get('origin') in ('setup', 'canon') else 'stated' if r['explicit'] else 'deduced'
    return (f"  {r['id']} | {r['period']} | {r['kind']} | {source} | "
            f"{r['fact']} | «{r['quote']}»")


def _cost(r: dict) -> int:
    """Prompt chars a reference brings: its row and, when located, its source excerpt."""
    return len(_ref_row(r)) + (2 * EXCERPT_RADIUS + len(r['quote']) if r['offset'] is not None else 0)


def _batches(refs: list[dict]) -> list[list[dict]]:
    """Consecutive references (story order) packed so references + excerpts fit ENRICH_BUDGET."""
    out, cur, cost = [], [], 0
    for r in refs:
        c = _cost(r)
        if cur and cost + c > ENRICH_BUDGET:
            out.append(cur)
            cur, cost = [], 0
        cur.append(r)
        cost += c
    return out + [cur] if cur else out


_ENRICH_RULES = """RULES
1. features: one per permanent physical thing — architecture, fixtures, built-in and heavy furniture, a car's body and paint, a face, scars, build — merged across references, with material, colour and where it is (which wall, side, next to what). Not a feature: the place as a whole, its size, light or atmosphere (they go in visual_desc), or something the text says is absent. It is drawn from the entity's BASE period ({first}) unless a reference says it was added, built, bought or damaged later: applies_from = that base period, even when the text first names it much later; a thing only a detour shows applies from that detour's period. until = the period from which it is gone, empty when never. Ids kebab-case.
2. variants: a look is what an image model must draw differently and what stays that way across shots — an outfit, a hairstyle or makeup, a wound or bandage, dirt, blood or soaked clothes, age; a room redecorated or after a fire; a car after a crash. Looks change with circumstance as well as with time: what someone wears for a job, an activity or a place is a look, also within one period — full tactical armour on a raid, the uniform at the desk typing a report, a tracksuit at home next morning; a spacesuit outside the ship, the same suit with the helmet off once inside. Putting on or taking off a worn item (a helmet, a coat, a mask, a hat), or being bound (chains, ropes, a gag), changes the look: an image model cannot take a cap off or chain a man from the base image and keep him the same, so each such state the story shows is its own variant (Fortunato; Fortunato without the jester's cap; Fortunato chained in the niche). An object or place built, filled, broken or destroyed in stages the story shows has one variant per stage (a wall laid course by course: knee-high, chest-high, sealed). NOT a look: expression, emotion, mood, pose, gesture, action, where the entity is or who watches it (a place is no look; what is worn there is), lighting or time of day, a door or window open or closed, a hand-held item picked up, put down or thrown, how a movable object is mounted or used. The look at the entity's first appearance in its base period ({first}) is the base (visual_desc), never a variant; a character shown at several ages has as base the age the base period shows (the story guide's primary look when it names one), and every younger or older age is a variant, also in a period with no detour; an entity that keeps one look has NO variants. A look the text puts on later (dresses, suits up, changes into) is never the base, even when nothing is said of the clothes before: then the base names no clothing. A period of another setting (its setting column: another era or world) is another look whenever the entity is drawn differently there — a T-800 as bare metal in 2029 and in human skin in 1984, a house in 1792 and in 1992. One variant per other look — later, earlier (a flashback: younger, another outfit), in another setting, or for another circumstance; a look that recurs (the armour on every raid) is one variant: label (kebab-case), variance (what differs from the base description), time_context (from/to period ids: the first and last period it is worn in; one period for both when it comes and goes within one), context (the circumstance it is worn in — job, activity or place — and what puts it on and takes it off), description (full standalone description for an image model). Clothing and movable things persist until a reference changes them; a colour or detail stated later applies back to the nearest earlier period where the item is worn with no change stated in between (source of the matching feature = inferred, reason names the references).
3. conflicts: references that cannot both be true (blue eyes in one period, brown in another). Keep the earlier in features, list the clash with both ids, never average. Only a permanent feature or a look can conflict: a passing state (expression, pallor, tears, fatigue, a limp, mood, what a hand holds at one moment) never does, nor does a thing replaced or changed later (that is a variant). Two references to one scene, or two spellings or names of one thing, are not a conflict; no clash, no conflicts entry.
4. visual_desc: the full English base description at the base period: every permanent feature, and for a character the clothing of the base look and what is worn or carried on the body throughout it (a watch, a bag, a holstered gun). A thing taken out, used and put away is a prop, not part of the look. A place's visual_desc names its light sources, never a time of day or one scene's sky (at night, under the noon sun): it is drawn at every hour the story shows it, each period's light comes from the period. Only what is known: never write that something is not described, not specified or none — leave it out.
5. refs: cite the reference ids (s01e002#003/7) each item rests on; only ids listed here. Nothing beyond these references and what follows from them.
6. "setup" references come from the production consultant's notes, not the novel: they fill what the story leaves open (room sizes, distances, where things stand). A stated or deduced story reference wins over a setup one; a clash with a setup reference is never a conflict — drop the setup fact. "canon" references are the same, from the story's canon (the series' other books, the author's world, the real era): a face, a build, a costume or a ship the text leaves open is drawn as the canon has it.
7. """ + EVERYDAY_CARRY + "\n8. Over rule 2: " + DRESSED


def _enrich_prompt(name: str, etype: str, role: str, periods: str, first: str, refs: list[dict],
                   excerpts: list[str], part: str, world: str = '', guide: str = '') -> str:
    return f"""You are a production designer writing the versioned reference for {name} ({etype}): the one description used to draw it in every period of the story.
Role: {role}
Story periods (id | label | detour | setting), in story order:
{periods}
{part}
REFERENCES in story order (id | period | kind | stated/deduced | fact | quote):
{chr(10).join(_ref_row(r) for r in refs)}

SOURCE EXCERPTS around the references (read them: they hold details the reference list dropped):
{chr(10).join(excerpts) or '(none)'}
{_world_block(world, _WORLD_DESCRIBE)}{_guide_block(guide)}
{_ENRICH_RULES.format(first=first)}"""


def _merge_prompt(name: str, etype: str, periods: str, first: str, parts: list[dict], world: str = '',
                  guide: str = '') -> str:
    body = "\n\n".join(f"PART {i + 1}:\n{json.dumps(p, ensure_ascii=False)}" for i, p in enumerate(parts))
    return f"""You are a production designer merging partial versioned references of {name} ({etype}), each written from consecutive story periods.
Story periods (id | label | detour | setting), in story order:
{periods}

{body}

Merge into one: a physical thing described in several parts is one feature (earliest applies_from, union of refs); the base look is the part's holding the BASE period ({first}), and another part's look that differs from it is a variant; a look that continues or recurs across parts is one variant with the widened time_context; a part that contradicts another is a conflict. Keep every ref id.
{_world_block(world, _WORLD_DESCRIBE)}{_guide_block(guide)}
{_ENRICH_RULES.format(first=first)}"""


_UNSAID = re.compile(r"\b(?:not|never) (?:described|specified|given|mentioned|stated|provided)\b|:\s*none\b"
                     r"|^\W*no\b[^.;]*\b(?:described|specified|given|mentioned|stated|provided)\b", re.I)
_CLAUSE = re.compile(r'((?<=[.!?])\s+|;\s+|,\s+and\s+(?=(?:its|their|his|her|the|it|they)\b))')  # ". ", "; ", ", and its"


def _said(text: str) -> str:
    """Clauses that say what is NOT in the text ("Clothing is not described.", "…; its colour is not stated") dropped:
    an image prompt would draw them. The rest keeps its punctuation; a cut across a sentence starts a new one."""
    parts = _CLAUSE.split(text.strip())
    out, sep = '', ''
    for i in range(0, len(parts), 2):
        clause = parts[i]
        sep = sep or (parts[i - 1] if i else '')  # after a dropped clause: the separator before it, if not a full stop
        if not clause or _UNSAID.search(clause):
            if not (parts[i - 1] if i else ' ').strip() or clause[-1:] in '.!?':
                sep = ' '                         # the dropped run crossed a sentence end
            continue
        if out and not sep.strip():
            out += '' if out[-1] in '.!?' else '.'
            clause = clause[0].upper() + clause[1:]
        out += (sep if out else '') + clause + ')' * (clause.count('(') - clause.count(')'))
        sep = ''
    return out + ('.' if out and out[-1] not in '.!?' and text.rstrip()[-1:] in '.!?' else '')


# The answer's own fields serialized into visual_desc (CRAB: Krab-Terrakotovyy's ended "Features: body-shell
# (applies_from: T01, …); … Variants: [{"label": …}]. Conflicts: []."): an image prompt would read it as the look.
_DUMP = re.compile(r'\s*(?:\b(?:Features|Variants|Conflicts)\s*:|\[\s*\{\s*"|\{\s*"\w+"\s*:)')


def _undumped(name: str, text: str) -> str:
    """visual_desc up to a dump of the answer's fields."""
    if not (m := _DUMP.search(text)):
        return text
    logger.warning(f"  ⚠️  {name}: visual_desc carried a dump of the answer's fields — cut ({len(text) - m.start()} chars)")
    return text[:m.start()].rstrip()


_FILLER = frozenset('a an the that is are was were be been of to in on at with and or his her their its by as for '
                    'who whose which this these those very'.split())
_BLEED_N = 4  # content words in a row: "one size too big" is what Lin's fact and Chen's look shared
_CLAUSE_END = re.compile(r"[,;!?]|\.(?!\d)")  # a decimal point ends nothing
_CLAUSE_START = re.compile(r"[,;:!?()]|\.(?!\d)|\b(?:wearing|with|carrying|holding|in|and|who|whose)\b", re.I)


def _content(text: str) -> list[re.Match]:
    return [m for m in re.finditer(r"[\w'-]+", text) if m[0].casefold() not in _FILLER]


def _grams(text: str) -> set[tuple[str, ...]]:
    words = [m[0].casefold() for m in _content(text)]
    return {tuple(words[i:i + _BLEED_N]) for i in range(len(words) - _BLEED_N + 1)}


def _bleed_spans(desc: str, own: set, foreign: set) -> list[tuple[int, int]]:
    """Clauses of desc (from a clause word or punctuation to the next punctuation) holding a run of content words
    another person's facts state and this one's never do."""
    words, spans = _content(desc), []
    for i in range(len(words) - _BLEED_N + 1):
        gram = tuple(m[0].casefold() for m in words[i:i + _BLEED_N])
        if gram in foreign and gram not in own:
            start = max(_CLAUSE_START.finditer(desc, 0, words[i].end()), key=lambda m: m.start(), default=None)
            lo = 0 if start is None else start.end() if not start[0][0].isalpha() else start.start()
            end = words[i + _BLEED_N - 1].end()
            spans.append((lo, next((m.start() for m in _CLAUSE_END.finditer(desc, end)), len(desc))))
    return spans


_PERSON = re.compile(r'\b(?:wom[ae]n|m[ae]n|girl|boy|lady|gentleman|wears?|wearing|dress(?:ed)?|suit|jacket|coat|shirt'
                     r'|blouse|skirt|trousers|uniform)\b', re.I)
_CARRIED = re.compile(r'\b(?:(?:hand|shoulder)?bags?|purse|clutch|tote|briefcase|satchel|backpack|wallet|billfold|keys'
                      r'|keyring|phone|holster|cigarette case|lighter|badge|pass)\b', re.I)


def carry_gaps(entities: dict[str, dict]) -> list[str]:
    """People (named so, or dressed) with nothing carried in their look or features (EVERYDAY_CARRY): logged."""
    return [e['ref_name'] for e in entities.values() if e.get('type') == 'Character'
            and _PERSON.search(e.get('visual_desc') or '')
            and not _CARRIED.search(' '.join([e.get('visual_desc') or '',
                                              *(f.get('description') or '' for f in e.get('features') or [])]))]


def _drop_bleed(entities: dict[str, dict]) -> None:
    """Cut from each person's visual_desc a trait copied from another person of a shared chapter: a run of content
    words the other's facts state and none of its own does (CRAB: Lin's "uniform one size too big, boots one size
    too small" in Chen's look, which no fact of Chen's gave). _copied guards the facts; this, the text written
    from them."""
    people = {k: e for k, e in entities.items() if e.get('type') == 'Character'}
    grams = {k: set().union(*(_grams(r.get('fact') or '') for r in e.get('refs') or [])) for k, e in people.items()}
    for k, e in people.items():
        foreign = set().union(*(grams[o] for o, x in people.items()
                                if o != k and set(x.get('chapters') or []) & set(e.get('chapters') or [])))
        desc = e.get('visual_desc') or ''
        if not (spans := _bleed_spans(desc, grams[k], foreign)):
            continue
        keep, last = [], 0
        for lo, hi in sorted(spans):
            keep.append(desc[last:max(lo, last)])
            last = max(last, hi)
        cut = re.sub(r'\s+([,.;])', r'\1', re.sub(r'([,;])(\s*[,;])+', r'\1', ''.join(keep) + desc[last:]))
        cut = re.sub(r',\s*\.', '.', cut).strip()
        logger.warning(f"  ⚠️  {e.get('ref_name', k)}: dropped from visual_desc as another person's trait: "
                       f"{'; '.join(dict.fromkeys(desc[lo:hi].strip(' ,;') for lo, hi in sorted(spans)))}")
        e['visual_desc'] = cut


def _check_enrich(name: str, result: dict, refs: list[dict], rank: dict[str, int], first: str, last: str) -> dict:
    """Period ids must exist and reference ids must belong to the entity; first_stated comes from the refs."""
    by_id = {r['id']: r for r in refs}
    result['visual_desc'] = _said(_undumped(name, result.get('visual_desc') or ''))

    def period(value: str, fallback: str) -> str:
        if value in rank:
            return value
        if value:
            logger.warning(f"  ⚠️  {name}: period {value!r} unknown → {fallback}")
        return fallback

    def cited(item: dict) -> list[str]:
        return [i for i in item.get('refs') or [] if i in by_id]

    for f in result.get('features') or []:
        f['id'] = ref_key(f.get('id', '')) or 'feature'
        f['refs'] = cited(f)
        f['applies_from'] = period(f.get('applies_from', ''), first)
        f['until'] = period(f.get('until', ''), '') if f.get('until') else ''
        f['first_stated'] = min((by_id[i]['period'] for i in f['refs']), key=rank.get, default=f['applies_from'])
        f['applies_from'] = min(f['applies_from'], f['first_stated'], key=rank.get)  # seen in a flashback: there then
        if not any(by_id[i]['explicit'] for i in f['refs']):  # setup notes and deductions are not the text's word
            f['source'] = 'inferred'
    for v in result.get('variants') or []:
        v['label'] = ref_key(v.get('label', '')) or 'variant'
        v['refs'] = cited(v)
        v['description'] = _said(v.get('description') or '')
        tc = v.get('time_context') or {}
        lo, hi = period(tc.get('from', ''), first), period(tc.get('to', ''), last)
        v['time_context'] = {'from': lo, 'to': hi} if rank[lo] <= rank[hi] else {'from': hi, 'to': lo}
    def clash(c: dict) -> bool:
        """Story references only, with two different facts from two different quotes. "None identified", a lone
        ref, one sentence cited twice, or any setup ref (it fills gaps, never contradicts) is no clash."""
        cited = [by_id[i] for i in c['refs']]
        if not cited or any(r.get('origin', 'story') != 'story' for r in cited):
            return False
        return (len({_words(r['fact']) for r in cited}) >= 2 and len({_words(r.get('quote', '')) for r in cited}) >= 2
                and bool(c['description']) and not _NULL_FACT.match(c['description']))

    conflicts = [{'description': c.get('description', ''), 'refs': cited(c)} for c in result.get('conflicts') or []]
    if dropped := [c['description'] for c in conflicts if not clash(c)]:
        logger.debug(f"  {name}: non-conflicts dropped: {dropped}")
    result['conflicts'] = [c for c in conflicts if clash(c)]
    return result


def _fallback(refs: list[dict]) -> dict:
    """Enrich failed: keep the raw references so nothing the text said is lost."""
    return {
        'visual_desc': '. '.join(r['fact'] for r in refs if r['kind'] in ('appearance', 'fixture', 'furniture')),
        'features': [{'id': ref_key(r['fact'])[:40] or 'feature', 'description': r['fact'],
                      'applies_from': refs[0]['period'], 'until': '', 'first_stated': r['period'],
                      'source': 'stated' if r['explicit'] else 'inferred', 'reason': '', 'refs': [r['id']]}
                     for r in refs],
        'variants': [], 'conflicts': [], 'consolidated': False,
    }


def _concat(parts: list[dict]) -> dict:
    """Merge failed: the parts side by side, base description from the earliest — finished work is not dropped."""
    return {'visual_desc': next((p['visual_desc'] for p in parts if p.get('visual_desc')), ''),
            **{k: [x for p in parts for x in p.get(k) or []] for k in ('features', 'variants', 'conflicts')},
            'consolidated': False}


@dataclass
class Subject:
    """One entity ready to enrich: what its prompts and cache keys are built from."""
    key: str
    name: str
    etype: str
    role: str
    base: dict                # the entity's bible entry without the description
    refs: list[dict]          # story order
    first: str = ''           # base period: a present one (a detour look is a variant); _base_period
    last: str = ''
    legend: str = ''          # its periods first..last, "id | label | detour | setting" rows
    span: tuple = ()          # those period ids: cache keys follow ids, not the model's wording of the labels
    worlds: tuple = ()        # (id, detour, setting) of its periods away from the present or the book's setting
    parts: list[list[dict]] = field(default_factory=list)  # budget-sized reference batches; one = fits one call
    world: str = ''           # setting.md's real-world anchor
    guide: str = ''           # custom_prompts/archivist_guide.md


def _legend_row(p: dict) -> str:
    return f"  {p['id']} | {p['label']} | {detour(p) or 'present'} | {p.get('setting') or 'book setting'}"


_NUM_WORDS = {w: i for i, w in enumerate(
    'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen '
    'eighteen nineteen'.split())} | {w: 10 * i for i, w in enumerate('_ _ twenty thirty forty fifty sixty seventy eighty ninety'.split()) if i > 1}
_AGE = re.compile(r"\b(\d{1,2}|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?"
                  r"|(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|one|two|three|four|five|six|seven|eight|nine))"
                  r"[- ]years?[- ]old\b", re.I)


def stated_age(text: str) -> int | None:
    """The first 'N years old' the text states, digits or words ('thirty-four years old' → 34)."""
    if not (m := _AGE.search(text or '')):
        return None
    word = m[1].lower()
    if word.isdigit():
        return int(word)
    return sum(_NUM_WORDS.get(part, 0) for part in re.split(r'[- ]', word))


ADULT = 18
# an age the fact gives its own entity ("Is 6 years old", "Six-year-old boy"), not "has a six-year-old son"
_OWN_AGE = re.compile(rf"\W*(?:(?:he|she|they|is|was|are|aged?)\s+)*{_AGE.pattern}", re.I)


def _base_period(etype: str, refs: list[dict], away: set[str]) -> str:
    """The first present period; for a character the story shows grown up, its first present one where no fact
    states it a child: a memoir's childhood can be a present period, and Learning to Be Me cast its 28-year-old hero
    as a boy of six. A child lead (Reyden, 15 throughout) keeps the first."""
    present = [r for r in refs if r['period'] not in away] or refs
    ages = [(r['period'], stated_age(m[0])) for r in present if (m := _OWN_AGE.match(r['fact']))]
    child = {p for p, age in ages if age < ADULT} if etype == 'Character' and any(a >= ADULT for _, a in ages) else ()
    return next((r['period'] for r in present if r['period'] not in child), present[0]['period'])


def _subject(key: str, group: dict, cands: dict, all_refs: list[dict], periods: list[dict]) -> Subject:
    cs = [cands[k] for k in group['keys']]
    rank = {p['id']: i for i, p in enumerate(periods)}
    read = [r for r in all_refs if r['key'] in group['keys']]   # reading order
    refs = sorted(read, key=lambda r: rank[r['period']])         # story order, stable within a period
    types: dict[str, int] = {}
    for c in cs:
        for t, n in c['types'].items():
            types[t] = types.get(t, 0) + n
    etype, name = max(types, key=types.get), latin_name(group['ref_name'])
    roles = [r for c in cs for r in c['roles']]
    base = {'key': key, 'ref_name': name, 'type': etype, 'aliases': sorted({n for c in cs for n in c['names']}),
            'role': roles[0] if roles else '', 'chapters': list(dict.fromkeys(r['chapter'] for r in read)),
            'periods': list(dict.fromkeys(r['period'] for r in refs)), 'refs': refs}
    s = Subject(key, name, etype, ' / '.join(roles[:3]), base, refs)
    if refs:
        away = {p['id'] for p in periods if detour(p)}
        s.first = _base_period(etype, refs, away)
        s.last = refs[-1]['period']
        span = periods[rank[refs[0]['period']]:rank[s.last] + 1]
        s.legend = "\n".join(map(_legend_row, span))
        s.span = tuple(p['id'] for p in span)
        s.worlds = tuple((p['id'], detour(p), p.get('setting', '')) for p in span if detour(p) or p.get('setting'))
        s.parts = _batches(refs)
    return s


_OTHER_PART = ("The entity's base period is not in these references, so its base look is not here: visual_desc holds only "
               "permanent features (face, build, hair), and every outfit or worn item these references show is a "
               "variant, even one worn throughout them.\n")


def _base_part(s: Subject) -> int:
    return next((i for i, refs in enumerate(s.parts) if any(r['period'] == s.first for r in refs)), 0)


def _part(s: Subject, i: int, texts: dict, cache: Path) -> tuple[Path, str, str]:
    """Part i's cache path, cache key and prompt. A one-part entity has the same path and key whether it is
    described alone or in a batch, so either answer serves the other."""
    refs = s.parts[i]
    excerpts = _excerpts(refs, texts)
    part = '' if len(s.parts) == 1 else (
        f"PART {i + 1} of {len(s.parts)}: periods {refs[0]['period']}–{refs[-1]['period']}; "
        "describe only what these references show.\n" + ('' if i == _base_part(s) else _OTHER_PART))
    return (cache / 'entities' / s.key / f'part-{i:03d}.json',
            _hash(_ENRICH_RULES, s.name, s.etype, s.span, s.worlds, s.first, refs, excerpts, part, s.world, s.guide),
            _enrich_prompt(s.name, s.etype, s.role, s.legend, s.first, refs, excerpts, part, s.world, s.guide))


def _batch_prompt(pack: list[Subject], periods: list[dict], texts: dict) -> str:
    rank = {p['id']: i for i, p in enumerate(periods)}
    lo, hi = min(rank[s.span[0]] for s in pack), max(rank[s.last] for s in pack)  # span: earliest ref period
    blocks = "\n\n".join(
        f"ENTITY {s.key}: {s.name} ({s.etype}); role: {s.role}; BASE period: {s.first}\n"
        f"REFERENCES in story order (id | period | kind | stated/deduced | fact | quote):\n"
        + "\n".join(_ref_row(r) for r in s.refs) for s in pack)
    excerpts = _excerpts([r for s in pack for r in s.refs], texts)
    return f"""You are a production designer writing the versioned references for the {len(pack)} entities below: for each, the one description used to draw it in every period of the story.
Story periods (id | label | detour | setting), in story order:
{chr(10).join(map(_legend_row, periods[lo:hi + 1]))}

{blocks}

SOURCE EXCERPTS around the references (read them: they hold details the reference lists dropped):
{chr(10).join(excerpts) or '(none)'}
{_world_block(pack[0].world, _WORLD_DESCRIBE)}{_guide_block(pack[0].guide)}
{_ENRICH_RULES.format(first='on its ENTITY line')}
9. entities: one entry per ENTITY above, key = its key. An entry rests only on its own entity's references: a fact about another entity never moves to this one."""


def _well_formed(entry) -> bool:
    """A usable batch entry; one whose visual_desc dumps the answer's fields is described alone instead."""
    return (isinstance(entry, dict) and isinstance(entry.get('visual_desc'), str) and not _DUMP.search(entry['visual_desc'])
            and all(isinstance(entry.get(k, []), list) for k in ('features', 'variants', 'conflicts')))


def _drop_foreign(result: dict, key: str, owner: dict[str, str]) -> int:
    """Items whose every cited reference of the batch belongs to another entity: a fact moved across entities.
    → how many were dropped. Items citing ids outside the batch are left to _check_enrich, as alone."""
    dropped = 0
    for k in ('features', 'variants', 'conflicts'):
        kept = []
        for item in result.get(k) or []:
            ids = [i for i in (item.get('refs') or []) if i in owner] if isinstance(item, dict) else []
            if ids and all(owner[i] != key for i in ids):
                dropped += 1
            else:
                kept.append(item)
        result[k] = kept
    return dropped


def _enrich_batches(subjects: list[Subject], periods: list[dict], order: list[str], texts: dict, llm: BaseLLM,
                    cache: Path, force: bool, workers: int) -> set[str]:
    """Pass 3a: one-part entities not yet cached, described ENRICH_BATCH per call — grouped by first chapter,
    references + excerpts within ENRICH_BUDGET. Each answer is stored as that entity's own part-000, where the
    solo pass reads it; an entity the reply drops or garbles stays uncached and is described alone.
    → keys stored by this pass."""
    chapter = {c: i for i, c in enumerate(order)}
    todo = sorted((s for s in subjects if len(s.parts) == 1
                   and (force or _cache_get(*_part(s, 0, texts, cache)[:2]) is _MISS)),
                  key=lambda s: (chapter[s.base['chapters'][0]], s.key))
    packs, cur, cost = [], [], 0
    for s in todo:
        c = sum(_cost(r) for r in s.refs)
        if cur and (len(cur) >= ENRICH_BATCH or cost + c > ENRICH_BUDGET):
            packs.append(cur)
            cur, cost = [], 0
        cur.append(s)
        cost += c
    packs = [p for p in packs + [cur] if len(p) > 1]  # a lone entity is described alone, by the solo pass
    if not packs:
        return set()
    logger.info(f"📖 Pass 3a: {sum(map(len, packs))} entit(ies) in {len(packs)} batch(es)...")

    def run(pack: list[Subject]) -> list[str]:
        _local.misses = _fresh_calls() + 1
        reply = _ask(llm, _batch_prompt(pack, periods, texts), BIBLE_ENRICH_BATCH_SCHEMA)
        entries: dict[str, dict] = {}
        for e in (reply or {}).get('entities') or []:
            if _well_formed(e):
                entries.setdefault(ref_key(str(e.get('key') or '')), e)
        owner = {r['id']: s.key for s in pack for r in s.refs}
        stored = []
        for s in pack:
            if (e := entries.get(s.key)) is None:
                continue
            result = {k: v for k, v in e.items() if k != 'key'}
            if n := _drop_foreign(result, s.key, owner):
                logger.warning(f"  ⚠️  {s.name}: {n} item(s) resting on another entity's references dropped")
            path, key, _ = _part(s, 0, texts, cache)
            _cache_put(path, key, result)
            stored.append(s.key)
        return stored

    def status(pack: list[Subject], stored: list[str]) -> str:
        alone = [s.name for s in pack if s.key not in stored]
        return f"{len(stored)}/{len(pack)} described" + (f"; alone next: {_names(alone)}" if alone else '')

    progress, stored = Progress('enrich batches', len(packs)), set()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for done in ex.map(lambda pack: progress.run(lambda: run(pack), lambda r: status(pack, r)), packs):
            stored.update(done)
    return stored


def _enrich(s: Subject, periods: list[dict], texts: dict, llm: BaseLLM, cache: Path, force: bool) -> dict:
    if not s.refs:
        return {**s.base, 'visual_desc': '', 'features': [], 'variants': [], 'conflicts': []}
    rank = {p['id']: i for i, p in enumerate(periods)}

    def call(path: Path, key: str, prompt: str):
        return _cached(path, key, lambda: _ask(llm, prompt, BIBLE_ENRICH_SCHEMA), force)

    if len(s.parts) > 1:
        logger.info(f"  📚 {s.name}: {len(s.refs)} references → {len(s.parts)} parts + merge")
    parts = [call(*_part(s, i, texts, cache)) for i in range(len(s.parts))]
    if any(p is None for p in parts):
        logger.error(f"  ❌ {s.name}: enrich failed — raw references kept")
        return {**s.base, **_fallback(s.refs)}
    level = 0
    while len(parts) > 1:  # hierarchical merge: packs of parts that fit the budget, at least two each
        packs, cur = [], []
        for p in parts:
            if len(cur) >= 2 and len(json.dumps(cur + [p], ensure_ascii=False)) > ENRICH_BUDGET:
                packs.append(cur)
                cur = []
            cur.append(p)
        packs.append(cur)
        level += 1
        merged = [pack[0] if len(pack) == 1 else
                  call(cache / 'entities' / s.key / f'merge-{level}-{j:03d}.json',
                       _hash(_ENRICH_RULES, s.name, s.span, s.worlds, s.first, pack, s.world, s.guide),
                       _merge_prompt(s.name, s.etype, s.legend, s.first, pack, s.world, s.guide))
                  for j, pack in enumerate(packs)]
        if any(m is None for m in merged):
            logger.error(f"  ❌ {s.name}: merge failed — its parts are kept unmerged")
        parts = [_concat(pack) if m is None else m for m, pack in zip(merged, packs)]
    return {**s.base, **_check_enrich(s.name, parts[0], s.refs, rank, s.first, s.last), 'parts': len(s.parts)}
