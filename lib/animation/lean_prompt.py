"""VIDEO_PROMPT=lean: the image-to-video prompt as what changes, what must not, and what is heard.

The first frame already fixes framing, place, wardrobe and light, so the full prompt's 15 blocks (Billionaire
clips-wan: ~8 KB) restated it: the lens four times, the action up to four times with other numbers, a dozen landmark
ids a 172mm close-up does not show, ~2 KB of text that was the same in every clip. Here each fact appears once:

    SHOT     scale, lens, angle, length; one CAMERA move
    WHO      each reference image bound to a name, a look and a frame side (the speaker binding of simple_speech)
    ACTION   the timed beats, minus the first frame's start state and degree / cm / mm magnitudes the model can't meter
    SPEECH   voices.simple_speech: speakers by ref name and frame side, the narrator's gender, else the silence line
    SOUND, KEEP, AVOID

The same reference images go out as with the full prompt; only the text changes.
"""
import re

from lib.animation.prompt_builder import (SFX_ONLY, _SCALE_WORDS, _parse_header, _shot_list, ambient_sounds,
                                          background_motion, camera_move, clean_motion, off_screen, place_terrain, without_ambient)
from lib.animation.voices import _on_screen
from lib.core.prompts import scene_setting
from lib.core.utils import ANCHOR

LEAN_ENV, LEAN = 'VIDEO_PROMPT', 'lean'

_START_STATE = re.compile(r"(?m)^\s*0s\s+[^:→\n]+:.*\n?")  # '0s Alisa: standing, …': the first frame shows it
# '8 degrees', '30 cm', 'a 50cm step', '2 mm': a video model cannot meter them; the verb and direction stay
_MAGNITUDE = re.compile(r"(?P<more>\s+(?:an additional|a further|another))?\s*\b\d+(?:\.\d+)?\s*"
                        r"(?:degrees?|°|cm|mm|centimet\w*|millimet\w*)(?![\w-])", re.I)
_ANCHOR = ANCHOR  # '[driveway-apron]' → 'the driveway apron': an id in brackets reads as lettering
_FIRST_SENTENCE = re.compile(r"^(?:an?\s+|the\s+)?(.+?[^.]{3})\.(?:\s|$)", re.I)

AVOID = "sweat, tears, saliva, breath vapour, exaggerated faces, morphing objects or bodies."


def _look(descriptor: str) -> str:
    """The ref's look in one sentence: 'A powerful, handsome man of 55 with …' → 'powerful, handsome man of 55 …'."""
    text = (descriptor or '').split(' — ')[0].strip()
    m = _FIRST_SENTENCE.match(text)
    return (m[1] if m else text).strip()


def _who(panel: dict, refs: list, with_refs: bool = True) -> list[str]:
    """One line per reference: its tag bound to a name, look and frame side. Without references sent (image-to-video
    alone) only the people, untagged: a tag would name an image the model never got."""
    has_turn = any(b.role == 'location' and getattr(b, 'reveal_direction', '') for b in refs or [])
    lines = []
    for b in refs or []:
        tag = f'{b.tag} = ' if with_refs else ''
        if b.role == 'first_frame':
            lines.append(f'{b.tag} is the first frame: the clip starts exactly on it.' if with_refs else '')
        elif b.role == 'location':
            reveal = getattr(b, 'reveal_direction', '')
            if reveal:
                lines.append(f"{tag}adjacent view of the place ({b.name}), {reveal}: its architecture, materials and light as it comes into view; keep <IMAGE_0> unchanged at 0s." if with_refs else '')
            elif has_turn:
                lines.append(f"{tag}opening view of the place around <IMAGE_0> at 0s ({b.name}): its materials and light, not the framing." if with_refs else '')
            else:
                lines.append(f"{tag}the place ({b.name}): its materials and light, not the framing." if with_refs else '')
        elif b.role == 'character':
            lines.append(f"{tag}{b.name}: {_look(b.descriptor)}; {_on_screen(b.name, panel) or 'enters during the clip'}.")
        elif b.role == 'end_look':
            lines.append(f"{tag}{b.name}, the same person's look at the end of the clip: {_look(b.descriptor)}; the "
                         "action changes them into it on screen, not at 0s.")
        elif with_refs:
            lines.append(f"{tag}{b.name}: {_look(b.descriptor)}.")
    return [line for line in lines if line]


def _shot(panel: dict, duration: int) -> str:
    m = _parse_header(panel.get('visual_start') or '')
    multi = len(panel.get('shots') or []) > 1
    frame = f"{_SCALE_WORDS.get(m['scale'].upper(), m['scale'])}, {m['lens']}mm, {m['angle'].lower()} — " if m else ''
    return f"{frame}{'shots in order' if multi else 'one take'}, {duration} s."  # CAMERA and KEEP say 'no cut'


def beats(panel: dict) -> str:
    """The timed action without the start state and magnitudes."""
    motion = _START_STATE.sub('', without_ambient(clean_motion(panel.get('motion_prompt'))))
    motion = _MAGNITUDE.sub(lambda m: ' further' if m['more'] else '', motion)  # 'an additional 5 cm' → 'further'
    motion = _ANCHOR.sub(lambda m: f"the {m[1].replace('-', ' ')}", motion)
    return re.sub(r'[ \t]{2,}', ' ', motion).strip()


def lean_video_prompt(panel: dict, refs: list, speech: str, duration: int, scene: dict | None = None,
                      with_refs: bool = True) -> str:
    """The lean I2V prompt; `speech` is voices.simple_speech for the panel (NO_VOICEOVER applied by the caller);
    `with_refs` False when the plan sends the first frame alone."""
    action = '\n'.join(filter(None, [_shot_list(panel, duration), beats(panel) or 'Subtle natural motion only.']))
    away = off_screen(panel)
    keep = ("The first frame's framing, light and colour; faces and clothes exactly as in the references; no new "
            "people or objects" + (f"; {', '.join(away)} stay{'s' * (len(away) == 1)} out of the shot" if away else '')
            + ('' if len(panel.get('shots') or []) > 1 else '; no cut') + '.')
    camera = camera_move(panel).removeprefix('Camera move: ')
    motion, sound = place_terrain(panel)
    blocks = [
        ('SHOT', _shot(panel, duration)),
        ('CAMERA', camera),
        ('', scene_setting(scene)),  # carries its own SCENE SETTING heading
        ('WHO', '\n'.join(_who(panel, refs, with_refs))),
        ('ACTION, in order', f"{action}\n{motion + chr(10) if motion else ''}The whole action fits the {duration} s."),
        ('MEANWHILE, in place', background_motion(panel)),
        ('', speech),
        ('SOUND', f"{ambient_sounds(panel) or 'ambient only'}." + (f' {sound}' if sound else '')),
        ('KEEP', keep),
        ('AVOID', AVOID),
    ]
    return '\n\n'.join([SFX_ONLY, *(f'{head}: {body}' if head else body for head, body in blocks
                                      if body and body.strip())]) + '\n'
