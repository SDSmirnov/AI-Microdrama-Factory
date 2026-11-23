"""Pinhole camera shared by car and room blocking: framing, projection, frame side, facing. Units: metres."""
import math
import os
import re
from dataclasses import dataclass

# Title of the room blocking prompt block; the panel prompt drops its Disposition line when the block is present.
ROOM_BLOCKING_TITLE = 'ROOM BLOCKING'


def blocking_mode() -> str:
    """AI_BLOCKING (AI_CAR_BLOCKING still read): sketch (block + Blender sketch, default) | text (block only) | off."""
    mode = (os.getenv('AI_BLOCKING') or os.getenv('AI_CAR_BLOCKING') or 'sketch').strip().lower()
    return mode if mode in ('sketch', 'text', 'off') else 'sketch'


# Subject width (m) a tight scale fits across the frame's short side.
SCALE_FRAME_M = {'ECU': 0.14, 'CU': 0.32, 'MCU': 0.5, 'MS': 0.8}

# What a blocking block wins over, in room and car blocking alike: the lens is computed per panel, so a style's
# "one prime lens" rule or a scene's "35 mm look" must not override it (imagery.md defers to this block).
BLOCKING_OVERRIDES = ('it overrides any lens, focal length, shot size, camera position, frame-left/right, distance '
                      'and facing wording elsewhere in this prompt, including the style\'s lens rules')

# The panel's scale in words. The camera is computed from SCALE_FRAME_M; without this line image models loosen a
# CU to a medium close-up (sketch-vs-render test, 2026-11-29).
SHOT_SIZES = {
    'ECU': 'extreme close-up: eyes, nose and mouth fill the frame; forehead and chin may be cut',
    'CU': 'close-up: one face and the top of the shoulders fill the frame; nothing below the collarbones',
    'MCU': 'medium close-up: head to mid-chest',
    'MS': 'medium shot: head to the waist',
    'MS-KNEES': 'medium two-shot: the people side by side fill the frame width, so they show head to the knees',
    'MS-FULL': 'medium two-shot: the people side by side fill the frame width, so they show head to toe; keep them '
               'this large, not a room-wide shot',
    'WS': 'wide shot: whole figures with the space around them',
    'FEET': 'extreme close-up of the feet: shoes and the floor around them fill the frame; no face',
}
_FEET = re.compile(r'\b(?:feet|foot|shoes?|stilettos?|heels?|ankles?|boots?|toes?)\b', re.I)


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


def parse_aspect(aspect: str) -> tuple[int, int]:
    try:
        w, h = (int(p) for p in aspect.split(':'))
        return (w, h) if w > 0 and h > 0 else (9, 16)
    except (ValueError, AttributeError):
        return 9, 16


def feet_shot(panel: dict) -> bool:
    """A close shot whose focus targets are someone's feet or shoes."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    return scale_of(panel) in ('CU', 'ECU') and isinstance(focus, dict) and bool(
        _FEET.search(f"{focus.get('primary_target') or ''} {focus.get('secondary_target') or ''}"))


# not a hyphenated compound (screen-left, TV-Camera) nor the screen's light
SCREEN_DEVICE = re.compile(
    r"\b(?:(?:smart|cell|mobile )?phones?|smartphones?|iphones?|laptops?|tablets?|ipads?|monitors?|screens?|displays?"
    r"|computers?|tvs?|televisions?|dashboards?|navigators?|gps|sat-?navs?|infotainment|consoles?|terminals?|pagers?"
    r"|e-readers?|kindles?|smartwatch(?:es)?)\b(?!-|\s+(?:light|glow|glare|reflection)\b)", re.I)
_FACE_FIRST = re.compile(r"\b(?:face|eyes?|profile|gaze|expression|reaction|lips|mouth|brow|tears?)\b", re.I)


def screen_device(panel: dict) -> str | None:
    """The focus target of a screen insert: a non-wide shot whose primary target (or an over-the-shoulder's
    secondary) names a screen device, with no face named before it."""
    drama = panel.get('drama_requirements') or {}
    focus = drama.get('focus_priority') or {}
    if scale_of(panel) == 'WS' or not isinstance(focus, dict):
        return None
    texts = [focus.get('primary_target'),
             *([focus.get('secondary_target')] if drama.get('composition_style') == 'Over-the-shoulder' else [])]
    return next((t for t in (str(x) for x in texts if x)
                 if (m := SCREEN_DEVICE.search(t)) and not _FACE_FIRST.search(t, 0, m.start())), None)


_SCREEN_SIZES = {
    'ECU': "the screen's content fills the frame edge to edge",
    'CU': 'the device fills the frame, a soft sliver of shoulder at one edge',
    'MCU': "the screen large in the frame centre, the viewer's shoulder and the back of the head soft in the foreground",
}


def screen_line(viewer: str, device: str, scale: str) -> str:
    """shot_size_line for a screen insert."""
    return (f"Shot size: screen insert over {viewer}'s shoulder onto {device}: "
            f"{_SCREEN_SIZES.get(scale, _SCREEN_SIZES['MCU'])}. The screen faces the lens (within 20° of flat-on), "
            "sharp and evenly lit, its content large and legible; the face is not visible.")


SUN_DEFAULT = {'azimuth_deg': 315, 'elevation_deg': 40}  # behind View-Primary's camera, over its left shoulder
_OVERCAST = re.compile(r'\b(?:overcast|(?<!partly )cloudy|rain(?:y|ing|fall)?|fog(?:gy)?|storm(?:y)?)\b', re.I)
_DARK = re.compile(r'\b(?:night|nighttime|twilight|moonlit|moonlight)\b', re.I)
_LOW_SUN = re.compile(r'\b(?:sunrise|sunset|dawn|dusk|golden hour|early morning|late afternoon)\b', re.I)
_HIGH_SUN = re.compile(r'\b(?:noon|midday)\b', re.I)
_DAY = re.compile(r'\b(?:day(?:light|time)?|morning|afternoon|sunny|sunlit|sunlight)\b', re.I)


def sun_line(forward: tuple[float, float], light: str, sun: dict | None = None) -> str:
    """The sun and its shadows for a camera looking along `forward` (place metres); '' when `light` has no sun."""
    light = light or ''
    low, high = _LOW_SUN.search(light), _HIGH_SUN.search(light)
    if _OVERCAST.search(light) or _DARK.search(light) and not (low or high or _DAY.search(light)):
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
            "One sun lights every view of this place; this overrides any other sun direction in this prompt.")


def scale_of(panel: dict) -> str:
    raw = (panel.get('scale') or (panel.get('drama_requirements') or {}).get('shot_scale') or '').upper()
    return next((k for k in ('ECU', 'MCU', 'CU', 'MS') if raw.startswith(k) or f'({k})' in raw), 'WS')


_AERIAL_WORDS = re.compile(r"\b(?:aerial|drone|bird'?s[- ]eye|overhead|top[- ]down|crane|helicopter)\b", re.I)
AERIAL_CAMERA_Z = 0.8  # the camera_z ladder's "overhead crane" rung (SCENE_SCHEMA)


def is_aerial(panel: dict) -> bool:
    """A wide shot from above: bird's-eye angle, an aerial/crane camera_position, or camera_z at crane height.
    Room blocking aims an eye-level view camera level, so such a shot gets the text disposition, not a sketch."""
    z = panel.get('camera_z')
    return scale_of(panel) == 'WS' and (
        (panel.get('drama_requirements') or {}).get('camera_angle') == "Bird's-eye"
        or bool(_AERIAL_WORDS.search(panel.get('camera_position') or ''))
        or (isinstance(z, (int, float)) and not isinstance(z, bool) and z >= AERIAL_CAMERA_Z))


def tight_fov(fov: float, aspect: tuple[int, int], scale: str, distance: float) -> tuple[float, float]:
    """(hfov, vfov) narrowed so the scale's subject width fills the short side, never wider than `fov`."""
    mount_short = min(frame_fovs(fov, aspect, 'h'))
    tight = math.degrees(2 * math.atan(SCALE_FRAME_M[scale] / 2 / max(0.2, distance)))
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
    """(img_x, img_y, depth): img in [0,1] when on frame, img_y = 0 at the top. Matches Blender's camera."""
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


def facing(cam: Camera, head, face_xy) -> str:
    """How a head turned along face_xy reads in this camera."""
    to_cam = [c - h for c, h in zip(cam.position, head)]
    n = math.hypot(to_cam[0], to_cam[1]) or 1.0
    fn = math.hypot(*face_xy) or 1.0
    cos_a = (face_xy[0] * to_cam[0] + face_xy[1] * to_cam[1]) / n / fn
    _, r, _ = basis(cam)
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


def eyeline(cam: Camera, head, target, pitch: float, who: str) -> str:
    """Where a visible head looks, in this camera: up/down from the head pitch (> 0 up), the frame side the look
    goes to, and whether it passes just beside the lens (the person looked at stands near or behind the camera)."""
    d = (target[0] - head[0], target[1] - head[1])
    lens = (cam.position[0] - head[0], cam.position[1] - head[1])
    cos_lens = (d[0] * lens[0] + d[1] * lens[1]) / ((math.hypot(*d) * math.hypot(*lens)) or 1.0)
    _, r, _ = basis(cam)
    side = 'frame-right' if d[0] * r[0] + d[1] * r[1] > 0 else 'frame-left'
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
    depth = 'foreground' if p[2] < bands[0] else 'mid-ground' if p[2] < bands[1] else 'background'
    part = '' if on_frame(h) else ' (body only, head cut by the frame)'
    return f'{side}, {depth}, {p[2]:.1f} m from the lens{part}', True, on_frame(h)


def equivalent_focal_mm(cam: Camera) -> int:
    """Full-frame equivalent focal length for the frame's short side (24 mm)."""
    return round(12 / math.tan(math.radians(min(cam.hfov, cam.vfov)) / 2))
