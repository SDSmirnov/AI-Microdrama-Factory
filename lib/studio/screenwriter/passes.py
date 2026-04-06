"""Scene passes: 1 architecture, 1A state, 1B placement, 2 visual, 3 motion and audio, and their merge."""
import copy
import json
import logging

from lib.core.prompts import (CAR_SEATED, CUT_ON_IMPACT, DIALOGUE_ADAPTATION, INTENSITY_FIRST, NEAR_SIDE, PANEL_MOMENTS, PLANNED_PANELS, SCALE_RHYTHM, STOREYS,
                              STREET_STAGING, TARGET_LANGUAGE, VENUE_STAGING, captions_on, place_physics, scene_arc, scene_setting)
from lib.core.schemas import (
    PASS1_SCHEMA,
    PASS1A_SCHEMA,
    PASS1B_SCHEMA,
    PASS2_SCHEMA,
    PASS3_SCHEMA,
)
from lib.llm.base import BaseLLM
from lib.core.utils import rooftop
from lib.studio.geometry.views.view_catalog import ROOFTOP_EDGE_VIEWS, VIEW_ALIKE, WIDE_VIEWS, ZOOM_VIEWS
from lib.studio.continuity.ledger import (
    area_of, end_look, environment_kind, location_anchors, panel_place, scene_places, stairwell, street_turns, terrain,
    vehicle_names,
)
from lib.studio.geometry.rooms.furnishing_rules import hall_scale
from lib.studio.geometry.rooms.room_models import is_facade, tiers
from lib.studio.geometry.blocking.blocking import insert_prop, part_shot
from lib.studio.geometry.blocking.blocking_sketch import block_text, panel_blocking
from lib.studio.geometry.blocking.room_model import RoomBlocking, subject
from lib.studio.geometry.blocking.panel_checks import repoint_camera
from lib.studio.geometry.blocking.people_lines import world_disposition
from lib.studio.qa.panel_lint import seated
from lib.studio.screenwriter import cast
from lib.studio.screenwriter.episodes import _episode_narrative_block, scene_anchors

logger = logging.getLogger(__name__)

_ENVIRONMENT_RULES = {
    'complex': "people may walk from one place to another: the change of place is a move in motion_action, through "
               "the opening between them",
    'area': "each person stays in one place for the whole scene; the camera cuts between them",
    'crosscut': "the same time in every place; each person stays in their own place, nobody is in two",
    'route': "people go from one street into the next: the panel that leaves a street says it in motion_action ('Jack "
             "turns right at the corner, out of sight'), at an anchor by that corner; the next street's panel has them "
             "come from its corner. A car driven along is a prop whose position names an anchor of the street it is in, so "
             "the street outside its windows changes at the corner. Through a door, the change of place is a move in motion_action",
}


def scene_scales(scene: dict | None) -> list[str]:
    """The shot scales of a scene's panels in order."""
    return [p.get('scale') or '?' for p in sorted((scene or {}).get('panels') or [], key=lambda p: p.get('panel_index', 0))]


def environment_block(scene_spec: dict, lighting: bool = False) -> str:
    """The scene's places for every pass; '' for a single-place scene. lighting: Pass 2 writes each place's light."""
    if len(places := scene_places(scene_spec)) < 2:
        return ''
    kind = environment_kind(scene_spec)
    corners = ''.join(f"\nThe far end of {a} meets the near end of {b}: {turn} from {a}, back the other way."
                      for a, b, turn in street_turns(scene_spec))
    light = ("\nlighting_master: one sentence per place, named; each panel's lights_and_camera is its own place's."
             if lighting else '')
    return (f"SCENE ENVIRONMENT ({kind}): {', '.join(places)}. Each panel is in ONE of these places (state.place, "
            f"verbatim); its actors are the people there, and their positions use that place's ROOM ANCHOR POINTS. "
            f"{_ENVIRONMENT_RULES[kind]}.{corners}{light}")


def terrain_block(scene_spec: dict, character_info: dict | None) -> str:
    """Motion and sound of each scene place that is no ground under air (open space, under water): Pass 3 writes
    motion_prompt and sound_design in it."""
    lines = [f"{place}: {' '.join(filter(None, physics))}" for place in scene_places(scene_spec)
             if any(physics := place_physics(*terrain(place, (character_info or {}).get)))]
    return "PLACE PHYSICS — motion_prompt and sound_design obey it:\n" + '\n'.join(lines) if lines else ''


def gravity_block(p1a_result: dict | None) -> str:
    """How bodies and things behave in each panel Pass 1A puts out of normal gravity (prompts.GRAVITY)."""
    felt: dict[str, list[str]] = {}
    for p in (p1a_result or {}).get('panels', []):
        felt.setdefault((p.get('state') or {}).get('gravity') or 'normal', []).append(f"P{p.get('panel_index')}")
    lines = [f"{', '.join(panels)}: {place_physics(gravity=gravity)[0]}" for gravity, panels in felt.items()
             if gravity != 'normal']
    return 'GRAVITY — every pose and move of these panels obeys it:\n' + '\n'.join(lines) if lines else ''


_VENUES = frozenset({'lecture theatre', 'cinema', 'theatre', 'arena'})


def _staging(place: str, lookup) -> str:
    """VENUE_STAGING for a place with rows of watchers (raked rows, or a hall of a venue kind), STREET_STAGING for a
    street on the ground (facades among its anchors), else ''."""
    card = lookup(f'{area_of(place)}-View-From-Entrance') or lookup(f'{area_of(place)}-View-Primary') or {}
    objects = (location_anchors(place, lookup) or {}).get('objects', [])
    if any(tiers(o)[1] for o in objects) or (hall_scale(card.get('visual_desc', '')) or ('',))[0] in _VENUES:
        return VENUE_STAGING
    street = card.get('type') == 'Outdoor' and terrain(place, lookup) == (True, 'air') and not rooftop(area_of(place))
    return STREET_STAGING if street and any(is_facade(o) for o in objects) else ''


def staging_block(scene_spec: dict, lookup) -> str:
    """The staging grammar of each kind of place the scene cuts between (Pass 1 and Pass 1B)."""
    return '\n\n'.join(dict.fromkeys(filter(None, (_staging(p, lookup) for p in scene_places(scene_spec)))))


def _pass1_architecture(
    scene_spec: dict,
    episode_context: dict,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    continuity_block: str,
    episode_type_block: str,
    prev_episode_exit: dict = None,
    character_info: dict = None,
    correction: str = '',
) -> dict | None:
    """Pass 1: scene arc (logline, turn panel) + panel skeletons (hook_type, duration, scale, motion_intent, dialogue_seed)."""
    setting = prompts.get('setting', '')
    rules = prompts.get('pass1_architecture', '')
    scene_id = scene_spec.get('scene_local_id', 1)
    panel_count = scene_spec.get('panel_count', 9)

    visual_end = (prev_episode_exit or {}).get('visual_end', '')
    prev_exit_block = (
        f"\nPREVIOUS SCENE EXIT STATE (last frame the viewer saw — first panel MUST visually follow from this):\n{visual_end}\n"
        if visual_end else ""
    )
    prev_scales = scene_scales((prev_episode_exit or {}).get('scene'))
    scales_block = (f"PREVIOUS SCENE SHOT SCALES: {' '.join(prev_scales)} — this scene's differ (SHOT SCALE RHYTHM)."
                    if prev_scales else '')

    prompt = f"""{setting}

{scene_setting(scene_spec)}

{rules}

{cast.block(character_info or {})}

{continuity_block}
{episode_type_block}
{prev_exit_block}
{SCALE_RHYTHM}
{scales_block}

{INTENSITY_FIRST}
{PANEL_MOMENTS}
{CUT_ON_IMPACT}

{staging_block(scene_spec, (character_info or {}).get)}

TARGET SCENE: {scene_id} — {scene_spec.get('location', '')}
{environment_block(scene_spec)}
PANEL COUNT: Generate EXACTLY {panel_count} panel stubs.
OUTPUT: "scenes" holds exactly ONE scene — this target scene. Stop after its panels; never write a second scene.

SCENE INSTRUCTIONS:
{scene_spec.get('scene_instructions', '')}

EPISODE CONTEXT:
{json.dumps(episode_context, ensure_ascii=False, indent=2)}

{PLANNED_PANELS}
{correction}
"""
    result = llm.make_json(prompt, PASS1_SCHEMA)
    if not result or not result.get('scenes'):
        logger.error(f"  ❌ Pass 1 failed for scene {scene_id}")
        return None
    return result['scenes'][0]


def _pass1a_state(
    scene_spec: dict,
    p1_scene: dict,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    character_info: dict,
    location_anchors: dict,
    episode_context: dict = None,
    prev_episode_exit: dict = None,
    correction: str = '',
) -> dict | None:
    """Pass 1A: panel state chain (actor positions, props, complete_disposition) + motion_action."""
    rules = prompts.get('pass1a_state', '')
    scene_id = scene_spec.get('scene_local_id', 1)
    panel_count = scene_spec.get('panel_count', 9)

    char_block = cast.block(character_info or {}, behaviour=True)

    anchors_block = ""
    if location_anchors:
        anchors_block = (
            "ROOM ANCHOR POINTS — authoritative spatial reference for this scene.\n"
            "Use ONLY these named landmarks for actor positions. FORBIDDEN: compass directions, invented doorway names.\n"
            + json.dumps(scene_anchors(location_anchors), ensure_ascii=False, indent=2)
        )

    skeletons_json = json.dumps(p1_scene.get('panels', []), ensure_ascii=False, indent=2)
    initial_disposition = scene_spec.get('initial_disposition', '')

    narrative_block = _episode_narrative_block(episode_context)

    prev_state = (prev_episode_exit or {}).get('state')
    prev_state_block = (
        "PREVIOUS SCENE EXIT STATE — actors/props/disposition at the last frame of the previous scene.\n"
        "Panel 1 state chain MUST begin from this baseline (carry positions, poses, props forward unless the scene explicitly changes them):\n"
        + json.dumps(prev_state, ensure_ascii=False, indent=2)
        if prev_state else ""
    )

    declared = {k: scene_spec[k] for k in ('transition_in', 'entry_state', 'exit_state') if scene_spec.get(k)}
    declared_block = (
        "SCREENPLAY STATE CONTRACT — panel 1 matches entry_state, the last panel reaches exit_state "
        "(seats, places, wardrobe); every change in between is performed by a motion_action. visual_ref is the "
        "panel's opening look: a costume change the last panel performs stays out of its visual_ref:\n"
        + json.dumps(declared, ensure_ascii=False, indent=2) if declared else ""
    )

    prompt = f"""{rules}

{scene_setting(scene_spec)}

{CAR_SEATED}

{NEAR_SIDE}

{char_block}

{anchors_block}

{narrative_block}

{prev_state_block}

{declared_block}

SCENE: {scene_spec.get('location', '')}
{environment_block(scene_spec)}
{STOREYS if any(stairwell(p, (character_info or {}).get) for p in scene_places(scene_spec)) else ''}
PANEL COUNT: {panel_count} panels — produce EXACTLY {panel_count} panel state entries.

INITIAL DISPOSITION (scene open — map every positional term to a named ROOM ANCHOR POINT above; anchor-relative relations only, no coordinates):
{initial_disposition if initial_disposition else "(not specified — infer from scene instructions)"}

PANEL SKELETONS (motion_intent per panel, from Pass 1):
{skeletons_json}

SCENE INSTRUCTIONS:
{scene_spec.get('scene_instructions', '')}

{PLANNED_PANELS}
{correction}
"""
    result = llm.make_json(prompt, PASS1A_SCHEMA)
    if not result or not result.get('panels'):
        logger.warning(f"  ⚠️  Pass 1A returned empty for scene {scene_id} — continuing without state")
        return None
    return result


# Counterpart views of each canonical (anchor-keyed) view; optional ones count only when their ref exists.
_COUNTERPART_VIEWS = {
    '-View-From-Entrance': ('-View-To-Entrance',),
    '-View-From-Left-Wall': ('-View-From-Right-Wall',),
    '-View-Center-To-Far': ('-View-Center-To-Entrance', '-View-Center-To-Left', '-View-Center-To-Right'),
    '-View-By-Far-Wall': ('-View-By-Entrance',),
    '-View-Primary': ('-View-Opposite', '-View-Ortho-Primary', '-View-Ortho-Opposite',
                      *(f'-{s}' for s in (*WIDE_VIEWS, *ROOFTOP_EDGE_VIEWS, *ZOOM_VIEWS))),
    '-Interior-From-Entrance': ('-Interior-To-Entrance',),
}
_OPTIONAL_VIEWS = ('-View-Ortho-Primary', '-View-Ortho-Opposite', '-View-Center-To-Left', '-View-Center-To-Right',
                   *(f'-{s}' for s in (*WIDE_VIEWS, *ROOFTOP_EDGE_VIEWS, *ZOOM_VIEWS)))  # places cast before them lack them


def _counterpart_slugs(location_keys, available) -> list[str]:
    """Other valid view refs of the anchored locations, for the prompt's location_references rule."""
    slugs = []
    for key in location_keys:
        for suffix, others in _COUNTERPART_VIEWS.items():
            if key.endswith(suffix):
                base = key[: -len(suffix)]
                slugs += [base + o for o in others if o not in _OPTIONAL_VIEWS and not rooftop(base)
                          or base + o in available]
    return slugs


def _pass1b_disposition(
    scene_spec: dict,
    p1_scene: dict,
    p1a_result: dict | None,
    prompts: dict,
    llm: BaseLLM,
    location_anchors: dict,
    correction: str = '',
    staging: str = '',
) -> dict | None:
    """Pass 1B: requested view (camera_position) + placements per panel.

    Requires location_anchors (room anchor_points) and the pass1b_disposition prompt.
    Returns None silently when either is absent — Pass 2 falls back to self-computed camera.
    """
    rules = prompts.get('pass1b_disposition', '')
    if not rules or not location_anchors:
        return None

    scene_id = scene_spec.get('scene_local_id', 1)
    panel_count = scene_spec.get('panel_count', 9)

    anchors_block = (
        "ROOM ANCHOR POINTS (use only named anchors listed below):\n"
        + json.dumps(scene_anchors(location_anchors), ensure_ascii=False, indent=2)
    )

    skeletons_json = json.dumps(p1_scene.get('panels', []), ensure_ascii=False, indent=2)
    state_json = (
        json.dumps(p1a_result.get('panels', []), ensure_ascii=False, indent=2)
        if p1a_result else "(not available)"
    )
    # drama_requirements per panel — declared in Pass 1; used here as area-of-interest signal for camera axis.
    # Keyed by panel_index so Pass 1B can look up the primary_target for each panel.
    drama_per_panel = {
        p.get('panel_index'): p.get('drama_requirements', {})
        for p in p1_scene.get('panels', [])
        if p.get('drama_requirements')
    }
    drama_block = (
        "DRAMA REQUIREMENTS from Pass 1 (keyed by panel_index).\n"
        "focus_priority.primary_target = the actor/anchor the camera looks AT — use as area of interest for STEP 2 axis derivation:\n"
        + json.dumps(drama_per_panel, ensure_ascii=False, indent=2)
    ) if drama_per_panel else ""

    prompt = f"""{rules}

{anchors_block}

{drama_block}

{staging}

SCENE: {scene_spec.get('location', '')}
{environment_block(scene_spec)}
PANEL COUNT: {panel_count} panels — produce EXACTLY {panel_count} entries.

INITIAL DISPOSITION:
{scene_spec.get('initial_disposition', '(not specified)')}

PANEL SKELETONS from Pass 1 (scale, hook_type, motion_intent, drama_requirements):
{skeletons_json}

PANEL STATES from Pass 1A (actor positions, chest_direction, complete_disposition):
{state_json}

{correction}
"""

    result = llm.make_json(prompt, PASS1B_SCHEMA)
    if not result or not result.get('panels'):
        logger.warning(f"  ⚠️  Pass 1B returned empty for scene {scene_id} — proceeding without disposition")
        return None
    return result


def _resolve_effective_char_info(character_info: dict, p1a_result: dict | None) -> dict:
    """
    After Pass 1A, substitute variation refs for base character refs in character_info.

    Scans visual_ref values from all panel states. Where a visual_ref is a variation
    (has character_ref set), replaces the base character entry with the variation entry
    (inheriting behavioral_signature/physical_vocabulary from the parent if not set on
    the variation). Non-character refs (locations, objects) pass through unchanged.

    Returns a new dict suitable for Pass 2 char_block construction.
    """
    if not p1a_result or not character_info:
        return character_info or {}

    # Collect all visual_refs used across the scene's panels
    used_visual_refs: set[str] = set()
    for panel in p1a_result.get('panels', []):
        for actor in panel.get('state', {}).get('actors', []):
            used_visual_refs |= {actor.get('visual_ref') or actor.get('name', ''), end_look(panel, actor)} - {'', None}

    # Determine which base characters are replaced by an active variation
    replaced_bases: set[str] = set()
    for vref in used_visual_refs:
        info = character_info.get(vref, {})
        parent = info.get('character_ref', '')
        if parent and parent in character_info:
            replaced_bases.add(parent)

    effective: dict = {}
    for name, info in character_info.items():
        is_variation = bool(info.get('character_ref'))
        if is_variation:
            # Include only variations that are actually used in this scene
            if name in used_visual_refs:
                entry = dict(info)
                parent = info.get('character_ref', '')
                base = character_info.get(parent, {})
                # Inherit behavioral/physical from parent when not set on the variation
                if not entry.get('behavioral_signature'):
                    entry['behavioral_signature'] = base.get('behavioral_signature', '')
                if not entry.get('physical_vocabulary'):
                    entry['physical_vocabulary'] = base.get('physical_vocabulary', '')
                effective[name] = entry
        elif name in replaced_bases:
            # Base character replaced by one or more active variations — skip its visual entry
            # BUT keep it as a face-anchor: do NOT add to char_block (variations carry style_reference → parent PNG)
            pass
        else:
            # Non-varied character, location, object, room, vehicle — include as-is
            effective[name] = info

    return effective or character_info


def _turn_views(scene_spec: dict, p1_scene: dict, p1a_result: dict | None, p1b_result: dict | None,
                character_info: dict, config: dict, truth: dict[str, str] | None = None) -> None:
    """Pass 1B panels take the computed disposition and view (the one camera_position requests, or the one the
    blocking turns to: a close shot seeing the subject's back or profile, a shot framing nobody; in a vehicle, the
    interior view its seat camera looks along), in place, so Pass 2's CAMERA PLACEMENT and BLOCKING agree. Pass 1B
    writes neither. A panel with no computed view takes its place's truth view (place → view)."""
    aspect = (config.get('image_generation') or {}).get('aspect_ratio', '9:16')
    by_index = [{p.get('panel_index'): p for p in (r or {}).get('panels', [])} for r in (p1a_result, p1b_result)]
    for skeleton in p1_scene.get('panels', []):
        if not (p1b := by_index[1].get(idx := skeleton.get('panel_index'))):
            continue
        panel = {**skeleton, **by_index[0].get(idx, {}), **p1b}
        b = panel_blocking(panel, scene_spec, character_info.get, aspect)
        if not isinstance(b, RoomBlocking):
            if b:  # a vehicle seat camera, and the street its windows show
                p1b['location_references'] = [b.view, *([b.street.view] if b.street else [])]
            elif view := (truth or {}).get(area_of(panel_place(panel, scene_spec))):
                p1b['location_references'] = [view]
            continue
        p1b['visual_disposition'] = world_disposition(b, panel.get('state', {}).get('actors', []))
        p1b['location_references'] = [f'{b.location}-{b.suffix}']
        if b.turned:
            logger.info(f"    🎥 P{idx}: {b.turned} → {b.suffix}")
        repoint_camera(p1b, b)


def pass2_frames(scene_spec: dict, p1_scene: dict, p1a_result: dict | None, p1b_result: dict | None,
                 character_info: dict, config: dict
                 ) -> tuple[dict[int, tuple[str | None, set[str]]], dict[int, set[str]], dict[int, tuple[set, set]]]:
    """({panel index: (subject, actors its BLOCKING says not to draw)} for the room panels Pass 2 got blocking for,
    {panel index: occupants not to draw} for the car panels, {panel index: (drawn, not drawn)} for both): their
    framing is the block's, not Pass 1A's flag."""
    aspect = (config.get('image_generation') or {}).get('aspect_ratio', '9:16')
    by_index = [{p.get('panel_index'): p for p in (r or {}).get('panels', [])} for r in (p1a_result, p1b_result)]
    frames, cars, framing = {}, {}, {}
    for skeleton in p1_scene.get('panels', []):
        panel = {**skeleton, **by_index[0].get(idx := skeleton.get('panel_index'), {}), **by_index[1].get(idx, {})}
        if isinstance(b := panel_blocking(panel, scene_spec, character_info.get, aspect), RoomBlocking):
            frames[idx] = subject(panel, b), set(b.hidden)
            framing[idx] = set(b.framed), set(b.hidden)
        elif b:
            cars[idx] = set(b.hidden)
            framing[idx] = {o.name for o in b.occupants} - cars[idx], cars[idx]
    return frames, cars, framing


def framed_state(p1a_result: dict | None, framing: dict) -> dict | None:
    """A copy of Pass 1A with the blocking's in_frame flags, for Pass 3; annotate reads Pass 1A's own as the intent."""
    result = copy.deepcopy(p1a_result)
    for panel in (result or {}).get('panels', []):
        drawn, hidden = framing.get(panel.get('panel_index'), ((), ()))
        for actor in (panel.get('state') or {}).get('actors', []):
            keys = {actor.get('name'), actor.get('visual_ref')}
            if keys & {*drawn, *hidden}:
                actor['in_frame'] = bool(keys & set(drawn))
    return result


def _pass2_blocking_block(scene_spec: dict, p1_scene: dict, p1a_result: dict | None, p1b_result: dict | None,
                         character_info: dict, config: dict) -> str:
    """Per-panel blocking (car seats or resolved room positions). Car panels: Pass 2 copies their frame sides. Room
    and outdoor panels: the block is the frame's geometry, so Pass 2 writes none of it (GEOMETRY-FREE FORMAT)."""
    aspect = (config.get('image_generation') or {}).get('aspect_ratio', '9:16')
    by_index = [{p.get('panel_index'): p for p in (r or {}).get('panels', [])} for r in (p1a_result, p1b_result)]
    blocks, rooms, cars = [], False, False
    for skeleton in p1_scene.get('panels', []):
        idx = skeleton.get('panel_index')
        b = panel_blocking({**skeleton, **by_index[0].get(idx, {}), **by_index[1].get(idx, {})}, scene_spec,
                           character_info.get, aspect)
        if b:
            body = block_text(b).splitlines()[1:]
            room = isinstance(b, RoomBlocking)
            rooms, cars = rooms or room, cars or not room
            shot = f' vehicle_shot={b.shot}' if hasattr(b, 'shot') else ' GEOMETRY-FREE' if room else ''
            blocks.append(f'P{idx}:{shot}\n' + '\n'.join(line for line in body if not line.startswith('Physical rules')))
    if not blocks:
        return ''
    return ('BLOCKING — computed from seats / resolved positions; AUTHORITATIVE.'
            + (' Vehicle panels: copy each vehicle_shot and write frame-left/right, distance, facing and background in '
               'visual_start/visual_end exactly as listed.' if cars else '')
            + (' GEOMETRY-FREE panels: code writes their camera header, and the render reads frame sides, depth, '
               'distance, size and facing from this block, so write visual_start/visual_end in GEOMETRY-FREE FORMAT: '
               'no header line, no frame-left/center/right, no FG/MG/BG, no PROFILE token, no metres or millimetres. '
               'One ACTOR line for each person the block draws (never one it marks "do not draw").' if rooms else '')
            + '\n\n' + '\n\n'.join(blocks))


_VIEW_TO_AXIS = {
    'View-From-Entrance':      'Entrance  (x drives lateral: x<0.35→frame-left, x>0.65→frame-right; depth: low-Y=FG)',
    'View-Center-To-Far':      'Entrance  (x drives lateral: x<0.35→frame-left, x>0.65→frame-right; depth: low-Y=FG)',
    'View-By-Far-Wall':        'Entrance  (x drives lateral: x<0.35→frame-left, x>0.65→frame-right; depth: low-Y=FG)',
    'View-Primary':            'Entrance  (x drives lateral: x<0.35→frame-left, x>0.65→frame-right; depth: low-Y=FG)',
    'View-To-Entrance':        'Far-wall  (1-x drives lateral: x>0.65→frame-left, x<0.35→frame-right; depth: high-Y=FG)',
    'View-Center-To-Entrance': 'Far-wall  (1-x drives lateral: x>0.65→frame-left, x<0.35→frame-right; depth: high-Y=FG)',
    'View-By-Entrance':        'Far-wall  (1-x drives lateral: x>0.65→frame-left, x<0.35→frame-right; depth: high-Y=FG)',
    'View-Opposite':           'Far-wall  (1-x drives lateral: x>0.65→frame-left, x<0.35→frame-right; depth: high-Y=FG)',
    'View-From-Left-Wall':     'Left-wall (1-y drives lateral: y>0.65→frame-left, y<0.35→frame-right; depth: low-X=FG)',
    'View-From-Right-Wall':    'Right-wall (y drives lateral: y<0.35→frame-left, y>0.65→frame-right; depth: high-X=FG)',
    'View-Center-To-Right':    'Left-wall (1-y drives lateral: y>0.65→frame-left, y<0.35→frame-right; depth: low-X=FG)',
    'View-Center-To-Left':     'Right-wall (y drives lateral: y<0.35→frame-left, y>0.65→frame-right; depth: high-X=FG)',
    'View-Ortho-Primary':      'Cross-axis (1-y drives lateral: y>0.65→frame-left, y<0.35→frame-right; depth: low-X=FG)',
    'View-Ortho-Opposite':     'Cross-axis (y drives lateral: y<0.35→frame-left, y>0.65→frame-right; depth: high-X=FG)',
}
# Explicit camera facing direction per view — used for PROFILE derivation.
# PROFILE depends on whether actor chest_direction matches or opposes the camera's look direction.
_VIEW_TO_DIRECTION = {
    'View-From-Entrance':      'toward far wall (away from entrance)',
    'View-Center-To-Far':      'toward far wall (away from entrance)',
    'View-By-Far-Wall':        'toward far wall (away from entrance)',
    'View-Primary':            'toward primary landmark (away from camera)',
    'Interior-From-Entrance':  'toward the rear seats (camera at the rear-view mirror)',
    'View-To-Entrance':        'toward entrance (away from far wall)',
    'View-Center-To-Entrance': 'toward entrance (away from far wall)',
    'View-By-Entrance':        'toward entrance (away from far wall)',
    'View-Opposite':           'toward opposite landmark (away from primary)',
    'Interior-To-Entrance':    'toward the windshield (camera behind the rear seat)',
    'View-From-Left-Wall':     'toward right wall (away from left wall)',
    'View-From-Right-Wall':    'toward left wall (away from right wall)',
    'View-Center-To-Right':    'toward right wall (away from left wall)',
    'View-Center-To-Left':     'toward left wall (away from right wall)',
    'View-Ortho-Primary':      'from the left side toward the x=1 side (90° right of primary)',
    'View-Ortho-Opposite':     'from the right side toward the x=0 side (90° left of primary)',
}
_VIEW_TO_AXIS.update({s: _VIEW_TO_AXIS[a] for s, a in VIEW_ALIKE.items()})
_VIEW_TO_DIRECTION.update({s: _VIEW_TO_DIRECTION[a] for s, a in VIEW_ALIKE.items()})


def _view_lookup(refs: list[str], table: dict[str, str], default: str) -> str:
    return next((value for ref in refs for suffix, value in table.items() if ref.endswith(suffix)), default)


def _axis_for_panel(refs: list[str]) -> str:
    return _view_lookup(refs, _VIEW_TO_AXIS, 'Entrance (default)')


def _direction_for_panel(refs: list[str]) -> str:
    return _view_lookup(refs, _VIEW_TO_DIRECTION, 'toward far wall (default)')


def _pass2_visual(
    scene_spec: dict,
    p1_scene: dict,
    p1a_result: dict | None,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    character_info: dict,
    location_anchors: dict,
    episode_context: dict = None,
    p1b_result: dict | None = None,
    correction: str = '',
) -> dict | None:
    """Pass 2: visual_start, visual_end, lights_and_camera, references per panel."""
    # the places whose views code picks: Pass 2 reads their truth view alone; a walk-in vehicle keeps its Exterior
    vehicles = vehicle_names(character_info)
    truth = {area_of(n): n for n in location_anchors if area_of(n) not in vehicles} if p1b_result else {}
    _turn_views(scene_spec, p1_scene, p1a_result, p1b_result, character_info, config, truth)
    setting = prompts.get('setting', '')
    imagery = prompts.get('imagery', '')
    rules = prompts.get('pass2_visual', '')
    scene_id = scene_spec.get('scene_local_id', 1)
    panel_count = scene_spec.get('panel_count', 9)

    # Character refs — visual deviations only (canonical appearance is in reference images)
    char_lines = [f"- {name}: {desc}" if (desc := cast.baseline(info)) else f"- {name}"
                  for name, info in (character_info or {}).items() if truth.get(area_of(name), name) == name]
    char_block = (
        "CHARACTER/LOCATION REFERENCE BASELINE — write ONLY deviations from these in visual_start/visual_end. "
        f"{cast.EMPTY_PLATES}\n"
        + "\n".join(char_lines)
    ) if char_lines else ""

    anchors_block = ""
    if location_anchors:
        _reversed_slugs = _counterpart_slugs([n for n in location_anchors if area_of(n) not in truth], character_info)
        _also_valid = (
            "\nAlso valid as location_references (opposite-direction counterparts): "
            + ", ".join(f'"{s}"' for s in _reversed_slugs)
            if _reversed_slugs else ""
        )
        anchors_block = (
            "ROOM ANCHOR POINTS — authoritative spatial reference.\n"
            "camera_position and location_references: copy them from CAMERA PLACEMENT (code computed the view from "
            "Pass 1B's requested view). A panel it lists without location_references: the canonical slug (top-level key "
            "below) or a listed counterpart."
            + _also_valid + "\n"
            "HARD FAILURE: a slug in location_references that is in neither CAMERA PLACEMENT, ROOM ANCHOR POINTS nor the listed counterparts.\n"
            + json.dumps(scene_anchors(location_anchors), ensure_ascii=False, indent=2)
        )

    skeletons_json = json.dumps(p1_scene.get('panels', []), ensure_ascii=False, indent=2)
    state_json = json.dumps(p1a_result.get('panels', []), ensure_ascii=False, indent=2) if p1a_result else "(not available)"
    initial_disposition = scene_spec.get('initial_disposition', '')
    narrative_block = _episode_narrative_block(episode_context)

    bg_activity = scene_spec.get('background_activity') or {}
    bg_block = (
        "BACKGROUND ACTIVITY — MANDATORY BGD: line in EVERY MS/MWS/WS/XWS panel "
        "(both visual_start and visual_end); skip at CU/ECU/Macro; state may progress across panels:\n"
        f"  crowd_type: {bg_activity.get('crowd_type', '')}\n"
        f"  density: {bg_activity.get('density', '')}\n"
        f"  movement: {bg_activity.get('movement', '')}\n"
        f"  focal_plane: {bg_activity.get('focal_plane', '')}\n"
    ) if bg_activity and bg_activity.get('density') != 'none' else ""

    # When Pass 1B produced camera placement, inject it as authoritative ground truth.
    # Pass 2 must copy these values verbatim and use visual_disposition as the projection baseline.
    # CRITICAL: projection axis is derived from location_references (already decided by 1B),
    # NOT re-derived from camera_x/y — the two can conflict on lateral-wall shots where
    # camera_y is high but the axis is lateral, not far-wall.

    p1b_block = ""
    if p1b_result and p1b_result.get('panels'):
        # a view only where code computed one (_turn_views): an empty list read as "copy []" left panels without a
        # location image
        p1b_data = [
            {
                'panel_index': p.get('panel_index'),
                'camera_position': p.get('camera_position'),
                **({'location_references': refs, 'projection_axis': _axis_for_panel(refs),
                    'camera_direction': _direction_for_panel(refs)} if (refs := p.get('location_references')) else {}),
                'visual_disposition': p.get('visual_disposition', ''),
            }
            for p in p1b_result['panels']
        ]
        p1b_block = (
            "CAMERA PLACEMENT — computed by code from Pass 1B's requested view and placements; AUTHORITATIVE.\n"
            "Copy camera_position, and location_references where listed, verbatim into your output; write no "
            "camera_x/y/z.\n"
            "A panel listed without location_references has no computed view: choose its view yourself as LOCATION "
            "REFERENCE NAMING says.\n"
            "DO NOT recompute camera position or view selection where listed — those decisions are final.\n"
            "PROJECTION AXIS — use the `projection_axis` field below to determine frame-left/frame-right for a panel the\n"
            "BLOCKING block does not list.\n"
            "CAMERA DIRECTION — use `camera_direction` field (per panel below) for STEP 1B PROFILE derivation.\n"
            "Use visual_disposition as the anchor-grounded starting point for visual_start projection.\n"
            + json.dumps(p1b_data, ensure_ascii=False, indent=2)
        )

    prompt = f"""{setting}

{scene_setting(scene_spec)}

{gravity_block(p1a_result)}

{car_seated(p1a_result)}

{imagery}

{char_block}

{anchors_block}

{narrative_block}

{bg_block}

{p1b_block}

{_pass2_blocking_block(scene_spec, p1_scene, p1a_result, p1b_result, character_info, config)}

{rules}

SCENE: {scene_spec.get('location', '')}
{environment_block(scene_spec, lighting=True)}
PANEL COUNT: {panel_count} panels — produce EXACTLY {panel_count} visual entries.

INITIAL DISPOSITION (all actors present at scene start — P1 non-ECU visual_start MUST include ALL of them):
{initial_disposition}

SCENE ARC: {scene_arc(p1_scene) or '(not declared)'}

PANEL SKELETONS from Pass 1 (scale, motion_intent, drama_requirements per panel):
{skeletons_json}

PANEL STATES from Pass 1A (use as projection source for visual_start):
{state_json}

{correction}
"""
    result = llm.make_json(prompt, PASS2_SCHEMA)
    if not result or not result.get('panels'):
        logger.error(f"  ❌ Pass 2 failed for scene {scene_id}")
        return None
    return result


MANNER_RULE = (
    "CHARACTER MANNER — each person's habits, from their ref. motion_prompt is the only acting the video model gets: "
    "write a character's manner into their own beats, as HOW a gesture, look or pause is made (deliberate, clipped, "
    "economical, a held stare). Never add a posture or move the visual_start → visual_end change does not have. A "
    "habit tied to a trigger ('Under pressure:', 'Tell:', 'when …') only on a panel whose beat is that trigger; "
    "nothing a habit names is drawn unless the panel has it (no sofa in a car, no glass without a drink).")


def car_seated(p1a_result: dict | None) -> str:
    """CAR_SEATED when Pass 1A seats someone in a vehicle: Passes 2 and 3 wrote the torso twist Pass 1A had."""
    return CAR_SEATED if any(seated(p1a_result).values()) else ''


def inserts_block(p1_scene: dict, p1a_result: dict | None) -> str:
    """INSERTS for Pass 3: the close panels on hands, feet or a prop (blocking.part_shot, insert_prop), which ECU FRAME
    LAW would otherwise write as a face (Sevens S2P6: Janet's hands on the lighter)."""
    states = {p.get('panel_index'): p.get('state') or {} for p in (p1a_result or {}).get('panels', [])}
    lines = [f"- P{p.get('panel_index')}: {what}" for p in p1_scene.get('panels', [])
             if (what := (lambda q: part_shot(q) and f"a close shot of {part_shot(q).lower()}, no face"
                          or (prop := insert_prop(q)) and f"an insert on {prop}, no face")(
                 {**p, 'state': states.get(p.get('panel_index'), {})}))]
    return "INSERTS — no face in these frames:\n" + '\n'.join(lines) if lines else ''


def manner_block(p1a_result: dict | None, character_info: dict) -> str:
    """CHARACTER MANNER for Pass 3: the habits of the people the scene's states place, a variation's from its own ref
    (passes._resolve_effective_char_info fills them from the base). Pass 1A saw them for motion_action; Pass 3 writes
    motion_prompt without them, and the video prompt's ACTING then pasted them beside a finished motion (Billionaire
    S1P2: 'arm draped over the back of a sofa' for a man turned over a car armrest)."""
    names = dict.fromkeys(a.get('visual_ref') or a.get('name') for p in (p1a_result or {}).get('panels', [])
                          for a in (p.get('state') or {}).get('actors', []))
    lines = [f"- {n}: {' | '.join(h)}" for n in names if n and (h := [x for x in (
        (character_info.get(n) or {}).get('behavioral_signature'), (character_info.get(n) or {}).get('physical_vocabulary'))
        if x])]
    return f"{MANNER_RULE}\n" + "\n".join(lines) if lines else ""


def _pass3_motion_audio(
    scene_spec: dict,
    p1_scene: dict,
    p1a_result: dict | None,
    p2_result: dict,
    prompts: dict,
    config: dict,
    llm: BaseLLM,
    episode_context: dict = None,
    correction: str = '',
    character_info: dict | None = None,
) -> dict | None:
    """Pass 3: motion_prompt, dialogue, voiceover, sound_design, duration per panel."""
    rules, schema = prompts.get('pass3_motion_audio', ''), PASS3_SCHEMA
    motion_dyn = prompts.get('motion_dynamics', '')
    scene_id = scene_spec.get('scene_local_id', 1)
    panel_count = scene_spec.get('panel_count', 9)

    skeletons_json = json.dumps(p1_scene.get('panels', []), ensure_ascii=False, indent=2)
    state_json = json.dumps(p1a_result.get('panels', []), ensure_ascii=False, indent=2) if p1a_result else "(not available)"
    visuals_json = json.dumps(p2_result.get('panels', []), ensure_ascii=False, indent=2)

    # the scene's seeds are the contract, never the episode's narrative: held to every line of it, Pass 3 gave the
    # one-line seed of a 6 s panel the source's 80 words back (Sevens.07 S2P6)
    cn = (episode_context or {}).get('rewritten_condensed_narrative', '')
    cn_block = (
        "DIALOGUE COVERAGE CONTRACT — each panel voices its own `dialogue_seed` (PANEL SKELETONS), every sentence of it "
        "whole, in order, in `dialogue`/`voiceover`: drop none, invent none." + (
            " The episode's narrative below gives their wording and context only: a line of it that no seed of this "
            f"scene holds is cut or spoken elsewhere, never added here.\n{DIALOGUE_ADAPTATION}\n{cn}" if cn else "")
    )

    bg_activity = scene_spec.get('background_activity') or {}
    bg_block = (
        "BACKGROUND ACTIVITY — append AMBIENT: note in EVERY panel that has a BGD: line (MS/MWS/WS/XWS); "
        "skip at CU/ECU/Macro; evolve crowd state to match Pass 2 BGD description for that panel:\n"
        f"  crowd_type: {bg_activity.get('crowd_type', '')}\n"
        f"  density: {bg_activity.get('density', '')}\n"
        f"  movement: {bg_activity.get('movement', '')}\n"
        f"  focal_plane: {bg_activity.get('focal_plane', '')}\n"
    ) if bg_activity and bg_activity.get('density') != 'none' else ""

    prompt = f"""{rules}

{scene_setting(scene_spec)}

{terrain_block(scene_spec, character_info)}

{gravity_block(p1a_result)}

{car_seated(p1a_result)}

{inserts_block(p1_scene, p1a_result)}

{motion_dyn}

{cn_block}

{bg_block}

SCENE: {scene_spec.get('location', '')}
PANEL COUNT: {panel_count} panels — produce EXACTLY {panel_count} motion/audio entries.
All dialogue, voiceover, and caption text MUST be in {TARGET_LANGUAGE}.
{'' if captions_on(config) else 'CAPTIONS ARE OFF: write every `caption` as an empty string.'}

PANEL SKELETONS from Pass 1 (motion_intent + dialogue_seed):
{skeletons_json}

PANEL STATES from Pass 1A (motion_action per actor):
{state_json}

PANEL VISUALS from Pass 2 (visual_start + visual_end — your motion must connect these two states):
{visuals_json}

{manner_block(p1a_result, character_info or {})}

{correction}
"""
    result = llm.make_json(prompt, schema)
    if not result or not result.get('panels'):
        logger.error(f"  ❌ Pass 3 failed for scene {scene_id}")
        return None
    if not captions_on(config):  # a caption nobody shows still reaches `summary`, and may tell the twist
        for panel in result['panels']:
            panel['caption'] = ''
    return result


def _setup(text: str, cap: int = 200) -> str:
    """The scene instructions cut at a word boundary: a cut word ('facing the f') reads as a typo in render prompts."""
    return text if len(text) <= cap else text[:cap].rsplit(' ', 1)[0] + '…'


SCENE_CONTRACT = ('transition_in', 'detour', 'detour_id', 'flashback', 'setting', 'environment', 'initial_disposition', 'entry_state',
                  'exit_state')


def _merge_scene_passes(
    scene_spec: dict,
    p1_scene: dict,
    p1a_result: dict | None,
    p2_result: dict,
    p3_result: dict,
    p1b_result: dict | None = None,
) -> dict:
    """Merge all pass outputs into a single scene dict matching SCENE_SCHEMA."""
    # Index each pass by panel_index
    p1_panels = {p['panel_index']: p for p in p1_scene.get('panels', [])}
    p1a_panels = {p['panel_index']: p for p in (p1a_result or {}).get('panels', [])}
    p1b_panels = {p['panel_index']: p for p in (p1b_result or {}).get('panels', [])}
    p2_panels = {p['panel_index']: p for p in p2_result.get('panels', [])}
    p3_panels = {p['panel_index']: p for p in p3_result.get('panels', [])}

    all_indices = sorted(p2_panels or p1_panels)  # a panel Pass 2 never drew has nothing to render
    if lost := sorted(set(p1_panels) - set(all_indices)):
        logger.warning(f"      ⚠️  Scene {scene_spec.get('scene_local_id', 1)}: Pass 2 drew no panel {lost}, dropped")
    merged_panels = []
    for idx in all_indices:
        panel = {}
        # Apply in order: p1 (skeleton) → p1a (state) → p2 (visual) → p3 (motion/audio)
        # Later passes win on overlap (e.g. p3 may refine hook_type from p1)
        panel.update(p1_panels.get(idx, {}))
        panel.update(p1a_panels.get(idx, {}))
        panel.update(p2_panels.get(idx, {}))
        panel.update(p3_panels.get(idx, {}))
        # the requested view (Pass 1B) and the view and disposition code computed from it (_turn_views) win over
        # whatever Pass 2 wrote
        if idx in p1b_panels:
            p1b = p1b_panels[idx]
            for key in ('camera_position', 'camera_side', 'camera_anchor', 'location_references', 'visual_disposition'):
                if p1b.get(key) is not None:
                    panel[key] = p1b[key]
        # Ensure required SCENE_SCHEMA defaults
        panel.setdefault('caption', '')
        panel.setdefault('references', [])
        panel.setdefault('location_references', [])
        panel.setdefault('panel_type', 'narrative')
        panel.setdefault('voiceover_settings', {})
        panel.setdefault('voiceover_timing', '')
        panel.setdefault('visual_disposition', '')
        panel.setdefault('anchor_refs', [])
        merged_panels.append(panel)

    merged: dict = {
        'scene_id': scene_spec.get('scene_local_id', 1),
        'location': scene_spec.get('location', ''),
        'pre_action_description': _setup(scene_spec.get('scene_instructions', '')),
        'camera_master': p2_result.get('camera_master', ''),
        'lighting_master': p2_result.get('lighting_master', ''),
        'scene_logline': p1_scene.get('scene_logline', ''),
        'turn_panel': p1_scene.get('turn_panel'),
        'panels': merged_panels,
        # the scene contract, kept in the metadata for blocking and quick-play
        **{k: scene_spec[k] for k in SCENE_CONTRACT if scene_spec.get(k)},
    }
    bg = scene_spec.get('background_activity')
    if bg and bg.get('density') != 'none':
        merged['background_activity'] = bg
    return merged
