"""RoomBlocking, the resolved blocking of one panel, and who its subject is."""
import dataclasses
import re
from dataclasses import dataclass

from lib.studio.geometry.blocking.blocking import Camera, basis, is_aerial
from lib.studio.geometry.blocking.panel_props import _prop_claim_for_target
from lib.studio.geometry.positions.positions import Pose
from lib.studio.geometry.positions.people_names import _name_ref, names_person, person_named
from lib.studio.geometry.vehicles.mannequin_colors import palette
from lib.studio.geometry.views.view_catalog import _OUTDOOR_VIEW_SUFFIXES
from lib.studio.geometry.views.view_geometry import _VIEW_CAMERA

_RAISED_GROUP_M = 1.0  # a group standing this high (a wire, a stage) is shot from its own height


@dataclass(frozen=True)
class RoomBlocking:
    location: str
    suffix: str
    camera: Camera
    poses: dict[str, Pose]
    room_m: tuple[float, float]
    room_h: float
    anchors: dict
    note: str | None   # vehicle blockings explain a replaced camera here; a room camera is computed, never replaced
    aspect: tuple[int, int]
    cut_back: float    # wall views: camera distance behind the section cut, as in the room-view sketches
    ots: str | None = None  # partner framed as the out-of-focus foreground shoulder
    scale: str = 'WS'
    hidden: frozenset = frozenset()  # placed but out of frame in this panel: never drawn
    unplaced: tuple = ()  # outsized beings (colossal, airborne): the panel text places them, not the sketch
    turned: str | None = None  # why the panel's view was replaced by `suffix`
    screen: tuple[str, str] | None = None  # (device, viewer)
    doors: tuple = ()  # ((door id, 'closed' | 'open'), ...) differing from the views
    sun: str = ''
    roll: float = 0.0  # dutch tilt, degrees
    props: tuple = ()  # ((prop, anchor id), ...) lying at an anchor, held by nobody
    low_props: tuple = ()  # props resting below a close shot's bottom edge: not drawn
    cast: tuple = ()  # everyone in the scene: one mannequin colour each for the whole scene
    view_aspect: float = 0.0  # location view PNG width / height
    framed: frozenset = frozenset()  # derived in_frame: whom this camera shows, minus must_hide
    actions: tuple = ()  # ((name, parallel_action), ...) of drawn people who are not the focus
    prop_actions: tuple = ()  # ... and of props in frame that are not the focus (a screen, a vehicle)
    unseen: frozenset = frozenset()  # must_hide: never drawn, a conflict when the camera shows them
    asked: str = ''  # the requested view `turned` left: the panel's stored view is already the turned one
    insert: str = ''  # what `screen` is: '' a screen device, 'prop' an object insert, 'worn' an object on the body
    pov: str = ''  # a point of view past the subject's shoulder: what the lens looks at beyond them
    audience: tuple = ()  # ((x, y, floor, facing), ...) metres: extras in raked seats, the same every panel
    carried: tuple = ()  # ((prop, zone id, label), ...) lost-and-found props on a zone: boxes in the sketch
    aerial: bool = False  # flown by camera_rig.aerial_camera
    traffic: tuple = ()  # ((prop, label, {x, y, yaw}, km/h), ...) other moving cars (traffic.traffic)
    gate: tuple[int, int] | None = None  # open gate: the aspect rendered, all of it spanned by an unmarked sketch
    arms: tuple = ()  # street_links.Arm of each street a route joins to this one at its crossroad
    storey: str = ''  # storey_line: which storey of a stairwell this is
    gravity: str = ''  # room_blocking.gravity_line: a panel that is not in normal gravity
    groups: tuple = ()  # ((name, how many people), ...) of those who are several (a card's headcount)
    mentioned: frozenset | None = None  # hidden people the panel's prose names: only they get a 'do not draw' line
    resolved: tuple | None = dataclasses.field(default=None, compare=False, repr=False)  # positions._resolve_core

    def __hash__(self):
        return hash((self.location, self.suffix, self.camera, tuple(self.poses.items()), self.aspect, self.hidden,
                     self.doors, self.gate))

    def heads(self, name: str) -> int:
        return dict(self.groups).get(name, 1)

    def colors(self) -> dict[str, str]:
        return {name: color for name, (color, _) in palette(self.cast or self.poses, drawn(self)).items()}


def drawn(b) -> list[str]:
    """Who the sketch draws: the posed, less the hidden."""
    return [n for n in b.poses if n not in b.hidden]


def view_suffix(location_ref: str) -> str | None:
    return next((s for s in sorted(_VIEW_CAMERA, key=len, reverse=True) if location_ref.endswith(f'-{s}')), None)


def from_text(panel: dict, suffix: str) -> bool:
    """An aerial shot rendered from its text camera: indoors; outdoors code flies the lens (camera_rig.aerial_camera)."""
    return is_aerial(panel) and suffix not in _OUTDOOR_VIEW_SUFFIXES


def _subject(panel: dict, poses: dict[str, Pose]) -> str | None:
    """The framed actor the primary focus target names, or who holds it unless its position names the secondary
    target ("at Evelin's shoulder"); else the first framed."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = focus.get('primary_target') or '' if isinstance(focus, dict) else str(focus)
    state = panel.get('state') or {}
    framed = [a.get('name') for a in state.get('actors', []) if a.get('in_frame') and a.get('name') in poses]
    claim = _prop_claim_for_target(panel, primary)
    if claim and (holder := claim.holder) in framed:
        other = focus.get('secondary_target') if isinstance(focus, dict) else None
        at = next((str(p.get('position') or '') for p in state.get('props') or [] if p.get('name') == primary), '')
        if other in framed and other != holder and names_person(other, at.lower()):
            return other
        return holder
    target = primary.lower()
    return person_named(target, framed) or next((n for n in framed if n.lower() in target or target in n.lower() and target),
                                                framed[0] if framed else None)


def _shoulder_of(name: str, camera: str) -> bool:
    """camera_position looks over this person's shoulder."""
    return bool(re.search(rf"\b(?:over|past|behind)\s+(?:the\s+)?{_name_ref(name)}['’]?s?\s+(?:\w+\s+)?shoulder", camera))


_MOVED_M = 0.5  # a smaller shift to the next panel's spot is a step in place, not a walk


def _cam_xz(cam: Camera, point) -> tuple[float, float]:
    """Camera-space right and depth: sides from x, so a point behind the lens keeps its side."""
    f, r, _ = basis(cam)
    d = [p - c for p, c in zip(point, cam.position)]
    return sum(a * b for a, b in zip(d, r)), sum(a * b for a, b in zip(d, f))


def subject(panel: dict, b: RoomBlocking) -> str | None:
    """Whom the computed camera frames the shot on."""
    return _subject(panel, b.poses)


def _focus_person(panel: dict, poses: dict[str, Pose]) -> str | None:
    """The placed person the primary focus target names, or who holds the prop it names."""
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    claim = _prop_claim_for_target(panel, primary)
    if claim and (holder := claim.holder) in poses:
        return holder
    return person_named(primary, poses)
