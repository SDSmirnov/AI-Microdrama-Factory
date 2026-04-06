"""Writes resolved cameras, positions and moves back into the panels."""
import logging
import math
import re

from lib.core.prompts import BELTED_SEATS
from lib.core.utils import ANCHOR
from lib.studio.geometry.blocking.background_lines import off_frame_fixtures, stale_background
from lib.studio.geometry.blocking.blocking import equivalent_focal_mm, scale_of
from lib.studio.geometry.blocking.panel_checks import _anchor_gaps, camera_notes, conflicts, repoint_camera
from lib.studio.geometry.blocking.people_lines import frame_facings, world_disposition
from lib.studio.geometry.blocking.place_lines import riders_car
from lib.studio.geometry.blocking.resting_spots import _far
from lib.studio.geometry.blocking.room_blocking import _WIDER, panel_blocking
from lib.studio.geometry.blocking.room_model import RoomBlocking, from_text
from lib.studio.geometry.blocking.screen_moves import corner_moves, screen_directions
from lib.studio.geometry.blocking.street_cars import panel_view, with_street
from lib.studio.geometry.blocking.turn_views import video_extra_turn_refs_enabled, video_turn_refs
from lib.studio.geometry.positions.positions import ground_rings, keep_sides, panel_place
from lib.studio.geometry.positions.room_solids import match_anchor
from lib.studio.geometry.positions.people_names import person_named, persons_named
from lib.studio.continuity.ledger import terrain
from lib.studio.geometry.rooms.room_geometry import camera_z_scale_m
from lib.studio.geometry.vehicles import vehicle_geometry, car_body, car_drivers, car_prompt

logger = logging.getLogger(__name__)

_ANGLE_TOKEN = {'Low-angle': 'low-angle', 'High-angle': 'high-angle', 'Dutch-angle': 'dutch-tilt',
                "Bird's-eye": 'overhead', "Worm's-eye": 'low-angle'}
# a header line Pass 2 wrote, placeholder brackets and all ('[MS] [53]mm [low-angle] cam@near exit-door')
_HEADER_LINE = re.compile(r'^(?:\[SCALE\]\s*)?\[?(?:ECU|CU|MCU|MS|MWS|WS|XWS|Macro)\]?\s+\[?\d{1,3}\]?\s*mm\b|cam@', re.I)
# Pass 2's placeholder brackets in that header ('[MS]' -> 'MS'), stripped when no seat camera replaces it
_HEADER_BRACKETS = re.compile(r'[\[\]]')


def camera_header(panel: dict, b: RoomBlocking) -> str:
    """The visual_start/end first line from the computed camera: scale, lens, angle and the anchor it stands at.
    Pass 2 writes no geometry on blocked panels; the video prompt reads its lens from this line."""
    drama = panel.get('drama_requirements') or {}
    scale = {'Macro': 'ECU', 'FEET': 'CU', 'HANDS': 'ECU'}.get(s := drama.get('shot_scale') or b.scale, s)
    gap = _anchor_gaps(b)
    at = f' cam@{min(gap, key=gap.get)}' if gap else ''
    return f"{scale} {equivalent_focal_mm(b.camera)}mm {_ANGLE_TOKEN.get(drama.get('camera_angle'), 'eye-level')}{at}"


# Pass 2's lens in lights_and_camera, and the shot size it opens with; not the gauge of a film stock
_PROSE_LENS = re.compile(r'\b\d{1,3}(?:\.\d+)?(?:\s?[-–]\s?\d{1,3})?\s?mm\b(?!\s*(?:film|stock))', re.I)
_PROSE_SCALE = re.compile(r'^\s*\[?(?:ECU|CU|MCU|MS|MWS|WS|EWS|XWS)\]?(?=[\s,;:])')


def with_lens(text: str, header: str) -> str:
    """lights_and_camera with the header's scale and lens: the video prompt carries both, and two lenses contradict."""
    scale, lens = header.split()[:2]
    return _PROSE_LENS.sub(lens, _PROSE_SCALE.sub(scale, text))


def with_header(text: str, header: str) -> str:
    """The text with its first line the header: Pass 2's own header replaced, else the header prepended."""
    lines = text.strip().splitlines()
    return '\n'.join([header, *(lines[1:] if lines and _HEADER_LINE.search(lines[0]) else lines)])


def _car_shot(panel: dict, scene: dict, lookup, aspect: str, cast: dict | None = None) -> None:
    """A car panel follows its seat camera (vehicle_geometry.panel_blocking), as a room panel follows its view:
    - the interior view is the one the camera looks along; only an Interior reference is replaced, an Exterior one is
      Pass 2's choice for a camera outside (interiors became the mirror-back and behind-the-rear-seat views);
    - a seated person the block says not to draw is out of frame, out of `references`, and their ACTOR lines leave
      visual_start/visual_end: an older block drew the over-the-shoulder owner as a 'foreground shoulder' the lens
      never shows, and the render drew him and widened a CU to an MS to fit him (Billionaire-fresh S2P4);
    - given the cast, a rider the panel stows as cargo sits in a free seat (car_drivers.seated_riders) and a driver
      sits at a free wheel of a car that drives (car_drivers.seat_driver);
    - every occupant the block draws is in `references` (a driver at the frame edge too)."""
    if cast is not None:
        if base := car_body.vehicle_base(panel, scene, cast.get):
            car_drivers.seated_riders(panel.get('state', {}).get('actors', []), cast, ' '.join(
                str((scene or {}).get(k) or '') for k in ('initial_disposition', 'scene_instructions')), base)
        car_drivers.seat_driver(panel, scene, cast)
    if not (b := vehicle_geometry.panel_blocking(panel, scene, lookup, aspect)):
        for field in ('visual_start', 'visual_end'):  # no seat camera: Pass 2's header, its placeholder brackets out
            if (lines := (panel.get(field) or '').splitlines()) and _HEADER_LINE.search(lines[0]):
                panel[field] = '\n'.join([_HEADER_BRACKETS.sub('', lines[0]), *lines[1:]])
        return
    b = with_street(b, panel, scene, lookup)
    refs = panel.get('location_references') or ([b.view] if b.street else [])
    if refs and refs[0].endswith(('-Interior-From-Entrance', '-Interior-To-Entrance')) and refs[0] != b.view:
        refs = [b.view, *refs[1:]]
    if b.street and refs:  # its PNG is the render's picture of what the windows show
        refs = [refs[0], *(r for r in refs[1:] if not r.startswith(f'{b.street.place}-View-')), b.street.view]
    if refs:
        panel['location_references'] = refs
    seated, hidden, gone = {o.name for o in b.occupants}, set(b.hidden), set()
    belted = {o.name for o in b.occupants if o.seat in BELTED_SEATS}
    tokens, heads = car_prompt.profile_tokens(b), {}
    for actor in panel.get('state', {}).get('actors', []):
        if (key := actor.get('visual_ref') or actor.get('name')) in seated:
            actor['in_frame'] = key not in hidden
            names = {n for n in (actor.get('name'), actor.get('visual_ref')) if n}
            if key in hidden:
                gone |= names
            elif key in tokens:
                heads.update(dict.fromkeys(names, (tokens[key], key in belted)))
            if key not in hidden and actor.get('visual_ref') and (actor.get('implied_driver') or lookup(key)) \
                    and key not in (refs := panel.setdefault('references', [])):
                refs.append(key)  # whoever the block draws: the driver at the frame edge too (Sevens S2P2)
    if gone:
        panel['references'] = [r for r in panel.get('references') or [] if r not in gone]
    for actor in panel.get('state', {}).get('actors', []):
        if (actor.get('visual_ref') or actor.get('name')) in seated:
            _in_cabin(actor)
    header = car_header(panel, b)
    if panel.get('lights_and_camera'):
        panel['lights_and_camera'] = with_lens(panel['lights_and_camera'], header)
    for field in ('visual_start', 'visual_end'):
        if text := panel.get(field):
            text = '\n'.join(_seated_line(line, heads) for line in text.splitlines()
                             if line.split(':', 1)[0].strip() not in gone)
            panel[field] = with_header(_ANCHOR_REF.sub(_unbracket, text), header)


# A car has no anchors: a place id in a car panel is the street its windows show, where Pass 1B stood the camera and
# seated people (Billionaire S1: 'cam@[right-bus-shelter-30m]', 'rear seat at [station-double-arm-lantern], 1.2m
# toward [behind-end-building-facade]'), beside the VEHICLE BLOCKING's own camera and seats.
_ANCHOR_REF = ANCHOR
_ANCHOR_CLAUSE = re.compile(rf',?\s*(?:(?:about\s+)?[\d.,]+\s*c?m\s+)?(?:at|near|by|beside|behind|toward|towards|'
                            rf'away from|from)\s+{ANCHOR.pattern}(?:\s+from\s+[\w-]+)?', re.I)


def _unbracket(m: re.Match) -> str:
    return m[1].replace('-', ' ')


def _in_cabin(actor: dict) -> None:
    """A seated occupant's text without the street's anchors: the seat says where they are and which way their body
    faces (prompts.CAR_SEATED), a window landmark they look at stays as words."""
    actor.pop('chest_direction', None)
    if actor.get('position'):
        actor['position'] = _ANCHOR_CLAUSE.sub('', actor['position']).strip(' ,')
    for key in ('gaze_target', 'head_direction'):
        if actor.get(key):
            actor[key] = _ANCHOR_REF.sub(_unbracket, actor[key])


def car_header(panel: dict, b) -> str:
    """The visual_start/end first line from the seat camera, as `camera_header` from a room's: Pass 2's own named a
    street anchor and a lens of its choosing (19–172 mm in one car scene), and the video prompt reads its lens."""
    drama = panel.get('drama_requirements') or {}
    scale = {'Macro': 'ECU', 'FEET': 'CU', 'HANDS': 'ECU'}.get(s := drama.get('shot_scale') or b.scale, s)
    return (f"{scale} {equivalent_focal_mm(b.camera)}mm {_ANGLE_TOKEN.get(drama.get('camera_angle'), 'eye-level')} "
            f"cam@{b.shot}")


_PROFILE_TOKEN = re.compile(r'\b(?:FRONTAL|3Q-FRONT|SIDE|3Q-REAR|BACK)(?=\s*→)')
_CHEST = re.compile(r'chest->\[?[^,\]]*\]?')


def _seated_line(line: str, heads: dict[str, tuple[str, bool]]) -> str:
    """An ACTOR line of a seated occupant with the block's PROFILE token and, belted, the chest square to the hood: a
    front seat faces it (prompts.CAR_SEATED); Pass 2 wrote '3Q-REAR, chest->rear-left-seat' for a head the block had
    in profile. A rear passenger's chest stays as written."""
    if (head := heads.get(line.split(':', 1)[0].strip())) is None:
        return line
    line = _PROFILE_TOKEN.sub(head[0], line, count=1)
    return _CHEST.sub('chest->windshield', line, count=1) if head[1] else line


ANNOTATE_PASSES = 4  # a pass writes the widened scale, in_frame and the turned view: inputs of the next pass's blocking


def _shots(scenes: list[dict]) -> list:
    return [(p.get('location_references'), scale_of(p), [a.get('in_frame') for a in p.get('state', {}).get('actors', [])])
            for s in scenes for p in s.get('panels', [])]


def annotate(scenes: list[dict], lookup, aspect: str = '9:16', cast: dict | None = None,
             story: list[dict] | None = None) -> dict:
    """Write resolved actor `pos`, the derived camera and the computed visual_disposition onto anchored panels, in place.

    Camera fields: camera_x/y/z (normalized, corrected when they contradicted the view), camera_look_x/y/z,
    camera_hfov. Returns {'panels', 'placed', 'in_frame', 'camera_fixed': [(scene, panel, turn)],
    'conflicts': [(scene, panel, person, message)], 'notes': [(scene, panel, note)]} (see conflicts(), camera_notes()).

    Passes repeat until views, scales and in_frame stop changing, so the stored view is the one panel_blocking computes
    from the stored panel at render time (an ECU widened to a CU is then turned to the face: Learning S4P11)."""
    for sid, pid, name, anchor in ground_rings(scenes, lookup):
        logger.warning(f"    ⚠️  S{sid} P{pid}: its people are placed only on each other; {name} stands at [{anchor}], "
                       "where they were last")
    keep_sides(story or scenes, lookup)  # a run on one scene remembers the ones before it
    fixed = []
    for _ in range(ANNOTATE_PASSES):
        before = _shots(scenes)
        stats = _annotate_pass(scenes, lookup, aspect, cast)
        fixed += [f for f in stats['camera_fixed'] if f not in fixed]
        if _shots(scenes) == before:
            break
    else:
        logger.warning(f"    ⚠️  blocking did not settle in {ANNOTATE_PASSES} passes; renders may warn of a stored view")
    return stats | {'camera_fixed': fixed}


def _frame_focus(panel: dict) -> dict | None:
    """The focus person is in frame whatever Pass 1A flagged, unless hidden: Sevens.07 S6P2 focused the Swordsman,
    framed only the Netman, and the MS lens stood over the Swordsman's head; the episode failed (UNFRAMED_FOCUS).
    The actor turned, if any."""
    state = panel.get('state') or {}
    focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
    primary = str((focus.get('primary_target') if isinstance(focus, dict) else focus) or '')
    hidden = set(state.get('must_hide') or [])
    actors = {a.get('name'): a for a in state.get('actors') or [] if a.get('name') not in hidden}
    if (who := person_named(primary, actors)) and not actors[who].get('in_frame'):
        actors[who]['in_frame'] = True
        return actors[who]
    return None


def far_block(panel: dict, lookup) -> str:
    """The framed people annotate left without a reference image (far_figures), one line each: render and QA."""
    rows = [f"- {f['name']} — {(lookup(f['ref']) or {}).get('video_visual_desc') or f['ref']} — {f['m']} m from the camera"
            for f in panel.get('far_refs') or []]
    return ('FAR FIGURES (no reference image: too small in this frame to match one; draw each from its line):\n'
            + '\n'.join(rows)) if rows else ''


FAR_REF_SHARE = 0.1  # a framed person this small a share of the frame's height gets a text line, not a ref image


def far_figures(b: RoomBlocking, actors: list[dict], keep: set[str]) -> dict[str, tuple[str, float]]:
    """visual_ref → (name, metres from the lens) of framed people under FAR_REF_SHARE of the frame's height: a face
    of a few pixels matches no reference image, and each costs one of the image API's few (Sevens S6P1: five 50 px
    fighters sent five portrait cards). Not whom the focus names (`keep`), nor a ref a nearer person shares."""
    tan = math.tan(math.radians(b.camera.vfov) / 2)
    far, near = {}, set()
    for a in actors:
        if not a.get('in_frame') or (n := a.get('name')) not in b.poses or not (ref := a.get('visual_ref')):
            continue
        pose = b.poses[n]
        tall = pose.head_z - pose.floor_m
        m = math.dist((*pose.metres(b.room_m), pose.floor_m + tall / 2), b.camera.position)
        if n in keep or tall / (2 * m * tan) >= FAR_REF_SHARE:
            near.add(ref)
        else:
            far.setdefault(ref, (n, m))
    return {r: v for r, v in far.items() if r not in near}


def _annotate_pass(scenes: list[dict], lookup, aspect: str, cast: dict | None) -> dict:
    stats = {'panels': 0, 'placed': 0, 'in_frame': 0, 'camera_fixed': [], 'conflicts': [], 'notes': []}
    for scene in scenes:
        panels = scene.get('panels', [])
        for panel in panels:
            panel.pop('screen_directions', None)
            if not video_extra_turn_refs_enabled():
                panel.pop('video_location_references', None)
                panel.pop('video_location_directions', None)
            ground, medium = terrain(panel_view(panel, scene, lookup), lookup)
            gravity = (panel.get('state') or {}).get('gravity') or 'normal'
            if ground and medium == 'air' and gravity == 'normal':  # a street's: the video prompts' grounded physics stand
                panel.pop('terrain', None)
            else:
                panel['terrain'] = {'ground': ground, 'medium': medium,
                                    **({'gravity': gravity} if gravity != 'normal' else {})}
            for actor in panel.get('state', {}).get('actors', []):
                actor.pop('pos', None)
                if actor.pop('out_of_shot', False):  # flags older annotate runs flipped: the story's own back
                    actor['in_frame'] = True
                if actor.pop('into_shot', False):
                    actor['in_frame'] = False
        authored = [_frame_focus(p) for p in panels]
        shots = [panel_blocking(p, scene, lookup, aspect) for p in panels]
        stats['notes'] += [(scene.get('scene_id', scene.get('scene_local_id')), p.get('panel_index'), note)
                           for (p, b), prev in zip(zip(panels, shots), [None, *zip(panels, shots)])
                           if b and not from_text(p, b.suffix) for note in camera_notes(p, b, prev if prev and prev[1] else None)]
        for i, (panel, b, after, nxt, actor) in enumerate(zip(panels, shots, [*panels[1:], None], [*shots[1:], None], authored)):
            if not b:
                if actor:  # no blocking frames them: the story's flag stands
                    actor['in_frame'] = False
                _car_shot(panel, scene, lookup, aspect, cast)
                continue
            state = panel['state']
            # the authored flags become the intent once, so in_frame can be derived and a re-run frames the same
            state.setdefault('must_show', sorted(a['name'] for a in state['actors'] if a.get('in_frame') and a.get('name')))
            stats['panels'] += 1
            refs = panel.get('location_references') or [panel_place(panel, scene)]
            if b.scale in _WIDER.values() and b.scale != scale_of(panel):  # widened to frame must_show
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{scale_of(panel)} → {b.scale}: frames {", ".join(sorted(b.framed))}'))
                panel['scale'] = b.scale
                if isinstance(panel.get('drama_requirements'), dict):
                    panel['drama_requirements']['shot_scale'] = b.scale
            if b.turned:  # a close shot turned to the subject's face, or a shot turned to whoever it frames
                stats['camera_fixed'].append((scene.get('scene_id'), panel.get('panel_index'),
                                              f'{b.location}-{b.asked} {b.turned} → {b.suffix}'))
            if refs[0] != (view := f'{b.location}-{b.suffix}'):  # the requested or turned view is code's
                panel['location_references'] = [view, *refs[1:]]
                if (comp := panel.get('composite')) and comp['kind'] == 'optical' and comp['inner_ref'] == refs[0]:
                    comp['inner_ref'] = view  # optics on the panel's own view turn with it
            w, d = b.room_m
            actors = state['actors']
            # behind a closed door or gone; a crowd or someone 'beyond [the pool]', with no pose either, keeps the flag
            absent = {a.get('name') for a, why, _ in b.resolved[1]['excluded'] if why in ('shut out', 'departed')}
            for actor in actors:
                if actor.get('name') in b.poses.keys() | absent:
                    actor['in_frame'] = actor['name'] in b.framed
            shown = {n for n, _ in b.prop_actions}
            for prop in state.get('props') or []:
                if prop.get('parallel_action'):
                    prop['in_frame'] = prop.get('name') in shown  # the video prompt's BACKGROUND MOTION reads it
            panel['visual_disposition'] = world_disposition(b, actors)
            if (car := riders_car(b)) and lookup(car[0]) \
                    and car[0] not in (named := panel.setdefault('references', [])):  # its picture goes to the render
                named.append(car[0])
            state['anchor_refs'] = sorted({*(p.anchor for p in b.poses.values() if p.anchor), *(a for _, a in b.props),
                                           *(i for i in ANCHOR.findall(state.get('complete_disposition') or '')
                                             if match_anchor(i, b.anchors, strict=True))})
            if off := off_frame_fixtures(panel, b):  # the video prompt keeps them out (prompt_builder)
                state['off_frame_anchors'] = off
            else:
                state.pop('off_frame_anchors', None)
            turns = {} if from_text(panel, b.suffix) else frame_facings(panel, b)
            for actor in actors:
                actor.pop('frame_facing', None)
                if turn := turns.get(actor.get('name')):
                    actor['frame_facing'] = turn  # spells Pass 2's PROFILE token in render prompts
                stats['in_frame'] += bool(actor.get('in_frame'))
                if pose := b.poses.get(actor.get('name')):
                    actor['pos'] = pose.as_dict(b.room_m)
                    stats['placed'] += bool(actor.get('in_frame'))
            if from_text(panel, b.suffix):
                continue  # rendered from the text camera, so the eye-level view camera must not overwrite it
            stats['conflicts'] += [(scene.get('scene_id', scene.get('scene_local_id')), panel.get('panel_index'), *c)
                                   for c in conflicts(panel, b)]
            if nxt and (nxt.location != b.location or (after.get('state') or {}).get('time_cut')):
                nxt = None  # another place's metres, or moved in the time cut: no walk of this clip
            if lines := corner_moves(panels, shots, i, scene) + screen_directions(panel, b, nxt):
                panel['screen_directions'] = lines
            if video_extra_turn_refs_enabled():
                extra_slugs, extra_dirs = video_turn_refs(panel, b, nxt, lookup)
                if extra_slugs:
                    panel['video_location_references'] = extra_slugs
                    panel['video_location_directions'] = extra_dirs
                else:
                    panel.pop('video_location_references', None)
                    panel.pop('video_location_directions', None)
            (x, y, z), (tx, ty, tz) = b.camera.position, b.camera.target
            zs = camera_z_scale_m(b.room_h)
            # camera_z: the 3 m ladder, clamped; camera_z_m: the height (Sniper S3P2 read 1.0 as 'on the ceiling')
            panel.update(camera_x=round(x / w, 3), camera_y=round(y / d, 3), camera_z=round(min(1.0, z / zs), 3),
                         camera_z_m=round(z, 2), camera_look_x=round(tx / w, 3), camera_look_y=round(ty / d, 3),
                         camera_look_z=round(min(1.0, tz / zs), 3), camera_look_z_m=round(tz, 2),
                         camera_hfov=round(b.camera.hfov, 1))
            repoint_camera(panel, b)
            header = camera_header(panel, b)
            if panel.get('lights_and_camera'):
                panel['lights_and_camera'] = with_lens(panel['lights_and_camera'], header)
            for field in ('visual_start', 'visual_end'):
                if panel.get(field):
                    panel[field] = stale_background(with_header(panel[field], header), b)
            # refs follow the framing: the image model drew a framed-out actor whose ref it was given (WWIMF S2P9)
            framed = [v for a in actors if a.get('in_frame') and (v := a.get('visual_ref')) and lookup(v)]
            # what the shot is about stays referenced: a creature or object no state lists (CRAB S4P3/P6: the crab
            # the point of view looks at never reached the image model)
            focus = (panel.get('drama_requirements') or {}).get('focus_priority') or {}
            targets = [t for t in ((focus.get('primary_target'), focus.get('secondary_target'))
                                   if isinstance(focus, dict) else ()) if isinstance(t, str)]
            people = {a.get('name') for a in actors}
            far = far_figures(b, actors, {n for t in targets for n in persons_named(t, people)})
            dropped = {*b.low_props, *({n for n, a in b.props if _far(b, a)} - set(targets)), *far,
                       *(v for a in actors if a.get('name') in b.poses.keys() | absent and not a.get('in_frame')
                         and (v := a.get('visual_ref')) not in framed)}
            aimed = [t for t in targets if t not in people and lookup(t)
                     and t not in (panel.get('state') or {}).get('must_hide', ())]
            panel['references'] = [r for r in dict.fromkeys([*(panel.get('references') or []), *framed, *aimed])
                                   if r not in dropped]
            if far:
                panel['far_refs'] = [{'name': n, 'ref': r, 'm': round(m)} for r, (n, m) in far.items()]
            else:
                panel.pop('far_refs', None)
    return stats
