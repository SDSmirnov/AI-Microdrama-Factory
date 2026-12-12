"""Checks on the episode plan that code can see and a weak model gets wrong: a scene whose P-blocks are not its
panel_count (the scene passes write exactly panel_count panels, so the rest is lost), a line the episode's
rewritten_condensed_narrative keeps that no DIALOGUE SEED speaks, and a seed cut off mid-sentence. The script editor
must not add lines: `added_lines` finds one neither the draft nor the source has."""
import re

from lib.studio.ledger import Issue

_P_BLOCK = re.compile(r'^P(\d+) \[', re.M)
_SEED = re.compile(r'DIALOGUE SEED:([^\n]*)')
_SENTENCE = re.compile(r'(?<=[.!?…])\s+')
_DASH = re.compile(r'\s+[—–]\s+')
_REST = 2  # words a source sentence must go on past a seed for the seed to be a cut fragment
# a cut before a relative or a joined clause leaves a whole sentence: 'нож мясника[, который вы одолжите на кухне]'
_VO_WORDS = 3  # a voiceover this long that opens a narrative line speaks it
_WHOLE_BEFORE = re.compile(r'(котор\w*|и|а|но|which|who|whom|whose|that|and|but)\b')
_NEAR, _NEAR_WORDS = 0.8, 6  # a long narrative sentence whose words the seeds keep this much is spoken
_LISTED = 8  # missing lines named in one issue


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


def source_sentences(source: str) -> list[str]:
    """The source's sentences, a dialogue paragraph without its attributions: '— Сначала, — сказал он, — мы выпьем
    мартини.' → 'сначала мы выпьем мартини'. A lowercase part after a spoken one is the attribution; narration that
    follows it stays (more text only makes the checks lenient)."""
    out = []
    for para in filter(None, map(str.strip, source.splitlines())):
        if para[0] in '—–':
            kept, spoken = [], False
            for part in _DASH.split(para.lstrip('—– ')):
                attribution = spoken and part[:1].islower()
                if not attribution:
                    kept.append(part)
                elif kept and part.rstrip()[-1:] in '.!?…':  # 'сказал он.' ended the sentence its line began
                    kept[-1] = kept[-1].rstrip(' ,—') + '.'
                spoken = not attribution and part.rstrip()[-1:] in ',!?…—'
            para = ' '.join(kept)
        out += sentences(para)
    return out


# an unquoted seed's speaker: 'Karlos (male): Готов', 'VO: …'; a word then a colon, never a phrase
_SPEAKER = re.compile(r'^\s*([^\W\d][\w-]*(?:\s*\([^)]*\))?)\s*:\s*(.+)$')


def _lines(seed: str) -> list[tuple[str, str]]:
    """(what precedes it, line) per spoken line of a seed: its «» quotes, else the text after its speaker."""
    if found := quotes(seed):
        return found
    if re.fullmatch(r'\W*silence\W*', seed.strip(), re.I):
        return []
    m = _SPEAKER.match(seed)
    return [(m.group(1) + ':', m.group(2).strip())] if m else [('', seed.strip())] if seed.strip() else []


def _seeds(scene: dict) -> list[tuple[int, str, bool]]:
    """(panel, line, voiceover) per spoken line of each panel's DIALOGUE SEED, quoted or after its speaker."""
    out = []
    for block in re.split(r'(?=^P\d+ \[)', scene.get('scene_instructions') or '', flags=re.M):
        panel = int(m.group(1)) if (m := _P_BLOCK.match(block)) else 0
        for seed in _SEED.findall(block):
            out += [(panel, line, bool(re.search(r'\bVO\b[^:]*:\s*$', before))) for before, line in _lines(seed)]
    return out


def count_issues(screenplay: dict) -> list[Issue]:
    issues = []
    for ep in screenplay.get('episodes') or []:
        for scene in ep.get('scenes') or []:
            blocks = len(_P_BLOCK.findall(scene.get('scene_instructions') or ''))
            if blocks and blocks != scene.get('panel_count'):
                issues.append(Issue(f"{ep.get('episode_id')}.{scene.get('scene_local_id')}", 'scene', '',
                                    f"scene_instructions has {blocks} panel blocks but panel_count is "
                                    f"{scene.get('panel_count')}: the scene is drawn with panel_count panels and the "
                                    "rest is lost — write exactly panel_count blocks, or take a larger panel_count "
                                    "option, or split the scene"))
    return issues


def coverage_issues(screenplay: dict) -> list[Issue]:
    """Lines the narrative gives a speaker ('X говорит: «…»') that no seed of the episode speaks."""
    issues = []
    for ep in screenplay.get('episodes') or []:
        spoken = ' | '.join(norm(line) for s in ep.get('scenes') or [] for _, line, _ in _seeds(s))
        words = set(spoken.split())

        def said(s: str) -> bool:
            return s in spoken or len(w := s.split()) >= _NEAR_WORDS and sum(x in words for x in w) >= _NEAR * len(w)

        # voiceover is capped at a few words: one that opens a line speaks it, the panel shows the rest
        vo = [v for s in ep.get('scenes') or [] for _, line, is_vo in _seeds(s) if is_vo
              and len((v := norm(line)).split()) >= _VO_WORDS]
        kept = [line for before, line in quotes(ep.get('rewritten_condensed_narrative') or '')
                if before.rstrip().endswith(':')]
        missing = [line for line in kept if (lines := sentences(line))
                   and 2 * sum(map(said, lines)) < len(lines)  # most of it unspoken
                   and not any(norm(line).startswith(v) for v in vo)]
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


def _told(screenplay: dict, source: str) -> tuple[list[str], int]:
    """The source's paragraphs and the index of the last long one the episodes' raw_narrative holds (-1: none)."""
    paras = [p for p in map(str.strip, source.splitlines()) if p]
    told = norm(' '.join(e.get('raw_narrative') or '' for e in screenplay.get('episodes') or []))
    return paras, max((i for i, p in enumerate(paras) if len((n := norm(p)).split()) >= _TOLD_WORDS and n in told),
                      default=-1)


def reach(screenplay: dict | None, source: str) -> int:
    """How far into the text the plan gets: the index of the last long paragraph it holds, -1 when none."""
    return _told(screenplay or {}, source)[1]


def uncovered(screenplay: dict, source: str) -> str:
    """The text after the last paragraph the plan adapts, '' when it gets to the end or nothing places it (a
    raw_narrative not copied from the text)."""
    paras, last = _told(screenplay, source)
    rest = paras[last + 1:]
    return '\n\n'.join(rest) if last >= 0 and sum(map(len, rest)) > _TAIL * len(source) else ''


def last_line(source: str, words: int = 12) -> str:
    """The text's last sentence, its last few words when long: what the plan's last episode must reach."""
    tail = (_SENTENCE.split(source.strip()) or [''])[-1].split()
    return ('… ' if len(tail) > words else '') + ' '.join(tail[-words:])


def last_told(screenplay: dict, source: str) -> str:
    paras, last = _told(screenplay, source)
    return paras[last] if last >= 0 else ''


def plan_issues(screenplay: dict | None, source: str) -> list[Issue]:
    return count_issues(screenplay or {}) + coverage_issues(screenplay or {}) + fragment_issues(screenplay or {}, source)


def added_lines(draft: dict, episode: dict, source: str) -> list[str]:
    """Spoken lines the rewrite has that neither the draft's seeds nor the source has: invented by the editor."""
    had = {s for scene in draft.get('scenes') or [] for _, line, _ in _seeds(scene) for s in sentences(line)}
    text = ' | '.join(source_sentences(source))
    return [line for scene in episode.get('scenes') or [] for _, line, _ in _seeds(scene)
            if any(s not in had and s not in text for s in sentences(line))]


def block(issues: list[Issue]) -> str:
    return ('SCRIPT ERRORS in your previous answer — fix every one:\n' + '\n'.join(f'- {i}' for i in issues)
            if issues else '')
