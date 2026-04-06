"""What a camera wording asks for: a rear or profile shot, an anchor named as seen, not stood at."""
import re

from lib.studio.geometry.positions.people_names import _name_ref

_PROFILE = re.compile(r'(?<![\w-])profile(?![\w-])', re.I)  # camera_position asking for a profile keeps it
# Pass 1B names an anchor on most panels; only an explicit rear shot is intent
_REAR = re.compile(r'(?<![\w-])(?:from behind|behind (?:him|her|them)|(?:his|her|their) back|back to (?:the )?(?:camera|lens)|rear (?:shot|view|angle))(?![\w-])', re.I)
# an anchor named after these is what the camera looks at, not where it stands ('looking toward [near-facade]')
_LOOKED_AT = re.compile(r'\b(?:toward|towards|facing|looking\s+(?:at|across\s+at|over)|past|beyond)\s+(?:the\s+)?$', re.I)
_OFF_FRAME = re.compile(r"\W*(?:[\w'’]+\W+){0,2}?(?:out of (?:the )?(?:frame|shot)|off[- ]?(?:screen|frame)|unseen"
                        r"|not (?:visible|seen|shown|in (?:the )?frame))", re.I)


def is_rear_request(text: str) -> bool:
    """Legacy camera_position prose asks for the focus person's back ('from behind', 'rear shot')."""
    return bool(_REAR.search(text or ''))


def is_profile_request(text: str) -> bool:
    """Legacy camera_position prose asks for the focus person's profile."""
    return bool(_PROFILE.search(text or ''))


def is_off_frame_mention(text: str, name: str) -> bool:
    """The mention of `name` in camera_position says they are out of frame ('out of frame', 'off-screen',
    'not visible'), so it does not put them in frame."""
    text = text or ''
    return any(_OFF_FRAME.match(text, m.end()) for m in re.finditer(_name_ref(name), text, re.I))


def is_looked_at_anchor_mention(text: str, token_span) -> bool:
    """The anchor token at `token_span` ((start, end) or match/int start) follows a looked-at cue in its clause
    (from the last ',' or ';' before it to the token)."""
    text = text or ''
    start = token_span.start() if hasattr(token_span, 'start') else (
        int(token_span[0]) if isinstance(token_span, (tuple, list)) else int(token_span))
    clause = max(text.rfind(',', 0, start), text.rfind(';', 0, start)) + 1
    return bool(_LOOKED_AT.search(text[clause:start]))


def _camera_side(panel: dict | None) -> str:
    """The schema `camera_side` field, lowered; '' when nothing is stated."""
    return str((panel or {}).get('camera_side') or '').strip().lower()


def _camera_anchor_field(panel: dict | None) -> str:
    """The schema `camera_anchor` field, normalized; '' when nothing is stated."""
    return str((panel or {}).get('camera_anchor') or '').strip().strip('[]').strip().lower()


def _is_rear_request(panel: dict) -> bool:
    """The panel asks for a rear view: its camera_side field wins; any/'' falls back to camera_position prose."""
    side = _camera_side(panel)
    if side == 'rear':
        return True
    if side in ('front', 'profile'):
        return False
    return is_rear_request((panel or {}).get('camera_position') or '')


def _is_profile_request(panel: dict) -> bool:
    """The panel asks for a profile: its camera_side field wins; any/'' falls back to camera_position prose."""
    side = _camera_side(panel)
    if side == 'profile':
        return True
    if side in ('front', 'rear'):
        return False
    return is_profile_request((panel or {}).get('camera_position') or '')
