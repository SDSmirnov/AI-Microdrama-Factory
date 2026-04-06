"""fixer.py — Logic/physics/space bug fixer + scene prerequisites appendix generator.

Two-pass per chapter:
  1. Logic pedant pass: fixes physical / spatial / temporal / causal errors in prose, in the prose's own language.
  2. Appendix pass: generates "Place Setup and Decorations Master" from fixed text, in English.
"""
import logging
import re
from difflib import SequenceMatcher
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

from lib.core.source_reader import read_source
from lib.core.utils import CYR_TO_LAT, cyrillic
from lib.llm.base import BaseLLM, accepted
from lib.studio.bible.bible_llm import Progress, _cached, _hash
from lib.studio.bible.source_text import _locate
from lib.studio.geometry.rooms.street_rules import OUTDOOR_MAX_M, OUTDOOR_SIZE

logger = logging.getLogger(__name__)

_CHAPTER_RE = re.compile(r'(?m)^(?=## )')

_ZANUDA_SYSTEM = """You are the "LOGIC PEDANT", a strict editor of logic, physics and space.

Mandatory checks:

1. PHYSICAL LOGIC:
   - Every described sound, movement and sensation: is it physically possible?
   - Do the verbs fit the properties of the objects that interact?
   - Example of an error: "the drizzle pounded" (drizzle does not pound, it drizzles)
   - Example of an error: "the ceramic scratched the carpet pile" (ceramic scrapes or rustles, it does not scratch soft pile)
   - Handling of objects, movements, falls, jumps, running: does anything break physics or biomechanics?

2. SPATIAL LOGIC:
   - Do characters teleport? Do the distances fit the travel times?
   - Does a character see / hear only what is physically possible from their position?
   - Do all the objects and characters fit in the described space?
   - Do details of the surroundings (floor type, furniture layout) contradict each other in different parts of the text?

3. TEMPORAL LOGIC:
   - Are there jumps or unexplained gaps in time?
   - Can a character do everything described in the stated time?
   - Do the time of day / lighting / weather fit the course of events?
   - Do actions that need a sequence happen at once?
   - The timing of words (speech runs at 130-150 words per minute) and of actions?
   - The speed of movements and travel?

4. LOGIC OF CONSEQUENCES:
   - If a character is injured, hit or physically acted on, are there consequences?
   - Does the body's reaction fit the described impact (pain, blood, loss of balance)?
   - The legal and regulatory limits of the world?

5. CAUSE AND EFFECT:
   - Do events follow from one another logically? Are intermediate steps missing?
   - How does a character know what they talk about? Do they use knowledge they have not yet received?

6. CINEMATIC CREDIBILITY (live actors will play the text, with no superhero effects):
   - Jumps, lunges, blows, throws and falls stay within an ordinary person's abilities.
   - Example of an error: "he leapt five metres straight at Jack and threw him three metres into the door" is a comic book.
     Fix: "he closed the distance in two strides and slammed Jack back-first into the door with his whole weight".
   - Keep the dramatic effect, change the scale.

EDITING RULES:
- Fix only the errors you find. Leave the style, metaphors, rhythm and author's voice alone.
- Add no new scenes, characters or plot turns.
- Never change a stated time, date, duration or deadline ("five hours left", "by Friday"): the other episodes count on
  it. Where an action does not fit it, change the action.
- Profanity and scenes of violence are allowed.
- The text stays in its original language, every fix included: never translate it. The claims are in English, their quotes
  verbatim in the text's language.
- Return the corrected text and all the claims."""

_APPENDIX_SYSTEM = f"""You are a technical consultant on locations and props for film and theatre.
From the finished text of a chapter you compile a technical appendix, the "Place Setup and Decorations Master":
the physical and spatial preconditions needed for every action described in the text to be physically possible.

For each location in the chapter, state:

1. **Location**: name / type of space; dimensions: width × depth × height in metres
   (estimated from the type of room and the actions when the text gives none; mark it "(estimate)")
2. **Required objects**: what must be in the scene and where (approximate placement)
3. **Spatial requirements**: the minimum distances, passages and free space the described actions need
4. **State of objects before the scene starts**: the condition things must be in
   (example: "papers lie on the desk", "the door is ajar", "a chair stands by the window")
5. **Physical conditions**: lighting, weather, time of day, when they affect whether the described actions are possible

Example of the reasoning: the hero trips and falls onto a desk, sweeping off the papers, therefore:
- something to trip on is needed (a threshold, a rug, a dropped thing, someone's foot)
- from the tripping point to the desk is 1–2 m, the desk in the direction of the fall
- papers lie on the desk before the scene starts
- free space for the falling body is at least 1.5 m

One location is one enclosed room with one width × depth × height box. Adjoining rooms (a ward and its corridor, a scrub
room and an operating theatre, a study and a bedroom) are always separate locations with their own dimensions, even in one
flat or hospital; name the door or passage between them in both.
{OUTDOOR_SIZE}

One choice: where the text leaves a detail open (a paper diary or a tablet, seats lengthwise or crosswise, a bed with its
head or its side to the wall), make one concrete decision and mark it "(assumed)". No "or", "either", "optional", no
alternatives to choose from.

The story's world only: write of characters, wounds, blood, an implanted port as they are in that world. No production
language: actor, extras, stunt double, makeup, prosthetic, prop, stage blood, glycerine, imitation, "if omitted".

Write in English, whatever the text's language; a proper name (a person, family, town, ship) keeps the text's own script and
spelling, in the nominative. Be concrete. This is a technical document for the production designer, not a critique of the text."""


_TEXT_MARK, _CLAIMS_MARK = '=== TEXT ===', '=== CLAIMS ==='
LOGIC_REPLY_TOKENS = 32_000     # an episode and its claims are ~12k; a looping model stops here, not at 100k
LOGIC_REASONING_TOKENS = 8_000  # thinking cap on top of the reply: uncapped, nemotron-3.5 spent up to 38k (2026-11-26)
_WORD_RATIO = (0.85, 1.3)  # fixed/original words outside this: the fix dropped or rewrote prose — rejected
_OUTPUT_RULES = (
    f"REPLY FORMAT — exactly two sections:\n{_TEXT_MARK}\n<the full corrected text in its original language, no comments>\n"
    f"{_CLAIMS_MARK}\n<a list of claims in English: quote → problem → fix; empty when nothing was fixed>"
)


_NUMBER = (r'\d+(?:[:.,]\d+)?|half|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six|seven|'
           r'eigh|nine)teen|(?:twen|thir|for|fif|six|seven|eigh|nine)ty(?:-\w+)?|couple|few|several|'
           r'один|одн(?:а|у|о|ого|ой)|два|две|двух|двум|три|тр[её]х|тр[её]м|четыр(?:е|[её]х|[её]м)|(?:пят|шест|сем|восем|восьм|'
           r'девят|десят)(?:ь|и|ью)|\w+надцат(?:ь|и|ью)|(?:два|три)дцат(?:ь|и|ью)|сорока?|полтор[аы]|полутора|пар[ауы]|'
           r'несколько|нескольких')
_UNIT = (r"(?:hour|minute|day|week|month|year)s?|o'clock|[ap]\.?m|час(?:а|ов|ам|у|е|ы)?|минут[аыу]?|день|дн(?:я|ей|и|ям|ю)|"
         r'сутки|суток|недел(?:я|и|ю|ь|е)|месяц(?:а|ев|у|ы|е)?|год(?:а|у|ы|ов)?|лет')
_TIMES = re.compile(rf"\b({_NUMBER})\b(?:[\s-]+\w+){{0,2}}?[\s-]*\b({_UNIT})\b|\b(an?)\s+({_UNIT})\b|\b(\d{{1,2}}:\d\d)\b|"
                    r'\b(полчаса|полдень|полночь|noon|midnight)\b', re.I)


def _times(text: str) -> list[tuple]:
    """The times, durations and deadlines a text states, in no order."""
    return sorted(tuple(g.lower() for g in m.groups() if g) for m in _TIMES.finditer(text))


def _split_reply(reply: str) -> tuple[str, str] | None:
    """(text, claims) from a marked reply; None when the text section is missing."""
    if _TEXT_MARK not in (reply or ''):
        return None
    body = reply.split(_TEXT_MARK, 1)[1]
    text, _, claims = body.partition(_CLAIMS_MARK)
    return (text.strip(), claims.strip()) if text.strip() else None


def _words_ok(original: str, fixed: str) -> bool:
    ratio = len(fixed.split()) / max(1, len(original.split()))
    return _WORD_RATIO[0] <= ratio <= _WORD_RATIO[1]


def _translated(original: str, fixed: str, label: str) -> bool:
    """An English prompt over Russian prose tempts a weak model to translate it, at a length _words_ok accepts."""
    if cyrillic(original) == cyrillic(fixed):
        return False
    logger.error(f"  ❌ {label}: fix changed the text's language — rejected")
    return True


_MIXED = re.compile(r'\w*(?:[a-zA-Z][а-яёА-ЯЁ]|[а-яёА-ЯЁ][a-zA-Z])\w*')


def _unmixed(original: str, fixed: str, label: str) -> str:
    """fixed with every word written in two scripts that the original lacks ("amerики", a decoding slip) put back
    as the original word it romanizes to; one with no such word is kept and reported."""
    known = set(_MIXED.findall(original))
    by_latin = {w.lower().translate(CYR_TO_LAT): w for w in re.findall(r'\w+', original)}

    def restore(m: re.Match) -> str:
        word = m.group()
        if word in known:
            return word
        if found := by_latin.get(word.lower().translate(CYR_TO_LAT)):
            logger.warning(f"  ⚠️  {label}: {word!r} → {found!r} (mixed scripts)")
            return found
        logger.warning(f"  ⚠️  {label}: {word!r} mixes Latin and Cyrillic letters — check it")
        return word

    return _MIXED.sub(restore, fixed)


def _split_chapters(text: str) -> list[str]:
    parts = _CHAPTER_RE.split(text)
    return [p.strip() for p in parts if p.strip()]


def _fix_chapter(chapter_text: str, chapter_num: int, llm: BaseLLM, setting: str = "") -> tuple[str, str]:
    """Run both passes on one chapter. Returns (fixed_text, appendix)."""
    logger.info(f"  [ch.{chapter_num}] logic fix pass...")
    try:
        fixed = _text(
            llm,
            prompt=(
                f"Act as the LOGIC PEDANT.\n\n"
                f"Task, step by step:\n"
                f"1) Analyse the chapter by all six criteria.\n"
                f"2) Make ALL the fixes directly in the text.\n"
                f"3) Return the full corrected text of chapter {chapter_num} in its original language.\n\n"
                f"Text of chapter {chapter_num}:\n\n{chapter_text}"
            ),
            system_prompt=_system(setting),
        )
        if not fixed or not fixed.strip():
            logger.warning(f"  [ch.{chapter_num}] empty fix response, using original")
            fixed = chapter_text
        if _translated(chapter_text, fixed, f"ch.{chapter_num}"):
            fixed = chapter_text
        fixed = _unmixed(chapter_text, fixed, f"ch.{chapter_num}")
    except Exception as e:
        logger.error(f"  [ch.{chapter_num}] fix pass failed: {e}")
        fixed = chapter_text

    logger.info(f"  [ch.{chapter_num}] appendix pass...")
    try:
        appendix = _text(
            llm,
            prompt=(
                f"From the text of chapter {chapter_num} compile the technical appendix "
                f"\"Place Setup and Decorations Master\".\n\n"
                f"Text of the chapter:\n\n{fixed}"
            ),
            system_prompt=_APPENDIX_SYSTEM,
        )
        if not appendix or not appendix.strip():
            appendix = "_no data_"
    except Exception as e:
        logger.error(f"  [ch.{chapter_num}] appendix pass failed: {e}")
        appendix = "_generation failed_"

    return fixed, appendix


def fix_novel(text: str, llm: BaseLLM, max_workers: int = 5, setting: str = "") -> str:
    """Fix all chapters in parallel. Returns combined fixed text with per-chapter appendixes."""
    chapters = _split_chapters(text)
    if not chapters:
        logger.warning("No '## ' chapter headers found — treating entire text as one chapter")
        chapters = [text.strip()]

    logger.info(f"Fixing {len(chapters)} chapter(s) with up to {max_workers} workers...")

    results: dict[int, tuple[str, str]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_fix_chapter, ch, i + 1, llm, setting): i
            for i, ch in enumerate(chapters)
        }
        for future in as_completed(futures):
            idx = futures[future]
            try:
                results[idx] = future.result()
                logger.info(f"  [ch.{idx + 1}] done")
            except Exception as e:
                logger.error(f"  [ch.{idx + 1}] failed: {e}")
                results[idx] = (chapters[idx], "_failed_")

    parts = []
    for i in range(len(chapters)):
        fixed, appendix = results[i]
        parts.append(fixed)
        parts.append(
            f"\n\n---\n"
            f"### APPENDIX: Place Setup and Decorations Master — Chapter {i + 1}\n\n"
            f"{appendix}\n\n"
            f"---"
        )

    return "\n\n".join(parts)


# ── book mode: episode files in, prose and setup appendix out ─────────────────

def _system(setting: str) -> str:
    return (f"WORLD AND SETTING CONTEXT (the standard of credibility):\n\n{setting.strip()}\n\n---\n\n"
            if setting and setting.strip() else '') + _ZANUDA_SYSTEM


def fix_episode(text: str, label: str, llm: BaseLLM, setting: str = '') -> dict | None:
    """Logic fix of one episode → {text, claims}; None when the fix is unusable (no marked text, or the word count
    drifted outside _WORD_RATIO, a translation)."""
    reply = _text(
            llm,
        prompt=(f"Act as the LOGIC PEDANT. Analyse episode {label} by all six criteria, make ALL the fixes directly in "
                f"the text and return it in full.\n\n{_OUTPUT_RULES}\n\nText of the episode:\n\n{text}"),
        system_prompt=_system(setting))
    parsed = _split_reply(reply)
    if not parsed:
        logger.error(f"  ❌ {label}: fix reply has no {_TEXT_MARK} section")
        return None
    fixed, claims = parsed
    if not _words_ok(text, fixed):
        logger.error(f"  ❌ {label}: fix changed the length {len(text.split())} → {len(fixed.split())} words — rejected")
        return None
    if _translated(text, fixed, label):
        return None
    fixed, reverted = _put_back(text, _unmixed(text, fixed, label), lambda old, new: _times(old) == _times(new))
    if reverted:
        logger.warning(f"  ⚠️  {label}: {reverted} change(s) to a stated time put back")
    return {'text': fixed, 'claims': claims}


_REGISTRY_MARK = '=== LOCATION REGISTRY ==='
_REGISTRY_RULE = (f"End the appendix with a section {_REGISTRY_MARK}: one line per location of the episode, "
                  "\"- <name>: <width> × <depth> × <height> m\".")


def registry_lines(appendix: str) -> dict[str, str]:
    """name → '- name: W × D × H m' from an appendix's registry section."""
    section = appendix.partition(_REGISTRY_MARK)[2]
    return {m[1].strip().casefold(): m[0].strip() for m in re.finditer(r'(?m)^\s*-\s*([^:\n]+):.*$', section)}


_SIDE = re.compile(r'(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?:,\d{1,2})?\s*(?:[mм]\b|[×xх*])', re.I)  # a side of W × D × H m; '25,5' is 25


def _oversized(appendix: str) -> list[str]:
    """Registry lines with a side over OUTDOOR_MAX_M."""
    return [line for line in registry_lines(appendix).values()
            if any(float(n.replace(',', '')) > OUTDOOR_MAX_M for n in _SIDE.findall(line.partition(':')[2]))]


def appendix_episode(fixed: str, label: str, llm: BaseLLM, registry: str = '') -> str | None:
    """The setup appendix of one fixed episode, its rooms held to the registry of earlier episodes; None when it states
    no size: a reply of one chatty sentence is no appendix."""
    known = (f"APPROVED LOCATIONS of earlier episodes — the same room keeps the same name and dimensions here and is "
             f"never entered a second time under another name:\n{registry}\n\n" if registry else '')

    def write(note: str = '') -> str:
        reply = _text(
            llm,
            prompt=f"From the text of episode {label} compile the technical appendix \"Place Setup and Decorations Master\".\n"
                   f"{_REGISTRY_RULE}\n\n{known}{note}Text of the episode:\n\n{fixed}",
            system_prompt=_APPENDIX_SYSTEM) or ''
        return reply if _SIDE.search(reply) else ''

    appendix = write()
    if _REGISTRY_MARK not in appendix:
        logger.warning(f"  ⚠️  {label}: appendix has no registry — asking again")
        appendix = write("YOUR LAST REPLY WAS NO APPENDIX. Reply with the whole appendix itself, registry included."
                         "\n\n") or appendix
    if big := _oversized(appendix):
        logger.warning(f"  ⚠️  {label}: over {OUTDOOR_MAX_M} m: {'; '.join(big)} — asking again")
        appendix = write(f"YOUR LAST APPENDIX HAD PLACES OVER {OUTDOOR_MAX_M} m; split each into the short places where "
                         "something happens:\n" + '\n'.join(big) + '\n\n') or appendix
    if not appendix:
        logger.error(f"  ❌ {label}: no appendix")
        return None
    return appendix.strip()


def _conflict_prompt(label: str, items: list[dict], text: str) -> str:
    def refs(rs):
        return "\n".join(f"    [{r['chapter']}] «{r['quote']}» — {r['fact']}" for r in rs) or "    (none)"
    blocks = "\n\n".join(f"{i + 1}. {c['entity']}: {c['description']}\n  CANON (other episodes, never changed):\n"
                          f"{refs(c['canon'])}\n  TO FIX IN THIS EPISODE:\n{refs(c['fix'])}"
                          for i, c in enumerate(items))
    return (f"Act as the LOGIC PEDANT. The bible of the whole book found contradictions between episode {label} and "
            f"other episodes.\n\n{blocks}\n\nRULES:\n"
            "- Fix ONLY these contradictions, bringing the episode in line with the CANON.\n"
            "- Change only the sentences quoted under TO FIX; all the other text stays verbatim.\n"
            "- When it is no real contradiction (a passing state, different moments, a plan and what really "
            "happened), return the text unchanged and say so in the claims.\n"
            "- Add no set-up scenes and no new descriptions: what appears later, the visuals will show.\n\n"
            f"{_OUTPUT_RULES}\n\nText of the episode:\n\n{text}")


def _text(llm: BaseLLM, prompt: str, system_prompt: str) -> str:
    return llm.make_text(prompt=prompt, system_prompt=system_prompt, **accepted(
        llm.make_text, max_tokens=LOGIC_REPLY_TOKENS, reasoning_tokens=LOGIC_REASONING_TOKENS))


_SENTENCE = re.compile(r'.*?(?:[.!?…]+[»"”)]*\s+|\n+|$)', re.S)


def _put_back(text: str, fixed: str, allowed) -> tuple[str, int]:
    """fixed with every changed run of sentences that allowed(old, new) refuses put back as in text. → (text, runs put
    back)."""
    old, new = [u for u in _SENTENCE.findall(text) if u], [u for u in _SENTENCE.findall(fixed) if u]
    out, reverted = [], 0
    for op, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        was, now = ''.join(old[i1:i2]), ''.join(new[j1:j2])
        if op == 'equal' or allowed(was, now):
            out += new[j1:j2]
        else:
            out += old[i1:i2]
            reverted += was.split() != now.split()  # whitespace alone is no change
    return ''.join(out), reverted


def _cited_only(text: str, fixed: str, quotes: list[str]) -> tuple[str, int]:
    """A conflict fix may touch only the sentences it cites."""
    return _put_back(text, fixed, lambda was, _: was.strip() and any(
        _locate(was, q) is not None or _locate(q, was) is not None for q in quotes))


def fix_conflicts(text: str, label: str, items: list[dict], llm: BaseLLM, setting: str = '') -> dict | None:
    """Targeted fix of the bible's cross-episode conflicts → {text, claims}; None when unusable or when
    more than the cited sentences changed (word similarity below 0.9). Changes outside the cited sentences
    are put back."""
    parsed = _split_reply(_text(llm, prompt=_conflict_prompt(label, items, text), system_prompt=_system(setting)))
    if not parsed:
        logger.error(f"  ❌ {label}: conflict reply has no {_TEXT_MARK} section")
        return None
    fixed, claims = parsed
    similarity = SequenceMatcher(None, text.split(), fixed.split(), autojunk=False).ratio()
    if similarity < 0.9:
        logger.error(f"  ❌ {label}: conflict fix rewrote too much (word similarity {similarity:.2f}) — rejected")
        return None
    fixed, reverted = _cited_only(text, _unmixed(text, fixed, label), [r['quote'] for c in items for r in c['fix']])
    if reverted:
        logger.warning(f"  ⚠️  {label}: {reverted} change(s) outside the cited sentences put back")
    return {'text': fixed, 'claims': claims}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + '\n', encoding='utf-8')


def fix_book(raw_dir: Path, out_dir: Path, llm: BaseLLM, workers: int, setting: str = '',
             force: bool = False) -> list[str]:
    """raw_dir/*.txt → out_dir/<same>.txt (fixed prose only) + out_dir/appendix/<same>.md (setup for the bible)
    + <same>.claims.md (review). Fixes run in parallel, appendices then in episode order, each given the rooms of the
    earlier ones (registry_lines) so an office keeps its size and name. Cached by raw text and prompts; the prose is
    rewritten only when its raw text or the fix prompts changed (not the appendix's), so a later conflict fix survives
    re-runs. → failed episode ids."""
    paths = sorted(raw_dir.glob('*.txt'))
    if not paths:
        raise FileNotFoundError(f"no episode files in {raw_dir}")
    state = out_dir / '.logic'
    logger.info(f"🧐 Logic: {len(paths)} episode(s) {raw_dir} → {out_dir}")
    progress = Progress('logic', len(paths))

    def one(p: Path) -> tuple[str, dict | None]:
        text = read_source(p)
        key = _hash('fix', _ZANUDA_SYSTEM, _OUTPUT_RULES, setting, text)
        result = _cached(state / f'{p.stem}.json', key, lambda: fix_episode(text, p.stem, llm, setting), force)
        base = state / f'{p.stem}.base'  # key of the fix the prose file was written from
        if result and (force or not (out_dir / p.name).exists() or not base.exists()
                       or base.read_text() != key):
            _write(out_dir / p.name, result['text'])
            _write(out_dir / 'appendix' / f'{p.stem}.claims.md', result['claims'] or '_no fixes_')
            base.write_text(key)
        return p.stem, result

    def describe(r):
        stem, result = r
        if result is None:
            return f"{stem}: ❌ no usable fix — re-run to retry"
        claims = sum(1 for line in result['claims'].splitlines() if line.strip())
        return f"{stem}: {len(result['text'].split()):,} words, {claims} claim line(s)"

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda p: progress.run(lambda: one(p), describe), paths))
    failed, registry = [stem for stem, r in results if r is None], {}
    progress = Progress('appendix', len(results) - len(failed))
    for stem, r in results:
        if r is None:
            continue
        rooms = '\n'.join(registry.values())
        key = _hash('appendix', _APPENDIX_SYSTEM, _REGISTRY_RULE, r['text'], rooms)
        appendix = progress.run(lambda: _cached(state / f'{stem}.appendix.json', key,
                                                lambda: appendix_episode(r['text'], stem, llm, rooms), force),
                                lambda a: f"{stem}: " + (f"{len(registry_lines(a))} room(s)" if a else '❌ no appendix'))
        if appendix is None:
            failed.append(stem)
            continue
        _write(out_dir / 'appendix' / f'{stem}.md', appendix)
        registry |= {k: v for k, v in registry_lines(appendix).items() if k not in registry}  # the first stays
    return sorted(failed)


def fix_book_conflicts(out_dir: Path, bible: dict, llm: BaseLLM, workers: int, setting: str = '',
                       force: bool = False) -> tuple[list[str], list[str]]:
    """Apply the bible's cross-episode conflicts to out_dir/<episode>.txt, once per conflict set and prose version
    (keyed by the conflicts and the fix the prose was written from, not the text, so a re-run never applies them
    twice, and prose rewritten by `logic` gets them again). → (fixed ids, failed ids)."""
    todo = bible.get('conflicts_by_chapter') or {}
    if not todo:
        logger.info("🧐 Logic: the bible reports no cross-episode conflicts")
        return [], []
    logger.info(f"🧐 Logic: {sum(map(len, todo.values()))} conflict(s) in {len(todo)} episode(s)")
    state = out_dir / '.logic'
    progress = Progress('conflicts', len(todo))

    def one(stem: str) -> tuple[str, str]:
        path = out_dir / f'{stem}.txt'
        if not path.exists():
            logger.error(f"  ❌ {path}: missing")
            return stem, 'failed'
        items = todo[stem]
        base = state / f'{stem}.base'
        key = _hash('conflicts', _OUTPUT_RULES, setting, items, base.read_text() if base.exists() else '')
        marker = state / f'{stem}.conflicts.applied'
        if not force and marker.exists() and marker.read_text() == key:
            return stem, 'applied before'
        text = path.read_text(encoding='utf-8')
        result = _cached(state / f'{stem}.conflicts.json', key,
                         lambda: fix_conflicts(text, stem, items, llm, setting), force)
        if result is None:
            return stem, 'failed'
        _write(path, result['text'])
        claims = out_dir / 'appendix' / f'{stem}.claims.md'
        _write(claims, (claims.read_text(encoding='utf-8') if claims.exists() else '')
               + '\n\n## Conflicts with other episodes\n\n' + (result['claims'] or '_no fixes_'))
        marker.write_text(key)
        return stem, 'fixed'

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(lambda s: progress.run(
            lambda: one(s), lambda r: f"{r[0]}: {len(todo[r[0]])} conflict(s) — {r[1]}"), sorted(todo)))
    return [s for s, r in results if r == 'fixed'], [s for s, r in results if r == 'failed']
