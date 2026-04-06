"""
Structured video prompt builder (Item 3, GROK-VIDEO-PLAN).

build_video_prompt() assembles the prompt from panel metadata + RefBite
(Item 2) + VoiceBite lists — nine fixed blocks in fixed order. Shared by every
animator (Grok via OpenRouter and x.ai direct, Veo); x.ai direct and Veo send
no reference bites. Transport details stay out of here.

Deleted relative to the old _build_prompt paths: raw-dict interpolation,
hardcoded genre line ("Filming Action Movie") and hardcoded lens line
("Arri Alexa Mini LF 50mm"). Veo/quickplay keep their own behavior; these
Grok animators use POSITIVE_PHOTO_LOCKS (positive phrasing) PLUS the hard
prohibition text restored verbatim as the HARD PROHIBITIONS block (real-
clip evidence 2026-11-11: positive phrasing alone doesn't stop the
exaggeration drift — tears, vapor, theatrical facial extremes).
"""
import logging
import os
import re
from dataclasses import dataclass

from lib.animation.base import ANIMATION_PROHIBITIONS
from lib.core.prompts import on_screen, place_physics, scene_setting
from lib.core.utils import ANCHOR, cue_words, delivery, off_screen_source, speaker_lines
from lib.studio.continuity.ledger import area_of, panel_place
from lib.studio.geometry.positions.prop_holders import prop_holder

logger = logging.getLogger(__name__)

_POV_NAMED = re.compile(
    r"(?:(?P<poss>[\w][\w\s'-]*?)\s*'s\s+POV"
    r"|POV\s+from\s+(?P<frm>[\w][\w\s'-]*)"
    r"|over[- ]the[- ]shoulder\s+of\s+(?P<ots>[\w][\w\s'-]*)"
    r"|OTS\s+(?P<ots2>[\w][\w\s'-]*)"
    r"|camera\s+behind\s+(?P<behind>[\w][\w\s'-]*))",
    re.IGNORECASE,
)


def detect_pov_character(lights_and_camera: str, visual_start: str) -> str | None:
    """The character behind the lens of a POV/OTS shot, or None (no such shot, or unnamed)."""
    m = _POV_NAMED.search(f"{lights_and_camera} {visual_start}")
    name = m and next(filter(None, m.groups()), None)
    return name.strip() if name else None

# Lens -> diagonal FOV degrees (full-frame ladder, cinematography standard).
_FOV_LADDER = ((8, 180), (12, 135), (16, 107), (24, 84), (35, 63),
               (50, 47), (85, 29), (135, 18), (200, 12), (300, 8))

# Observable outcome phrases per FOV degree (what the glass does, not adjectives).
_FOV_OUTCOME = {
    180: "edge-warping fisheye: straight lines bend, space balloons at the rim",
    135: "ultra-wide: edge stretching at the frame rim, very deep space",
    107: "very wide: expansive space, mild edge stretching",
    84: "wide: energetic framing, rooms read bigger than they are",
    63: "mildly wide: natural-ish depth with visible background",
    47: "standard: human-scale framing, perspective matches the eye",
    29: "short telephoto: gentle compression, flattering face volume",
    18: "telephoto: background pulled close, flattened depth",
    12: "long telephoto: heavy compression, image layers stacked",
    8: "extreme telephoto: planes stacked, distance shows only in sizes",
}

_SCALE_WORDS = {
    "ECU": "extreme close-up", "CU": "close-up", "MCU": "medium close-up",
    "MS": "medium shot", "MWS": "medium wide shot", "WS": "wide shot",
    "XWS": "extreme wide shot",
}

# Positive-phrasing photoreal guards (replaces the ANIMATION_PROHIBITIONS pile
# in these two animators only; Veo/quickplay keep their existing behavior).
POSITIVE_PHOTO_LOCKS = (
    "PHOTOGRAPHIC REALISM (positive locks): true photographic texture — visible "
    "skin pores and a natural micro-expression range; clean, dry skin; real hair "
    "movement; cloth with weight that wraps the body; one continuous take, the "
    "camera making only the move CAMERA names; light obeys the geometry — bodies "
    "and objects occlude it consistently; art-directed film-grade color."
)

# The single-shot variant keeps the "one continuous take" clause; a
# multi-shot panel must NOT say that, or it contradicts the shot list.
POSITIVE_PHOTO_LOCKS_MULTISHOT = (
    "PHOTOGRAPHIC REALISM (positive locks): true photographic texture — visible "
    "skin pores and a natural micro-expression range; clean, dry skin; real hair "
    "movement; cloth with weight that wraps the body; light obeys the geometry — "
    "bodies and objects occlude it consistently; art-directed film-grade color. "
    "Each shot is a separate take, and the cuts between shots are clean and "
    "motivated."
)

# CAMERA's first line, from Pass 1's movement_intent: "a real operator's small corrective motion" in every clip
# and a handheld line in the style made wan-3.0 drift, orbit and pull back on 8 of 9 Doppelganger S1 panels,
# the Static one included. A move turns or travels on one line; nothing else moves.
CAMERA_MOVES = {
    "Static": "none — a locked-off tripod: zero camera movement, zero zoom, zero pull-back, zero reframing for the "
              "whole clip",
    "Dolly-in": "{speed}dolly-in, straight toward the subject: no pull-back, no orbit",
    "Dolly-out": "{speed}dolly-out, straight back from the subject: no orbit",
    "Pan": "{speed}pan: the camera turns in place on a fixed tripod head; it does not travel or orbit",
    "Tilt": "{speed}tilt: the camera turns up or down in place on a fixed tripod head; it does not travel",
    "Truck": "{speed}lateral truck on a straight line, on the same side of the action: no orbit, no crossing the line",
    "Pedestal": "{speed}pedestal: the camera rises or sinks straight up or down; it does not travel or orbit",
    "Handheld-shake": "handheld: a real operator's small corrective motion around one fixed position; no travel, "
                      "no zoom, no reframing",
}
_SPEEDS = {"Slow": "slow ", "Standard": "", "Burst": "quick "}


def camera_move(panel: dict) -> str:
    """'Camera move: …' for the panel's movement_intent; '' without one (a multi-shot clip lists its own)."""
    intent = (panel.get("drama_requirements") or {}).get("movement_intent") or {}
    move = CAMERA_MOVES.get(intent.get("type"))
    if not move or len(panel.get("shots") or []) > 1:
        return ""
    move = move.format(speed=_SPEEDS.get(intent.get("dynamic_speed"), ""))
    only = "no cut" if intent["type"] == "Static" else "the only camera move in the clip, no cut"
    return f"Camera move: {move[0].upper()}{move[1:]}; {only}."

# Pass 2 copies its template's placeholder brackets: '[MS] [53]mm [low-angle] cam@near exit-door' (WWIMF S2).
_HEADER_RE = re.compile(
    r"^(?:\[SCALE\]\s*)?\[?(?P<scale>[^\]\s]+)\]?\s+\[?(?P<lens>\d{1,3})\]?\s*mm\s+"
    r"\[?(?P<angle>[^\]\s]+)\]?\s+cam@\s*(?:near\s+)?\[?(?P<anchor>[^\]\s]+)\]?",
    re.IGNORECASE,
)
_LIGHTING_LINE_RE = re.compile(r"^(LIGHT|BGD):\s", re.MULTILINE)


@dataclass
class VoiceBite:
    """One resolved voice slot (Item 5b produces these; builder renders them)."""
    tag: str      # "<AUDIO_0>", "<AUDIO_1>", ... — empty on the OpenRouter route
    speaker: str  # ref-side character name for tag binding
    line: str     # spoken text
    kind: str     # "dialogue" | "off_screen" (a speaker the clip does not show) | "voiceover"
    descriptor: str = ""  # prose voice steer (OpenRouter: bound to <IMAGE_N>)


def _words(text: str, cap: int) -> str:
    """Whole sentences of text within cap words: a mid-sentence cut reads as a fragment."""
    out, n = [], 0
    for sentence in _split_sentences(text):
        n += len(sentence.split())
        if n > cap:
            break
        out.append(sentence)
    return " ".join(out)


# a walk in the motion: PHYSICS RULES names footfall only then
_GAIT = re.compile(r"\b(?:gait|strid\w*|walk\w*|shuffl\w*|stagger\w*|pac(?:e|es|ing)|march\w*|strut\w*)\b", re.I)


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9а-я]", "", (name or "").lower().replace("ё", "е"))


def build_spatial_map(scene: dict, catalog, panel: dict | None = None) -> str:
    """Item 8a: the landmarks of the panel's place (a scene may cut between places: ledger.scene_places), else of
    the scene's dominant place; a scene-wide compass or other panels' placements contradict the clip's own."""
    panels = sorted((scene or {}).get("panels", []),
                    key=lambda p: p.get("panel_index", 0))
    if panel is not None:
        here = area_of(panel_place(panel, scene))
        panels = [p for p in panels if area_of(panel_place(p, scene)) == here] or [panel]
    flat = [loc for p in panels for loc in p.get("location_references") or [] if loc]
    if not flat:
        return ""
    loc = max(set(flat), key=flat.count)  # the place's dominant view ref

    info, _ = (catalog.lookup(loc) if catalog else (None, None))
    anchor = None
    if info and (info.get("anchor_points") or {}).get("objects"):
        anchor = info
    else:
        # Populated sibling of the same location: '<loc>-view-<variant>'
        # variant JSONs are often empty; the location's primary (or any
        # populated sibling) carries the shared anchor_points geometry.
        base = re.sub(r"-view-[a-z-]+$", "", (loc or "").lower())
        for slug, candidate in sorted((catalog.info or {}).items()):
            if (slug.startswith(base) and candidate is not info
                    and (candidate.get("anchor_points") or {}).get("objects")):
                anchor = candidate
                break
    if not anchor:
        logger.info("    Spatial map omitted for scene %s: no anchor JSON "
                    "for location ref '%s'.", (scene or {}).get("scene_id"),
                    loc)
        return ""

    # zones too: positions stand on them, and a Disposition on an unlisted [open-field] reads as an invented place
    points = anchor["anchor_points"]
    landmarks = ", ".join(dict.fromkeys(f"[{o['id']}]" for o in [*points.get("objects", []), *points.get("zones", [])]
                                        if o.get("id")))
    return f"Landmarks (stable across every shot in this location): {landmarks}." if landmarks else ""


def _split_sentences(text: str) -> list:
    """Split prose into sentences. Only a period/question/exclamation
    followed by whitespace ends a sentence, so decimals ('0.8m') and
    hyphenated names ('Private-Hu') stay intact."""
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def _fov_for(lens_mm: int) -> int:
    """Nearest ladder entry (ties round to the longer focal = wider claim)."""
    return min(_FOV_LADDER, key=lambda p: (abs(p[0] - lens_mm), -p[0]))[1]


def _parse_header(visual_start: str):
    if not visual_start:
        return None
    return _HEADER_RE.match(visual_start.strip().splitlines()[0])


def _speaker_of(dialogue_line: str) -> str:
    """'Reporter (female): text' -> 'Reporter' (annotation stripped)."""
    head = dialogue_line.split(':', 1)[0]
    return re.sub(r"\([^)]*\)", "", head).strip()


def _split_dialogue(dialogue: str) -> list:
    """Return [(speaker_raw, line_text)] one per spoken line (`utils.speaker_lines`)."""
    return speaker_lines(dialogue)


def _voice_tag_for(speaker: str, voices: list) -> str:
    for v in voices:
        if v.kind != "dialogue":
            continue
        a, b = _norm_name(speaker), _norm_name(v.speaker)
        if a == b or a in b or b in a:
            return v.tag
    return ""


def _active_references(refs: list) -> str:
    has_turn = any(b.role == "location" and getattr(b, "reveal_direction", "") for b in refs)
    lines = []
    for b in refs:
        if b.role == "first_frame":
            lines.append(f"{b.tag}: first frame of the clip, match its framing, composition and content exactly.")
        elif b.role == "location":
            reveal = getattr(b, "reveal_direction", "")
            if reveal:
                lines.append(
                    f"{b.tag} ({b.name} — adjacent space: {reveal}): {b.descriptor} — "
                    "100% matches this reference's architecture, materials and light as that direction enters view; "
                    "do NOT blend or morph it into <IMAGE_0> at 0s.")
            elif has_turn:
                lines.append(
                    f"{b.tag} ({b.name} — opening view around <IMAGE_0> at 0s): {b.descriptor} — "
                    "100% matches the reference for the starting camera direction. "
                    "This controls geometry, materials, light and atmosphere ONLY, not framing.")
            else:
                lines.append(
                    f"{b.tag} ({b.name}): {b.descriptor} — 100% matches the reference. "
                    "This controls geometry, materials, light and atmosphere ONLY, "
                    "not framing.")
        elif b.role == "end_look":
            lines.append(
                f"{b.tag} ({b.name}): {b.descriptor} — the same character's look at the END of the clip. <IMAGE_0> shows "
                "the look before; the action changes one into the other on screen, never at 0s and never by a cut.")
        else:
            lines.append(
                f"{b.tag} ({b.name}, character): {b.descriptor} — 100% matches "
                "the reference; identity must hold frame to frame.")
    return "\n".join(lines)


def _spatial_blocking(prompt_data) -> str:
    lines = []
    # Item 8a: the scene's landmarks first, then the panel's own blocking.
    spatial_map = prompt_data.get("spatial_map") or ""
    if spatial_map:
        lines.append(spatial_map)
    lines.append(prompt_data["vs_clean"])  # LIGHT/BGD lines go to LIGHTING, parsed header or not
    disposition = (prompt_data["panel"].get("visual_disposition") or "").strip()
    if disposition:
        lines.append(f"Disposition: {disposition}")
    off = (prompt_data["panel"].get("state") or {}).get("off_frame_anchors") or []
    anchors = [a for a in prompt_data.get("anchor_refs") or [] if a not in off]
    if anchors:
        lines.append("Locked in place for the entire shot, do not shift: "
                     + ", ".join(anchors) + ".")
    if off:  # background_lines.off_frame_fixtures: the model builds what the motion names
        has_turn = any(b.role == "location" and getattr(b, "reveal_direction", "") for b in prompt_data.get("refs") or [])
        if has_turn:
            lines.append(f"Off-frame at 0s: {', '.join(off)}. Keep <IMAGE_0>'s starting walls intact at 0s "
                         "(never paste off-frame doors/windows onto them); reveal them ONLY along the adjacent "
                         "location reference's direction as the shot turns, tracks or cuts.")
        else:
            lines.append(f"Outside this shot: {', '.join(off)}. Never draw them nor open a wall for them; a look or a "
                         "step toward one goes past the frame edge and touches nothing in frame.")
    return "\n".join(lines)


def _optics(prompt_data) -> str:
    if not prompt_data["header"]:
        return ("no lens data in visual_start — camera behavior follows the "
                "shot description alone")
    m = prompt_data["header"]
    lens = int(m.group("lens"))
    fov = _fov_for(lens)
    scale_word = _SCALE_WORDS.get(m.group("scale").upper(), m.group("scale"))
    return (
        f"lens {lens}mm — diagonal FOV ≈ {fov}° ({_FOV_OUTCOME[fov]}); "
        f"{scale_word}; camera {m.group('angle').lower()} at @{m.group('anchor')}. "
        "One lens for the entire shot."
    )


_VOICE_SOUND = re.compile(r"\b(?:voice\w*|speech|speak\w*|whisper\w*|murmur\w*|talk\w*|dialogue|baritone|tenor|soprano|"
                          r"vocal\w*|narrat\w*)\b", re.I)  # crowd chatter and laughter stay: ambience


# every video prompt opens with it (the full one after its STYLE PREFIX), as the original x.ai prompt did
SFX_ONLY = "BACKGROUND SOUNDS: SFX ONLY, NO MUSIC"


def ambient_sounds(panel: dict) -> str:
    """sound_design minus any voice: a voice among the sounds is a second voice outside the speaker lock ('Quiet
    velvety feminine voice', 'smooth male baritone': Billionaire S3P4, S1P2); the voice lines own speech."""
    return ", ".join(x for x in re.split(r"\s*[,;]\s*", (panel.get("sound_design") or "").strip().rstrip('.'))
                     if x and not _VOICE_SOUND.search(x))


def _talk(panel: dict) -> list:
    """[(head, spoken text, delivery cues)] per dialogue line (`utils.delivery`)."""
    return [(head, *delivery(text)) for head, text in _split_dialogue(panel.get("dialogue", ""))]


def spoken(panel: dict) -> bool:
    """Any word in the panel's dialogue or voiceover; laughter and stage marks are none."""
    return bool(delivery(panel.get("voiceover") or "")[0] or any(words for _, words, _ in _talk(panel)))


def wordless(panel: dict) -> list:
    """Who only laughs or makes a stage-marked sound and says no word: a sound in AUDIO, no speaker in the locks."""
    talk = _talk(panel)
    said = {_speaker_of(h) for h, words, _ in talk if h and words}
    vo, vo_cues = delivery(panel.get("voiceover") or "")
    return list(dict.fromkeys([_speaker_of(h) for h, words, cues in talk if h and cues and not words
                               and _speaker_of(h) not in said] + (["the narrator"] if vo_cues and not vo else [])))


def _nonverbal(who: str, cues: list) -> str:
    return f"{who}, non-verbal only, no words: {', '.join(cues)}"


def _audio_block(panel: dict, voices: list) -> tuple:
    """(audio_text, speaker_names_in_order_or_None). Laughter and stage marks leave the spoken text as delivery
    cues ('Fortunato (m), laughing: …'); a line of nothing else is a non-verbal line, its speaker no speaker."""
    sound = ambient_sounds(panel)
    sound_line = f"Background sounds: {sound or 'ambient'}."
    lines = [sound_line]
    # Voice casting first (Item 5b OpenRouter route: prose descriptors, no
    # native <AUDIO_N> slots) — speaker lines below stay untouched.
    for v in voices:
        if v.descriptor:
            lines.append(f"Voice: {v.speaker or 'narrator'}: {v.descriptor}")
    speakers = []
    away = {v.speaker for v in voices if v.kind == "off_screen"}
    for head, text, cues in _talk(panel):
        tag = _voice_tag_for(head, voices)
        prefix = f"{tag} " if tag else ""
        how = f", {cue_words(cues)}" if cues else ""
        if head and _speaker_of(head) in away:
            how = "".join(f", {x}" for x in (off_screen_source(head), cue_words(cues) if cues else "") if x)
            lines.append(f"{prefix}OFF-SCREEN VOICE ({_speaker_of(head)} speaks it{how}, lips in frame do not move): {text}"
                         if text else f"{prefix}OFF-SCREEN, lips in frame do not move: {_nonverbal(_speaker_of(head), cues)}")
        elif not text:
            lines.append(prefix + _nonverbal(head or "the same person", cues))
        else:
            lines.append(f"{prefix}{head}{how}: {text}" if head else text)
            if head:  # else a continuation line, not another speaker
                speakers.append(_speaker_of(head))
    vo, vo_cues = delivery(panel.get("voiceover") or "")
    vo_tags = [v for v in voices if v.kind == "voiceover"]
    if vo or vo_cues:
        vo_tag = vo_tags[0].tag if vo_tags else ""
        who = vo_tags[0].speaker if vo_tags else ""
        lips = ", ".join(filter(None, [who and f"{who} speaks it", cue_words(vo_cues), "lips do not move"]))
        lines.append(f"{vo_tag} OFF-SCREEN VOICE OVER ({lips}): \"{vo}\"" if vo else
                     f"{vo_tag} OFF-SCREEN VOICE OVER, lips do not move: {_nonverbal(who or 'narrator', vo_cues)}")
    rules = ("\nAt least 1 second of silence after each spoken line; no ad-libs in any language."
             if spoken(panel) else '')
    return "\n".join(lines) + rules, speakers  # a silent clip's Silence lock is its only word on speech


def _hard_prohibitions(prompts: dict = None) -> str:
    """User evidence (2026-11-11): positive locks alone don't stop Grok's
    exaggeration drift (tears, vapor, theatrical facial extremes). The
    prohibition text is restored verbatim — one source of truth with
    lib.animation.base.ANIMATION_PROHIBITIONS (Veo/quickplay keep using
    that constant directly) unless the style ships animation_prohibitions.md."""
    return (prompts or {}).get('animation_prohibitions') or ANIMATION_PROHIBITIONS


_EDIT_NOTES = re.compile(
    r"(?:^|(?<=[.!?\n]))[ \t]*(?:(?:MATCH CUT|OFF-FRAME):[^\n]*?(?:\.(?=\s|$)|(?=\n)|$)"
    r"|{w}(?:,? {w}){{0,5}} (?:is|are) off-frame\b[^.!?\n]*\.)".format(  # a subject, not a clause: 'while she is'
        w=r"(?!(?:at|after|before|when|while|as|but|then|until|he|she|they|it|we)\b)[\w'-]+"), re.M | re.I)


def clean_motion(text: str) -> str:
    """motion_prompt without MATCH CUT and off-frame notes: the video model would draw what they name."""
    return re.sub(r'\n{3,}', '\n\n', re.sub(r'[ \t]{2,}', ' ', _EDIT_NOTES.sub('', text or ''))).strip()


_AMBIENT = re.compile(r'^[ \t]*AMBIENT:[ \t]*(.*?)[ \t]*$\n?', re.M)


def without_ambient(text: str) -> str:
    """The timed beats without Pass 3's AMBIENT note: among the beats it read as the shot's action, and the camera
    went to it ('shadows of gates glide across the rear window glass' drove Billionaire S2P3 out through the glass)."""
    return _AMBIENT.sub('', text).strip()


def ambient(panel: dict) -> str:
    """Pass 3's AMBIENT note, for the background block."""
    return '; '.join(m.rstrip('.') for m in _AMBIENT.findall(clean_motion(panel.get('motion_prompt'))) if m)


def _action_timing(panel: dict, duration: int) -> str:
    """ACTION TIMING — the beat sheet, as a shot list when the panel has
    several shots.

    Single-shot panels keep the existing wording (motion_prompt + "complete
    the full action within the N-second clip").

    Multi-shot panels get an explicit numbered shot list with time windows,
    which is the format today's models are documented to follow for
    multi-shot generation (Seedance 2.0: "Shot 1... Shot 2... Shot 3...").
    The motion_prompt is still appended - it carries the per-actor body
    mechanics that the shot list does not.
    """
    motion = without_ambient(clean_motion(panel.get('motion_prompt')))
    shot_list = _shot_list(panel, duration)
    if shot_list:
        return (
            f"{shot_list}\n"
            f"{motion}\n"
            f"Complete every shot in order within the {duration}-second clip."
        ).strip()
    return (f"{motion} "
            f"Complete the full action within the {duration}-second clip.")


def background_motion(panel: dict) -> str:
    """What each in-frame entity other than the focus does meanwhile (Pass 1A parallel_action): people and props
    annotate put in frame (in_frame; a prop annotate never saw counts when someone drawn holds it); without it the
    video model freezes them or invents a move."""
    state = panel.get('state') or {}
    focus = str(((panel.get('drama_requirements') or {}).get('focus_priority') or {}).get('primary_target') or '').lower()
    drawn = {n for a in state.get('actors') or [] if a.get('in_frame') and (n := a.get('name'))}
    motion = clean_motion(panel.get('motion_prompt')).lower()  # timed beats beat a 'meanwhile' line (S3P4)
    people = [(a['name'], act) for a in state.get('actors') or [] if a.get('name') in drawn
              and a['name'].lower() not in focus and a['name'].lower() not in motion
              and (act := (a.get('parallel_action') or '').strip())]
    things = [(p['name'], act) for p in state.get('props') or [] if p.get('name') and p['name'].lower() not in focus
              and (act := (p.get('parallel_action') or '').strip())
              and p.get('in_frame', prop_holder(state, p['name']) in drawn)]
    lines = [f'- {name}: {act}' for name, act in people + things]
    if bg := ambient(panel):
        lines.append(f'- background, only where the first frame already shows it; the camera does not go to it: {bg}')
    return '\n'.join(lines)


def _positive_locks(panel: dict, refs: list, voices: list, speakers: list) -> str:
    multi = len(panel.get("shots") or []) > 1
    locks = [POSITIVE_PHOTO_LOCKS_MULTISHOT if multi else POSITIVE_PHOTO_LOCKS]
    n_speakers = len(dict.fromkeys(speakers)) if speakers else 0
    mute = wordless(panel)  # laughter-only lines: a sound, not speech
    sounds = (f" Only exception: {', '.join(mute)} {'make' if len(mute) > 1 else 'makes'} the non-verbal sounds in "
              "AUDIO, without words." if mute else "")
    if n_speakers:
        names = ", ".join(dict.fromkeys(speakers))
        locks.append(
            f"Speaker-count lock: Exactly {n_speakers} person"
            f"{'s' if n_speakers > 1 else ''} "
            f"{'speak' if n_speakers > 1 else 'speaks'} "
            f"{'on screen' if any(v.kind == 'off_screen' for v in voices) else 'in this clip'} "
            f"({names}). "
            "Every other visible person stays silent; their lips do not move." + sounds
            + (" This holds in EVERY shot of the clip."
               if len(panel.get("shots") or []) > 1 else ""))
    elif any(v.kind == "off_screen" and v.speaker not in mute for v in voices):
        locks.append("Lip lock: every line is spoken off-screen; no visible person's lips move.")
    elif not spoken(panel):
        # nothing to say: an empty AUDIO left the model to invent speech (Doppelganger S1P8: an English line)
        locks.append("Silence lock: nobody speaks in this clip, on screen or off; mouths stay closed except to "
                     "breathe; no voices, whispers or narration in any language." + sounds)
    for b in refs:
        if b.role == "location":
            if reveal := getattr(b, "reveal_direction", ""):
                locks.append(
                    f"{b.name} ({b.tag}) is an off-screen spatial continuation ({reveal}): "
                    "keep <IMAGE_0> unchanged at 0s and reveal this view's architecture and materials ONLY "
                    "along that direction as the action/camera moves — never morph walls in place.")
            else:
                locks.append(
                    f"{b.name} ({b.tag}) is a geometry, material, light and atmosphere "
                    "reference only — not framing; framing follows the shot "
                    "description.")
    off = [] if multi else off_screen(panel)
    if off:
        locks.append(
            f"Off-screen lock: {', '.join(off)} {'is' if len(off) == 1 else 'are'} NOT in this shot — "
            "never visible: no face, limb, silhouette, shadow or reflection.")
    return "\n".join(locks)


# Both edges of each emotional_beat (the screenplay's word list): above the floor so the face is not blank, below
# the ceiling so it is not a caricature. The ceilings agree with ANIMATION_PROHIBITIONS (no tears, no bared teeth).
EMOTION_RANGE = {
    'tension': ('a set jaw and eyes that track', 'visible trembling or panic'),
    'revelation': ('a slight widening of the eyes and a held breath', 'a gasp or an open mouth'),
    'grief': ('heavy eyelids, a lowered gaze and slack shoulders', 'crying or a crumpled face'),
    'desire': ('a lingering gaze and softened lips', 'an open-mouthed or leering look'),
    'defiance': ('a raised chin and a steady gaze', 'a sneer or shouting'),
    'dread': ('shallow breathing and eyes darting to the threat', 'frozen wide-eyed terror'),
    'relief': ('dropping shoulders and a slow exhale', 'laughing or collapsing'),
    'rage': ('a clenched jaw, flared nostrils and narrowed eyes', 'shouting or bared teeth'),
    'longing': ('a lingering, unfocused gaze', 'tears or a trembling lip'),
    'shock': ('a sharp breath and a brief freeze', 'a gaping mouth held open'),
    'shame': ('a dropped gaze and a half-turned head', 'hiding the face or crying'),
    'triumph': ('a contained half-smile and a straightened back', 'a grin, a cheer or a raised fist'),
    'confrontation': ('squared shoulders and locked eye contact', 'shoving or shouting'),
}


def emotion_range(beat) -> str:
    """'rage — more than …; less than …' for a known beat, else the beat as written."""
    beat = (beat or '').strip()
    edges = EMOTION_RANGE.get(beat.lower())
    return f"{beat} — more than {edges[0]}; less than {edges[1]}" if edges else beat


# a name after these is looked at, spoken to or placed by, not entering: 'head turned toward Manager',
# 'gaze:General-Director', 'off-frame Chief-Accountant' (Doppelganger S1P5/P7/P9 sent the absent man's ref)
_NOT_ENTERING = re.compile(r"(?:\b(?:toward|towards|to|at|onto|on|into|from|with|past|behind|beside|between|of|over"
                           r"|under|near|by|facing|watching|eyeing|addressing|off-frame|off-screen)|gaze:|@)\s*$", re.I)


def in_end_frame(name: str, panel: dict) -> bool:
    """screen_directions say the actor enters, or the end frame has their ACTOR line."""
    return (any(d.startswith(f"{name} enters") for d in panel.get("screen_directions") or [])
            or _drawn(name, panel.get("visual_end")))


def acts_in(name: str, motion: str) -> bool:
    """The cleaned motion names the actor as one who acts: not a word inside an anchor id ('cam@manager-chair'), not
    a gaze or direction target, not an out-of-frame note."""
    return any(not _NOT_ENTERING.search(motion[:m.start()])
               for m in re.finditer(rf"(?<![\w@-]){re.escape(name)}(?![\w-])", motion, re.I))


def enters(name: str, panel: dict) -> bool:
    """The clip lets an out-of-frame actor in: in_end_frame, or the motion has them act. Someone the blocking placed
    out of this frame (`pos`) enters only by in_end_frame, and not when visual_start draws them too: that text was
    written for a frame that held them (Sevens S5P2: the couple in the stands behind the fight, in both frames and
    the motion, came into the clip by the fighters)."""
    if any(a.get("name") == name and a.get("pos") for a in (panel.get("state") or {}).get("actors") or []):
        return in_end_frame(name, {**panel, "visual_end": "" if _drawn(name, panel.get("visual_start"))
                                   else panel.get("visual_end")})
    return in_end_frame(name, panel) or acts_in(name, clean_motion(panel.get("motion_prompt")))


def _drawn(name: str, frame: str | None) -> bool:
    """The frame text has an ACTOR line for them."""
    return bool(re.search(rf"^{re.escape(name)}(?:-[\w-]+)?\s*:", on_screen(frame), re.M))


def own_line(names, line: str) -> bool:
    """The line is one of these people's own: their ACTOR line (timed or not), or a PROP line of a thing on them
    ('PROP: Revolver at Stanton-Frelaine's left breast pocket')."""
    who = "|".join(map(re.escape, names))
    return bool(who and (re.match(rf"\s*(?:[\d.]+s\s+)?(?:{who})(?:-[\w-]+)?\s*:", line)
                         or re.match(rf"\s*PROP:.*?\b(?:{who})(?:-[\w-]+)?['’]s\b", line)))


def without_unseen(panel: dict) -> dict:
    """The panel with the shot text of everyone off screen for the whole clip dropped: their own lines (own_line) in
    visual_start/visual_end, their own timed lines and the clauses they lead in motion_prompt."""
    away = off_screen(panel)
    if not away:
        return panel
    who = "|".join(map(re.escape, away))
    led = re.compile(rf"\s*(?:CONCURRENT:\s*)?(?:{who})(?![\w-])")

    def motion_line(line: str) -> str:
        head, *rest = line.split(";")
        kept = ";".join([head, *(c for c in rest if not led.match(c))])
        return kept if kept == line or kept.rstrip().endswith((".", "!", "?")) else f"{kept.rstrip()}."

    lines = lambda text: "\n".join(l for l in (text or "").splitlines() if not own_line(away, l))
    return {**panel, "visual_start": lines(panel.get("visual_start")), "visual_end": lines(panel.get("visual_end")),
            "motion_prompt": "\n".join(motion_line(l) for l in lines(panel.get("motion_prompt")).splitlines())}


def off_screen(panel: dict) -> list:
    """Actors out of frame for the whole clip: not the POV/OTS source behind the lens (their hands or shoulder
    may show), not anyone the clip lets in (`enters`)."""
    # the detector's capture runs on past the name ("POV from Oli's eyes" -> "Oli's eyes"): match its start
    pov = (detect_pov_character(panel.get("lights_and_camera") or "", panel.get("visual_start") or "") or "").lower()
    return [n for a in ((panel.get("state") or {}).get("actors") or [])
            if a.get("in_frame") is False and (n := (a.get("name") or "").strip())
            and not re.match(rf"{re.escape(n.lower())}\b", pov) and not enters(n, panel)]


# ---------------------------------------------------------------------------
# Blocks derived from Higgsfield's published clip prompt (2026-11-11).
#
# Their prompt is 15 blocks / 10 897 chars for one ~10 s clip and restates
# the same fact SEMANTICALLY across 3-5 blocks with different wording (0
# verbatim duplicates) — semantic reinforcement, which is how a video
# model attends to a fact. Our bug was the opposite (the SAME sentence
# copied N times).
#
# These five are the blocks we were missing. All are $0 (pure prompt text).
# ---------------------------------------------------------------------------

def _format_mode(panel: dict, duration: int) -> str:
    """FORMAT MODE — what kind of clip this is, structurally.

    Higgsfield: "~10s, INT office, STATIC TIGHT, square-on to the CRT glass
    (glass fills frame). 0-0.5s locator of the full screen; then 0.5-10s ONE
    static held FIXED CCTV frame (no zoom) while the action plays ON THE
    SCREEN."

    The key idea: state the clip's TEMPORAL SHAPE, not just its duration. A
    model that knows the shot is "one held frame" does not invent a push-in.

    MULTISHOT: when the panel declares more than one shot
    (`panel["shots"]`, each with its own scale/description), the clip holds
    SEVERAL shots in one generation. Today's models can do that - Seedance
    2.0's documented multi-shot mode takes "Shot 1... Shot 2... Shot 3..."
    in one prompt - and it is the cheapest way to cover a scene: one clip,
    one generation, N beats. Then the clip is NOT one continuous take, so
    the wording changes.
    """
    vs = (panel.get("visual_start") or "").strip()
    scale = ""
    m = re.search(r"\b(ECU|CU|MS|WS|FS)\b", vs)
    if m:
        scale = m.group(1)
    shots = panel.get("shots") or []
    bits = [f"{duration}s clip"]
    if scale:
        bits.append(f"opening shot scale {scale}")
    if len(shots) > 1:
        bits.append(f"{len(shots)} shots inside this one clip")
        return (
            f"{', '.join(bits)}. This is a MULTI-SHOT clip: the action is "
            "divided into the shots listed in ACTION TIMING, in order, with a "
            "clean cut between them. Keep each shot's framing EXACTLY as "
            "described for that shot. The character identity, wardrobe, "
            "location and lighting stay identical across every shot in the "
            "clip."
        )
    bits.append("one continuous take, no cuts, no dissolves, no time jumps")
    still = ((panel.get("drama_requirements") or {}).get("movement_intent") or {}).get("type") == "Static"
    return (f"{', '.join(bits)}. The action plays fully inside this single clip. {HOLD_LIGHT}"
            + (f" {ECU_HOLD}" if scale == "ECU" else "")
            + (" The camera does not move: the first frame's framing is the last frame's." if still else ""))


HOLD_LIGHT = ("The light keeps the first frame's exposure and colour temperature to the last frame: no darkening, "
              "no shift toward dusk, unless the action itself changes the light.")
ECU_HOLD = ("The frame holds the face from brow to chin for the whole clip: no pull-back, no zoom out; anything "
            "below the chin stays out of frame and shows only as the head and face moving.")


def _shot_list(panel: dict, duration: int) -> str:
    """ACTION TIMING for a MULTI-SHOT panel: an explicit shot list.

    The format is Seedance 2.0's documented multi-shot prompt style
    ("Shot 1... Shot 2..."), which is also how a film editor would write
    it. Each shot carries its own scale, its own beat, and its own time
    window, so the model knows where the cut falls.

    Returns "" when the panel is a single shot - the normal ACTION TIMING
    block handles that case.
    """
    shots = panel.get("shots") or []
    if len(shots) <= 1:
        return ""
    lines = []
    t = 0.0
    for i, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            continue
        dur = shot.get("duration") or shot.get("seconds") or 0
        try:
            dur = float(dur)
        except (TypeError, ValueError):
            dur = 0.0
        end = t + dur
        desc = (shot.get("description") or shot.get("action")
                or shot.get("motion") or "").strip()
        scale = (shot.get("scale") or "").strip()
        camera = (shot.get("camera") or "").strip()
        head = f"SHOT {i}"
        if scale:
            head += f" ({scale})"
        if dur:
            head += f" [{t:g}s-{end:g}s]"
        body = " — ".join(p for p in (desc, camera) if p)
        lines.append(f"{head}: {body}")
        t = end
    if not lines:
        return ""
    tail = ""
    if t and abs(t - duration) > 0.5:
        tail = (f" (the shot list totals {t:g}s; the clip is {duration}s — "
                f"compress the final beat to fit)")
    return "\n".join(lines) + tail


def _motion_cadence(duration: int, multi_shot: bool = False) -> str:
    """MOTION CADENCE — the anti-stutter / anti-jitter rule.

    Higgsfield: "A static held tight frame on the glass; the motion is all
    inside the screen, in SMOOTH REAL-TIME motion — NO frame-stutter, NO
    dropped frames, NO jitter/twitching."

    A negative rule aimed at a known video-model failure mode. The video
    prompt is the ONLY place it can be enforced — the QA judge never sees
    the clip's motion.
    """
    tail = ("Each shot is smooth real-time motion and the cuts between "
            "shots are clean and motivated."
            if multi_shot else "One continuous take.")
    return (
        f"Motion runs in smooth real time across the full {duration}s: "
        "NO frame-stutter, NO dropped frames, NO jitter, NO twitching, "
        "NO frame-blending. Movement is fluid and continuous, never sharp "
        f"or jerky. {tail}"
    )


def place_terrain(panel: dict) -> tuple[str, str]:
    """(motion, sound) lines of the panel's place when it is no ground under air (`annotate` writes `terrain`)."""
    return place_physics(**panel.get('terrain') or {})


def _physics_rules(panel: dict) -> str:
    """PHYSICS RULES — grounded weight and object interaction.

    Higgsfield: "Real weight: Cal's and Oli's loose drunken sway and
    over-balance as they gesture and point; the Morris rocks on its springs
    as Horace climbs out; his tense, fast, grounded walk through the gate."

    The idea: name the SPECIFIC physical interactions in this shot and say
    they have weight. Without it, characters slide and props float.
    """
    if motion := place_terrain(panel)[0]:  # "Nothing floats" in open space fought the place
        return f"{motion} Everything keeps real inertia and mass; no clipping through surfaces."
    actors = panel.get("state", {}).get("actors", []) or []
    named = [a.get("name") for a in actors if a.get("in_frame") and a.get("name")]
    if named:
        who = ", ".join(named)
        # footfall and over-balance for people who do not walk asked for big moves (Billionaire S1: two seated in a car)
        walk = "weight shifts, footfall, over-balance and recoil are visible" if _GAIT.search(
            clean_motion(panel.get("motion_prompt"))) else "weight shifts are visible and small moves stay small"
        return (
            f"Real weight and grounded physics throughout: {who} move with "
            f"real inertia — {walk}. Any prop that is touched, picked up, "
            "moved or leaned on responds with real mass: it shifts, "
            "settles, creaks or swings. Nothing floats, nothing slides "
            "weightlessly, no clipping through surfaces."
        )
    return (
        "Real weight and grounded physics throughout: anything that moves "
        "does so with real inertia and mass. Nothing floats, nothing "
        "slides weightlessly, no clipping through surfaces."
    )


_TRAVEL = re.compile(ANCHOR.pattern + r"|\b(?:walk\w*|strid\w*|steps?|stepping|stepped|cross\w*|enter\w*|exit\w*|leav\w*|"
                     r"climb\w*|run\w*|ran|rush\w*|approach\w*|gets? (?:in|out|up|down)|arriv\w*|follow\w*)\b", re.I)


def _location_map(panel: dict) -> str:
    """LOCATION MAP — the MOVEMENT PATH through the shot.

    Higgsfield: "On the screen (STATIC FIXED CCTV of the yard by the
    collapsed gate): the pale yellow RHD Morris stopped up by the gate at
    UPPER-LEFT with HORACE inside; CAL and OLI stand in the collapsed-gate
    gap (CAL LEFT, OLI RIGHT)... Movement path: HORACE gets out of the car
    and walks IN through the gate into the yard (toward the workshop); the
    lads follow him."

    The difference from SPATIAL BLOCKING: SPATIAL BLOCKING says WHERE things
    are; LOCATION MAP says the PATH — where a subject moves TO during the
    clip. We had no movement path anywhere.

    The path comes from motion_action: ACTION TIMING already carries
    motion_prompt, SPATIAL BLOCKING the geography.
    """
    away = off_screen(panel)
    clauses = re.split(r"(?<=[.;])\s+", (panel.get("motion_action") or "").strip())  # one actor per clause
    # travel only: an in-place move restated Pass 1's action beside ACTION TIMING's, with other numbers (Billionaire
    # S1P2: 'turns his torso 45 degrees' where the clip opens turned 45° and pivots 15° more)
    path = " ".join(c for c in clauses if c and _TRAVEL.search(c) and not any(c.startswith(n) for n in away))
    motion = panel.get("motion_prompt") or ""
    path = " ".join(s for s in _split_sentences(path) if s not in motion)
    screen = " ".join(panel.get("screen_directions") or [])
    return "\n".join(filter(None, [f"Movement path: {path}" if path else "", f"On screen: {screen}" if screen else ""]))


STYLE_PREFIX_CHARS = 1400  # Higgsfield's whole STYLE PREFIX is ~800 chars


def _style_prefix(prompts: dict) -> str:
    """STYLE PREFIX — look, lighting and quality, stated once, up front.

    Higgsfield: "STYLE — Grounded photoreal British social-realist
    crime-comedy texture... LIGHTING — Cold and submerged... QUALITY —
    ARRI Alexa capture of the room; the ON-SCREEN footage is BADLY DEGRADED
    period lo-fi VHS CCTV..."

    Their style block is a PREFIX (before the shot description), which
    primes the model to render everything through that lens.

    The storyboard-only fields are EXCLUDED. The style file's
    "FORMAT: Single 2K portrait grid (9 panel-pairs)" describes the IMAGE
    stage - pasting it into a video prompt would tell the video model to
    render a nine-panel grid. "RESOLUTION" is meaningless to a video model
    (it has its own resolution parameter).
    """
    style = (prompts or {}).get("style", "") or ""
    if not style.strip():
        return ""
    # image-stage fields: a video model has its own; CAMERA is the CAMERA block's alone ('restrained handheld
    # micro-movement for commuter chaos…' in the style's camera line drifted every Doppelganger S1 clip)
    # FRAME_SAFETY and PANEL_GRID are the storyboard's; a LENS set fought OPTICS' one lens (Billionaire: 35/50/85/100mm
    # beside a 172mm close-up)
    # CAST is for casting and stills: a clip animates faces already drawn
    skip = ("FORMAT", "RESOLUTION", "ASPECT_RATIO", "RENDER", "CAMERA", "LENS", "FRAME_SAFETY", "PANEL_GRID", "CAST")
    lines = []
    for l in style.splitlines():
        s = l.strip()
        if not s or s.startswith("#") or s.startswith("---"):
            continue
        head = s.split(":", 1)[0].strip().upper()
        if head in skip:
            continue
        lines.append(s)
    out = " ".join(lines)
    if len(out) > STYLE_PREFIX_CHARS:  # whole sentences: a cut word read 'tactile.' (Doppelganger S1)
        kept = []
        for sentence in _split_sentences(out):
            if len(" ".join(kept + [sentence])) > STYLE_PREFIX_CHARS:
                break
            kept.append(sentence)
        out = " ".join(kept)
    return out


# 1 = clips carry no off-screen voiceover (it is dubbed separately: `tts` / `dub`); dialogue stays.
NO_VOICEOVER_ENV = 'NO_VOICEOVER'


def _without_voiceover(panel: dict, voices: list = ()) -> tuple:
    """(panel, voices) minus the voiceover and its voice when NO_VOICEOVER=1."""
    if os.getenv(NO_VOICEOVER_ENV) != '1':
        return panel, list(voices)
    return {**panel, 'voiceover': ''}, [v for v in voices if v.kind != 'voiceover']


def simple_video_prompt(panel: dict, speech: str) -> str:
    """The original x.ai prompt (VIDEO_PROMPT_SIMPLE=1, simple-prompt.txt): prohibitions, fixed genre and lens, the
    panel's start frame, camera, intent and motion, and `speech` (voices.simple_speech: speakers named as START
    names them, with frame side and voice; else the silence line)."""
    intent = (panel.get('motion_intent') or '').strip()
    return (
        f"{ANIMATION_PROHIBITIONS}"
        f"{SFX_ONLY}\n\n"
        f"VIDEO INSTRUCTIONS: Filming Action Movie. Smooth transition, high temporal consistency.\n"
        f"STYLE: Hyper-realistic cinematic photography, shot on Arri Alexa Mini LF with 50mm lens.\n\n"
        f"START: {panel.get('visual_start', '')}\n\n"
        f"CAMERA: {panel.get('lights_and_camera', '')}\n\n"
        + (f"MOTION INTENT: {intent}\n\n" if intent else '')
        + f"ANIMATION: {clean_motion(panel.get('motion_prompt')) or 'Animate this.'}\n\n"
        + ''.join(f"{line}\n\n" for line in place_terrain(panel) if line)
        + f"{speech}\n"
    )


def _scene_setup(scene: dict | None, panel: dict | None = None) -> str:
    """The scene's place and logline; the turn named only on its own panel: 'The scene turns at P4' in P1's clip
    invited the turn's events early (CRAB S1P1: the streetlights' death and the radio's silence)."""
    scene = scene or {}
    where = (scene.get('location') or '').strip()
    turn = scene.get('turn_panel')
    at_turn = "This shot is the scene's turn." if turn and turn == (panel or {}).get('panel_index') else ''
    parts = [p for p in (f"Scene at {where}." if where else '', (scene.get('scene_logline') or '').strip(), at_turn) if p]
    return ' '.join(parts) + ' ' if parts else ''


def far_figures(panel: dict) -> str:
    """The framed people too small for a reference image (annotation.far_figures): <IMAGE_0> alone shows them."""
    return '\n'.join(f"- {f['name']}, {f['m']} m from the camera: as drawn in <IMAGE_0>, as small, in place"
                     for f in panel.get('far_refs') or [])


def build_video_prompt(panel: dict, refs: list, voices: list,
                       duration: int, anchor_refs=None,
                       spatial_map: str = None,
                       prompts: dict = None, scene: dict = None) -> str:
    """Build the structured Grok video prompt (plan Item 3, fixed block order).

    refs: RefBite list from lib.animation.refs.assemble_refs (tag order is
    consumed verbatim — the ACTIVE REFERENCES block binds <IMAGE_N> to the Nth
    entry). voices: VoiceBite list (Item 5b). duration: clip seconds.
    No ACTING block: Pass 3 writes each character's manner into motion_prompt (passes.manner_block); habits pasted
    beside a finished motion fought it. spatial_map: Item 8a per-scene geography block;
    pasted verbatim as SPATIAL BLOCKING's first line when non-empty.

    anchor_refs: optional override; when None the panel's own anchor_refs, else
    its state's (Pass 1A writes them there).
    prompts: optional prompt bundle; used for the STYLE PREFIX block.
    scene: optional; a detour or a scene with its own setting gets a SETTING block instead of the AI_ERA_LOCK guard.
    NO_VOICEOVER=1 drops the panel's voiceover and its voice; dialogue stays.
    """
    panel, voices = _without_voiceover(panel or {}, voices or [])
    panel = without_unseen(panel)
    vs = (panel.get("visual_start") or "").strip()
    header = _parse_header(vs)
    vs_clean = "\n".join(
        l for l in vs.splitlines() if not _LIGHTING_LINE_RE.match(l))
    if anchor_refs is None:
        anchor_refs = panel.get("anchor_refs") or (panel.get("state") or {}).get("anchor_refs")
    pd = {"panel": panel, "visual_start": vs, "header": header, "vs_clean": vs_clean,
          "anchor_refs": anchor_refs, "spatial_map": spatial_map, "refs": refs}
    audio_text, speakers = _audio_block(panel, voices)
    if sound := place_terrain(panel)[1]:
        audio_text = f"{audio_text}\n{sound}".strip()

    dialogue_present = bool((panel.get("dialogue") or "").strip())
    lock_text = _positive_locks(panel, refs, voices,
                                speakers if dialogue_present else [])
    lighting_lines = re.findall(r"^(?:LIGHT|BGD):[^\n]*", vs, re.MULTILINE)
    lighting_text = "\n".join(lighting_lines) if lighting_lines \
        else "lighting follows the reference frame"

    setting = scene_setting(scene)
    era = '' if setting else os.getenv('AI_ERA_LOCK', '').strip()  # Item 10b: era-drift guard
    style_prefix = _style_prefix(prompts)
    location_map = _location_map(panel)
    blocks = []
    if style_prefix:
        # Higgsfield puts STYLE first, as a PREFIX: it primes the model to
        # render everything through that lens.
        blocks.append(("STYLE PREFIX", style_prefix))
    blocks += [
        ("SCENE CONTEXT",
         _scene_setup(scene, panel) +
         f"This shot: {(panel.get('motion_intent') or '').strip()} "
         f"({emotion_range(panel.get('emotional_beat'))})".rstrip()
         + (f" {era}" if era else "")),
        *([("SETTING", setting)] if setting else []),
        ("ACTIVE REFERENCES", _active_references(refs or [])),
    ]
    if location_map:
        # The MOVEMENT PATH, which SPATIAL BLOCKING does not carry.
        blocks.append(("LOCATION MAP", location_map))
    blocks.append(("SPATIAL BLOCKING", _spatial_blocking(pd)))
    if far := far_figures(panel):
        blocks.append(("FAR FIGURES", far))
    blocks += [
        ("OPTICS", _optics(pd)),
        ("CAMERA", "\n".join(filter(None, [camera_move(panel), (panel.get("lights_and_camera") or "").strip()
                                             or "follow the framing in the shot description"]))),
        ("FORMAT MODE", _format_mode(panel, duration)),
        ("ACTION TIMING", _action_timing(panel, duration)),
        *([("BACKGROUND MOTION", f"Meanwhile, in place, without leaving their spots:\n{bg}")]
          if (bg := background_motion(panel)) else []),
        ("PHYSICS RULES", _physics_rules(panel)),
        ("MOTION CADENCE",
         _motion_cadence(duration, multi_shot=len(panel.get("shots") or []) > 1)),
        ("LIGHTING", lighting_text),
        ("AUDIO", audio_text),
        ("POSITIVE LOCKS", lock_text),
        ("HARD PROHIBITIONS", _hard_prohibitions(prompts).rstrip()),
    ]
    lines = [f"{name}: {body}" for name, body in blocks]
    lines.insert(bool(style_prefix), SFX_ONLY)  # right after the STYLE PREFIX, which primes everything after it
    prompt = "\n\n".join(lines)
    logger.debug("built video prompt (%d chars) for panel %s",
                 len(prompt), panel.get('panel_index'))
    return prompt
