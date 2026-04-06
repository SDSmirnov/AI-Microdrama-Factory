"""Pinhole camera shared by car and room blocking: framing, projection, frame side, facing. Units: metres."""
import math
import os
import re
from dataclasses import dataclass

from lib.core import style_limits
from lib.core.utils import ANCHOR
from lib.studio.geometry.positions.people_names import person_named

# Title of the room blocking prompt block; the panel prompt drops its Disposition line when the block is present.
ROOM_BLOCKING_TITLE = 'ROOM BLOCKING'


def blocking_mode() -> str:
    """AI_BLOCKING (AI_CAR_BLOCKING still read): sketch (block + 3D sketch, default) | text (block only) | off."""
    mode = (os.getenv('AI_BLOCKING') or os.getenv('AI_CAR_BLOCKING') or 'sketch').strip().lower()
    return mode if mode in ('sketch', 'text', 'off') else 'sketch'


def orientation(aspect: tuple[int, int]) -> str:
    return 'landscape' if aspect[0] > aspect[1] else 'portrait'


def scale_frame_m(scale: str, aspect: tuple[int, int]) -> float:
    """The subject size a tight scale fits across this frame's short side."""
    table = style_limits.SCALE_FRAME[orientation(aspect)]
    return table.get(scale, table['MS'])


# What a blocking block wins over, in room and car blocking alike: the lens is computed per panel, so a style's
# "one prime lens" rule or a scene's "35 mm look" must not override it (imagery.md defers to this block).
BLOCKING_OVERRIDES = ('it overrides any lens, focal length, shot size, camera position, frame-left/right, distance '
                      'and facing wording elsewhere in this prompt, including the style\'s lens rules')

# The panel's scale in words. The camera is computed from SCALE_FRAME_M; without this line image models loosen a
# CU to a medium close-up (sketch-vs-render test, 2026-11-29).
SHOT_SIZES = {
    'ECU': 'extreme close-up: eyes, nose and mouth fill the frame; forehead and chin may be cut',
    'CU': 'close-up: one face and the top of the shoulders fill the frame',
    'MCU': 'medium close-up: head to mid-chest',
    'MS': 'medium shot: head to the waist',
    'MS-KNEES': 'medium two-shot: the people side by side fill the frame width, so they show head to the knees',
    'MS-FULL': 'medium two-shot: the people side by side fill the frame width, so they show head to toe; keep them '
               'this large, not a room-wide shot',
    'WS': 'wide shot: whole figures with the space around them',
    'FEET': 'extreme close-up of the feet: shoes and the floor around them fill the frame; no face',
    'HANDS': 'extreme close-up of the hands: the hands and what they hold or touch fill the frame; no face',
}
_FEET = re.compile(r'\b(?:feet|foot|shoes?|stilettos?|heels?|ankles?|boots?|toes?)\b', re.I)
_HANDS = re.compile(r'\b(?:hands?|fingers?|fingertips?|fists?|palms?|knuckles?|grip)\b', re.I)
# the shot held on a body part: 'Hold tightly on Martin's fingers twisting …' (target_trajectory)
_HELD_ON = re.compile(r"\bon\s+(?:(?:his|her|their|the|\w+['’]s)\s+)?(?:\w+\s+){0,2}?"
                      r"(?:hands?|fingers?|fingertips?|fists?|palms?|knuckles?|grip)\b", re.I)
PART_SCALES = ('FEET', 'HANDS')  # body-part inserts: no face in frame


# Where a frame's bottom edge crosses a body, metres below the head centre (Pose.head_z). The frame's width sets a
# tight scale, so a 9:16 CU runs below the collarbones; a fixed 'nothing below the collarbones' made the judge demand
# crops the frame cannot give (WWIMF: 'remove the waist', 'collarbones up' on an over-the-shoulder CU).
BODY_EDGES = ((0.13, 'the chin'), (0.26, 'the collarbones'), (0.4, 'the upper chest'), (0.52, 'mid-chest'),
              (0.68, 'the waist'), (0.85, 'the hips'))


def bottom_edge_line(name: str, drop_m: float, aspect: tuple[int, int]) -> str | None:
    """The body line the frame's bottom edge crosses, drop_m below the subject's head centre; None past the hips."""
    if drop_m > BODY_EDGES[-1][0] + 0.1:
        return None
    part = min(BODY_EDGES, key=lambda edge: abs(edge[0] - drop_m))[1]
    side = 'width' if aspect[0] < aspect[1] else 'height'  # the short side: SCALE_FRAME_M fits it
    return (f"Bottom edge: the frame crosses {name} at {part}; this {aspect[0]}:{aspect[1]} frame's {side} sets the "
            'scale, so that is this shot size — no looser, and no tighter crop.')


def shot_size_line(scale: str) -> str:
    return f'Shot size: {SHOT_SIZES.get(scale, SHOT_SIZES["WS"])}.'


@dataclass(frozen=True)
class Camera:
    position: tuple[float, float, float]
    target: tuple[float, float, float]
    hfov: float          # horizontal, degrees
    vfov: float
    hidden_seat: str | None = None   # POV owner: the camera sits in their head


def _scale_fov(fov: float, ratio: float) -> float:
    return math.degrees(2 * math.atan(math.tan(math.radians(fov) / 2) * ratio))


def frame_fovs(fov: float, aspect: tuple[int, int], axis: str) -> tuple[float, float]:
    """(hfov, vfov) with `fov` on axis 'h' (wide shots: people run across both 9:16 and 16:9)
    or 'short' (tight scales: a CU fills the short side)."""
    w, h = aspect
    if axis == 'short' and w > h:
        return _scale_fov(fov, w / h), fov
    return fov, _scale_fov(fov, h / w)


SKETCH_HFOV_MAX = 100.0  # a wider sketch lens bends the place more than its reference view does


def sketch_width(aspect: tuple[int, int], hfov: float, view_aspect: float) -> float:
    """Sketch width over frame width: the location view's proportions (width / height, 0 = unknown) at the frame's
    height, so a close-up keeps the place around the subject; 1 when the view is no wider than the frame."""
    w, h = aspect
    k = min(view_aspect * h / w, math.tan(math.radians(SKETCH_HFOV_MAX) / 2) / math.tan(math.radians(hfov) / 2))
    return k if k > 1.05 else 1.0


# open gate (AI_SKETCH_CROP): a portrait panel is rendered at this aspect, then cropped. A car's is wider: 3:4 is 1.33
# frames across, too little cabin around a close shot (vehicle_geometry.CAR_SKETCH_WIDTH)
GATE_ASPECT, CAR_GATE_ASPECT = (3, 4), (4, 3)


def gate_width(aspect: tuple[int, int], gate: tuple[int, int]) -> float:
    """Open-gate image width over frame width, at the frame's height."""
    w, h = aspect
    return gate[0] * h / (gate[1] * w)


def gate_fits(aspect: tuple[int, int], hfov: float, gate: tuple[int, int]) -> bool:
    """The gate's lens stays within SKETCH_HFOV_MAX: a 9:16 frame's up to 83.6° at 3:4, 53.4° at 4:3."""
    return gate_width(aspect, gate) * math.tan(math.radians(hfov) / 2) <= math.tan(math.radians(SKETCH_HFOV_MAX) / 2)


def gate_line(aspect: tuple[int, int], gate: tuple[int, int]) -> str:
    """The render's frame rule for an open-gate panel: the image is wider than the panel and cropped to it."""
    w, h = aspect
    return (f'OPEN GATE: render the whole {gate[0]}:{gate[1]} image; the panel is its central {w}:{h} '
            f'strip ({1 / gate_width(aspect, gate):.0%} of the width), cropped out after rendering. Compose for that strip: '
            'every person, every named prop and the subject\'s whole head lie inside it, and the shot size is '
            'measured on it. The sides only continue the place around it (walls, furniture, light, depth) and hold '
            'no person the text does not place there.')


def frame_band_line(place: str, image: int = 1) -> str:
    """The block's note for a widened sketch (`sketch_width` > 1): blocking_sketch._mark_frame dims its sides."""
    return (f'IMAGE {image} is wider than the panel: the panel frame is its undimmed central band between the two black lines. '
            f'The dimmed sides only show the {place} around the frame, to match the sketch to the location reference: '
            'never draw them.')


def parse_aspect(aspect: str) -> tuple[int, int]:
    try:
        w, h = (int(p) for p in aspect.split(':'))
        return (w, h) if w > 0 and h > 0 else (9, 16)
    except (ValueError, AttributeError):
        return 9, 16


_OWNER = re.compile(r"([^\W\d][\w-]*(?:\s+[^\W\d][\w-]*)?)['’]s\b")  # "Janet-Marie Patzig's hands"


def _owner(text: str, names: list[str]) -> str:
    """Whose a focus target is, of the panel's `names` if one fits: "Janet's hands", 'Janet-Marie-Patzig hand'."""
    said = m.group(1).lower() if (m := _OWNER.search(text)) else ''
    return person_named(said or text, names) or said


def part_shot(panel: dict) -> str | None:
    """'FEET' or 'HANDS': a close shot on someone's feet or hands. Feet when a focus target names them; hands when
    one does, or the shot is held on them ('Hold tightly on Martin's fingers …'), and no focus target is a face
    (Learning S1P4: an ECU of fingers twisting the bedsheet aimed at the head and was written as a face) — but
    another person's face at the frame's edge (Sevens S2P6: Janet's hands on the lighter, Frelaine's eye over the
    gun sight in the foreground) is no face shot."""
    drama = panel.get('drama_requirements') or {}
    focus = drama.get('focus_priority') or {}
    if scale_of(panel) not in ('CU', 'ECU') or not isinstance(focus, dict):
        return None
    primary, secondary = str(focus.get('primary_target') or ''), str(focus.get('secondary_target') or '')
    targets = f"{primary} {secondary}"
    if _FEET.search(targets):
        return 'FEET'
    move = drama.get('movement_intent') or {}
    held = str(move.get('target_trajectory') or '') if isinstance(move, dict) else ''
    names = [a['name'] for a in (panel.get('state') or {}).get('actors') or [] if a.get('name')]
    mine, theirs = _owner(primary, names), _owner(secondary, names)
    other = mine and theirs and mine != theirs
    faced = _FACE_FIRST.search(primary) or not other and _FACE_FIRST.search(secondary)
    if not faced and (_HANDS.search(targets) or _HELD_ON.search(held)):
        return 'HANDS'
    return None


def feet_shot(panel: dict) -> bool:
    """A close shot whose focus targets are someone's feet or shoes."""
    return part_shot(panel) == 'FEET'


# not a hyphenated compound (screen-left, TV-Camera) nor the screen's light
SCREEN_DEVICE = re.compile(
    r"\b(?:(?:smart|cell|mobile )?phones?|smartphones?|iphones?|laptops?|tablets?|ipads?|monitors?|screens?|displays?"
    r"|computers?|tvs?|televisions?|dashboards?|navigators?|gps|sat-?navs?|infotainment|consoles?|terminals?|pagers?"
    r"|e-readers?|kindles?|smartwatch(?:es)?)\b(?!-|\s+(?:light|glow|glare|reflection)\b)", re.I)
_FACE_FIRST = re.compile(r"\b(?:face|eyes?|profile|gaze|expression|reaction|lips|mouth|brow|tears?|jaw|chin|cheeks?"
                         r"|smile)\b", re.I)


# a prop that shows something: what its state says it does (a monitor named 'Ekran-Chenya' displaying a map); never
# a bare 'showing', which any object does (Sevens.07 S5P8: the lighter's 'base showing .38 bore' was filmed as a phone
# over Janet's shoulder, her back filling the frame)
_SHOWS = re.compile(r"\b(?:display(?:s|ing|ed)?|readouts?|scrolling|lit (?:screen|display)|pixels?"
                    r"|on-?screen|log lines?|terminal log|interface|UI)\b", re.I)


def _state_prop(panel: dict, text: str) -> dict | None:
    """The state prop a focus target names: its exact name, or the name inside the text ('box 16 on Chek-List')."""
    props = [p for p in (panel.get('state') or {}).get('props') or [] if p.get('name')]
    low = text.lower()
    return next((p for p in props if p['name'].lower() == low.strip()), None) or next(
        (p for p in props if re.search(rf"(?<![\w-]){re.escape(p['name'].lower())}(?![\w-])", low)), None)


def _shows_content(prop: dict) -> bool:
    text = ' '.join(str(prop.get(k) or '') for k in ('name', 'position', 'prop_change', 'parallel_action'))
    return bool(SCREEN_DEVICE.search(text) or _SHOWS.search(text))


# a camera_position clause that places the lens by a device rather than filming it ('near the terminal')
_PLACED_BY = re.compile(r"\b(?:near|at|by|beside|behind|from|over|past|across|beyond|in\s+front\s+of)\b", re.I)
# ...and one that films its face: a car's 'center console' is where a camera stands, not a screen
_SCREEN_FACE = re.compile(r"\b(?:screens?|displays?|readouts?)\b|\bfill(?:s|ing)?\s+(?:the\s+)?frame\b", re.I)


def _framed_screen(panel: dict) -> str | None:
    """The clause of a CU or ECU's camera_position that frames a screen device ('tutor-computer-terminal screen on
    tutor-desk filling frame', Learning S1P3: the primary target named the essay on it)."""
    if scale_of(panel) not in ('CU', 'ECU'):
        return None
    for clause in re.split(r'[,;]', panel.get('camera_position') or ''):
        if (m := SCREEN_DEVICE.search(clause)) and _SCREEN_FACE.search(clause) \
                and not _PLACED_BY.search(clause, 0, m.start()) and not _FACE_FIRST.search(clause, 0, m.start()):
            return clause.strip()
    return None


def screen_device(panel: dict) -> str | None:
    """The focus target of a screen insert: a non-wide shot whose primary target (or an over-the-shoulder's
    secondary) names a screen device, with no face named before it, or names a state prop whose state says it
    displays something (a transliterated ref name such as 'Ekran-Chenya' names no device word: CRAB S2P7). A close
    shot whose camera_position frames a device (_framed_screen) is that device before the content its prop shows:
    the viewer is who looks at the device (Learning S1P3: the essay on the tutor's terminal went to Martin, 2.9 m
    away, the monitor's back to the lens)."""
    drama = panel.get('drama_requirements') or {}
    focus = drama.get('focus_priority') or {}
    if scale_of(panel) == 'WS' or not isinstance(focus, dict):
        return None
    texts = [str(x) for x in (focus.get('primary_target'),
             *([focus.get('secondary_target')] if drama.get('composition_style') == 'Over-the-shoulder' else []))
             if x]
    found = next((t for t in texts if (m := SCREEN_DEVICE.search(t)) and not _FACE_FIRST.search(t, 0, m.start())), None)
    if found or texts and _FACE_FIRST.search(texts[0]):
        return found
    if framed := _framed_screen(panel):  # the device the lens frames, not the content shown on it
        return framed
    prop = texts and _state_prop(panel, texts[0])
    return prop['name'] if prop and _shows_content(prop) else None


def insert_prop(panel: dict) -> str | None:
    """A CU or ECU whose primary target is a prop of the panel's state (a checklist, a radio, a letter), not a
    person, a face or a screen: an insert on the object. The camera frames the prop, not whoever holds it
    (CRAB S2P2/P8: the checklist under Chen's hand became a frontal portrait of Chen)."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    if scale_of(panel) not in ('CU', 'ECU') or not isinstance(focus, dict) or screen_device(panel):
        return None
    text = str(focus.get('primary_target') or '')
    move = (panel.get('drama_requirements') or {}).get('movement_intent')
    held = str(move.get('target_trajectory') or '') if isinstance(move, dict) else ''
    # the shot held on a face behind the prop is a face shot (Sevens.07 S7P14: 'the raised lighter's base and Janet's
    # face behind it' as she speaks)
    if not text or _FACE_FIRST.search(f"{text} {held}") or _FEET.search(text) or _HANDS.search(text):
        return None
    actors = [str(a.get('name') or '').lower() for a in (panel.get('state') or {}).get('actors') or []]
    if text.lower() in actors:
        return None
    prop = _state_prop(panel, text)
    return prop['name'] if prop else None


_SCREEN_SIZES = {
    'ECU': "the screen's content fills the frame edge to edge",
    'CU': 'the device fills the frame, a soft sliver of shoulder at one edge',
    'MCU': "the screen large in the frame centre, the viewer's shoulder and the back of the head soft in the foreground",
}


_INSERT_SIZES = {
    'ECU': "the object's detail (writing, a mark, a dial) fills the frame edge to edge",
    'CU': 'the object fills the frame, a soft sliver of hand, sleeve or shoulder at one edge at most',
}


def insert_line(viewer: str, prop: str, scale: str, kind: str = 'prop') -> str:
    """shot_size_line for a prop insert: the object is the subject, the person around it at most a soft edge.
    kind: 'prop' resting on a surface (over the shoulder), 'held' in the hands or 'worn' on the body (from in front)."""
    where = {'worn': f"on {prop} carried on {viewer}'s body, the lens facing their chest",
             'held': f"on {prop} in {viewer}'s hands, from in front of them"}.get(kind, f"over {viewer}'s shoulder onto {prop}")
    return (f"Shot size: {scale} insert {where}: {_INSERT_SIZES.get(scale, _INSERT_SIZES['CU'])}. {prop} is "
            "sharp and readable in the frame centre; the face is not visible (out of frame above or behind the lens).")


def screen_line(viewer: str, device: str, scale: str) -> str:
    """shot_size_line for a screen insert."""
    return (f"Shot size: screen insert over {viewer}'s shoulder onto {device}: "
            f"{_SCREEN_SIZES.get(scale, _SCREEN_SIZES['MCU'])}. The screen faces the lens (within 20° of flat-on), "
            "sharp and evenly lit, its content large and legible; the face is not visible.")


SUN_DEFAULT = {'azimuth_deg': 315, 'elevation_deg': 40}  # behind View-Primary's camera, over its left shoulder
_OVERCAST = re.compile(r'\b(?:overcast|(?<!partly )cloudy|rain(?:y|ing|fall)?|fog(?:gy)?|storm(?:y)?|'
                       r'snow(?:fall|ing|storm)|blizzard|falling snow|snow (?:falls|falling))\b', re.I)  # lying snow may be sunlit
_DARK = re.compile(r'\b(?:night|nighttime|twilight|moonlit|moonlight)\b', re.I)
_LOW_SUN = re.compile(r'\b(?:sunrise|sunset|dawn|dusk|golden hour|early morning|late afternoon)\b', re.I)
_HIGH_SUN = re.compile(r'\b(?:noon|midday)\b', re.I)
_DAY = re.compile(r'\b(?:day(?:light|time)?|morning|afternoon|sunny|sunlit|sunlight)\b', re.I)


def is_sunlit(light: str) -> bool:
    return any(p.search(light) for p in (_LOW_SUN, _HIGH_SUN, _DAY))


def is_night(light: str) -> bool:
    return bool(_DARK.search(light)) and not is_sunlit(light)


def sun_line(forward: tuple[float, float], light: str, sun: dict | None = None, medium: str = 'air') -> str:
    """The sun and its shadows for a camera looking along `forward` (place metres); '' when `light` has no sun, or
    under water (light is what the scene names, falling off through the water). In vacuum the sun stays, with no sky
    light to fill its shadows."""
    light = light or ''
    low, high = _LOW_SUN.search(light), _HIGH_SUN.search(light)
    if medium == 'water' or _OVERCAST.search(light) or is_night(light):
        return ''
    sun = {**SUN_DEFAULT, **(sun or {})}
    elevation = 15 if low else 65 if high else sun['elevation_deg']
    a = math.radians(sun['azimuth_deg'])
    sx, sy = math.sin(a), -math.cos(a)
    n = math.hypot(*forward) or 1.0
    fx, fy = forward[0] / n, forward[1] / n
    along, side = sx * fx + sy * fy, sx * fy - sy * fx  # +1: ahead of the lens / on frame-right
    near, far = ('right', 'left') if side > 0 else ('left', 'right')
    skew = abs(side) > 0.3
    if along < -0.5:
        where = f"behind the camera{f', over its {near} shoulder' if skew else ''}"
        fall = f"away from the camera{f' and toward frame-{far}' if skew else ''}"
        lit = 'surfaces facing the camera are sunlit'
    elif along > 0.5:
        where = f"ahead of the camera{f', above frame-{near}' if skew else ''}"
        fall = f"toward the camera{f' and frame-{far}' if skew else ''}"
        lit = 'surfaces facing the camera are in shade, with bright rims'
    else:
        where, fall = f'to frame-{near}, beside the camera', f'toward frame-{far}'
        lit = f'sides facing frame-{near} are sunlit, the others in shade'
    return (f"SUN: {elevation}° above the horizon, {where}; shadows fall {fall}, about "
            f"{1 / math.tan(math.radians(elevation)):.1f}× the height of what casts them; {lit}. "
            "One sun lights every view of this place; this overrides any other sun direction in this prompt."
            + (" No sky light, no air: shadows are pitch black and hard-edged." if medium == 'vacuum' else ''))


def scale_of(panel: dict) -> str:
    raw = (panel.get('scale') or (panel.get('drama_requirements') or {}).get('shot_scale') or '').upper()
    return next((k for k in ('ECU', 'MCU', 'CU', 'MS') if raw.startswith(k) or f'({k})' in raw), 'WS')


# Where a prop rests below a close shot's bottom edge, by its state position (anchor ids stripped first)
_LOW = re.compile(r"\b(?:knees?|lap|thighs?|hips?|waist|belt|pockets?|at (?:his|her|their) sides?|floor|parquet"
                  r"|carpet|rug|ground|planted|propped)\b", re.I)


def below_frame_props(panel: dict) -> list[str]:
    """Props a CU/ECU/MCU cannot show: resting low (on a knee, in a pocket, planted on the floor) and not a focus
    target. Listed in its refs, the image model drew them anyway, raised into the frame (WWIMF S2P2/P4: the knife from
    his knee to his throat; S2P8: the cane handle at Evelin's chin)."""
    if scale_of(panel) not in ('ECU', 'CU', 'MCU') or part_shot(panel):
        return []
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    named = f"{focus.get('primary_target') or ''} {focus.get('secondary_target') or ''}".lower() \
        if isinstance(focus, dict) else ''
    shown = ' '.join([*(panel.get('references') or []), panel.get('visual_start') or '', panel.get('visual_end') or '']).lower()
    # the first clause places the prop ('clutched against the bodice, two scraps on the parquet' is at the bodice)
    return [name for p in (panel.get('state') or {}).get('props') or []
            if (name := p.get('name')) and name.lower() not in named and name.lower() in shown
            and _LOW.search(re.split(r'[,;]', ANCHOR.sub('', p.get('position') or ''))[0])]


# not inside kebab anchor ids: 'beneath overhead-skylight' (Sniper S3P1)
_AERIAL_WORDS = re.compile(r"(?<![\w-])(?:aerial|bird'?s[- ]eye|top[- ]down)(?![\w-])", re.I)
# the camera's own craft: where its text opens, 'from' it, or a 'helicopter shot'; else it is what the lens looks at
_CRAFT = r'(?:helicopter|drone)(?![\w-])'
_LOOKED_AT = (r'\b(?:(?:look|fac|tilt|track|follow|hid|flee)\w*|away|to|towards?|up|at|with|beyond|past|behind|under(?:neath)?|below|'
              r'beneath|by|near|beside)\b')
_FROM_CRAFT = re.compile(
    rf"^(?:(?!{_LOOKED_AT})[^,;])*?(?<![\w-]){_CRAFT}"
    rf"|(?:^|[,;]|\b(?:view|shot|seen|down|high|camera))\s*from\s+(?:[\w'-]+\s+){{0,3}}?{_CRAFT}"
    rf"|(?<![\w-]){_CRAFT}\s+(?:shot|view|pov|camera)\b", re.I)
_FROM_BELOW = ('Low-angle', "Worm's-eye")
_HIGH_WORDS = re.compile(r"(?<![\w-])(?<!helicopter )(?<!drone )(?:overhead|crane)(?![\w-])", re.I)  # only height: a stated angle wins


def is_aerial(panel: dict) -> bool:
    """A wide shot from above: bird's-eye angle or an aerial/crane camera_position. Such a shot gets the text
    disposition, not a sketch. camera_z is the panel camera's output, never read here: a 'High-angle' WS from the
    screen of a 2.6 m control room with camera_z 0.8 lost its blocking, its sketch, and the third chair (Lincor S1P7).
    'crane' and 'overhead' are aerial only when no other camera_angle is stated: a 'High-angle' WS 'crane near
    entrance-door' is the panel camera's high angle, in the room (Eagan S2P1). A low angle is never aerial, whatever
    flies in it."""
    angle = (panel.get('drama_requirements') or {}).get('camera_angle')
    text = panel.get('camera_position') or ''
    return scale_of(panel) == 'WS' and (
        angle == "Bird's-eye" or angle not in _FROM_BELOW and bool(_AERIAL_WORDS.search(text) or _FROM_CRAFT.search(text))
        or (not angle and bool(_HIGH_WORDS.search(text))))


def tight_fov(fov: float, aspect: tuple[int, int], scale: str, distance: float) -> tuple[float, float]:
    """(hfov, vfov) narrowed so the scale's subject width fills the short side, never wider than `fov`."""
    mount_short = min(frame_fovs(fov, aspect, 'h'))
    tight = math.degrees(2 * math.atan(scale_frame_m(scale, aspect) / 2 / max(0.2, distance)))
    return frame_fovs(max(8.0, min(mount_short, tight)), aspect, 'short')


def basis(cam: Camera):
    f = [t - p for t, p in zip(cam.target, cam.position)]
    n = math.sqrt(sum(c * c for c in f)) or 1.0
    f = [c / n for c in f]
    r = [f[1], -f[0], 0.0]  # f × z_up
    rn = math.hypot(r[0], r[1])
    r = [c / rn for c in r] if rn > 1e-6 else [1.0, 0.0, 0.0]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    return f, r, u


def project(cam: Camera, point) -> tuple[float, float, float]:
    """(img_x, img_y, depth): img in [0,1] when on frame, img_y = 0 at the top. Matches the render engine's camera."""
    f, r, u = basis(cam)
    d = [p - c for p, c in zip(point, cam.position)]
    z = sum(a * b for a, b in zip(d, f))
    if z <= 1e-6:
        return math.nan, math.nan, z
    x = sum(a * b for a, b in zip(d, r)) / z
    y = sum(a * b for a, b in zip(d, u)) / z
    tx, ty = math.tan(math.radians(cam.hfov) / 2), math.tan(math.radians(cam.vfov) / 2)
    return 0.5 + x / (2 * tx), 0.5 - y / (2 * ty), z


def lateral(cam: Camera, point) -> str | None:
    """frame-left/right, on or off frame; None behind the camera."""
    f, r, _ = basis(cam)
    d = [p - c for p, c in zip(point, cam.position)]
    if sum(a * b for a, b in zip(d, f)) <= 0:
        return None
    return 'frame-right' if sum(a * b for a, b in zip(d, r)) > 0 else 'frame-left'


def _face_cos(cam: Camera, head, face_xy) -> float:
    """cos of the angle between where the head faces and the lens, seen from the head (floor plane)."""
    to_cam = [c - h for c, h in zip(cam.position, head)]
    n = math.hypot(to_cam[0], to_cam[1]) or 1.0
    fn = math.hypot(*face_xy) or 1.0
    return (face_xy[0] * to_cam[0] + face_xy[1] * to_cam[1]) / n / fn


# What of a head the lens sees, by the angle between its face and the lens: both eyes, one eye and the nose in
# silhouette, no eye. The bounds are facing()'s (cos ±0.34 ≈ 70°/110°); a head within HEAD_MARGIN_DEG of one may be
# read as either side.
HEAD_VIEWS = {'face': (0.0, 70.0), 'profile': (70.0, 110.0), 'back': (110.0, 180.0)}
HEAD_MARGIN_DEG = 12.0


def head_views(cam: Camera, head, face_xy) -> tuple[str, ...]:
    """The HEAD_VIEWS a judge may read this head as: 'Ruslan three-quarter from behind' (~140°) is ('back',)."""
    a = math.degrees(math.acos(max(-1.0, min(1.0, _face_cos(cam, head, face_xy)))))
    return tuple(v for v, (lo, hi) in HEAD_VIEWS.items() if lo - HEAD_MARGIN_DEG <= a <= hi + HEAD_MARGIN_DEG)


def pitch_down(cam: Camera) -> float:
    """Degrees the lens looks below the horizon."""
    return -math.degrees(math.asin(max(-1.0, min(1.0, basis(cam)[0][2]))))


_OVERHEAD_DEG = 70  # looking down steeper than this, a lens sees crowns and shoulders: no face, profile or back of a head


def facing(cam: Camera, head, face_xy) -> str:
    """How a head turned along face_xy reads in this camera."""
    _, r, u = basis(cam)
    if pitch_down(cam) > _OVERHEAD_DEG:
        across, up = (face_xy[0] * a[0] + face_xy[1] * a[1] for a in (r, u))
        way = (('right' if across > 0 else 'left') if abs(across) > abs(up) else 'top' if up > 0 else 'bottom')
        return f'seen from above, the crown of the head and the shoulders, facing frame-{way}'
    cos_a = _face_cos(cam, head, face_xy)
    side = 'frame-right' if face_xy[0] * r[0] + face_xy[1] * r[1] > 0 else 'frame-left'
    if cos_a > 0.87:
        return 'face toward the camera'
    if cos_a > 0.34:
        return f'three-quarter toward the camera, turned to {side}'
    if cos_a > -0.34:
        return f'in profile, facing {side}'
    if cos_a > -0.87:
        return f'three-quarter from behind, turned to {side}'
    return 'back of the head to the camera'


def on_frame(p) -> bool:
    """A projected point (img_x, img_y, depth) in front of the lens and within the frame, with a 2% edge margin."""
    return p[2] > 0 and -0.02 <= p[0] <= 1.02 and -0.02 <= p[1] <= 1.02


_LENS_DEG = 15     # a gaze target within this angle of the lens, seen from the head: the look passes the lens
_LEVEL_DEG = 7     # head pitch within ±this reads as a level eyeline


_ON_LINE = math.sin(math.radians(1))  # a look this near the lens's own line passes it on no side


def eyeline(cam: Camera, head, target, pitch: float, who: str, line: tuple[float, float] | None = None) -> str:
    """Where a visible head looks, in this camera: up/down from the head pitch (> 0 up), the frame side the look
    goes to, and whether it passes just beside the lens (the person looked at stands near or behind the camera).
    `line`: the normal of the pair's line toward the side their shots keep to; a lens on the line itself sees the look
    a lens there would (Billionaire S3P6–P7: a tie read 'frame-left' in both, and the two looked the same way)."""
    if pitch_down(cam) > _OVERHEAD_DEG:
        return f'looking at {who}'
    d = (target[0] - head[0], target[1] - head[1])
    lens = (cam.position[0] - head[0], cam.position[1] - head[1])
    cos_lens = (d[0] * lens[0] + d[1] * lens[1]) / ((math.hypot(*d) * math.hypot(*lens)) or 1.0)
    _, r, _ = basis(cam)
    across = (d[0] * r[0] + d[1] * r[1]) / (math.hypot(*d) or 1.0)
    if line and abs(across) < _ON_LINE:
        across = -(line[0] * r[0] + line[1] * r[1])
    side = 'frame-right' if across > 0 else 'frame-left'
    vertical = 'down' if pitch < -_LEVEL_DEG else 'up' if pitch > _LEVEL_DEG else 'level'
    if cos_lens > math.cos(math.radians(_LENS_DEG)):
        where = f'just {side} of the lens, not into it'
    elif on_frame(project(cam, target)):
        where = f'toward {side}'
    else:
        where = f'off {side}, out of frame'
    return f'eyeline {vertical}, {where}, at {who}'


def placement(cam: Camera, head, chest, bands=(0.75, 1.6)) -> tuple[str, bool, bool]:
    """(text, visible, head in frame); bands = foreground / mid-ground depth limits in metres."""
    h, c = project(cam, head), project(cam, chest)
    if not on_frame(h) and not on_frame(c):
        return f"out of frame{' (beside or behind the camera)' if h[2] <= 0 else ''}", False, False
    p = h if on_frame(h) else c
    side = 'frame-left' if p[0] < 0.38 else 'frame-right' if p[0] > 0.62 else 'frame-center'
    dist = round(p[2], 1)  # the printed distance decides, so two people both '4.0 m' share one depth word
    depth = 'foreground' if dist < bands[0] else 'mid-ground' if dist <= bands[1] else 'background'
    part = '' if on_frame(h) else ' (body only, head cut by the frame)'
    return f'{side}, {depth}, {dist:.1f} m from the lens{part}', True, on_frame(h)


def equivalent_focal_mm(cam: Camera) -> int:
    """Full-frame equivalent focal length for the frame's short side (24 mm)."""
    return round(12 / math.tan(math.radians(min(cam.hfov, cam.vfov)) / 2))
