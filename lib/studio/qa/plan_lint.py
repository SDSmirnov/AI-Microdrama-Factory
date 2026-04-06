"""Checks on the episode plan that code can see and a weak model gets wrong: a scene whose P-blocks are not its
panel_count (the scene passes write exactly panel_count panels, so the rest is lost), a line the episode's
rewritten_condensed_narrative keeps that no DIALOGUE SEED speaks, a seed cut off mid-sentence, a time cut inside a
scene, a shared seed without its speakers, a named person a panel shows outside its scene, and a source line or
thought no panel voices (a narrative squeezed to a summary passes every check against itself: `beat_issues`). The script editor
must not add lines: `added_lines` finds one neither the draft nor the source has."""
import math
import re

from lib.core.prompts import KEEP_BEATS, SCENE_GROWS, SEED_TURNS, WORDS_PER_SEC, video_max_seconds
from lib.core.utils import detour, timeline
from lib.studio.continuity.ledger import Issue, environment_kind

P_BLOCK = re.compile(r'^P(\d+) \[', re.M)
_SEED = re.compile(r'DIALOGUE SEED:([^\n]*)')
_ACTION = re.compile(r'ACTION:(.*?)(?=\s+[A-Z][A-Z ]{3,}:|$)', re.M)  # to the next field, a one-line block's too
_SENTENCE = re.compile(r'(?<=[.!?…])\s+')
_DASH = re.compile(r'\s+[—–]\s+')
_REST = 2  # words a source sentence must go on past a seed for the seed to be a cut fragment
# a cut before a relative or a joined clause leaves a whole sentence: 'нож мясника[, который вы одолжите на кухне]'
_VO_WORDS = 3  # a voiceover this long that opens a narrative line speaks it
_WHOLE_BEFORE = re.compile(r'(котор\w*|и|а|но|which|who|whom|whose|that|and|but)\b')
_NEAR, _NEAR_WORDS = 0.8, 6  # a long narrative sentence whose words the seeds keep this much is spoken
_LISTED = 8  # missing lines named in one issue
# a panel past a scene's first that jumps in time: 'CUT TO a later time in a separate bay', 'ECU a year later at the
# desk' (Learning E02 EP5); the first panel may open on 'months later', the scene's own time
# Sevens S5.1 P7 'Time has passed: the sun is low', P8 supper at dusk, one scene with the afternoon talk
_TIME_CUT = re.compile(r'\bCUT TO\b|\b(?:a|some) later (?:time|day|date)\b|'
                       r'\b(?:hours|days|weeks|months|years|an hour|a day|a week|a month|a year) later\b|'
                       r'\b(?:time|some time|hours) (?:has|have|had) passed\b|\blater that (?:day|evening|night)\b', re.I)


def norm(text: str) -> str:
    return re.sub(r'[\W_]+', ' ', text.lower().replace('ё', 'е')).strip()


def quotes(text: str) -> list[tuple[str, str]]:
    """(what precedes it, line) for each outermost «…» of a text; inner «» stay in the line."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == '«':
            depth += 1
            start = i + 1 if depth == 1 else start
        elif ch == '»' and depth:
            depth -= 1
            if not depth:
                out.append((text[:start - 1], text[start:i]))
    return out


def sentences(text: str) -> list[str]:
    return [s for s in map(norm, _SENTENCE.split(text)) if s]


_OPEN, _CLOSE = '“"„', '”"“'  # a paragraph opening with these quotes is speech ('“Slowly, now,” he told the driver.')
_QUOTED = re.compile(r'[“"„]([^”"“]*)[”"“]?')


def _spoken_parts(para: str) -> list[tuple[str, bool]]:
    """(part, spoken) of a dialogue paragraph: in a '— …' one, a part after a spoken one ending in a comma, !, ? or …
    is the attribution; in a quoted one, what lies outside its quotes."""
    if para[0] in _OPEN:
        out, at = [], 0
        for m in _QUOTED.finditer(para):
            out += [(para[at:m.start()], False), (m[1], True)]
            at = m.end()
        return [(part, spoken) for part, spoken in out + [(para[at:], False)] if part.strip()]
    out, spoken = [], False
    for part in _DASH.split(para.lstrip('—– ')):
        attribution = spoken
        out.append((part, not attribution))
        spoken = not attribution and part.rstrip()[-1:] in ',!?…—'
    return out


def source_sentences(source: str) -> list[str]:
    """The source's sentences, a dialogue paragraph ('— …' or opening with a quote) without its attributions:
    '— Сначала, — сказал он, — мы выпьем мартини.' → 'сначала мы выпьем мартини'; '“Slowly, now,” he told the
    driver.' → 'slowly now'. The part after a spoken one ending in a comma, !, ? or … is the attribution, whatever its
    case ('— Слушай, — Руслан сделал паузу, — может, заедем?': a capitalised name kept the attribution and dropped the
    line after it), and so is narration after a quoted line. A line resumed with a capital after a comma-ended
    attribution ('— Думаю, да, — ответил он, — Съезд закрывается.') also gives its parts as sentences: a seed may end
    the first part, or keep both as one."""
    out = []
    for para in filter(None, map(str.strip, source.splitlines())):
        if para[0] in '—–' + _OPEN:
            kept = []
            for part, spoken in _spoken_parts(para):
                if spoken:
                    kept.append(part.strip())
                elif kept and part.rstrip()[-1:] in '.!?…':  # 'сказал он.' ended the sentence its line began
                    kept[-1] = kept[-1].rstrip(' ,—') + '.'
            cuts = [0, *(i for i in range(1, len(kept)) if kept[i][:1].isupper()), len(kept)]
            if len(cuts) > 2:
                out += [s for a, b in zip(cuts, cuts[1:]) for s in sentences(' '.join(kept[a:b]))]
            para = ' '.join(kept)
        out += sentences(para)
    return out


# a seed's speaker: 'Karlos (male)', 'VO', 'Janet-Marie Patzig'; a name of up to three words, every word after the
# first capitalised, never a phrase ('he said:')
_NAME = r"[^\W\d][\w'-]*(?:\s+[A-ZА-ЯЁ][\w'-]*){0,2}(?:\s*\([^)]*\))?"
_SPEAKER = re.compile(rf'^\s*({_NAME})\s*:\s*(.+)$')


# 'A (male): "…" / B (female): "…"' or 'A: “…” B: “…”' (Sevens S3.1 P1): one seed, two lines
_PARTS = re.compile(rf'\s+/\s+|(?<=[”"])\s+(?={_NAME}\s*:\s*[“"«])')
_SILENCE = re.compile(r'\W*silence\W*', re.I)
_WRAPPED = re.compile(r'^["“„](.*)["”“]$', re.S)  # a line in straight or curly quotes; «» nest, so quotes() reads them
# a weak model's own count after a line: 'VO: "Too easy, no sport." (4 words)' (Sevens.07 S1.1 P5)
_COUNT_NOTE = re.compile(r'\s*\(\s*\d+\s*(?:words?|слов\w*)\s*\)\s*$', re.I)


def _lines(seed: str) -> list[tuple[str, str]]:
    """(what precedes it, line) per spoken line of a seed: each ' / ' part, its speaker cut off, unwrapped from its
    "…" quotes or read from its «» ones, else the text after its speaker."""
    out = []
    for part in map(str.strip, _PARTS.split(seed)):
        if not part or _SILENCE.fullmatch(part):
            continue
        m = _SPEAKER.match(part)
        head, text = (m.group(1) + ':', m.group(2).strip()) if m else ('', part)
        text = _COUNT_NOTE.sub('', text)
        if wrapped := _WRAPPED.match(text):
            out.append((head, wrapped.group(1).strip()))
        elif text.startswith('«') and (found := quotes(text)):
            out += [(head + before, line) for before, line in found]
        elif not head and (found := quotes(text)):
            out += found
        else:
            out.append((head, text))
    return out


def _blocks(scene: dict) -> list[tuple[int, str]]:
    """(panel, its block) of a scene's P-blocks; 0 for the text before the first."""
    return [(int(m[1]) if (m := P_BLOCK.match(b)) else 0, b)
            for b in re.split(r'(?=^P\d+ \[)', scene.get('scene_instructions') or '', flags=re.M)]


def panel_blocks(scene: dict, count: int) -> list[str]:
    """The scene's P-blocks when it writes one per panel, in the panels' order; else []."""
    blocks = [b for n, b in _blocks(scene) if n]
    return blocks if len(blocks) == count else []


def _seeds(scene: dict, runs: bool = False) -> list[tuple[int, str, bool]]:
    """(panel, line, voiceover) per spoken line of each panel's DIALOGUE SEED, quoted or after its speaker; with
    runs, one speaker's consecutive lines in a seed are one ('Janet: “When I had my Victim in the sights—” / Janet:
    “when I saw how easily I could—”' is one sentence, Sevens S5.1 P4)."""
    out = []
    for panel, block in _blocks(scene):
        for seed in _SEED.findall(block):
            prev = None
            for before, line in _lines(seed):
                if runs and before and before == prev:
                    out[-1] = (panel, f'{out[-1][1]} {line}', out[-1][2])
                else:
                    out.append((panel, line, bool(re.search(r'\bVO\b[^:]*:\s*$', before))))
                prev = before
    return out


def count_issues(screenplay: dict) -> list[Issue]:
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            blocks = len(P_BLOCK.findall(scene.get('scene_instructions') or ''))
            if blocks and blocks != scene.get('panel_count'):
                issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", 'scene', '',
                                    f"scene_instructions has {blocks} panel blocks but panel_count is "
                                    f"{scene.get('panel_count')}: the scene is drawn with panel_count panels and the "
                                    "rest is lost — write exactly panel_count blocks. " + SCENE_GROWS))
    return issues


def cut_issues(screenplay: dict) -> list[Issue]:
    """A panel after a scene's first whose ACTION cuts to another time: the scene has to end there."""
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for panel, block in _blocks(scene):
                action = _ACTION.search(block)
                if panel > 1 and action and (cut := _TIME_CUT.search(action[1])):
                    issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, '',
                                        f"cuts in time ('{cut[0]}'): end the scene before this panel and open a new "
                                        "scene with it. " + SCENE_GROWS))
    return issues


def crosscut_issues(screenplay: dict) -> list[Issue]:
    """Single-place scenes going back and forth between two places (a, b, a, b): a script's headings copied, not scenes."""
    scenes = [(ep.get('episode_id'), s) for ep in screenplay.get('episodes') or [] for s in ep.get('scenes') or []]

    def alternates(i: int) -> bool:
        """Scene i returns to the place of the one two before it, in the same running time."""
        (_, a), (_, b), (_, c) = scenes[i - 2:i + 1]
        return (a.get('location') == c.get('location') != b.get('location') and c.get('transition_in') != 'time_skip'
                and all(environment_kind(s) == 'single' and not detour(s) for s in (a, b, c)))

    issues, first = [], 0
    for i in range(2, len(scenes) + 1):
        if i < len(scenes) and alternates(i):
            continue
        if i - first >= 4:
            (ep, a), (_, b), (last_ep, last) = scenes[first], scenes[first + 1], scenes[i - 1]
            issues.append(Issue(f"{ep}.{a.get('scene_local_id')}", 'scene', a.get('location', ''),
                                f"scenes {ep}.{a.get('scene_local_id')} to {last_ep}.{last.get('scene_local_id')} cut back "
                                f"and forth between {a.get('location')} and {b.get('location')}: unless someone goes from "
                                "one to the other, write them as one scene, environment crosscut of both places, each "
                                "panel naming its own. " + SCENE_GROWS))
        first = i - 1
    return issues


def speaker_issues(screenplay: dict) -> list[Issue]:
    """A seed holding several lines that leaves one without its speaker: Pass 3 guesses who says it (Sevens S4.2 P9
    gave one speech in two parts, read as two voices) (`prompts.PANEL_IS_SHOT`)."""
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for panel, block in _blocks(scene)[1:]:
                for seed in _SEED.findall(block):
                    parts = [x for x in map(str.strip, _PARTS.split(seed)) if x and not _SILENCE.fullmatch(x)]
                    if len(parts) > 1 and not all(_SPEAKER.match(x) for x in parts):
                        issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, '',
                                            f"DIALOGUE SEED «{seed.strip()}» holds {len(parts)} lines without "
                                            "naming each one's speaker: write Name: “…” / Name: “…”; one person's "
                                            "speech is one part"))
    return issues


_HEADER = re.compile(r'^P\d+ \[[^|\]]*\|\s*([^|\]]*?)\s*(?:\||\])', re.M)
SCALES = frozenset({'ECU', 'CU', 'MCU', 'MS', 'WS', 'WIDE', 'MACRO'})  # a P-block's SCALE: Pass 1's scales and WIDE


def shot_issues(screenplay: dict) -> list[Issue]:
    """A P-block whose SCALE is no shot scale ('OTS' is an angle, 'dialogue' a hook), or whose seed swaps speakers
    more than SEED_TURNS times: one shot cannot play it."""
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            sid = f"{ep.get('episode_id')}.{scene.get('scene_local_id')}"
            for panel, block in _blocks(scene)[1:]:
                if (head := _HEADER.match(block)) and head[1].upper() not in SCALES:
                    issues.append(Issue(sid, panel, '', f"SCALE '{head[1]}' is no shot scale: write one of "
                                                        "ECU, CU, MCU, MS, WS; an angle goes in ACTION"))
                for seed in _SEED.findall(block):
                    parts = [x for x in map(str.strip, _PARTS.split(seed)) if x and not _SILENCE.fullmatch(x)]
                    speakers = [m[1] for x in parts if (m := _SPEAKER.match(x))]
                    if (turns := 1 + sum(a != b for a, b in zip(speakers, speakers[1:]))) > SEED_TURNS:
                        issues.append(Issue(sid, panel, '', f"DIALOGUE SEED has {turns} turns: one shot plays at most "
                                                            f"{SEED_TURNS}; give the rest panels of their own"))
    return issues


def crowded_issues(screenplay: dict) -> list[Issue]:
    """A DIALOGUE SEED with more speech than the longest clip voices at WORDS_PER_SEC (Sevens S3P13: four speeches,
    45 words, in one shot of a cafe talk): the turns take panels of their own."""
    cap, issues = round(WORDS_PER_SEC * video_max_seconds()), []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for panel, block in _blocks(scene)[1:]:
                words = sum(len(text.split()) for seed in _SEED.findall(block) for _, text in _lines(seed))
                if words > cap:
                    issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, '',
                                        f"DIALOGUE SEED holds {words} words, more than the {cap} a "
                                        f"{video_max_seconds()} s clip voices at {WORDS_PER_SEC:g} words a second: "
                                        "give the turns panels of their own (a larger panel_count)"))
    return issues


_SPOKEN_AFTER = re.compile(r'(?<=[.!?…])\s+(?=[—–]\s)')  # narration, then a dashed line in the same paragraph


def narration_spoken_issues(screenplay: dict, source: str) -> list[Issue]:
    """A seed line a speaker says that is the source's narration, not anyone's speech: a thought said aloud (Sevens
    S6.2 P6: 'You don't kill the girl you love', Frelaine's thought, spoken with Janet 3 m off). Speech the source
    reports ('Frelaine told her of his business') may be staged as a line (prompts.DIALOGUE_ADAPTATION)."""
    if not any(kind == 'line' for _, kind in beats(source)):
        return []  # a text that marks no speech (WWIMF): its narration and lines cannot be told apart
    said, told = set(), set()
    for para in _paras(source):
        # a line after narration in the same paragraph: 'Она помолчала. — Мне будет без тебя грустно.' (Seventh S6)
        head, *lines = _SPOKEN_AFTER.split(para) if para[0] not in '—–' + _OPEN else ('', para)
        for line in lines:
            said |= {s for part, spoken in _spoken_parts(line if line[0] in '—–' + _OPEN else f'— {line}')
                     if spoken for s in sentences(part)}
        # a line quoted inside narration ('She was silent for a moment. “I'll be sorry to see you go.”') is speech
        said |= {s for _, line in quotes(head) for s in sentences(line)} | {
            s for m in _QUOTED.finditer(head) for s in sentences(m[1])}
        told |= {s for s in sentences(_INLINE_QUOTE.sub(' ', head)) if not _SPEECH.search(s)}
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for panel, line, voiceover in _seeds(scene):
                lines = [x for x in sentences(line) if len(x.split()) >= 3]
                if not voiceover and lines and all(x in told and x not in said for x in lines):
                    issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, '',
                                        f"«{line}» is the source's narration, nobody's speech: a thought is a VO "
                                        "(VO: …), never said aloud"))
    return issues


# the one spoken to: '“Drive around the block very slowly,” he told the driver' (Sevens.07 S1.1 P1 gave it the driver)
_ADDRESSED = re.compile(r'\b(?:told|tells?|asked|asks?|said to|says to|whispered to|called to|сказал\w*|спросил\w*'
                        r'|велел\w*|ответил\w*)\s+(?:the |his |her |their |a )?(?!(?:he|she|он|она)\b)([^\W\d_][\w-]*)', re.I)
_PRONOUN_SEX = {'he': 'male', 'он': 'male', 'she': 'female', 'она': 'female'}
_SAY = (r'(?:sa(?:id|ys?)|ask\w*|told|tells?|repl\w*|answer\w*|whisper\w*|shout\w*|cr(?:ied|ies|y)|murmur\w*'
        r'|mutter\w*|add\w*|protest\w*|object\w*|interrupt\w*|insist\w*|began|went on|сказал\w*|спросил\w*'
        r'|ответил\w*|прошептал\w*|крикнул\w*|добавил\w*|возразил\w*|пробормотал\w*|произн\w*)')
# the pronoun saying it: 'he asked', 'сказал он'; never 'he heard her say' (Sevens.07 S3.1 P7: she says it)
_PRONOUN = re.compile(rf"\b(he|she|он|она)\s+(?:\w+ly\s+)?{_SAY}\b|\b{_SAY}\s+(he|she|он|она)\b", re.I)
_SEX_NOTE = re.compile(r'\((?:[^)]*?\b)?(female|male|жен\w*|муж\w*)', re.I)  # 'Janet (female)': female tried first


def _attributions(source: str) -> dict[str, str]:
    """Each spoken sentence of a paragraph that opens with speech → the words outside its quotes ('he told the
    driver'). A quote inside narration is left out: who the narration's pronoun is, code cannot tell."""
    out = {}
    for para in _paras(source):
        if para[0] not in '—–' + _OPEN:
            continue
        parts = _spoken_parts(para)
        said = ' '.join(part for part, spoken in parts if not spoken)
        for part in (part for part, spoken in parts if spoken):
            for s in sentences(part):
                if len(s.split()) >= 2:
                    out.setdefault(s, said)
    return out


def _sex(head: str, sex_of) -> str:
    if note := _SEX_NOTE.search(head):
        return 'female' if note[1].lower().startswith(('f', 'ж')) else 'male'
    return (sex_of(re.sub(r'\s*\([^)]*\)\s*$', '', head)) if sex_of else '') or ''


def attribution_issues(screenplay: dict, source: str, sex_of=None) -> list[Issue]:
    """A seed line the source attributes to someone else: its speaker is the one the attribution speaks to ('he told
    the driver' given to Cab-Driver), or of the other sex than its pronoun ('he asked' given to Janet, Sevens.07 S2.1
    P2). sex_of: speaker name → 'male' | 'female' | ''."""
    said, issues = _attributions(source), []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for panel, block in _blocks(scene)[1:]:
                for seed in _SEED.findall(block):
                    for part in map(str.strip, _PARTS.split(seed)):
                        if not (m := _SPEAKER.match(part)) or re.fullmatch(r'VO\b.*', m[1]):
                            continue
                        head = m[1]
                        words = {w.lower() for w in re.split(r'[\W_]+', re.sub(r'\([^)]*\)', '', head)) if len(w) > 2}
                        for s in sentences(_COUNT_NOTE.sub('', m[2])):
                            if (attribution := said.get(s)) is None:
                                continue
                            to = _ADDRESSED.search(attribution)
                            pronoun = _PRONOUN.search(_ADDRESSED.sub(' ', attribution))
                            sex = pronoun and _sex(head, sex_of)
                            if to and to[1].lower() in words:
                                why = f"the source says it to {to[1]} («{attribution.strip()}»)"
                            elif pronoun and sex and _PRONOUN_SEX[(pronoun[1] or pronoun[2]).lower()] != sex:
                                why = f"the source's «{attribution.strip()}» is not {head}"
                            else:
                                continue
                            issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, head,
                                                f"«{s}» is given to {head}, but {why}: give the line to who says "
                                                "it in the source"))
                            break
    return issues


# words any text has: a voiceover sharing only these with the source shares nothing of it
_COMMON_WORDS = frozenset({'this', 'that', 'with', 'will', 'have', 'been', 'were', 'what', 'when', 'then', 'than',
                           'there', 'here', 'into', 'your', 'they', 'them', 'their', 'from', 'just', 'only', 'very',
                           'about', 'again', 'still', 'would', 'could', 'should', 'going', 'want', 'know',
                           'knew', 'сейчас', 'теперь', 'этот',
                           'чтобы', 'только', 'когда', 'тебя', 'меня', 'него', 'неё'})


def _content(text: str) -> set[str]:
    return _stems(text) - _COMMON_WORDS


def invented_vo(line: str, source_stems: set[str]) -> bool:
    """A voiceover none of whose words the source has: a verdict of its own ('The trap snaps shut', Sevens.07 S3.1
    P12), not a thought or a narration of the source condensed (prompts.VO_FROM_SOURCE)."""
    return bool(stems := _content(line)) and not _roots(stems) & _roots(source_stems)


_ENDING = re.compile(r'(?<=\w{3})(?:ing|e?[sd]|e|[а-я]{1,2})$')


def _roots(stems: set[str]) -> set[str]:
    """The stems with and without their endings: a thought told in the third person is voiced in the first ('loved' →
    'love', 'любит' → 'люблю')."""
    return stems | {_ENDING.sub('', s) for s in stems}


def restated_vo(line: str, earlier: list[str]) -> str | None:
    """The earlier voiceover this one rephrases: over half the words of the shorter shared ('This is too easy.' / 'Too
    easy for sport.' / 'Too easy, no sport.', Sevens.07 S1 P3-P5; not 'Bull fighting.' / 'Then lion fighting.')."""
    stems = _content(line)
    return next((e for e in earlier if (shared := stems & (own := _content(e)))
                 and 2 * len(shared) > min(len(stems), len(own))), None)


def third_person_vo(line: str, text: str, sex: str) -> bool:
    """The source's narration of someone of this sex copied as it stands, 'he' and all ('He alone was responsible.',
    Prize E01); a thought retold in another's words is theirs. text: norm(source)."""
    return bool(sex) and norm(line) in text and any(
        _PRONOUN_SEX[p.lower()] == sex for p in re.findall(r'\b(?:he|she|он|она)\b', line, re.I))


def vo_issues(screenplay: dict, source: str, sex_of=None) -> list[Issue]:
    """Seed voiceovers that invent or repeat (invented_vo, restated_vo), in any scene before it, or narrate the
    episode's pov_character in the third person."""
    known, text, issues, earlier = _stems(source), norm(source), [], []
    for ep in screenplay.get('episodes') or []:
        pov = ep.get('pov_character') or ''
        sex = _sex(pov, sex_of) if pov else ''
        for scene in ep.get('scenes') or []:
            sid = f"{ep.get('episode_id')}.{scene.get('scene_local_id')}"
            for panel, line, voiceover in _seeds(scene):
                if not voiceover:
                    continue
                if invented_vo(line, known):
                    issues.append(Issue(sid, panel, 'VO', f"VO «{line}» says nothing the source says: voice the "
                                                          "source's thought or narration at this beat, in its words"))
                elif prior := restated_vo(line, earlier):
                    issues.append(Issue(sid, panel, 'VO', f"VO «{line}» restates the earlier «{prior}»: "
                                                          "voice another beat, or give this panel no voiceover"))
                elif third_person_vo(line, text, sex):
                    issues.append(Issue(sid, panel, 'VO', f"VO «{line}» is narration in the third person: if it is "
                                                          f"about {pov}, say it as {pov}'s own thought, in the first "
                                                          "person"))
                earlier.append(line)
    return issues


def _people(screenplay: dict) -> dict[str, re.Pattern]:
    """Each cast character's id or a name word no other character shares ('Janet-Marie-Patzig' → Janet, Marie,
    Patzig) and the plan never writes in lower case (a common noun: 'Cab' of 'Cab-Driver' is a cab), never inside
    another hyphenated name ('Daphne-Letter' is a prop): a role-word extra (visual_ref '') has none a panel could
    name."""
    cast = {e['character'] for ep in screenplay.get('episodes') or [] for s in ep.get('scenes') or []
            for e in (s.get('entry_state') or []) + (s.get('exit_state') or [])
            if isinstance(e, dict) and e.get('character') and e.get('visual_ref')}
    lower = set(re.findall(r'\b[^\W\d_A-ZА-ЯЁ][\w]*', ' '.join(s.get('scene_instructions') or ''
                                                               for ep in screenplay.get('episodes') or []
                                                               for s in ep.get('scenes') or [])))
    words = {c: {w for w in re.split(r'[\W_]+', c) if len(w) > 2 and w[0].isupper() and w.lower() not in lower}
             for c in cast}
    own = {c: [c, *(w for w in ws if not any(w in other for o, other in words.items() if o != c))]
           for c, ws in words.items()}
    return {c: re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, names))})(?![\w-])") for c, names in own.items()}


def presence_issues(screenplay: dict) -> list[Issue]:
    """A panel whose ACTION names a cast character the scene's entry and exit states leave out: drawn without their
    reference, in a place the scene has not got (Sevens S4.1: Janet at the cafe seen through the cab window of a
    Cab-only scene)."""
    people, issues = _people(screenplay), []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            here = {e.get('character') for e in (scene.get('entry_state') or []) + (scene.get('exit_state') or [])
                    if isinstance(e, dict)}
            for panel, block in _blocks(scene) if here else ():
                action = _ACTION.search(block)
                for who, named in people.items():
                    if panel and action and who not in here and named.search(action[1]):
                        issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, who,
                                            f"the ACTION shows {who}, who is not in the scene's entry_state or "
                                            "exit_state: a person seen from here in another place (through a window, "
                                            "across a street) makes the environment an area of both places with them "
                                            "in entry_state; else keep them out of the panel"))
    return issues


def detour_issues(screenplay: dict) -> list[Issue]:
    """Detour markup that contradicts itself: a detour_id on the present, one id under two kinds, and a scene in the
    same place as the one before it, in another timeline, called new_location (Learning E02: the lecture of the
    present EP1 went on in EP2 as a flashback of the same hall; back from Martin's home at 24 to it at 28 with no
    time_skip). The present resuming `continuous` after a detour is its own last scene's continuation, not flagged."""
    issues, kinds, prev = [], {}, None
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            sid, kind, did = f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", detour(scene), scene.get('detour_id') or ''
            where = scene.get('location', '')
            if did and not kind:
                issues.append(Issue(sid, 'scene', where, f"detour_id {did!r} on a scene of the present (detour "
                                                         f"{scene.get('detour')!r}): name the detour, or clear the id"))
            if did and kind and kinds.setdefault(did, kind) != kind:
                issues.append(Issue(sid, 'scene', where, f"detour_id {did!r} is a {kinds[did]} in an earlier scene and "
                                                         f"a {kind} here: one detour, one kind"))
            if prev and timeline(scene) != timeline(prev) and scene.get('transition_in') == 'new_location' \
                    and where and where == prev.get('location'):
                was, now = timeline(prev) or 'the present', timeline(scene) or 'the present'
                issues.append(Issue(sid, 'scene', where, f"new_location into the place of the scene before, in another "
                                                         f"timeline ({was} → {now}): the same moment is one timeline, so "
                                                         "mark both scenes alike; where the time changes, the "
                                                         "transition is time_skip"))
            prev = scene
    return issues


def coverage_issues(screenplay: dict) -> list[Issue]:
    """Lines the narrative gives a speaker ('X говорит: «…»') that no seed of the episode speaks."""
    issues = []
    for ep in screenplay.get('episodes') or []:
        spoken = ' | '.join(norm(line) for s in ep.get('scenes') or [] for _, line, _ in _seeds(s))
        words = set(spoken.split())

        def said(s: str) -> bool:
            return s in spoken or len(w := s.split()) >= _NEAR_WORDS and sum(x in words for x in w) >= _NEAR * len(w)

        # voiceover is capped at a few words: one that opens a line speaks it, the panel shows the rest; a kept
        # thought ('Алиса думает: «…»') is voiced by a VO condensing it (`_echoes`)
        voiceover = [line for s in ep.get('scenes') or [] for _, line, is_vo in _seeds(s) if is_vo]
        vo = [v for line in voiceover if len((v := norm(line)).split()) >= _VO_WORDS]
        kept = [line for before, line in quotes(ep.get('rewritten_condensed_narrative') or '')
                if before.rstrip().endswith(':')]
        missing = [line for line in kept if (lines := sentences(line))
                   and 2 * sum(map(said, lines)) < len(lines)  # most of it unspoken
                   and not any(norm(line).startswith(v) for v in vo)
                   and not any(_echoes(v, line) for v in voiceover)]
        if missing:
            issues.append(Issue(f"{ep.get('episode_id')}.*", 'episode', '',
                                f"{len(missing)} line(s) rewritten_condensed_narrative keeps have no DIALOGUE SEED: "
                                + ' '.join(f'«{m}»' for m in missing[:_LISTED])
                                + " — give each a panel's DIALOGUE SEED (a question with its answer; take a larger "
                                  "panel_count or split the scene when it is full), or drop it from the narrative "
                                  "as a whole minor beat"))
    return issues


def fragment_issues(screenplay: dict, source: str) -> list[Issue]:
    """A spoken seed sentence that is the start of a longer source sentence: cut mid-sentence. Voiceover is exempt
    (the style caps it at a few words)."""
    whole = source_sentences(source)
    known = set(whole)
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for panel, line, voiceover in _seeds(scene, runs=True):
                for s in () if voiceover else sentences(line):
                    if len(s.split()) < 2 or s in known:
                        continue
                    full = next((w for w in whole if w.startswith(s + ' ') and len(rest := w[len(s):].split()) >= _REST
                                 and not _WHOLE_BEFORE.fullmatch(rest[0])), None)
                    if full and full not in norm(line):  # a seed that goes on with the rest only repunctuates
                        issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", panel, '',
                                            f"DIALOGUE SEED «{line}» stops mid-sentence; the source goes on: «{full}» — "
                                            "keep the whole sentence, condense it into one complete sentence, or "
                                            "drop the beat"))
    return issues


_TOLD_WORDS = 5  # a paragraph this long found in the plan's raw_narrative marks how far it got ('— Да.' is anywhere)
_TAIL = 0.1  # an unadapted tail shorter than this share of the text is a dropped detail, not a lost act
_MATCH, _MATCH_STEMS, _STEM, _STEM_MIN = 0.6, 2, 6, 4  # a seed voices a beat holding this share of its word stems
_EXCERPT = 14  # words of a lost beat quoted in its issue
_AFTER = 2  # unvoiced beats after the last voiced one that place the plan's end there; one is a dropped minor line


def _paras(source: str) -> list[str]:
    return [p for p in map(str.strip, source.splitlines()) if p]


def _stems(text: str, n: int = _STEM) -> set[str]:
    return {w[:n] for w in norm(text).split() if len(w) >= _STEM_MIN}


# narration that is a character's mind (prompts.NARRATIVE_KEPT): Sevens S4 'How could he be proud of this one?', 'It's
# too easy, he told himself' were lost while every quoted line was voiced
_THINKS = re.compile(r'\b(?:thought|wonder(?:ed|s|ing)?|(?:told|asked) (?:him|her|them)sel(?:f|ves)|(?:по)?думал\w*'
                     r'|сказал\w* себе|спросил\w* себя)\b', re.I)
_INLINE_QUOTE = re.compile(r'[“"„«][^”"“»]*[”"“»]')


def _kind(para: str) -> str | None:
    """'line' for a paragraph someone speaks ('— …' or opening “…”), 'thought' for one they think: opening «…», or
    narration asking a question or naming the thinking outside its quotes; None for narration, shown not voiced."""
    if para[0] in '—–' + _OPEN:
        return 'line'
    bare = _INLINE_QUOTE.sub('', para)
    return 'thought' if para[0] == '«' or '?' in bare or _THINKS.search(bare) else None


def beats(source: str) -> list[tuple[int, str]]:
    """(paragraph index, kind) of each paragraph someone speaks or thinks (`_kind`): the story the panels must
    carry."""
    return [(i, kind) for i, p in enumerate(_paras(source)) if (kind := _kind(p))]


def _echo(stems: set[str], text_stems: set[str]) -> float:
    """The share of a seed line's word stems a text holds, 0 below _MATCH_STEMS shared."""
    shared = len(stems & text_stems)
    return shared / len(stems) if shared >= _MATCH_STEMS else 0.0


def _echoes(line: str, text: str) -> bool:
    """A seed line that condenses the text: most of its word stems are the text's."""
    return _echo(_stems(line), _stems(text)) >= _MATCH


def _voiced(screenplay: dict, source: str) -> set[int]:
    """Paragraph indices of the beats some DIALOGUE SEED voices: a whole source sentence of it, or most word stems of
    a seed line (a voiceover condenses a thought). Each seed line voices one beat, the one it matches best: whole
    sentences over stems, more of the line's words in them, then a beat not voiced yet, then the earlier."""
    paras = _paras(source)
    found = {i: (_stems(paras[i]), set(source_sentences(paras[i]))) for i, _ in beats(source)}
    voiced = set()
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            for _, line, _ in _seeds(scene):
                said, stems = set(sentences(line)), _stems(line)
                score = {i: 1.0 if said & whole else _echo(stems, own) for i, (own, whole) in found.items()}
                # 'Janet. I love you.' voices '“Janet,” he said. “I love you.”', not an earlier '“Janet.”'
                words = {i: sum(len(s.split()) for s in said & whole) for i, (_, whole) in found.items()}
                if best := [i for i, x in score.items() if x >= _MATCH]:
                    voiced.add(max(best, key=lambda i: (score[i], words[i], i not in voiced, -i)))
    return voiced


def _told(screenplay: dict, source: str) -> tuple[list[str], int]:
    """The source's paragraphs and the index of the last one the plan adapts (-1: none). Its panels say how far it
    gets: the last beat a seed voices, when _AFTER or more beats the panels never voice follow it; else its raw_narrative, which
    a weak model copies whole while its scenes stop halfway."""
    paras = _paras(source)
    told = norm(' '.join(e.get('raw_narrative') or '' for e in screenplay.get('episodes') or []))
    raw = max((i for i, p in enumerate(paras) if len((n := norm(p)).split()) >= _TOLD_WORDS and n in told), default=-1)
    voiced = _voiced(screenplay, source)
    last = max(voiced, default=-1)
    if voiced and sum(i > last for i, _ in beats(source)) >= _AFTER:
        return paras, last
    return paras, max(raw, last)


def reach(screenplay: dict | None, source: str) -> int:
    """How far into the text the plan gets: the index of the last paragraph it adapts, -1 when none."""
    return _told(screenplay or {}, source)[1]


def uncovered(screenplay: dict, source: str) -> str:
    """The text after the last paragraph the plan adapts, '' when it gets to the end or nothing places it (a
    raw_narrative not copied from the text, no seed voicing a beat)."""
    paras, last = _told(screenplay, source)
    rest = paras[last + 1:]
    return '\n\n'.join(rest) if last >= 0 and sum(map(len, rest)) > _TAIL * len(source) else ''


def voiced(screenplay: dict | None, source: str) -> int:
    """How many of the text's spoken and thought paragraphs the plan's panels voice."""
    return len(_voiced(screenplay or {}, source))


def _lost(screenplay: dict, source: str, keep: float) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """(beats up to where the plan gets, those no seed voices when they are more than 1 - keep of them, else [])."""
    last = reach(screenplay, source)
    found = [(i, kind) for i, kind in beats(source) if last < 0 or i <= last]
    voiced = _voiced(screenplay, source)
    lost = [(i, kind) for i, kind in found if i not in voiced]
    return found, lost if len(lost) > (1 - keep) * len(found) else []


def _beat_issue(paras: list[str], i: int, kind: str) -> Issue:
    words = paras[i].split()
    excerpt = ' '.join(words[:_EXCERPT]).strip('«»"“”') + (' …' if len(words) > _EXCERPT else '')
    how = ("give it a DIALOGUE SEED quoting it" if kind == 'line' else
           "voice it in a panel's DIALOGUE SEED as a VO condensing it to its point in one short whole sentence")
    return Issue('*', 'text', '', f"no panel voices the {'spoken line' if kind == 'line' else 'thought'} «{excerpt}» — "
                                  f"{how} and keep it in rewritten_condensed_narrative, or drop it whole only if it "
                                  "is a minor beat")


def beat_issues(screenplay: dict, source: str, episodes_count: int | None = None,
                keep: float = KEEP_BEATS) -> list[Issue]:
    """Up to where the plan gets (the rest is a continuation's), the spoken and thought paragraphs no seed voices,
    one issue each, when fewer than `keep` of them (`prompts.keep_beats`) are voiced: a condensed narrative squeezed
    to a summary loses the
    story while every check against it passes. Too few panels for them is an issue of its own: grow the scenes."""
    found, lost = _lost(screenplay, source, keep)
    if not lost:
        return []
    need = math.ceil(len(found) * keep)
    panels = sum(s.get('panel_count') or 0 for e in screenplay.get('episodes') or [] for s in e.get('scenes') or [])
    budget = [Issue('*', 'plan', '', f"{panels} panels for {len(found)} spoken and thought paragraphs of the text: "
                                     f"voice at least {need} of them, never squeezing the text into fewer panels"
                                     f"{f' (episodes configured: {episodes_count})' if episodes_count else ''}. "
                                     + SCENE_GROWS)] if panels < need else []
    paras = _paras(source)
    return budget + [_beat_issue(paras, i, kind) for i, kind in lost]


def episode_beat_issues(screenplay: dict, source: str, n: int, keep: float = KEEP_BEATS) -> list[Issue]:
    """The plan's lost beats (`beat_issues`) that fall to its episode at index n: a beat belongs to the first episode
    whose panels get past it."""
    _, lost = _lost(screenplay, source, keep)
    ends = [max(_voiced({'episodes': [e]}, source), default=-1) for e in screenplay.get('episodes') or []]
    paras = _paras(source)
    return [_beat_issue(paras, i, kind) for i, kind in lost
            if next((j for j, end in enumerate(ends) if end >= i), None) == n]


def last_line(source: str, words: int = 12) -> str:
    """The text's last sentence, its last few words when long: what the plan's last episode must reach."""
    tail = (_SENTENCE.split(source.strip()) or [''])[-1].split()
    return ('… ' if len(tail) > words else '') + ' '.join(tail[-words:])


def last_told(screenplay: dict, source: str) -> str:
    paras, last = _told(screenplay, source)
    return paras[last] if last >= 0 else ''


def form_issues(screenplay: dict | None, source: str, sex_of=None) -> list[Issue]:
    """What a plan gets wrong in the panels it has: P-blocks, time cuts in a scene, a crosscut in pieces, detour markup, unnamed speakers,
    people outside their scene, a seed too long for a clip, narration said aloud, unspoken kept lines, cut seeds,
    a line given to the wrong speaker, an invented or repeated voiceover."""
    plan = screenplay or {}
    return (count_issues(plan) + cut_issues(plan) + crosscut_issues(plan) + detour_issues(plan) + speaker_issues(plan) + shot_issues(plan) + presence_issues(plan)
            + crowded_issues(plan) + narration_spoken_issues(plan, source) + coverage_issues(plan)
            + fragment_issues(plan, source) + attribution_issues(plan, source, sex_of) + vo_issues(plan, source, sex_of))


def plan_issues(screenplay: dict | None, source: str, episodes_count: int | None = None,
                keep: float = KEEP_BEATS, sex_of=None) -> list[Issue]:
    return form_issues(screenplay, source, sex_of) + beat_issues(screenplay or {}, source, episodes_count, keep)


def better(new: dict | None, old: dict | None, source: str, new_other: int, old_other: int) -> bool:
    """A retry or rewrite is taken when it gets as far into the text, voices as many of its beats and has no more
    other issues (`new_other`: form and continuity issues), and is ahead on one: fewer issues by adapting less of the
    text is no fix, and more beat issues from getting further is no loss."""
    ahead = (reach(new, source), voiced(new, source), -new_other)
    behind = (reach(old, source), voiced(old, source), -old_other)
    return bool(new) and all(x >= y for x, y in zip(ahead, behind)) and ahead != behind


# a sentence that reports speech: its content may be staged as the speaker's line (prompts.DIALOGUE_ADAPTATION)
_SPEECH = re.compile(r'\b(?:t[oe]ll|told|sa(?:y|ys|id)|ask|explain|shout|yell|scream|cr(?:y|ied|ies)|call|whisper'
                     r'|murmur|mutter|warn|promis|invit|insist|admit|confess|repl|answer|announc|beg|plead|order|swore|swear'
                     r'|сказа|говор|рассказ|сообщ|объясн|спрос|крикн|крич|закрич|кричал|орал|шепт|прошепт|бормот|ответ'
                     r'|позва|приглас|приглаш|окликн|предупред|пообещ|призна|умоля|приказ|поклял)', re.I)
_UNSAID = re.compile(r'\b(?:something|anything|words?|in (?:english|spanish|french|german|italian|russian|chinese|\w+ish)'
                     r'|что-то|что-нибудь|по-\w+|неразборчиво|невнятно)\b', re.I)
_BARK_WORDS = 4  # an unspecified cry staged as a line: this many words at most, no new fact
# a staged line reports a sentence holding this share of its stems, cut short: 'There's a jewel' ~ 'there was a jewel'
_REPORTED, _REPORTED_STEM = 0.6, 5
_WHEN = frozenset({'today', 'tonig', 'tomor', 'yeste', 'сегод', 'завтр', 'вчера'})  # the speaker's now, never in reported speech


def reported(line: str, said: list[str]) -> bool:
    """A line staging speech the source reports ('they told me there was a small, dark jewel inside my skull' →
    'There's a jewel inside your skull'): most of its words in a reporting sentence; or a short cry for speech it
    leaves unsaid ('his wife ran in, shouting something in Spanish' → 'Carlos! No!'). `said`: reporting sentences."""
    stems = _stems(line, _REPORTED_STEM) - _WHEN
    cry = all(p.rstrip().endswith('!') for p in _SENTENCE.split(line.strip()) if p.strip())
    if cry and len(norm(line).split()) <= _BARK_WORDS and any(_UNSAID.search(s) for s in said):
        return True
    return bool(stems) and any(len(stems & _stems(s, _REPORTED_STEM)) >= _REPORTED * len(stems) for s in said)


def added_lines(draft: dict, episode: dict, source: str) -> list[str]:
    """Spoken lines the rewrite has that neither the draft's seeds nor the source has: invented by the editor. A
    voiceover condenses a thought into a few words of its own, so it is never one; nor is speech the source reports,
    staged as the line it reports, or a spoken line condensed (reported)."""
    had = {s for scene in draft.get('scenes') or [] for _, line, _ in _seeds(scene) for s in sentences(line)}
    sents = source_sentences(source)
    text = ' | '.join(sents)
    said = [s for s in sents if _SPEECH.search(s)] + [
        s for para in _paras(source) if _kind(para) == 'line' for s in sentences(para)]
    return [line for scene in episode.get('scenes') or [] for _, line, vo in _seeds(scene)
            if not vo and any(s not in had and s not in text for s in sentences(line)) and not reported(line, said)]


def block(issues: list[Issue]) -> str:
    return ('SCRIPT ERRORS in your previous answer — fix every one:\n' + '\n'.join(f'- {i}' for i in issues)
            if issues else '')
