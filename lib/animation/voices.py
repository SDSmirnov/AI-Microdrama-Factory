"""Item 5b (OpenRouter route): per-speaker voice resolution.

OpenRouter refs-only has no <AUDIO_N> passthrough (probes 12-13 in
PROBES.md: the field is absent from the API surface,
allowed_passthrough_parameters=[] on every grok video model), so voices
resolve into PROSE descriptors rendered in the AUDIO block, bound to the
speaker's character <IMAGE_N> tag when one exists.

resolve_voice(panel, bites):
- parses dialogue speakers exactly like the prompt builder does (prefix
  before ':' per line);
- binds the speaker to a character bite by the ref its nick names: the
  bible name or an alias ('Гендир' -> General-Director, `cast.person`), else
  transliterated nickname matching ('Линь' -> 'lin' -> Lin-Wei-ming); an
  unbound speaker gets no character (voiceover_settings.actor named another
  speaker on half the panels: Doppelganger S1P6/P7 spoke in the wrong voice);
- caps descriptors at 3 speakers (model voice limit parity); extras are
  logged and left to the post VO pipeline.

VoiceBite.tag stays empty here — native <AUDIO_N> slots belong to the
untaken x.ai-direct route (needs a separate Grok subscription; user
decision 2026-11-10). The existing TTS/dub pipeline remains untouched.
"""
import logging
import re

from lib.animation.prompt_builder import VoiceBite, _split_dialogue, off_screen
from lib.core.utils import CYR_TO_LAT as _CYR_TO_LAT, cue_words, delivery, off_screen_source
from lib.studio.screenwriter.cast import person

logger = logging.getLogger(__name__)

SPEAKER_LIMIT = 3

_GENDER_WORDS = {"female": "female", "male": "male", "жен": "female", "муж": "male"}  # 'male' is in 'female'
_GENDER_LETTERS = {"f": "female", "m": "male", "ж": "female", "м": "male"}  # steady_voices' one-letter tags


def _norm(name: str) -> str:
    """Latin lowercase letters only — the common denominator for matching."""
    return re.sub(r"[^a-z]", "", (name or "").lower().translate(_CYR_TO_LAT))


def _label(head: str) -> str:
    """Dialogue head minus the gender annotation: 'Ху (мужской)' -> 'Ху'."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", head).strip()


def _gender_word(head: str, settings: dict) -> str:
    """The line's own tag ('Руслан (м)') first: voiceover_settings is the panel narrator's, so on a two-speaker
    panel it gave Ruslan Alisa's female voice (Billionaire S1P4); then settings, which callers pass only when trusted."""
    ann = re.search(r"\(([^)]*)\)", head or "")
    raw = ((ann.group(1) if ann else "") or (settings or {}).get("gender") or "").lower().strip()
    if letter := next((t for t in map(str.strip, raw.split(',')) if t in _GENDER_LETTERS), None):
        return _GENDER_LETTERS[letter]
    for key, word in _GENDER_WORDS.items():
        if key in raw:
            return word
    return "neutral" if off_screen_source(head) is not None else raw or "neutral"


_FEMALE = re.compile(r"\b(?:woman|girl|lady|female|mother|grandmother|wife|actress)\b", re.I)
_MALE = re.compile(r"\b(?:man|boy|gentleman|male|father|grandfather|husband|guy)\b", re.I)
_AGE = re.compile(r"\b(?:of|aged)\s+(\d{1,2})\b|\b(\d{1,2})[- ]years?[- ]old\b|"
                  r"\bin (?:his|her|their) ((?:early|mid|late)[- ]?)?(\d0)s\b", re.I)


def ref_look(info: dict) -> tuple[str, str]:
    """(gender, age words) the ref's own look states — 'man of 55' → ('male', '~55 years old'); '' each where
    it says none. The screenplay's voiceover_settings invented age 32 for him."""
    text = (info or {}).get("video_visual_desc") or (info or {}).get("visual_desc") or ""
    gender = "female" if _FEMALE.search(text) else "male" if _MALE.search(text) else ""
    m = _AGE.search(text)
    age = "" if not m else f"~{m[1] or m[2]} years old" if m[1] or m[2] else \
        f"in {'her' if gender == 'female' else 'his' if gender == 'male' else 'their'} {' '.join(filter(None, [(m[3] or '').strip(' -'), m[4] + 's']))}"
    return gender, age


def _match_bite(slug: str, bites: list):
    """First character bite whose name matches the actor slug."""
    target = _norm(slug)
    if not target:
        return None
    for b in bites or []:
        if b.role != "character":
            continue
        name = re.sub(r"[^a-z]", "", (b.name or "").lower())
        if not name:
            continue
        if target in name or name in target or _norm(slug) in name:
            return b
    return None


def _bind(head: str, bites: list, character_info: dict) -> tuple:
    """(bite, ref) a dialogue head names: the ref by its bible name or alias, the bite showing it, else a bite by
    transliteration; a ref with no bite speaks off-screen."""
    if base := person(_label(head), character_info):
        chars = [b for b in bites or [] if b.role == "character"]
        hit = next((b for b in chars if b.name == base), None) or next(
            (b for b in chars if (character_info.get(b.name) or {}).get("character_ref") == base), None)
        return hit, base
    return _match_bite(_label(head), bites), None


def _descriptor(head: str, settings: dict, bound, use_profile: bool, voice: str = "", look=("", "")) -> str:
    """The ref's voice, else gender (line tag, trusted settings, the ref's look) and age (the ref's look, trusted
    settings); tone from trusted settings. Untrusted settings name another speaker: nothing of theirs is used."""
    trusted = settings if use_profile else {}
    parts = [voice] if voice else []
    gender = _gender_word(head, trusted)
    if gender == "neutral" and look[0]:
        gender = look[0]
    if gender != "neutral" and not voice:
        parts.append(f"{gender} voice")
    if (age := look[1] or (f"~{trusted['age']} years old" if trusted.get("age") else "")) and not voice:
        parts.append(age)
    if tone := trusted.get("tone"):
        parts.append(f"{tone} delivery")
    bind = f", matching the character from {bound.tag} ({bound.name})" if bound is not None else ""
    if not parts:
        return f"natural {gender} delivery{bind}" if bind else ""
    return ", ".join(parts) + bind + "."


def _ref_info(name: str | None, character_info: dict) -> dict:
    """A ref's JSON, a variation's base where the variation states no look of its own."""
    info = character_info.get(name or "", {})
    return info if info.get("voice") or not info.get("character_ref") else {**character_info.get(info["character_ref"], {}), **info}


def _ref_voice(bound, character_info: dict) -> str:
    """The ref's own voice, a variation's from its base: the same voice in every clip."""
    info = character_info.get(bound.name, {}) if bound else {}
    return info.get("voice") or character_info.get(info.get("character_ref"), {}).get("voice", "")


def resolve_voice(panel: dict, bites: list, character_info: dict | None = None) -> list:
    """Per-speaker voice descriptors for the AUDIO block (3 max, logs extras).

    Speaker identity comes from the dialogue nick first (the dialogue prefix
    IS who speaks; CRAB data shows 9/13 panels carry a mismatched
    voiceover_settings.actor). The settings profile (age/tone) is trusted
    only when it names the same character as the nick binding; on a panel
    with voiceover and no dialogue it is the narrator's own.
    """
    heads = list(dict.fromkeys(h for h, _ in _split_dialogue(panel.get("dialogue", "")) if h))
    if len(heads) > SPEAKER_LIMIT:
        logger.warning(
            "    %d dialogue speakers exceeds the %d-voice limit; speakers %s "
            "stay silent in-clip (post VO fallback).",
            len(heads), SPEAKER_LIMIT, heads[SPEAKER_LIMIT:])
        heads = heads[:SPEAKER_LIMIT]
    settings = panel.get("voiceover_settings") or {}
    actor_bite = _match_bite(settings.get("actor"), bites)
    voices = []
    info = character_info or {}
    actors = (panel.get("state") or {}).get("actors")
    # who the clip shows, by the panel's state: a ref the budget dropped (AI_VIDEO_MAX_REFS) is still on screen
    shown = None if actors is None else {a.get("name") for a in actors if a.get("in_frame")} | (
        {a.get("name") for a in actors if a.get("in_frame") is False} - set(off_screen(panel)))
    for head in heads:
        bound, ref = _bind(head, bites, info)
        marked = off_screen_source(head) is not None and (ref is None or ref not in (shown or ()))
        if marked or ref and bound is None and shown is not None and ref not in shown:  # not the face in frame (S1P7)
            voice = info[ref].get("voice", "") if ref else ""
            gender, age = ref_look(_ref_info(ref, info))
            if (tagged := _gender_word(head, {})) != "neutral":
                gender = tagged
            descriptor = (f"{voice}, " if voice else ", ".join(filter(None, [f"{gender or 'natural'} voice", age])) + ", ") + \
                f"{ref or _label(head)}, off-screen: no one in frame speaks this line."
            voices.append(VoiceBite(tag="", speaker=_label(head), line="", kind="off_screen", descriptor=descriptor))
            continue
        if bound is None:
            logger.warning("    Speaker '%s' %s: voice left unbound.", _label(head),
                           f"({ref}) has no reference image in this clip" if ref else "names no character ref")
        # profile applies only when it provably names the SAME speaker;
        # an actor who isn't even on this panel cannot be verified.
        use_profile = bound is not None and actor_bite is bound
        voice = _ref_voice(bound, info) or (info.get(ref) or {}).get("voice", "")
        descriptor = _descriptor(head, settings, bound, use_profile, voice,
                                 ref_look(_ref_info(bound.name if bound else ref, info)))
        if descriptor:
            voices.append(VoiceBite(tag="", speaker=_label(head),
                                    line="", kind="dialogue",
                                    descriptor=descriptor))
    if not heads and (panel.get("voiceover") or "").strip() and (
            descriptor := _descriptor("", settings, actor_bite, True, _ref_voice(actor_bite, info),
                                      ref_look(_ref_info(actor_bite.name if actor_bite else None, info)))):
        voices.append(VoiceBite(tag="", speaker=settings.get("actor") or "", line="",
                                kind="voiceover", descriptor=descriptor))
    return voices


SILENCE = ("NO VOICES, NO SPEECH, NO DIALOGUES, NO TALKING, SFX ONLY. Silent film aesthetic — purely visual "
           "storytelling, no implied dialogue or vocal performance ever.")
# a panel whose lines are only laughter or stage marks: the sounds, no words (Amontillado's "Ha! ha! ha!")
WORDLESS = "NO WORDS, NO DIALOGUE, NO TALKING: only these non-verbal sounds, and no other voice:"


def _on_screen(ref: str, panel: dict) -> str:
    """Where the START frame shows `ref`: its frame side ('Ruslan-Vikontov: frame-left MG, …'), 'on screen' when
    START or the state draws them without a side (a geometry-free START: the blocking holds the sides), else ''."""
    start = panel.get("visual_start") or ""
    if m := re.search(rf"^{re.escape(ref)}\b[^:\n]*:\s*(frame-(?:left|right|center))?", start, re.M):
        return m[1] or "on screen"
    actors = (panel.get("state") or {}).get("actors") or []
    return "on screen" if any(a.get("in_frame") and ref in (a.get("name"), a.get("visual_ref")) for a in actors) else ""


def simple_speech(panel: dict, character_info: dict | None = None) -> str:
    """The speech block of the simple prompt (prompt_builder.simple_video_prompt). Each line names its speaker as
    START does — the ref, not the Cyrillic nick, which the model could not tie to a face — with frame side and voice;
    a speaker START does not draw speaks off-screen. A voiceover keeps its gender (the original x.ai prompt's
    `OFF-SCREEN NARRATOR <gender> VOICE OVER`). No speech: the silence line."""
    info = character_info or {}
    settings = panel.get("voiceover_settings") or {}
    actor = person(settings.get("actor") or "", info)
    lines, seen, said = [], 0, 0
    for head, raw in _split_dialogue(panel.get("dialogue", "")):
        text, cues = delivery(raw)
        ref = person(_label(head), info) if head else None
        trusted = settings if ref and ref == actor else {}
        gender, age = ref_look(_ref_info(ref, info))
        gender = g if (g := _gender_word(head, trusted)) != "neutral" else gender
        voice = _ref_info(ref, info).get("voice") or ", ".join(filter(None, [gender and f"{gender} voice", age]))
        shown = _on_screen(ref, panel) if ref else ""
        seen += bool(shown and text)
        said += bool(text)
        where = shown or ", ".join(filter(None, ["off-screen", off_screen_source(head), "no lips in frame move"]))
        how = ", ".join(filter(None, [where, voice, trusted.get("tone"), cue_words(cues) if text else ""]))
        who = ref or _label(head) or "Speaker"
        lines.append(f'{who} ({how}): "{text}"' if text else f"{who} ({how}), non-verbal only, no words: {', '.join(cues)}")
    vo, vo_cues = delivery(panel.get("voiceover") or "")
    narrated = ""
    if vo:
        gender, age = ref_look(_ref_info(actor, info))
        gender = g if (g := _gender_word("", settings)) != "neutral" else gender
        voice = ", ".join(filter(None, [_ref_info(actor, info).get("voice") or ", ".join(
            filter(None, [age, settings.get("tone")])), cue_words(vo_cues)]))
        narrated = (f"OFF-SCREEN NARRATOR {(gender or 'neutral').upper()} VOICE OVER"
                    f"{f' ({voice})' if voice else ''}; no one in frame moves their lips"
                    f"{' to it, and it overlaps no line' if said else ''}: \"{vo}\"")
    if said:
        rules = (["The lines are spoken one after another, in this order."] if len(lines) > 1 else []) + \
            (["Only the speaking person's lips move."] if seen else [])
        return "\n".join(filter(None, ["DIALOGUE:", *lines, " ".join(rules), narrated]))
    if narrated:
        return "\n".join([narrated, *lines])
    return "\n".join([WORDLESS, *lines]) if lines else SILENCE
