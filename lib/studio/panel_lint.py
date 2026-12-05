"""Deterministic checks of Pass 2 / Pass 3 output against rules the prompts mark as HARD FAILURE."""
import re

from lib.studio.ledger import Issue

VOICE_CHARS_PER_SEC = 24  # screenplay.md VOICE BUDGET

# a single tear is allowed (motion_dynamics.md)
_FLUIDS = re.compile(
    r"\b(?:tears\s+(?:well|stream|roll|run|fill|glint|brim|spill|pool|stand)\w*|tear[- ](?:tracks?|streaked|film)|teary"
    r"|eyes\s+(?:brim|glisten|well|moisten)\w*|(?:wet|glistening|glassy)\s+(?:film|sheen)"
    r"|glisten\w*\s+(?:eyes|cheeks?|skin|lashes|with\s+moisture)|(?:eye)?lash(?:es)?\s+glisten\w*"
    r"|moisture\s+(?:pool|glint|stand)\w*|wet\s+(?:lower\s+|upper\s+)?(?:eye)?lash\w*"
    r"|sweat(?:s|ing|y|ed|-soaked|-slick)?|saliva|drool\w*|spittle"
    r"|visible\s+(?:breath|exhale)|breath\s+(?:cloud|vapou?r|dissipates)|(?:wisp|fog)\s+of\s+breath"
    r"|(?:vapou?r|steam|condensation)\s+from\s+(?:his|her|their|the)?\s*(?:nose|mouth|lips))\b", re.I)
_TO_CAMERA = re.compile(r"\b(?:toward|towards|away\s+from)\s+(?:the\s+)?(?:camera|lens|viewer)\b", re.I)
_SPEAKER = re.compile(r"^[^:\n]{1,40}:\s*", re.M)
_DESTINATION = re.compile(r'\b(?:to|toward|towards|into|onto)\s+(?:the\s+)?\[([a-z0-9-]+)\]')
_POSTURE = re.compile(r'\b(?:sits?|sitting|sat|kneel\w*|knelt|crouch\w*|(?:lies?|lay)\s+down|stands?\s+up'
                      r'|(?:rises?|gets?\s+up)\s+(?:from|off|to)\b)', re.I)
_POSTURE_DONE = re.compile(rf'{_POSTURE.pattern}|\b(?:seated|kneeling|crouching|lowers?\s+(?:him|her|them)sel\w+'
                           r'|sinks?\s+(?:down|onto|into))\b', re.I)
# below an ECU's frame: the video model pulls back to show them
_BELOW_CHIN = re.compile(r'\b(?:shoulders?|arms?|hands?|fingers?|knuckles?|wrists?|elbows?|chest|ribcage|ribs|torso'
                         r'|waist|hips?|legs?|knees?|feet|foot|weight\s+(?:shifts?|transfers?))\b', re.I)
_OUT_OF_FRAME = re.compile(r'\b(?:below|beyond|outside|out of|off)[ -](?:the\s+)?(?:\w+\s+)?frame\b', re.I)
# 6-letter stems absorb inflection; 5 matched 'отвратителен' to 'отвращением'
_SOURCE_SHARE, _STEM = 0.75, 6


def _stems(text: str) -> list[str]:
    return [w[:_STEM] for w in re.findall(r'\w+', text.lower().replace('ё', 'е')) if len(w) >= 3]


def invented_lines(dialogue: str, source: str) -> list[str]:
    """Dialogue lines (speaker tags dropped) whose word stems are mostly missing from the source."""
    known = set(_stems(source))
    return [line for raw in (dialogue or '').splitlines() if (stems := _stems(line := _SPEAKER.sub('', raw).strip()))
            and sum(s in known for s in stems) / len(stems) < _SOURCE_SHARE]


def _found(pattern: re.Pattern, text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in pattern.finditer(text or '')})


def _by_index(p1a: dict | None) -> dict:
    return {p.get('panel_index'): p for p in (p1a or {}).get('panels', [])}


def _actor_line(name: str, text: str) -> bool:
    return bool(re.search(rf'^{re.escape(name)}(?:-[\w-]+)?\s*:', text, re.M))  # 'Evelin-Exposed-Corset:' too


def _setup(panel: dict) -> tuple:
    dr = panel.get('drama_requirements') or {}
    return dr.get('shot_scale'), dr.get('camera_angle'), (dr.get('focus_priority') or {}).get('primary_target')


def architecture_issues(p1: dict | None, scene_id) -> list[Issue]:
    """Pass 1: adjacent panels with one shot scale, angle and primary focus are a jump cut."""
    panels = (p1 or {}).get('panels', [])
    return [Issue(scene_id, b.get('panel_index'), '', f"repeats panel {a.get('panel_index')}'s shot scale, angle and "
                                                      "focus: change the scale, angle or subject")
            for a, b in zip(panels, panels[1:]) if all(setup := _setup(a)) and setup == _setup(b)]


def visual_issues(p2: dict | None, p1a: dict | None, scene_id,
                  frames: dict[int, tuple[str | None, set[str]]] | None = None) -> list[Issue]:
    """Pass 2: forbidden fluids in visual_start/visual_end; an ACTOR line for someone Pass 1A put out of frame or
    the computed BLOCKING says not to draw, or none for the person the blocking frames the shot on (`frames`:
    {panel: (subject, not drawn)}; WWIMF S1P3 described the Bride's face in a close-up computed on the Man, and the
    render followed the text); a prop the panel's action uses hidden out of frame at its start (the video model
    would have to invent it)."""
    states, frames = _by_index(p1a), frames or {}
    out_of_frame = {i: {a['name'] for a in (p.get('state') or {}).get('actors', [])
                        if a.get('name') and a.get('in_frame') is False} for i, p in states.items()}
    issues = []
    for p in (p2 or {}).get('panels', []):
        idx = p.get('panel_index')
        subject, undrawn = frames.get(idx, (None, set()))
        for field in ('visual_start', 'visual_end', 'lights_and_camera'):
            text = p.get(field) or ''
            if words := _found(_FLUIDS, text):
                issues.append(Issue(scene_id, idx, '', f"{field} shows unrenderable fluids {words}: use body mechanics"))
            for name in sorted(out_of_frame.get(idx, set()) | undrawn):
                if _actor_line(name, text):
                    why = 'Pass 1A puts them out of frame' if name in out_of_frame.get(idx, ()) else \
                        'the BLOCKING camera does not frame them (do not draw this person)'
                    issues.append(Issue(scene_id, idx, name, f"{field} has an ACTOR line but {why}"))
        if subject and (text := p.get('visual_start') or '') and not _actor_line(subject, text):
            issues.append(Issue(scene_id, idx, subject, f"visual_start has no ACTOR line for {subject}, whom the "
                                                        "BLOCKING frames this shot on: describe them, not someone else"))
        state = states.get(idx) or {}
        action = (state.get('motion_action') or '').lower()
        props = [n for x in (state.get('state') or {}).get('props', []) if (n := x.get('name'))]
        for line in re.findall(r'^PROP:[^\n]*', p.get('visual_start') or '', re.M):
            if _OUT_OF_FRAME.search(line) and (name := next((n for n in props if n in line), None)) \
                    and name.lower() in action:
                issues.append(Issue(scene_id, idx, name, f"visual_start hides {name} out of frame, but the panel's "
                                                         "action uses it: show it in frame from the first frame"))
    return issues


def motion_issues(p3: dict | None, scene_id, source: str = '', p1a: dict | None = None,
                  p1: dict | None = None) -> list[Issue]:
    """Pass 3: forbidden fluids and camera-relative directions in motion_prompt; a place the panel's action moves
    to or a posture it takes that motion_prompt never reaches; an ECU (Pass 1 scale) moving the body below the chin;
    voice over the TTS budget; dialogue not in the source."""
    states, scales = _by_index(p1a), {i: _setup(p)[0] for i, p in _by_index(p1).items()}
    issues = []
    for p in (p3 or {}).get('panels', []):
        idx, motion = p.get('panel_index'), p.get('motion_prompt') or ''
        if scales.get(idx) == 'ECU' and (words := _found(_BELOW_CHIN, motion)):
            issues.append(Issue(scene_id, idx, '', f"ECU motion_prompt moves {words}, below the brow-to-chin frame: "
                                                   "move only the face and the head"))
        action = (states.get(idx) or {}).get('motion_action') or ''
        if (verbs := _found(_POSTURE, action)) and not _POSTURE_DONE.search(motion):
            issues.append(Issue(scene_id, idx, '', f"motion_action changes posture {verbs}, but motion_prompt never "
                                                   "performs it: perform the whole action within the clip"))
        for anchor in dict.fromkeys(a for a in _DESTINATION.findall(action) if a not in motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt never reaches [{anchor}], where motion_action "
                                                   "moves: perform the whole action within the clip"))
        for line in invented_lines(p.get('dialogue') or '', source) if source else ():
            issues.append(Issue(scene_id, idx, '', f"dialogue line {line!r} is not in the source text: no invented "
                                                   "speech; make it voiceover (inner monologue) or drop it"))
        if words := _found(_FLUIDS, motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt animates unrenderable fluids {words}"))
        if words := _found(_TO_CAMERA, motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt uses camera-relative direction {words}: name a world target"))
        duration = p.get('duration')
        if isinstance(duration, (int, float)) and duration > 0:
            chars = len(_SPEAKER.sub('', p.get('dialogue') or '').strip()) + len((p.get('voiceover') or '').strip())
            if chars > VOICE_CHARS_PER_SEC * duration:
                issues.append(Issue(scene_id, idx, '', f"dialogue + voiceover is {chars} chars, over the "
                                                       f"{VOICE_CHARS_PER_SEC * duration:g}-char budget of a {duration:g}s panel"))
    return issues


def issues_block(issues: list[Issue]) -> str:
    return ('RULE VIOLATIONS found by the checker in your previous answer — fix every one and change nothing else:\n'
            + '\n'.join(f'- {i}' for i in issues))
