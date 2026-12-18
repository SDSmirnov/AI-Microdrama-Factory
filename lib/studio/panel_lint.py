"""Deterministic checks of Pass 2 / Pass 3 output against rules the prompts mark as HARD FAILURE."""
import os
import re
from collections.abc import Callable

from lib.core.prompts import (AGENTS, BELTED_SEATS, CAR_SEATED, CLIP_MIN_SECONDS, DIALOGUE_WORDS, REMOTE_PARTY, SCALE_RUN, captions_on,
                              VOICE_CHARS_PER_SEC, dialogue_words, video_max_seconds)
from lib.animation.prompt_builder import acts_in, clean_motion, in_end_frame
from lib.core.utils import speaker_lines
from lib.studio import seating
from lib.studio.ledger import Issue, area_of, environment_kind, scene_places

# the styles' hard caps (pass1_architecture.md) and the schema's duration description: a 7 s cold open, a 13 s
# verbal hook and an 8 s pivot (Doppelganger S1) held a monologue the clip could not
HOOK_MAX_SECONDS = {'cold_open': 4, 'verbal_hook': 4, 'pivot': 4}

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
_DESTINATION = re.compile(r'\b(?:to|toward|towards|into|onto)\s+(?:the\s+)?\[([a-z0-9-]+)\]')
_POSTURE = re.compile(r'\b(?:sits?|sitting|sat|kneel\w*|knelt|crouch\w*|(?:lies?|lay)\s+down|stands?\s+up'
                      r'|(?:rises?|gets?\s+up)\s+(?:from|off|to)\b)', re.I)
_POSTURE_DONE = re.compile(rf'{_POSTURE.pattern}|\b(?:seated|kneeling|crouching|lowers?\s+(?:him|her|them)sel\w+'
                           r'|sinks?\s+(?:down|onto|into))\b', re.I)
# below an ECU's frame: the video model pulls back to show them
_BELOW_CHIN = re.compile(r'\b(?:shoulders?|arms?|hands?|fingers?|knuckles?|wrists?|elbows?|chest|ribcage|ribs|torso'
                         r'|waist|hips?|legs?|knees?|feet|foot|weight\s+(?:shifts?|transfers?))\b', re.I)
_FACE = re.compile(r'\b(?:face|eyes?|gaze|lips|mouth|brows?|forehead|jaw|cheeks?|tears?|expression|pupils?|eyelids?'
                   r'|lashes|stare)\b', re.I)
_CHEST_TOKEN = re.compile(r'chest->\[?[^,\]\s]*\]?', re.I)  # ACTOR line orientation, not a body in frame
# 'lips part 3 mm' (Lincor S1, every panel): the video model renders no millimetre; a lens, film or calibre is no move
_MILLIMETRES = re.compile(r'\b\d+(?:[.,]\d+)?\s?mm\b(?!\s*(?:lens|prime|focal|equivalent|film|pistol|handgun|gun|rifle'
                          r'|round|bullet|shell|cartridge|calib(?:er|re)))', re.I)
# a parallel_action holds its place ('stands braced' is no move)...
_MOVE = re.compile(r'\b(?:(?:sit|sits|sat|stand|stands|stood|kneel|kneels|knelt|crouch|crouches|lie|lies|lay)\s+(?:up|down)'
                   r'|rises|rose|gets\s+up|(?:walk|step|stride|cross|run|approach|enter|exit|leave|go)(?:s|es|ing)?)\b(?!-)',
                   re.I)
# ...but is never still: the video model invents a move for a still figure (PASSIVE MOTION LAW)
_STILL = re.compile(r'\b(?:motionless|stock-still|(?:stands?|stood|sits?|sat|stays?|holds?|remains?)\s+(?:\w+\s+)?still|frozen|unmoving'
                    r'|immobile|statues?)\b'
                    r'|^\s*(?:watch|listen|look|stare|gaz)\w*\b(?!.*(?:,|\band\b|\bwhile\b))', re.I)
# what a close shot cannot show: the video model pulls back or cuts to show it (Doppelganger S1: P6 cut to a palm on
# the tablet 'below lower frame-edge', P9 pulled back to rubbing palms) — entering from below is fine
_BELOW_FRAME = re.compile(r'(?<!from )\b(?:below|beneath|under)\s+(?:the\s+)?(?:lower\s+|bottom\s+)?(?:frame(?:[- ]edge)?|crop'
                          r'|collarbone\s+crop)\b|(?<!upper-)(?<!upper )\b(?:chest|waist|lap|table|tabletop|desk)[- ](?:level'
                          r'|height)\b', re.I)
# an ECU leaning the face or body: the frame must follow it (S1P7 'face leans 15 cm toward Manager' pulled back)
_ECU_LEAN = re.compile(r'\b(?:torso|body|face|chest|shoulders?)\s+lean\w*|\blean\w*\s+(?:forward|toward|towards|over|across'
                       r'|into|closer)\b|\b\d+\s?cm\s+lean\b', re.I)
# a close shot's camera travelling or turning: an I2V model invents the space it reveals (S1P3 Truck crossed the
# line, S1P5 Pan orbited the table); a dolly keeps the subject, a handheld stays in place
_CLOSE_MOVES = frozenset({'Truck', 'Pan', 'Tilt', 'Pedestal'})
# a seated car occupant's body twisting toward the rear (CAR_SEATED): 'torso turned toward backseat', 'torso rotates
# 30 degrees further', 'right elbow hooked on seatback', 'arm draped over passenger seatback'
_TWIST = re.compile(r'\b(?:torso|body|chest|hips?|trunk|upper\s+body)\s+(?:\S+\s+){0,3}?(?:turn|rotat|twist|swivel|pivot'
                    r'|angl)\w*|\b(?:turn|twist|swivel)\w*\s+(?:round|around)\b'
                    r'|\b(?:sits?|sitting|seated)\s+(?:sideways|rotated|turned|twisted|angled|swiveled)\b'
                    r'|\b(?:arms?|elbows?|forearms?)\s+(?:\S+\s+){0,2}?(?:draped|hooked|slung|thrown|propped|resting|rests|'
                    r'braced)\s+(?:over|across|on|along)\s+(?:\S+\s+){0,2}?(?:seat\s?-?backs?|backrests?|headrests?)\b', re.I)
_NOT_SEATS = frozenset({'none', 'outside', 'cargo', 'trunk', ''})
_OUT_OF_FRAME = re.compile(r'\b(?:below|beyond|outside|out of|off)[ -](?:the\s+)?(?:\w+\s+)?frame\b', re.I)
# 6-letter stems absorb inflection; 5 matched 'отвратителен' to 'отвращением'
_SOURCE_SHARE, _STEM = 0.75, 6
_BRACKETED = re.compile(r'\[([\w-]+)\]')
# a call device held to the ear, or talking into or over it
_ON_CALL = re.compile(r'\b(?:handset|receiver|(?:tele)?phone|radio|walkie[- ]talkie|intercom)\b[^.;|]{0,40}?\b(?:to|at|'
                      r'against)\s+(?:his|her|their|the)\s+ear\b|\b(?:on|into|over)\s+the\s+(?:tele)?(?:phone|line|radio|'
                      r'intercom|handset|receiver)\b', re.I)


# camera geometry Pass 2 leaves to the BLOCKING block on blocked panels. Millimetres are a lens only beside a lens word
# or after a shot size ('MCU 50mm'): 'lips part 2 mm' (a micro-motion, Doppelganger S3P4) failed Pass 2 as a lens
_LENS_MM = r'\d+(?:[.,]\d+)?\s?mm\b'
_GEOMETRY = re.compile(r'\bframe[- ](?:left|right|cent(?:er|re))\b|\b\d+(?:[.,]\d+)?\s?m from (?:the )?(?:lens|camera)\b'
                       rf'|\bcam@|\b{_LENS_MM}(?=[\s-]*(?:lens|prime|focal|fisheye|telephoto|wide[- ]angle|anamorphic))'
                       rf'|\b(?:ECU|CU|MCU|MS|MLS|MWS|WS|LS|EWS|close-up|medium shot|wide shot)\]?\s+\[?{_LENS_MM}', re.I)


def _stems(text: str) -> list[str]:
    return [w[:_STEM] for w in re.findall(r'\w+', text.lower().replace('ё', 'е')) if len(w) >= 3]


def _cyrillic(text: str) -> bool:
    letters = [c for c in text.lower() if c.isalpha()]
    return sum('а' <= c <= 'я' or c == 'ё' for c in letters) * 2 > len(letters)


def invented_lines(dialogue: str, source: str) -> list[str]:
    """Dialogue lines (speaker tags dropped) whose word stems are mostly missing from the source. A line in another
    script than the source is a translation (TARGET_LANGUAGE): its stems cannot match, so it is not compared."""
    known, script = set(_stems(source)), _cyrillic(source)
    return [line for _, line in speaker_lines(dialogue) if (stems := _stems(line)) and _cyrillic(line) == script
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


def seated(p1a: dict | None, seats=None) -> dict[int, set[str]]:
    """{panel: names (and visual_refs) Pass 1A seats in a vehicle}, or in one of `seats` (BELTED_SEATS: those
    CAR_SEATED keeps square)."""
    def on(a: dict) -> bool:
        seat = str(a.get('vehicle_position') or '').strip().lower()
        return seat in seats if seats else seat not in _NOT_SEATS

    return {i: {n for a in (p.get('state') or {}).get('actors', []) if on(a)
                for n in (a.get('name'), a.get('visual_ref')) if n}
            for i, p in _by_index(p1a).items()}


def twist_issues(text: str, names: set[str], scene_id, idx, where: str) -> list[Issue]:
    """A seated car occupant's body turned toward the rear in their clauses of `text` (CAR_SEATED): a clause is the
    first named person's ('Ruslan: …, gaze:Alisa' and '… torso rotates. CONCURRENT: Alisa …' are Ruslan's)."""
    owned = {}
    for clause in re.split(r'\n|(?<=\.)\s+|CONCURRENT:|\bwhile\b', text):
        if hits := [(clause.find(n), n) for n in names if n in clause]:
            owned.setdefault(min(hits)[1], []).append(clause)
    issues = []
    for name in sorted(owned):
        if words := sorted({w for line in owned[name] for w in _found(_TWIST, line)}):
            issues.append(Issue(scene_id, idx, name, f"{where} twists {name}'s body {words} in a car seat: "
                                                     f"{CAR_SEATED}"))
    return issues


# A prop that moves itself: CRAB S01E01 S3 'crawls out of the churning foam', 'advances 2 meters forward while dual
# optical lenses turn'. The verb opens one of the prop's own clauses ('as he climbs', 'during his sprint' are a
# carrier's). Not rise, run or fly: smoke rises, water runs, a thrown knife flies.
_SELF_MOVES = re.compile(
    r"(?:^|[,;]\s*|\b(?:and|then|while|it|they|units?)\s+)(?:\w+ly\s+)?((?:crawl|walk|march|advanc|clamber|climb|"
    r"scuttl|creep|crept|emerg|strid|strode|stalk|patrol|hunt|swim|swam|sprint|lunge|leap|prowl|slither)\w*)"
    r"|(?<!\bhis )(?<!\bher )(?<!\btheir )\b((?:lens|lenses|optics|sensors?|eyes?)\s+(?:\w+\s+)?"
    r"(?:turn|swivel|track|lock|scan)\w*)", re.I)
_MOVED = re.compile(r"\b(?:carri(?:ed|es)|carry(?:ing)?|held|holds?|holding|drag(?:s|ged|ging)?|push(?:es|ed|ing)?|"
                    r"pull(?:s|ed|ing)?|tow(?:s|ed|ing)?|thrown|throws?|driven|drives?|driving|kick(?:s|ed)?|slung|"
                    r"clutch(?:es|ed|ing)?|gripp(?:ed|ing)|worn|wearing|fastened|in \S+ hands?)\b"
                    r"|\b\S+'s (?:\w+ ){0,2}(?:hands?|wrist|arm|face|chest|shoulder|belt|neck|pocket|head|back|lap|grip)\b",
                    re.I)


def agent_prop_issues(p1a: dict | None, scene_id, vehicle: Callable[[str], bool] = lambda _: False) -> list[Issue]:
    """Pass 1A: a prop that moves by itself (AGENTS) is an actor, once per prop at its first such panel. Props: a
    vehicle or a place (`vehicle`: a train carriage rolls on), a thing on or moved by someone, a passive form
    ('advanced until its edge touches')."""
    seen, issues = set(), []
    for p in (p1a or {}).get('panels', []):
        for prop in (p.get('state') or {}).get('props') or []:
            name, fields = prop.get('name', ''), (prop.get('position') or '', prop.get('prop_change') or '')
            verb = next((v for f in fields if (v := _SELF_MOVES.search(f.strip())) and not (v[1] or '').endswith('ed')),
                        None)
            if name not in seen and not vehicle(name) and verb and not any(map(_MOVED.search, fields)):
                seen.add(name)
                issues.append(Issue(scene_id, p.get('panel_index'), name, f"{name} moves by itself "
                                    f"({(verb[1] or verb[2])!r}) but is "
                                    f"listed in props: make it an actor in state.actors in every panel it is in. {AGENTS}"))
    return issues


def state_issues(p1a: dict | None, scene_id) -> list[Issue]:
    """Pass 1A: a parallel_action that moves or changes posture where neither its own nor the panel's motion_action
    (naming it) moves that entity, or an actor's that is still or only looks; a seated car occupant's pose or motion twisting their body (CAR_SEATED);
    someone beside or touching another with no side, or with the far hand (NEAR_SIDE, `seating.hand_issues`)."""
    issues = []
    for p in (p1a or {}).get('panels', []):
        state, action = p.get('state') or {}, p.get('motion_action') or ''
        issues += [Issue(scene_id, p.get('panel_index'), name, message)
                   for name, message in seating.hand_issues(state.get('actors') or [])]
        for a in state.get('actors') or []:
            if str(a.get('vehicle_position') or '').strip().lower() in BELTED_SEATS and (name := a.get('name')):
                pose = f"{name}: {a.get('pose') or ''}. {name}: {a.get('motion_action') or ''}"
                issues += twist_issues(pose, {name}, scene_id, p.get('panel_index'), 'pose')
        for e in (state.get('actors') or []) + (state.get('props') or []):
            name = e.get('name') or ''
            if (verbs := _found(_MOVE, e.get('parallel_action') or '')) and not (
                    _MOVE.search(e.get('motion_action') or '') or name and name in action and _MOVE.search(action)):
                issues.append(Issue(scene_id, p.get('panel_index'), name, f"parallel_action moves {verbs}: it stays "
                                    "in place; put the move in motion_action or drop it"))
        issues += [Issue(scene_id, p.get('panel_index'), a.get('name') or '', f"parallel_action {words} is still: the "
                         "video model invents a move for a still figure; give one small action in place (grip "
                         "tightens, weight shifts, head turns)")
                   for a in state.get('actors') or [] if (words := _found(_STILL, a.get('parallel_action') or ''))]
    return issues


def place_issues(p1a: dict | None, scene: dict, scene_id) -> list[Issue]:
    """Pass 1A in a scene of several places: each panel's place is one of them; in an area or a cross-cut nobody
    changes place, so a cross-cut's two groups share no one."""
    places = scene_places(scene)
    if len(places) < 2:
        return []
    own, where, issues = {area_of(p).lower(): p for p in places}, {}, []
    for p in (p1a or {}).get('panels', []):
        place = own.get(area_of((p.get('state') or {}).get('place') or '').lower())
        if not place:
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"place {(p.get('state') or {}).get('place')!r} "
                                f"is none of the scene's places: {', '.join(places)}"))
            continue
        for a in (p.get('state') or {}).get('actors') or []:
            where.setdefault(a.get('name') or '', {}).setdefault(place, p.get('panel_index'))
    if (kind := environment_kind(scene)) in ('area', 'crosscut'):
        issues += [Issue(scene_id, min(seen.values()), name, f"is in {', '.join(seen)} (panels "
                         f"{', '.join(map(str, seen.values()))}): in {'an area' if kind == 'area' else 'a cross-cut'} "
                         "each person stays in one place; list a panel's actors only where they are")
                   for name, seen in where.items() if name and len(seen) > 1]
    return issues


def scope_issues(p1a: dict | None, p1: dict | None, scene: dict, scene_id, anchors: dict[str, set[str]],
                 vehicles: set[str], person: Callable[[str], str | None]) -> list[Issue]:
    """Pass 1A: whoever is in frame stays in the scene's places, at no [anchor] of another place (`anchors`: place ->
    ids) and on no vehicle seat when none of them is a vehicle; the shot's primary_target person is an actor."""
    places = scene_places(scene)
    own, listed = {area_of(p) for p in places}, ', '.join(places)
    here = set().union(*(anchors.get(p, set()) for p in own))
    elsewhere = {i: p for p, ids in anchors.items() if p not in own for i in ids - here}
    focus = {p.get('panel_index'): _setup(p)[2] for p in (p1 or {}).get('panels', [])}
    issues = []
    for p in (p1a or {}).get('panels', []):
        idx, state = p.get('panel_index'), p.get('state') or {}
        actors = state.get('actors') or []
        shown = [a for a in actors if a.get('in_frame') is not False]
        issues += [Issue(scene_id, idx, a.get('name') or '', f"[{i}] is an anchor of {elsewhere[i]}, none of the "
                         f"scene's places ({listed}): stage them there, or out of frame")
                   for a in shown for i in dict.fromkeys(_BRACKETED.findall(a.get('position') or '')) if i in elsewhere]
        if not own & vehicles and (seated := [a.get('name') for a in shown
                                              if str(a.get('vehicle_position') or '').strip().lower() not in _NOT_SEATS]):
            issues.append(Issue(scene_id, idx, '', f"{', '.join(seated)} on a vehicle seat in frame, but none of the "
                                f"scene's places ({listed}) is a vehicle: stage them there (vehicle_position 'none')"))
        if (target := focus.get(idx)) and (who := person(target)) and who not in {
                person(n) for a in actors for n in (a.get('name'), a.get('visual_ref')) if n}:
            issues.append(Issue(scene_id, idx, target, f"{target} is the shot's primary_target but not in "
                                "state.actors: list them, in frame"))
    return issues


def call_issues(p1a: dict | None, scene_id) -> list[Issue]:
    """Pass 1A: two people on a call in one place at one panel are the two ends of it put together (REMOTE_PARTY);
    once per pair."""
    seen, issues = set(), []
    for p in (p1a or {}).get('panels', []):
        state = p.get('state') or {}
        talking = [a.get('name') for a in state.get('actors') or [] if _ON_CALL.search(' '.join(
            str(a.get(k) or '') for k in ('position', 'pose', 'parallel_action', 'motion_action')))]
        if len(talking) >= 2 and (pair := tuple(sorted(talking))) not in seen:
            seen.add(pair)
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"{', '.join(pair)} are on a call in one place "
                                f"({state.get('place') or 'the scene'}): {REMOTE_PARTY}"))
    return issues


def _hook(panel: dict) -> str:
    return (panel.get('hook_type') or '').split('/')[0].strip().lower()  # 'cold_open/revelation'


def duration_issues(panel: dict, scene_id) -> list[Issue]:
    """A panel longer than its hook type's cap, or than the video model takes (the animator cut 13-15 s panels to
    10 s and their speech with them: Doppelganger S1P2/P5/P6 on wan-3.0), or shorter than CLIP_MIN_SECONDS."""
    idx, seconds, hook = panel.get('panel_index'), panel.get('duration'), _hook(panel)
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return []
    issues = []
    if (cap := HOOK_MAX_SECONDS.get(hook)) and seconds > cap:
        issues.append(Issue(scene_id, idx, '', f"a {hook} panel runs {seconds:g}s, over its {cap}s cap: shorten it"))
    if seconds < CLIP_MIN_SECONDS:
        issues.append(Issue(scene_id, idx, '', f"duration {seconds:g}s is under the {CLIP_MIN_SECONDS}s a clip needs to "
                                               "show a beat: lengthen it or merge it into a neighbour"))
    if seconds > (top := video_max_seconds()):
        issues.append(Issue(scene_id, idx, '', f"duration {seconds:g}s is over the {top}s clip the video model takes: "
                                               "split the beat across panels"))
    return issues


def _move(panel: dict) -> str:
    return ((panel.get('drama_requirements') or {}).get('movement_intent') or {}).get('type') or ''


def architecture_issues(p1: dict | None, scene_id) -> list[Issue]:
    """Pass 1: adjacent panels with one shot scale, angle and primary focus are a jump cut; a panel over its hook
    type's or the video model's length; a close shot whose camera travels or turns."""
    panels = (p1 or {}).get('panels', [])
    return [Issue(scene_id, b.get('panel_index'), '', f"repeats panel {a.get('panel_index')}'s shot scale, angle and "
                                                      "focus: change the scale, angle or subject")
            for a, b in zip(panels, panels[1:]) if all(setup := _setup(a)) and setup == _setup(b)] + \
        [i for p in panels for i in duration_issues(p, scene_id)] + \
        [Issue(scene_id, p.get('panel_index'), '', f"a {_setup(p)[0]} with a {_move(p)} camera: a close shot is Static "
                                                   "or a slow Dolly-in / Dolly-out")
         for p in panels if _setup(p)[0] in ('CU', 'ECU') and _move(p) in _CLOSE_MOVES]


_SCALE_SPREAD = 6, 3  # a scene of this many panels uses at least this many scales


def scale_issues(p1: dict | None, scene_id, previous: list[str] = ()) -> list[Issue]:
    """Pass 1, prompts.SCALE_RHYTHM: a run over SCALE_RUN panels at one scale, a long scene on too few scales, a cut
    to the scale the previous scene ended on (but an arc_pickup's match cut), or the previous scene's sequence again."""
    panels = sorted((p1 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    scales = [p.get('scale') or '' for p in panels]
    issues, run = [], 1
    for i in range(1, len(scales)):
        run = run + 1 if scales[i] and scales[i] == scales[i - 1] else 1
        if run == SCALE_RUN + 1:
            issues.append(Issue(scene_id, panels[i].get('panel_index'), '',
                                f"the {run}th {scales[i]} in a row: at most {SCALE_RUN} panels at one scale"))
    if len(scales) >= _SCALE_SPREAD[0] and len(set(filter(None, scales))) < _SCALE_SPREAD[1]:
        issues.append(Issue(scene_id, 'scene', '', f"{len(scales)} panels on {len(set(scales))} scale(s): use at "
                                                   f"least {_SCALE_SPREAD[1]} (WS or MS, CU, ECU)"))
    if previous and scales and scales[0] == previous[-1] and 'pickup' not in (panels[0].get('hook_type') or ''):
        issues.append(Issue(scene_id, panels[0].get('panel_index'), '',
                            f"opens on {scales[0]}, the scale the previous scene ended on: cut to another"))
    if previous and scales == list(previous):
        issues.append(Issue(scene_id, 'scene', '', f"repeats the previous scene's scales {' '.join(scales)}"))
    return issues


def count_issues(result: dict | None, count: int, scene_id) -> list[Issue]:
    n = len((result or {}).get('panels') or [])
    return [Issue(scene_id, 'scene', '', f"{n} panels: write exactly {count}")] if n != count else []


def configure(config: dict | None) -> None:
    """Apply the style's dialogue.max_words_per_line ({{DIALOGUE_WORDS}}) and captions ({{REVEAL_REACTION}})."""
    global DIALOGUE_WORDS, CAPTIONS
    DIALOGUE_WORDS, CAPTIONS = dialogue_words(config), captions_on(config)


CAPTIONS = True
_CLOSE = frozenset({'CU', 'ECU', 'MCU'})


def _reveals(p1: dict | None) -> list[tuple[dict, dict | None]]:
    panels = sorted((p1 or {}).get('panels', []), key=lambda p: p.get('panel_index', 0))
    return [(p, nxt) for p, nxt in zip(panels, [*panels[1:], None])
            if 'revelation' in {part.strip().lower() for part in (p.get('hook_type') or '').split('/')}]


def _face_of(panel: dict | None, person: Callable[[str], str | None], revealed: str | None) -> bool:
    if not panel:
        return False
    scale, _, target = _setup(panel)
    return (scale or panel.get('scale')) in _CLOSE and (who := person(target or '')) is not None and who != revealed


def reveal_issues(p1: dict | None, scene_id, person: Callable[[str], str | None]) -> list[Issue]:
    """Pass 1: a revelation neither framed on nor followed by the recogniser's face (Sniper S4). `person` maps a
    focus target to its character ref, None for a thing."""
    issues = []
    for p, nxt in _reveals(p1):
        focus = (p.get('drama_requirements') or {}).get('focus_priority') or {}
        target, watcher = person(focus.get('primary_target') or ''), person(focus.get('secondary_target') or '')
        revealed = target if watcher and watcher != target else None
        if not (_face_of(p, person, revealed) or _face_of(nxt, person, revealed)):
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"revelation of {focus.get('primary_target')!r} with "
                                f"no reaction: make the next panel (add one after the last) a CU, ECU or MCU whose primary_target is "
                                f"{watcher or 'the person who recognises it'}"))
    return issues


def reveal_speech_issues(p3: dict | None, p1: dict | None, scene_id) -> list[Issue]:
    """Pass 3, captions off: a revelation whose panel and the next are silent (Sniper S4)."""
    if CAPTIONS:
        return []
    said = {p.get('panel_index') for p in (p3 or {}).get('panels', [])
            if (p.get('dialogue') or '').strip() or (p.get('voiceover') or '').strip()}
    return [Issue(scene_id, p.get('panel_index'), '', "a revelation with no captions and no line: give this panel or "
                                                      "the reaction after it one line of voiceover or dialogue that "
                                                      "names what is recognised")
            for p, nxt in _reveals(p1) if not {p.get('panel_index'), (nxt or {}).get('panel_index')} & said]


_PATH = re.compile(r'(?<!from )\b(?i:to|into|onto|across|through|past)\s+(?:the\s+)?\[([a-z0-9-]+)\]')
_ANCHOR_ID = r'\[?([a-z0-9]+(?:-[a-z0-9]+)+)\b'
_CAMERA_AT = re.compile(r'\b(?i:at|near|by|from|beside|behind|inside|on|in)\s+(?:the\s+)?' + _ANCHOR_ID)


def lens_issues(panels: list[dict], scene_id) -> list[Issue]:
    """Pass 1B: a motion_action to or across the camera's anchor runs into the lens (Sniper S2P3)."""
    issues = []
    for p in panels:
        camera = (p.get('camera_position') or '').strip()
        if not (at := _CAMERA_AT.search(camera) or re.match(_ANCHOR_ID, camera)):
            continue
        actions = [p.get('motion_action') or '', *(a.get('motion_action') or ''
                                                   for a in (p.get('state') or {}).get('actors') or [])]
        if at[1] in {a for text in actions for a in _PATH.findall(text)}:
            issues.append(Issue(scene_id, p.get('panel_index'), '', f"motion_action moves to [{at[1]}], where "
                                f"camera_position stands the camera: the mover runs into the lens; stand the camera "
                                "where it sees the move pass or go away (behind the mover, beside the path)"))
    return issues


def speech_issues(panel: dict, scene_id, out_of_frame: set[str],
                  speaker: Callable[[str], str | None] | None = None) -> list[Issue]:
    """Pass 3 dialogue the video model voices wrong: two speakers on one line (one voice read both), a line over
    DIALOGUE_WORDS, any dialogue on a pivot panel (voiceover only), a speaker out of frame (the face in frame mouthed
    their line: Doppelganger S1P7). `speaker` maps a dialogue nick to its character ref."""
    idx, dialogue = panel.get('panel_index'), panel.get('dialogue') or ''
    lines = speaker_lines(dialogue)
    issues = []
    if dialogue.strip() and _hook(panel) == 'pivot':
        issues.append(Issue(scene_id, idx, '', "a pivot panel has no dialogue: make it voiceover (inner monologue)"))
    if len(lines) > sum(bool(raw.strip()) for raw in dialogue.splitlines()):
        issues.append(Issue(scene_id, idx, '', "two speakers on one dialogue line: put each speaker's line on its own line"))
    for head, text in lines:
        name = re.sub(r"\s*\([^)]*\)\s*$", '', head)
        if (words := len(text.split())) > DIALOGUE_WORDS:
            issues.append(Issue(scene_id, idx, name, f"dialogue line has {words} words, over {DIALOGUE_WORDS}: condense "
                                                     "it into a shorter complete sentence or split it across panels at a "
                                                     "sentence end, never into a fragment"))
        if name and speaker and (who := speaker(name)) in out_of_frame:
            issues.append(Issue(scene_id, idx, who, f"{name} speaks, but the shot keeps {who} out of frame: move the "
                                                    "line to a panel that shows them, or make it voiceover"))
    return issues


def _face_ecu(p1_panel: dict, state: dict) -> str | None:
    """An ECU's target when it is a face; an ECU of hands or a prop frames them."""
    scale, _, target = _setup(p1_panel)
    target, st = (target or '').lower(), state.get('state') or {}
    named = lambda items, *keys: any(n.lower() in target for x in items for k in keys if (n := x.get(k)))
    if scale != 'ECU' or _BELOW_CHIN.search(target) or named(st.get('props', []), 'name'):
        return None
    return target if _FACE.search(target) or named(st.get('actors', []), 'name', 'visual_ref') else None


# The motion's verb, done (prompts.JUST_BEFORE): Shekley S2P7 'lowers the handset' started on 'handset lowered at waist
# height', S9P6 'collapses over the coffee table' on him already lying. verb → its completed form
_DONE = {'lower': 'lowered', 'raise': 'raised', 'lift': 'lifted', 'open': 'opened|flung open|swung open',
         'close': 'closed|shut', 'shut': 'shut', 'slam': 'slammed', 'jerk': 'jerked', 'drop': 'dropped',
         'throw': 'thrown', 'toss': 'tossed', 'insert': 'inserted', 'draw': 'drawn', 'grab': 'grabbed',
         'pull': 'pulled', 'push': 'pushed', 'slide': 'slid', 'set': 'set down'}
_FALLS = re.compile(r'\b(?:collapses?|falls?(?!(?:\s+\w+)?\s+(?:asleep|silent|quiet|still|in\s+love))|slumps?|lies\s+down|sinks?\s+to\s+the\s+floor)\b', re.I)
_FILLER = frozenset({'his', 'her', 'their', 'the', 'a', 'an', 'its', 'back', 'up', 'down', 'out', 'and', 'with',
                     'toward', 'towards', 'onto', 'into', 'from', 'off', 'fully', 'slightly'})


def done_issues(motion: str, start: str, scene_id, idx) -> list[Issue]:
    """visual_start showing the motion already done: its verb completed next to the same object, or the fall the
    motion performs already lying (prompts.JUST_BEFORE)."""
    issues = []
    for verb, done in _DONE.items():
        for m in re.finditer(rf'\b{verb}(?:s|es)?\b((?:\s+[\w-]+){{1,4}})', motion, re.I):
            things = {w for w in re.findall(r'[\w-]+', m.group(1).lower()) if w not in _FILLER and len(w) > 2}
            for d in re.finditer(rf'\b(?:{done})\b', start, re.I):
                if re.search(r'\b(?:not|never)(?:\s+yet)?\s*$', start[:d.start()], re.I):  # 'not yet pushed'
                    continue
                clause = start[max(start.rfind(c, 0, d.start()) for c in ',;\n') + 1:
                               min((i for c in ',;\n' if (i := start.find(c, d.end())) >= 0), default=len(start))]
                near = set(re.findall(r'[\w-]+', clause.lower()))  # its own clause: not 'chin raised' by a pistol
                if things & near:
                    issues.append(Issue(scene_id, idx, '', f"visual_start shows the {' '.join(sorted(things & near))} "
                                                           f"already {d.group(0)}, the end of '{m.group(0).strip()}': "
                                                           "show the instant before the motion"))
                    break
    if _FALLS.search(motion) and re.search(r'\blying\b', start):
        issues.append(Issue(scene_id, idx, '', "visual_start shows them lying, where the motion falls: show the "
                                               "instant before the fall"))
    return issues


def visual_issues(p2: dict | None, p1a: dict | None, scene_id,
                  frames: dict[int, tuple[str | None, set[str]]] | None = None,
                  cars: dict[int, set[str]] | None = None, p1: dict | None = None) -> list[Issue]:
    """Pass 2: forbidden fluids in visual_start/visual_end; on a blocked panel, frame sides, millimetres, distances
    from the lens or a cam@ header (the block owns the frame's geometry); an ACTOR line for someone Pass 1A put out of frame or
    the computed BLOCKING says not to draw, or none for the person the blocking frames the shot on (`frames`:
    {panel: (subject, not drawn)}; WWIMF S1P3 described the Bride's face in a close-up computed on the Man, and the
    render followed the text; `cars`: {panel: occupants the VEHICLE BLOCKING does not draw}, whose over-the-shoulder
    partner and seat-camera framing Pass 2 copies whatever Pass 1A flagged); a prop the panel's action uses hidden out of frame at its start (the video model
    would have to invent it); an ECU on a face describing a body below the chin (the image pulls back to show it)."""
    states, frames, cars, riders = _by_index(p1a), frames or {}, cars or {}, seated(p1a, BELTED_SEATS)
    skeletons = _by_index(p1)
    # a blocked panel's framing is the camera's (frames, cars), not Pass 1A's flag
    out_of_frame = {i: {a['name'] for a in (p.get('state') or {}).get('actors', [])
                        if a.get('name') and a.get('in_frame') is False}
                    for i, p in states.items() if i not in frames and i not in cars}
    issues = []
    for p in (p2 or {}).get('panels', []):
        idx = p.get('panel_index')
        subject, undrawn = frames.get(idx, (None, cars.get(idx, set())))
        face = _face_ecu(skeletons.get(idx) or {}, states.get(idx) or {})
        for field in ('visual_start', 'visual_end', 'lights_and_camera'):
            text = p.get(field) or ''
            if words := _found(_FLUIDS, text):
                issues.append(Issue(scene_id, idx, '', f"{field} shows unrenderable fluids {words}: use body mechanics"))
            if field != 'lights_and_camera':
                issues += twist_issues(text, riders.get(idx, set()), scene_id, idx, field)
            if face and field != 'lights_and_camera' and (words := _found(_BELOW_CHIN, _CHEST_TOKEN.sub('', text))):
                issues.append(Issue(scene_id, idx, '', f"{field} of an ECU on {face} describes {words}, below the "
                                                       "brow-to-chin frame: describe the face only"))
            if idx in frames and field != 'lights_and_camera' and (words := _found(_GEOMETRY, text)):
                issues.append(Issue(scene_id, idx, '', f"{field} writes camera geometry {words} the BLOCKING owns: "
                                                       "GEOMETRY-FREE FORMAT, look, expression and action only"))
            for name in sorted(out_of_frame.get(idx, set()) | undrawn):
                if _actor_line(name, text):
                    why = 'Pass 1A puts them out of frame' if name in out_of_frame.get(idx, ()) else \
                        'the BLOCKING camera does not frame them (do not draw this person)'
                    issues.append(Issue(scene_id, idx, name, f"{field} has an ACTOR line but {why}"))
        skeleton = skeletons.get(idx) or {}
        if skeleton.get('hook_type') != 'cold_open':  # a cold open may start mid-action
            issues += done_issues(skeleton.get('motion_intent') or '', p.get('visual_start') or '', scene_id, idx)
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


# Artificial light sources a blackout or 'no streetlights' turns off, by kind: the words that name one lit
_LIGHT_KINDS = {
    'streetlights': r"street\s*-?\s*(?:lights?|lamps?)|sodium(?:-vapou?r)?|lamp-?posts?|street\s+lighting",
    'windows': r"lit windows?|window (?:light|glow)|lights? in (?:the )?windows?",
    'neon': r"neon",
}
_BLACKOUT = re.compile(r"\b(?:black-?out|power (?:cut|outage|failure)|grid (?:down|dead)|no (?:power|electricity))\b", re.I)
_DARK = r"(?:dark|off|out|extinguished|dead|unlit|switched off|gone)"
_NEGATED = re.compile(r"\b(?:no|without|unlit|dead|dark|darkened|extinguished|black(?:ed)?(?:-out)?|absent|zero)\W+(?:\w+\W+){0,3}$", re.I)


def dark_lights(active_lighting: str) -> list[str]:
    """The light kinds an episode's ACTIVE LIGHTING turns off: a blackout turns off all of them; 'no streetlights',
    'streetlights … completely dark' one kind."""
    if _BLACKOUT.search(active_lighting or ''):
        return list(_LIGHT_KINDS)
    off = []
    for kind, words in _LIGHT_KINDS.items():
        if re.search(rf"\b(?:no|without)\s+(?:\w+\s+){{0,2}}(?:{words})", active_lighting, re.I) or re.search(
                rf"(?:{words})\w*(?:\s+[\w-]+){{0,5}}?\s+(?:are|is|were|was|go|went|stay|remain)?\s*(?:completely\s+|all\s+|fully\s+)?{_DARK}\b",
                active_lighting, re.I):
            off.append(kind)
    return off


def light_issues(p2: dict | None, active_lighting: str, scene_id, changes: str = '') -> list[Issue]:
    """Pass 2: lighting_master, lights_and_camera or a visual lighting a source the episode's ACTIVE LIGHTING keeps
    dark (CRAB S3: 'inland sodium streetlight back-scatter' after the village blacked out in S1), unless the text
    itself says it is dark ('dead streetlights'), or the episode's own STATE CHANGES turn it off on screen (CRAB S1:
    the streetlights go out wave by wave; before that they burn)."""
    kinds = [k for k in dark_lights(active_lighting) if not re.search(rf"\b(?:{_LIGHT_KINDS[k]})", changes or '', re.I)
             and not (k != 'streetlights' and _BLACKOUT.search(changes or ''))]
    if _BLACKOUT.search(changes or ''):
        kinds = []
    if not kinds or not p2:
        return []
    fields = [(None, 'lighting_master', p2.get('lighting_master') or '')] + [
        (p.get('panel_index'), f, p.get(f) or '') for p in p2.get('panels', [])
        for f in ('lights_and_camera', 'visual_start', 'visual_end')]
    issues = []
    for idx, field, text in fields:
        for kind in kinds:
            lit = [m[0] for m in re.finditer(rf"\b(?:{_LIGHT_KINDS[kind]})\w*", text, re.I)
                   if not _NEGATED.search(text[:m.start()][-60:])
                   and not re.match(rf"\w*(?:\s+[\w-]+){{0,3}}?\s+(?:are|is|stand|stay|remain)?\s*{_DARK}\b", text[m.end():], re.I)]
            if lit:
                issues.append(Issue(scene_id, idx if idx is not None else 'scene', '',
                                    f"{field} lights {sorted(set(lit))}, but ACTIVE LIGHTING keeps them dark "
                                    f"({active_lighting[:120]}): light the frame only by sources that are on"))
    return issues


def motion_issues(p3: dict | None, scene_id, p1a: dict | None = None,
                  p1: dict | None = None, speaker: Callable[[str], str | None] | None = None,
                  p2: dict | None = None) -> list[Issue]:
    """Pass 3: forbidden fluids and camera-relative directions in motion_prompt; a place the panel's action moves
    to or a posture it takes that motion_prompt never reaches; an ECU (Pass 1 scale) moving the body below the chin;
    voice over the TTS budget of the clip the video model makes; `speech_issues`;
    `duration_issues`; an actor who acts in motion_prompt but is in neither the start frame nor the end frame
    (`unseen_actor_issues`)."""
    states, scales, riders = _by_index(p1a), {i: _setup(p)[0] for i, p in _by_index(p1).items()}, seated(p1a, BELTED_SEATS)
    ends = _by_index(p2)
    issues = []
    for p in (p3 or {}).get('panels', []):
        idx, motion = p.get('panel_index'), p.get('motion_prompt') or ''
        issues += twist_issues(motion, riders.get(idx, set()), scene_id, idx, 'motion_prompt')
        if scales.get(idx) == 'ECU' and (words := sorted({*_found(_BELOW_CHIN, motion), *_found(_ECU_LEAN, motion),
                                                          *_found(_BELOW_FRAME, motion)})):
            issues.append(Issue(scene_id, idx, '', f"ECU motion_prompt moves {words}, below the brow-to-chin frame: "
                                                   "move only the face and the head"))
        if scales.get(idx) == 'CU' and (words := _found(_BELOW_FRAME, motion)):
            issues.append(Issue(scene_id, idx, '', f"{scales[idx]} motion_prompt acts {words}, below the frame: the "
                                                   "video model pulls back to show it; keep the action inside the frame"))
        action = (states.get(idx) or {}).get('motion_action') or ''
        if (verbs := _found(_POSTURE, action)) and not _POSTURE_DONE.search(motion):
            issues.append(Issue(scene_id, idx, '', f"motion_action changes posture {verbs}, but motion_prompt never "
                                                   "performs it: perform the whole action within the clip"))
        for anchor in dict.fromkeys(a for a in _DESTINATION.findall(action) if a not in motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt never reaches [{anchor}], where motion_action "
                                                   "moves: perform the whole action within the clip"))
        if words := _found(_FLUIDS, motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt animates unrenderable fluids {words}"))
        if words := _found(_TO_CAMERA, motion):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt uses camera-relative direction {words}: name a world target"))
        away = {a['name'] for a in ((states.get(idx) or {}).get('state') or {}).get('actors', [])
                if a.get('name') and a.get('in_frame') is False}
        issues += speech_issues(p, scene_id, away, speaker) + duration_issues(p, scene_id)
        issues += unseen_actor_issues(away, motion, ends.get(idx) or {}, scene_id, idx)
        duration = p.get('duration')
        if isinstance(duration, (int, float)) and duration > 0:
            seconds = min(duration, video_max_seconds())  # the clip is cut to the model's length, speech with it
            chars = sum(len(text) for _, text in speaker_lines(p.get('dialogue'))) + len((p.get('voiceover') or '').strip())
            if chars > VOICE_CHARS_PER_SEC * seconds:
                issues.append(Issue(scene_id, idx, '', f"dialogue + voiceover is {chars} chars, over the "
                                                       f"{VOICE_CHARS_PER_SEC * seconds:g}-char budget of a {seconds:g}s "
                                                       "clip: lengthen duration up to the clip's maximum, or give a "
                                                       "line to the next panel; never squeeze the speech"))
    return issues


def foreign_line_issues(p3: dict | None, scene_id, own: str, others: str) -> list[Issue]:
    """Pass 3 dialogue that the plan gives another scene of the episode, not this one (Sevens S1P2: 'Drive around the
    block very slowly' at the curb, then again as the cab scene opened on it). own, others: scene_instructions."""
    from lib.studio.screenwriter.plan_lint import _seeds, sentences
    mine = {x for _, line, _ in _seeds({'scene_instructions': own}) for x in sentences(line)}
    theirs = {x for _, line, _ in _seeds({'scene_instructions': others}) for x in sentences(line)} - mine
    issues = []
    for p in (p3 or {}).get('panels', []):
        for _, text in speaker_lines(p.get('dialogue')):
            if foreign := [x for x in sentences(text) if len(x.split()) >= 2 and x in theirs]:
                issues.append(Issue(scene_id, p.get('panel_index'), '', f"dialogue «{text}» is another scene's line "
                                                                        f"({'; '.join(foreign)}): speak only the "
                                                                        "lines this scene's DIALOGUE SEEDs give"))
    return issues


def motion_notes(p3: dict | None, scene_id, source: str = '') -> list[Issue]:
    """Pass 3 advisories, logged and never retried: millimetres in motion_prompt; with WARN_SPEECH=1 and a source,
    dialogue whose words the source mostly lacks (an adapted reply is allowed, so this is only a hint)."""
    speech = bool(source) and os.environ.get('WARN_SPEECH') == '1'
    issues = []
    for p in (p3 or {}).get('panels', []):
        idx = p.get('panel_index')
        if words := _found(_MILLIMETRES, p.get('motion_prompt') or ''):
            issues.append(Issue(scene_id, idx, '', f"motion_prompt measures in millimetres {words}: give face, breath "
                                                   "and finger actions a verb and no number"))
        for line in invented_lines(p.get('dialogue') or '', source) if speech else ():
            issues.append(Issue(scene_id, idx, '', f"dialogue line {line!r} is not in the source text"))
    return issues


_COMES_IN = r'(?:enters?|comes?\s+in|steps?\s+in|walks?\s+in|bursts?\s+in|runs?\s+in|appears?|emerges?)'


def unseen_actor_issues(away: set[str], motion: str, end: dict, scene_id, idx) -> list[Issue]:
    """An actor out of the start frame who acts in the clip must come into it: in the end frame (visual_end's ACTOR
    line) or entering in the motion itself ('Joshua enters through the door'). Otherwise the video model either invents
    a person or drops the action (Oldie 11.4: Bob shoulders aside a Frenki no frame holds)."""
    motion = clean_motion(motion)
    return [Issue(scene_id, idx, name, f"motion_prompt has {name} act, but {name} is in neither the start frame nor "
                                       "visual_end: perform the action with those in frame, or bring them in "
                                       f"('{name} enters through …'); a look toward them names a direction")
            for name in sorted(away)
            if acts_in(name, motion) and not in_end_frame(name, end)
            and not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])\W+(?:\w+\W+){{0,2}}{_COMES_IN}\b", motion, re.I)]


def geometry(text: str) -> set[str]:
    return set(_found(_GEOMETRY, text))


def issues_block(issues: list[Issue]) -> str:
    return ('RULE VIOLATIONS found by the checker in your previous answer — fix every one and change nothing else:\n'
            + '\n'.join(f'- {i}' for i in issues))
