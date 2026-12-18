"""Checks on the episode plan that code can see and a weak model gets wrong: a scene whose P-blocks are not its
panel_count (the scene passes write exactly panel_count panels, so the rest is lost), a line the episode's
rewritten_condensed_narrative keeps that no DIALOGUE SEED speaks, a seed cut off mid-sentence, a time cut inside a
scene, and a source line or
thought no panel voices (a narrative squeezed to a summary passes every check against itself: `beat_issues`). The script editor
must not add lines: `added_lines` finds one neither the draft nor the source has."""
import math
import re

from lib.core.prompts import KEEP_BEATS, SCENE_GROWS
from lib.studio.ledger import Issue

P_BLOCK = re.compile(r'^P(\d+) \[', re.M)
_SEED = re.compile(r'DIALOGUE SEED:([^\n]*)')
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
_TIME_CUT = re.compile(r'\bCUT TO\b|\b(?:a|some) later (?:time|day|date)\b|'
                       r'\b(?:hours|days|weeks|months|years|an hour|a day|a week|a month|a year) later\b', re.I)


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


# an unquoted seed's speaker: 'Karlos (male): Готов', 'VO: …'; a word then a colon, never a phrase
_SPEAKER = re.compile(r'^\s*([^\W\d][\w-]*(?:\s*\([^)]*\))?)\s*:\s*(.+)$')


# 'A (male): "…" / B (female): "…"' or 'A: “…” B: “…”' (Sevens S3.1 P1): one seed, two lines
_PARTS = re.compile(r'\s+/\s+|(?<=[”"])\s+(?=[^\W\d][\w-]*(?:\s*\([^)]*\))?\s*:\s*[“"«])')
_WRAPPED = re.compile(r'^["“„](.*)["”“]$', re.S)  # a line in straight or curly quotes; «» nest, so quotes() reads them


def _lines(seed: str) -> list[tuple[str, str]]:
    """(what precedes it, line) per spoken line of a seed: each ' / ' part, its speaker cut off, unwrapped from its
    "…" quotes or read from its «» ones, else the text after its speaker."""
    out = []
    for part in map(str.strip, _PARTS.split(seed)):
        if not part or re.fullmatch(r'\W*silence\W*', part, re.I):
            continue
        m = _SPEAKER.match(part)
        head, text = (m.group(1) + ':', m.group(2).strip()) if m else ('', part)
        if wrapped := _WRAPPED.match(text):
            out.append((head, wrapped.group(1).strip()))
        elif text.startswith('«') and (found := quotes(text)):
            out += [(head + before, line) for before, line in found]
        elif not head and (found := quotes(text)):
            out += found
        else:
            out.append((head, text))
    return out


def _seeds(scene: dict) -> list[tuple[int, str, bool]]:
    """(panel, line, voiceover) per spoken line of each panel's DIALOGUE SEED, quoted or after its speaker."""
    out = []
    for block in re.split(r'(?=^P\d+ \[)', scene.get('scene_instructions') or '', flags=re.M):
        panel = int(m.group(1)) if (m := P_BLOCK.match(block)) else 0
        for seed in _SEED.findall(block):
            out += [(panel, line, bool(re.search(r'\bVO\b[^:]*:\s*$', before))) for before, line in _lines(seed)]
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
            for block in re.split(r'(?=^P\d+ \[)', scene.get('scene_instructions') or '', flags=re.M):
                m = P_BLOCK.match(block)
                action = re.search(r'ACTION:([^\n]*)', block)
                if m and int(m[1]) > 1 and action and (cut := _TIME_CUT.search(action[1])):
                    issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", int(m[1]), '',
                                        f"cuts in time ('{cut[0]}'): end the scene before this panel and open a new "
                                        "scene with it. " + SCENE_GROWS))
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
            for panel, line, voiceover in _seeds(scene):
                for s in () if voiceover else sentences(line):
                    if len(s.split()) < 2 or s in known:
                        continue
                    full = next((w for w in whole if w.startswith(s + ' ') and len(rest := w[len(s):].split()) >= _REST
                                 and not _WHOLE_BEFORE.fullmatch(rest[0])), None)
                    if full:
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


def beats(source: str) -> list[tuple[int, str]]:
    """(paragraph index, kind) of each paragraph someone speaks ('— …' or opening “…”: 'line') or thinks (opening
    «…»: 'thought'): the story the panels must carry. Narration between them is shown, not voiced."""
    return [(i, 'thought' if p[0] == '«' else 'line') for i, p in enumerate(_paras(source)) if p[0] in '—–«' + _OPEN]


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
           "give it a panel whose DIALOGUE SEED is a VO condensing it to its point in 4–5 words")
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


def form_issues(screenplay: dict | None, source: str) -> list[Issue]:
    """What a plan gets wrong in the panels it has: P-blocks, time cuts in a scene, unspoken kept lines, cut seeds."""
    return (count_issues(screenplay or {}) + cut_issues(screenplay or {}) + coverage_issues(screenplay or {})
            + fragment_issues(screenplay or {}, source))


def plan_issues(screenplay: dict | None, source: str, episodes_count: int | None = None,
                keep: float = KEEP_BEATS) -> list[Issue]:
    return form_issues(screenplay, source) + beat_issues(screenplay or {}, source, episodes_count, keep)


def better(new: dict | None, old: dict | None, source: str, new_other: int, old_other: int) -> bool:
    """A retry or rewrite is taken when it gets as far into the text, voices as many of its beats and has no more
    other issues (`new_other`: form and continuity issues), and is ahead on one: fewer issues by adapting less of the
    text is no fix, and more beat issues from getting further is no loss."""
    ahead = (reach(new, source), voiced(new, source), -new_other)
    behind = (reach(old, source), voiced(old, source), -old_other)
    return bool(new) and all(x >= y for x, y in zip(ahead, behind)) and ahead != behind


# a sentence that reports speech: its content may be staged as the speaker's line (prompts.DIALOGUE_ADAPTATION)
_SPEECH = re.compile(r'\b(?:t[oe]ll|told|sa(?:y|ys|id)|ask|explain|shout|yell|scream|cr(?:y|ied|ies)|call|whisper'
                     r'|murmur|mutter|warn|promis|insist|admit|confess|repl|answer|announc|beg|plead|order|swore|swear'
                     r'|сказа|говор|рассказ|сообщ|объясн|спрос|крикн|крич|закрич|кричал|орал|шепт|прошепт|бормот|ответ'
                     r'|позва|окликн|предупред|пообещ|призна|умоля|приказ|поклял)', re.I)
_UNSAID = re.compile(r'\b(?:something|anything|words?|in (?:english|spanish|french|german|italian|russian|chinese|\w+ish)'
                     r'|что-то|что-нибудь|по-\w+|неразборчиво|невнятно)\b', re.I)
_BARK_WORDS = 4  # an unspecified cry staged as a line: this many words at most, no new fact
# a staged line reports a sentence holding this share of its stems, cut short: 'There's a jewel' ~ 'there was a jewel'
_REPORTED, _REPORTED_STEM = 0.6, 5


def reported(line: str, said: list[str]) -> bool:
    """A line staging speech the source reports ('they told me there was a small, dark jewel inside my skull' →
    'There's a jewel inside your skull'): most of its words in a reporting sentence; or a short cry for speech it
    leaves unsaid ('his wife ran in, shouting something in Spanish' → 'Carlos! No!'). `said`: reporting sentences."""
    stems = _stems(line, _REPORTED_STEM)
    cry = all(p.rstrip().endswith('!') for p in _SENTENCE.split(line.strip()) if p.strip())
    if cry and len(norm(line).split()) <= _BARK_WORDS and any(_UNSAID.search(s) for s in said):
        return True
    return bool(stems) and any(len(stems & _stems(s, _REPORTED_STEM)) >= _REPORTED * len(stems) for s in said)


def added_lines(draft: dict, episode: dict, source: str) -> list[str]:
    """Spoken lines the rewrite has that neither the draft's seeds nor the source has: invented by the editor. A
    voiceover condenses a thought into a few words of its own, so it is never one; nor is speech the source reports,
    staged as the line it reports (reported)."""
    had = {s for scene in draft.get('scenes') or [] for _, line, _ in _seeds(scene) for s in sentences(line)}
    sents = source_sentences(source)
    text = ' | '.join(sents)
    said = [s for s in sents if _SPEECH.search(s)]
    return [line for scene in episode.get('scenes') or [] for _, line, vo in _seeds(scene)
            if not vo and any(s not in had and s not in text for s in sentences(line)) and not reported(line, said)]


def block(issues: list[Issue]) -> str:
    return ('SCRIPT ERRORS in your previous answer — fix every one:\n' + '\n'.join(f'- {i}' for i in issues)
            if issues else '')
