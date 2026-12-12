"""Episode breakdown and per-episode prompt blocks; scopes refs to a scene's location."""
import copy
import json
import logging
import re

from lib.core.prompts import TARGET_LANGUAGE
from lib.core.schemas import (
    SCREENPLAY_SCHEMA,
)
from lib.core.utils import DETOUR_PANEL_COUNTS, PANEL_COUNT_OPTIONS, detour
from lib.llm.base import BaseLLM
from lib.studio import ledger
from lib.studio.screenwriter import cast

logger = logging.getLogger(__name__)


_ARC_TYPES = {'arc_open', 'arc_mid', 'arc_close'}

DETOUR_RULE = (
    "SETTING AND DETOURS: a scene is one setting — one environment, one time, one reality. Any change of time or "
    "reality, and any place outside its environment, starts a new scene. Its environment (kind and places, location "
    "first) is one of: single — one place; complex — rooms of one building or vessel that people walk through (a "
    "party hall, the corridor, the bathroom door: the walk is the scene); area — open places in sight of each other "
    "plus at most one interior people watch from or ride in, nobody changing place (an observation post and the beach "
    "it watches; a bathyscaphe's cockpit, the vent field outside and its Exterior); crosscut — exactly two places at "
    "the same time, two groups, nobody in both (the two ends of one phone call). An environment scene is one scene "
    "toward the episode's limit, and its panel beats name only its places. A scene's location is its main place: "
    "where it opens, whose light leads. A scene is set where its people are, in the innermost place that holds them: Jack and Rose in a car in "
    "the cargo hold of a ship at sea are in the car (location the car's reference; the hold, the ship and the sea are "
    "what its windows show, what is heard and how it moves). People riding a vehicle stay in its scene while it "
    "passes a station, platform, tunnel, bridge or street: those are window views, and someone out there — a drunk "
    "shouting on the platform the train leaves — is seen and heard through the window, from inside, never a scene of "
    "their own while the passage follows the riders or their vehicle. A scene at a place outside the vehicle needs "
    "the passage to leave the riders: they get out, or it follows someone else with no rider in it. The riders' scene "
    "may cut outside to show their vehicle in what it moves through, with no one out there: its Exterior reference, or "
    "the Outdoor reference of that place (a bathyscaphe over the vents in the abyss, a ship in a meteor stream), as an "
    "area environment. "
    "People outside a "
    "vehicle or building — on foot, in suits, in free flight — are never set in its rooms, not even the one they are "
    "headed for: until they are inside, location = the Outdoor reference of where they are, else the vehicle's or "
    "building's Exterior reference, else '' (a place no reference shows). "
    "A passage shown as events outside the story's present is a detour, its own "
    "scene, never panels inside a present scene: detour = flashback (an earlier time, a recalled scene), foresight (a future: a premonition, a "
    "prophecy, a plan played out) or vision (a dream, a fantasy, a hallucination); location = the reference of the "
    "place where it happens (from the references below; '' when none fits: a place with no reference is still a "
    "detour, never voiceover over a present face); setting = its world when it differs from "
    "the book's (era or year, place, technology, dress, rules of reality), else ''; transition_in \"new_location\"; "
    f"panel_count one of {', '.join(map(str, DETOUR_PANEL_COUNTS))}; everyone in their look of that time (a younger, "
    "older or other variation when one is listed). Detour scenes do not count toward the episode's scene limit. The "
    "present scene after a detour continues from the last present scene before it: its transition_in and entry_state "
    "follow that scene, not the detour. An event the source shows in images (people, a place, what happens there) is a "
    "detour even inside a character's thoughts, one detour per event, the thought's words as its voiceover; only an "
    "event named with no image stays in the present scene, as voiceover. Every other scene has detour \"none\"."
)

FIELD_LANGUAGE = (
    f"LANGUAGE: raw_narrative and rewritten_condensed_narrative keep the source language, spoken words are in "
    f"{TARGET_LANGUAGE}; every other field is in English. People are named by ref_name, places and positions by ref "
    "and anchor id exactly as listed ('station-zone', never 'station' or a translation); a speaker label too: "
    "'Evelin (female): …', never the name in the text's script."
)


# ---------------------------------------------------------------------------
# Duel mode instruction builder
# ---------------------------------------------------------------------------
def _build_duel_instruction(duel_cfg: dict, prompts: dict, episodes_count: int) -> str:
    """Build the __DUEL_INSTRUCTION__ block injected into screenplay_episodes prompt."""
    char_a = duel_cfg.get('character_a', 'Character A')
    char_b = duel_cfg.get('character_b', 'Character B')

    if episodes_count == 2:
        arc_map = (
            "### DUEL ARC — 2-EPISODE STRUCTURE\n\n"
            "```\n"
            "arc_open  (Ep1, P1–PN): cold_open[A+B] → first_demand[A] → first_counter[B] →\n"
            "                         escalation[A] → emotional_capture[B] → rising_action[A] →\n"
            "                         pivot → near_collapse[B] → arc_bridge[A+B]\n"
            "arc_close (Ep2, P1–PN): arc_pickup[A+B] → pressure_exchange[A] → decisive_blow[B] →\n"
            "                         impact[A] → pivot → twist → cost[A+B] →\n"
            "                         consequence[A+B] → cliffhanger[A+B: ambiguous]\n"
            "```\n"
        )
    elif episodes_count == 4:
        arc_map = (
            "### DUEL ARC — 4-EPISODE STRUCTURE\n\n"
            "```\n"
            "arc_open  (Ep1, P1–PN): cold_open[A+B] → first_demand[A] → first_counter[B] →\n"
            "                         escalation[A] → emotional_capture[B] → rising_action[A] →\n"
            "                         pivot → near_collapse[B] → arc_bridge[A+B]\n"
            "arc_mid   (Ep2, P1–PN): arc_pickup[A+B] → pressure_exchange → complication →\n"
            "                         rising_pressure[B] → pivot → new_weapon[A] →\n"
            "                         counter_offensive[B] → pre_collapse[A] → arc_bridge[A+B]\n"
            "arc_mid   (Ep3, P1–PN): arc_pickup[A+B] → deepening_complication → revelation[B] →\n"
            "                         escalating_cost[A] → pivot → point_of_no_return[A] →\n"
            "                         final_gambit[B] → convergence[A+B] → arc_bridge[A+B]\n"
            "arc_close (Ep4, P1–PN): arc_pickup[A+B] → collapse_point → reversal →\n"
            "                         aftermath → pivot → twist → cost[A+B] →\n"
            "                         consequence[A+B] → cliffhanger[A+B: ambiguous]\n"
            "```\n"
        )
    elif episodes_count == 5:
        arc_map = (
            "### DUEL ARC — 5-EPISODE STRUCTURE\n\n"
            "```\n"
            "arc_open  (Ep1, P1–PN): cold_open[A+B] → first_demand[A] → first_counter[B] →\n"
            "                         escalation[A] → emotional_capture[B] → rising_action[A] →\n"
            "                         pivot → near_collapse[B] → arc_bridge[A+B]\n"
            "arc_mid   (Ep2, P1–PN): arc_pickup[A+B] → pressure_exchange → complication →\n"
            "                         rising_pressure[B] → pivot → new_weapon[A] →\n"
            "                         counter_offensive[B] → pre_collapse[A] → arc_bridge[A+B]\n"
            "arc_mid   (Ep3, P1–PN): arc_pickup[A+B] → deepening_complication → revelation[B] →\n"
            "                         escalating_cost[A] → pivot → point_of_no_return[A] →\n"
            "                         final_gambit[B] → convergence[A+B] → arc_bridge[A+B]\n"
            "arc_mid   (Ep4, P1–PN): arc_pickup[A+B] → last_chance[A] → ultimatum[B] →\n"
            "                         desperation_move[A] → pivot → cost_revealed[A+B] →\n"
            "                         forced_choice[B] → threshold_crossed[A] → arc_bridge[A+B]\n"
            "arc_close (Ep5, P1–PN): arc_pickup[A+B] → collapse_point → reversal →\n"
            "                         aftermath → pivot → twist → cost[A+B] →\n"
            "                         consequence[A+B] → cliffhanger[A+B: ambiguous]\n"
            "```\n"
        )
    else:
        arc_map = (
            "### DUEL ARC — 3-EPISODE STRUCTURE\n\n"
            "```\n"
            "arc_open  (Ep1, P1–PN): cold_open[A+B] → first_demand[A] → first_counter[B] →\n"
            "                         escalation[A] → emotional_capture[B] → rising_action[A] →\n"
            "                         pivot → near_collapse[B] → arc_bridge[A+B]\n"
            "arc_mid   (Ep2, P1–PN): arc_pickup[A+B] → pressure_exchange → complication →\n"
            "                         rising_pressure[B] → pivot → new_weapon[A] →\n"
            "                         counter_offensive[B] → pre_collapse[A] → arc_bridge[A+B]\n"
            "arc_close (Ep3, P1–PN): arc_pickup[A+B] → collapse_point → reversal →\n"
            "                         aftermath → pivot → twist → cost[A+B] →\n"
            "                         consequence[A+B] → cliffhanger[A+B: ambiguous]\n"
            "```\n"
        )

    duel_block = (prompts.get('episode_type_duel', '')
                  .replace('__CHAR_A__', char_a)
                  .replace('__CHAR_B__', char_b))
    return f"## DUEL MODE — {char_a.upper()} vs {char_b.upper()}\n\n{arc_map}\n{duel_block}"


# ---------------------------------------------------------------------------
# Ref helpers (used by both screenplay and 4-pass scene generation)
# ---------------------------------------------------------------------------

def _get_location_anchors(character_info: dict) -> dict:
    """Extract anchor_points from all room/vehicle/outdoor refs that have them.

    Returns {ref_name: anchor_points_dict}. Prefers canonical views
    (View-From-Entrance, View-Primary, Exterior, Interior-From-Entrance) to avoid
    duplicate anchor sets; falls back to any typed ref with anchor_points.
    """
    canonical_suffixes = ('-View-From-Entrance', '-View-Primary', '-Exterior', '-Interior-From-Entrance')
    result: dict = {}
    fallback: dict = {}
    for name, info in (character_info or {}).items():
        if info.get('type') in ('Room', 'Vehicle', 'Outdoor') and info.get('anchor_points'):
            if any(name.endswith(s) for s in canonical_suffixes):
                result[name] = info['anchor_points']
            else:
                fallback[name] = info['anchor_points']
    return result or fallback


_LOCATION_TYPES = frozenset({'room', 'vehicle', 'outdoor', 'location'})
# Words too generic to tell one location ref from another.
_LOCATION_STOPWORDS = frozenset({'room', 'interior', 'exterior', 'the', 'and'})


def _scope_refs_to_scene(character_info: dict, scene_text: str) -> dict:
    """Drop location refs unrelated to this scene; characters and props pass through.

    Every scene used to receive the anchors and descriptions of every location in the
    project. A location ref is kept when every distinctive word of its name occurs in
    scene_text — all of them, because a partial match on a common word ("office") would
    scope the scene to the wrong room and hide the right one. scene_text must be the
    scene's location AND its instructions: a scene often cuts to a second location that
    only the instructions name (2 of 5 scenes in the CRAB test project).
    Returns character_info unchanged when nothing matches (non-Latin text, paraphrased
    names) — an unscoped prompt is costlier but never wrong.
    """
    words = set(re.findall(r'[a-z0-9]{3,}', (scene_text or '').lower()))

    def _matches(name: str) -> bool:
        tokens = set(re.findall(r'[a-z0-9]{3,}', ledger.area_of(name).lower()))
        tokens = (tokens - _LOCATION_STOPWORDS) or tokens
        return bool(tokens) and tokens <= words

    is_location = {
        name: (info.get('type') or '').lower() in _LOCATION_TYPES
        for name, info in (character_info or {}).items()
    }
    kept = {name for name, loc in is_location.items() if loc and _matches(name)}
    if not kept:
        return character_info
    dropped = sorted(name for name, loc in is_location.items() if loc and name not in kept)
    if dropped:
        logger.info(f"      🗺  Scene location refs: {sorted(kept)} ({len(dropped)} other location ref(s) left out)")
    return {name: info for name, info in character_info.items() if not is_location[name] or name in kept}


# ---------------------------------------------------------------------------
# Episode-level screenplay — verbatim from 01_cinematic_preroll.py:529-592
# ---------------------------------------------------------------------------
def canonical_people(screenplay: dict | None, refs: dict) -> dict | None:
    """The screenplay's characters, pov_character and scene contracts named by base ref, as the scene passes
    expect; extras keep their names."""
    if not screenplay:
        return screenplay
    def who(name: str) -> str:
        return cast.person(name, refs) or name

    screenplay['characters'] = list(dict.fromkeys(map(who, screenplay.get('characters') or [])))
    for ep in screenplay.get('episodes') or []:
        if ep.get('pov_character'):
            ep['pov_character'] = who(ep['pov_character'])
        for scene in ep.get('scenes') or []:
            for item in (scene.get('entry_state') or []) + (scene.get('exit_state') or []):
                item['character'] = who(item.get('character', ''))
    return screenplay


def episodes_brief(prompts: dict, config: dict, character_info: dict = None, scope: dict | None = None) -> tuple[str, dict]:
    """The episode breakdown's rules, setting, refs, episodics, bible detours and anchors, and its schema: the writer's
    and the editor's. scope: cast.story_scope."""
    setting_context = prompts.get('setting', '')
    transitions_cfg = config.get('transitions', {})
    transitions_enabled = transitions_cfg.get('enabled', True)
    gap_threshold = transitions_cfg.get('gap_threshold', '4h')
    transition_style = transitions_cfg.get('style', 'visual_rhyme')
    panel_count_options = config['format'].get('panel_count_options', PANEL_COUNT_OPTIONS)

    transitions_instruction = (
        f'7. TRANSITION EPISODES (episode_type: "transition"): When a significant time gap (>{gap_threshold}) exists between chapters, insert one Transition episode BEFORE the next episode. Transitions bridge the gap using {transition_style} technique — parallel environmental shots from each character\'s space during the time gap (e.g. both characters\' environments at dawn, rain on two different windows). Rules: no dialogue, no voiceover, no character close-ups, panel_type "narrative", panel durations 2–3s. pov_character: "". Transition episodes use 4–6 panels (brief atmospheric bridge).'
        if transitions_enabled else
        '7. Do not generate transition episodes.'
    )

    multi_pov_instruction = (
        '6. EPISODE STRUCTURE: Each narrative chapter produces one episode covering its full events in chronological order. '
        'Set episode_type: "standard" and pov_character: "" for all episodes.'
    )
    schema = copy.deepcopy(SCREENPLAY_SCHEMA)
    panel_count_field = schema['properties']['episodes']['items']['properties']['scenes']['items']['properties']['panel_count']
    panel_count_field['description'] = panel_count_field['description'].replace(
        ', '.join(map(str, PANEL_COUNT_OPTIONS)), ', '.join(map(str, panel_count_options)))
    ep_required = schema['properties']['episodes']['items']['required']
    for field in ('chapter_id', 'episode_type', 'pov_character'):
        if field in ep_required:
            ep_required.remove(field)

    episodes_rules = prompts.get('screenplay_episodes', '')
    episodes_rules = episodes_rules.replace('__MULTI_POV_INSTRUCTION__', multi_pov_instruction)
    episodes_rules = episodes_rules.replace('__TRANSITIONS_INSTRUCTION__', transitions_instruction)
    episodes_rules += f"\n\n{DETOUR_RULE}\n\n{FIELD_LANGUAGE}"
    episodes_count = config.get('episodes_count', 2)
    min_panels = episodes_count * min(panel_count_options)
    max_panels = episodes_count * max(panel_count_options)
    arc_duration = f'~{min_panels * 3}s–{max_panels * 3}s'
    duel_cfg = config.get('duel', {})
    duel_instruction = _build_duel_instruction(duel_cfg, prompts, episodes_count) if duel_cfg.get('enabled') else ''
    episodes_rules = (
        episodes_rules
        .replace('__EPISODES_COUNT__', str(episodes_count))
        .replace('__PANEL_COUNT_OPTIONS__', str(panel_count_options))
        .replace('__ARC_DURATION__', arc_duration)
        .replace('__DUEL_INSTRUCTION__', duel_instruction)
    )
    char_refs_block = ""
    anchors_block = ""
    if character_info:
        lines = []
        heads = {m[0] for m in cast.units(cast.visible(character_info)).values()}
        for name, info in cast.visible(character_info).items():
            if cast.kind(info) == 'place' and name not in heads:  # one description per place: its truth view
                continue

            desc = cast.baseline(info)
            lines.append(f"- {name}: {desc}" if desc else f"- {name}")
        char_refs_block = cast.block(character_info) + (
            "\n\nCHARACTER/LOCATION REFERENCES — for screenplay planning and visual_continuity_rules only "
            "(use exact descriptions to prevent hallucination). Panel visual_start/visual_end must describe "
            f"only scene-specific deviations, not repeat these baselines. {cast.EMPTY_PLATES}\n" + "\n".join(lines)
        )
        location_anchors = _get_location_anchors(cast.visible(character_info))
        if location_anchors:
            anchors_block = (
                "LOCATION ANCHOR POINTS — authoritative room geometry.\n"
                "Use ONLY these named landmarks when writing scene_instructions and initial_disposition.\n"
                "FORBIDDEN: compass directions not derived from these axes, invented doorway/wall names.\n"
                + json.dumps(location_anchors, ensure_ascii=False, indent=2)
            )

    story_block = cast.story_block(scope or {})
    return (f"{episodes_rules}\n\n{setting_context}\n\n"
            + (f"{char_refs_block}\n\n" if char_refs_block else "")
            + (f"{story_block}\n\n" if story_block else "")
            + (f"{anchors_block}\n\n" if anchors_block else "")), schema


def analyze_episodes_master(text: str, prompts: dict, config: dict, llm: BaseLLM, character_info: dict = None,
                            scope: dict | None = None) -> dict:
    logger.info("\n🎥 MASTER SCREENWRITER: Preparing screenplay...")
    panel_count_options = config['format'].get('panel_count_options', PANEL_COUNT_OPTIONS)
    brief, schema = episodes_brief(prompts, config, character_info, scope)
    detour_ids = detour_ids_of(scope)
    prompt = f"{brief}Respond in specified JSON format.\n\nTEXT TO ADAPT:\n<STORY>{text}</STORY>"
    screenplay = canonical_people(_clamp_panel_counts(llm.make_json(prompt, schema), panel_count_options),
                                  character_info or {})
    issues = ledger.screenplay_issues(screenplay or {}, character_info, detour_ids)
    if not issues:
        return screenplay
    for issue in issues:
        logger.warning(f"  ⚠️  Continuity: {issue}")
    retry = llm.make_json(f"{prompt}\n\n{ledger.issues_block(issues)}", schema)
    retry = retry and canonical_people(_clamp_panel_counts(retry, panel_count_options), character_info or {})
    left = ledger.screenplay_issues(retry or {}, character_info, detour_ids)
    if retry and len(left) < len(issues):
        logger.info(f"  🔁 Screenplay retry: {len(issues)} → {len(left)} continuity issue(s)")
        return retry
    return screenplay


def detour_ids_of(scope: dict | None) -> set[str] | None:
    """The bible detour ids a detour scene may name; None when the bible lists none (an older bible: no check)."""
    detours = (scope or {}).get('detours')
    return None if detours is None else {d['id'] for d in detours}


def _clamp_panel_counts(screenplay: dict, panel_count_options: list[int]) -> dict:
    """The grid renderer has layouts only for the style's panel counts; a detour is a short insert."""
    for episode in screenplay.get('episodes', []):
        for scene in episode.get('scenes', []):
            count = scene.get('panel_count')
            options = DETOUR_PANEL_COUNTS if detour(scene) else panel_count_options
            if count is not None and count not in options:
                scene['panel_count'] = min(options, key=lambda option: (abs(option - count), -option))
                logger.warning(f"  ⚠️  Episode {episode.get('episode_id')} scene {scene.get('scene_local_id')}: "
                               f"panel_count {count} not in {options} → {scene['panel_count']}")
    return screenplay


# ---------------------------------------------------------------------------
# Episode-type-specific prompt block
# ---------------------------------------------------------------------------
def _episode_type_block(episode_type: str, pov_character: str, prompts: dict, config: dict) -> str:
    """Return episode-type-specific cinematic constraints loaded from prompts."""
    if episode_type == 'pov':
        return prompts.get('episode_type_pov', '')
    if episode_type == 'transition':
        panel_duration = str(config['format'].get('panel_duration_s', 6))
        tmpl = prompts.get('episode_type_transition', '')
        return tmpl.replace('{{PANEL_DURATION}}', panel_duration)
    if episode_type in ('arc_open', 'arc_mid', 'arc_close'):
        block = prompts.get(f'episode_type_{episode_type}', '')
        duel_cfg = config.get('duel', {})
        if duel_cfg.get('enabled'):
            duel_block = (prompts.get('episode_type_duel', '')
                          .replace('__CHAR_A__', duel_cfg.get('character_a', 'Character A'))
                          .replace('__CHAR_B__', duel_cfg.get('character_b', 'Character B')))
            block = f'{block}\n\n{duel_block}'
        return block
    block = prompts.get(f'episode_type_{episode_type}', '')
    if not block and episode_type not in ('', 'standard'):
        logger.warning(f"  ⚠️  No episode_type_{episode_type}.md in the active style — episode gets no type-specific rules")
    return block


# ---------------------------------------------------------------------------
# 4-Pass scene generation
# ---------------------------------------------------------------------------

def _episode_narrative_block(episode_context: dict | None) -> str:
    """Build a concise narrative context block from episode_context for injection into passes 1A–3."""
    if not episode_context:
        return ""
    parts = []
    cn = episode_context.get('rewritten_condensed_narrative', '')
    if cn:
        parts.append(f"CONDENSED NARRATIVE (dialogue + action coverage contract):\n{cn}")
    meta = []
    pov = episode_context.get('pov_character', '')
    daytime = episode_context.get('daytime', '')
    if pov:
        meta.append(f"POV_CHARACTER: {pov}")
    if daytime:
        meta.append(f"DAYTIME: {daytime}")
    if meta:
        parts.insert(0, " | ".join(meta))
    rules = episode_context.get('visual_continuity_rules', '')
    if light := active_lighting(rules):
        # Pass 2 writes lighting_master and every visual: without this line it relit the blacked-out village with
        # sodium streetlights (CRAB S3), since only Pass 1 had the continuity rules
        changes = state_changes(rules)
        parts.append(f"ACTIVE LIGHTING (the light state this episode ends in — lighting_master, lights_and_camera and "
                     f"every visual keep to it; a light source it calls dark, off or absent stays dark"
                     f"{', except before a change listed below happens on screen' if changes else ''}): {light}"
                     + (f"\nSTATE CHANGES THIS EPISODE:\n{changes}" if changes else ''))
    return "\n\n".join(parts)


def active_lighting(rules: str) -> str:
    """The ACTIVE LIGHTING line of visual_continuity_rules, '' when it has none."""
    m = re.search(r'ACTIVE LIGHTING:\s*([^\n]+)', rules or '')
    return m[1].strip() if m else ''


def state_changes(rules: str) -> str:
    """The STATE CHANGES THIS EPISODE section of visual_continuity_rules (its bullets up to the next heading)."""
    m = re.search(r'STATE CHANGES THIS EPISODE:\s*(.*?)(?=\n[A-Z][A-Z /]{3,}:|\Z)', rules or '', re.S)
    return m[1].strip() if m else ''


def _extract_episode_exit(scenes_data: dict) -> dict | None:
    """
    Extract exit context from the last panel of the last scene of an episode data dict.
    Returns {'visual_end': str, 'state': dict | None} or None if no panels found.
    visual_end → injected into Pass 1 (visual continuity anchor).
    state      → injected into Pass 1A (structural state bootstrap: actor positions, poses, props).
    """
    scenes = [s for s in scenes_data.get('scenes', []) if not detour(s)]  # the present resumes after a detour
    if not scenes:
        return None
    last_panel = max(
        scenes[-1].get('panels', []),
        key=lambda p: p.get('panel_index', 0),
        default=None,
    )
    if not last_panel:
        return None
    return {
        'visual_end': last_panel.get('visual_end', ''),
        'state': last_panel.get('state') or None,
        'panel': last_panel,
        'scene': scenes[-1],
    }
