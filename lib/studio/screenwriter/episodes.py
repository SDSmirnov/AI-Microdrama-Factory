"""Episode breakdown and per-episode prompt blocks; scopes refs to a scene's location."""
import copy
import json
import logging
import math
import re

from lib.core.prompts import FULL_TEXT, PANEL_IS_SHOT, SCENE_GROWS, TARGET_LANGUAGE, keep_beats
from lib.core.schemas import (
    SCREENPLAY_SCHEMA,
)
from lib.animation.voices import ref_look
from lib.core.utils import DETOUR_PANEL_COUNTS, detour, panel_counts, panel_counts_text, timeline
from lib.llm.base import BaseLLM
from lib.studio.continuity import ledger
from lib.studio.geometry.vehicles import car_drivers
from lib.studio.bible.ref_names import ref_name
from lib.studio.continuity.ledger import area_of, street_turns
from lib.studio.screenwriter import cast
from lib.studio.screenwriter.fast_play import fast_play
from lib.studio.qa import plan_lint

logger = logging.getLogger(__name__)


_ARC_TYPES = {'arc_open', 'arc_mid', 'arc_close'}

DETOUR_RULE = (
    "SETTING AND DETOURS: a scene is one setting — one environment, one time, one reality. Any change of time or "
    "reality, and any place outside its environment, starts a new scene. Its environment (kind and places, location "
    "first) is one of: single — one place; complex — rooms of one building or vessel that people walk through (a "
    "party hall, the corridor, the bathroom door: the walk is the scene); area — open places in sight of each other "
    "plus at most one interior people watch from or ride in, nobody changing place (an observation post and the beach "
    "it watches; a bathyscaphe's cockpit, the vent field outside and its Exterior); crosscut — two or more places at "
    "the same time, each with people of its own, nobody in two (the two ends of one phone call; a race to stop an "
    "execution: the car, the death chamber, the governor's house; riflemen on a ledge and the man they shoot at): action "
    "that keeps cutting back and forth between the same places is one crosscut scene, though the source gives each cut "
    "a scene heading; route — streets that people walk, run "
    "or drive along one after another, with the rooms they leave or enter and the vehicle they drive (Jack leaves the "
    "drugstore, goes along the street, turns right and sits down at a sidewalk cafe; a robber runs round the corner, "
    "the car after him): each street is its own Outdoor place, one with no reference is a cast_request, and "
    "environment.turns names the corner between each two. An environment scene is one scene "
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
    f"panel_count as its beats need: {', '.join(map(str, DETOUR_PANEL_COUNTS))} for a glimpse, a remembered scene as "
    "many as any scene; consecutive scenes of one detour continue each other like present scenes; everyone in their "
    "look of that time (a younger, "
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


def plan_anchors(anchors: dict) -> dict:
    """A place's anchors as the episode plan names them: size, objects with what they are, zones. Coordinates, axes
    and view projections are for the scene passes and code (8k a place, a quarter of the plan prompt)."""
    return {place: {'size_m': a.get('room_m'),
                    'objects': [{k: o[k] for k in ('id', 'label', 'notes') if o.get(k)} for o in a.get('objects') or []],
                    'zones': [{k: z[k] for k in ('id', 'label') if z.get(k)} for z in a.get('zones') or []]}
            for place, a in anchors.items()}


def scene_anchors(anchors: dict) -> dict:
    """A place's anchors as the scene passes read them: a custom shape is its one-line `shape`; its mesh operations
    and `shape_key` are the sketch's (half an outdoor place's anchors)."""
    def text(entry: dict) -> dict:
        shape = (entry.get('custom_shape') or {}).get('shape')
        return {k: v for k, v in entry.items() if k not in ('custom_shape', 'shape_key')} | ({'shape': shape} if shape else {})
    return {place: a | {k: [text(e) for e in a[k]] for k in ('objects', 'zones') if a.get(k)}
            for place, a in anchors.items()}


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
_BACK = {'left': 'right', 'right': 'left'}  # a turn walked back


def canonical_places(screenplay: dict | None, refs: dict) -> dict | None:
    """Each place the plan names, by its ref's unit ('Box Canyon' → 'Box-Canyon', as its panels and anchors say), or
    with no ref in a ref's Title-Kebab form (ref_names.ref_name), in the scenes' locations, environments and
    cast_requests alike: its card, file and views are named from it. A ref's own name stays; a location that only names the environment ('Canyon-Boulders-Crosscut') is its first
    place. A route's corner walked back is written the way its first scene walks it."""
    corners = set()

    def known(name: str) -> str | None:
        return cast.resolve(name, refs) or cast.resolve(area_of(name), refs)

    def kebab(name: str) -> str:
        if not name or name in refs:
            return name
        return cast.unit(hit, refs[hit]) if (hit := known(name)) else ref_name(name)

    for ep in (screenplay or {}).get('episodes') or []:
        for scene in ep.get('scenes') or []:
            listed = (scene.get('environment') or {}).get('places') or []
            where = scene.get('location')
            if (where and ledger.environment_kind(scene) != 'single' and where not in listed and not known(where)
                    and listed and all(map(known, listed))):
                logger.warning(f"  ⚠️  Episode {ep.get('episode_id')} scene {scene.get('scene_local_id')}: location {where} "
                               f"is none of its places → {listed[0]}")
                scene['location'] = listed[0]
            if scene.get('location'):
                scene['location'] = kebab(scene['location'])
            if env := scene.get('environment'):
                env['places'] = [kebab(p) for p in env.get('places') or []]
                for turn in env.get('turns') or []:
                    turn |= {end: kebab(turn.get(end) or '') for end in ('from', 'to')}
                    if (turn['to'], turn['from']) in corners:  # walked back: one corner, not a second one
                        turn |= {'from': turn['to'], 'to': turn['from'], 'turn': _BACK.get(turn.get('turn'), 'ahead')}
                    corners.add((turn['from'], turn['to']))
            for req in scene.get('cast_requests') or []:
                if req.get('type') not in ('Character', 'Object'):
                    req['name'] = kebab(req.get('name') or '')
    return screenplay


def canonical_people(screenplay: dict | None, refs: dict) -> dict | None:
    """The screenplay's characters, pov_character and scene contracts named by base ref, as the scene passes
    expect; extras keep their names. A contract visual_ref that is another person's look becomes the character's
    base ref. Its places too (canonical_places)."""
    if not canonical_places(screenplay, refs):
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
                look = cast.person(item.get('visual_ref') or '', refs)
                if look and item['character'] in refs and look != item['character']:  # never another person's look
                    logger.warning(f"  ⚠️  Episode {ep.get('episode_id')} scene {scene.get('scene_local_id')}: "
                                   f"{item['character']} wore {item['visual_ref']} → {item['character']}")
                    item['visual_ref'] = item['character']
            text = ' '.join(scene.get(k) or '' for k in ('initial_disposition', 'scene_instructions'))
            for key in ('entry_state', 'exit_state'):
                where = scene.get('location') or ''
                if seated := car_drivers.seated_riders(scene.get(key) or [], refs, text, where) \
                        + car_drivers.kerb_riders(scene.get(key) or [], refs, text, where):
                    logger.info(f"  🚗 Episode {ep.get('episode_id')} scene {scene.get('scene_local_id')} {key}: "
                                f"{', '.join(seated)} reseated as the text says")
                if moved := car_drivers.at_the_wheel(scene.get(key) or [], refs, text):
                    logger.info(f"  🚗 Episode {ep.get('episode_id')} scene {scene.get('scene_local_id')} {key}: "
                                f"{', '.join(moved)} at the wheel")
    return screenplay


def episodes_brief(prompts: dict, config: dict, character_info: dict = None, scope: dict | None = None) -> tuple[str, dict]:
    """The episode breakdown's rules, setting, refs, episodics, bible detours and anchors, and its schema: the writer's
    and the editor's. scope: cast.story_scope."""
    setting_context = prompts.get('setting', '')
    transitions_cfg = config.get('transitions', {})
    transitions_enabled = transitions_cfg.get('enabled', True)
    gap_threshold = transitions_cfg.get('gap_threshold', '4h')
    transition_style = transitions_cfg.get('style', 'visual_rhyme')
    panel_count_options = panel_counts(config)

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
    panel_count_field['description'] = (
        f"Number of panels for this scene: {panel_counts_text(config)}: its panels, never padded. {PANEL_IS_SHOT} "
        f"{SCENE_GROWS} "
        f"A detour scene: {', '.join(map(str, DETOUR_PANEL_COUNTS))} for a glimpse, else as any scene.")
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
        .replace('__PANEL_COUNT_OPTIONS__', panel_counts_text(config))
        .replace('__ARC_DURATION__', arc_duration)
        .replace('__DUEL_INSTRUCTION__', duel_instruction)
    )
    char_refs_block = ""
    anchors_block = ""
    if character_info:
        char_refs_block = cast.block(character_info)  # each ref with its look: the cards' image prompts stay out
        location_anchors = _get_location_anchors(cast.visible(character_info))
        if location_anchors:
            anchors_block = (
                "LOCATION ANCHOR POINTS — each place's named landmarks and zones; code places people and cameras on them.\n"
                "Use ONLY these named landmarks when writing scene_instructions and initial_disposition.\n"
                "FORBIDDEN: compass directions, invented doorway/wall names.\n"
                + json.dumps(plan_anchors(location_anchors), ensure_ascii=False, indent=1)
            )

    story_block = cast.story_block(scope or {})
    return (f"{episodes_rules}\n\n{setting_context}\n\n"
            + (f"{char_refs_block}\n\n" if char_refs_block else "")
            + (f"{story_block}\n\n" if story_block else "")
            + (f"{anchors_block}\n\n" if anchors_block else "")), schema


CONTINUATIONS = 4  # asks for the rest of a text whose plan stopped short
CONTINUE = ("CONTINUATION: the episodes written so far adapt the text up to «{last}». Adapt ONLY the rest of the text "
            "below, to its end, numbering its episodes from episode_id {first}. Its first scene continues from where "
            "the last episode ended:\n{exit}\nKeep the title, logline and character names.")


def analyze_episodes_master(text: str, prompts: dict, config: dict, llm: BaseLLM, character_info: dict = None,
                            scope: dict | None = None) -> dict:
    """The episode plan, retried once on its continuity and script errors (never in `fast_play`); a plan that stops before the end of the
    text (`plan_lint.uncovered`) is asked for the rest, up to CONTINUATIONS times, and the episodes appended."""
    logger.info("\n🎥 MASTER SCREENWRITER: Preparing screenplay...")
    panel_count_options = panel_counts(config)
    brief, schema = episodes_brief(prompts, config, character_info, scope)
    detour_ids = detour_ids_of(scope)
    episodes_count, keep = config.get('episodes_count'), keep_beats(config)

    def sex_of(name: str) -> str:  # a speaker's sex from their ref's look, for plan_lint.attribution_issues
        return ref_look((character_info or {}).get(name) or {})[0]

    def plan(story: str, note: str = '') -> dict | None:
        prompt = (f"{brief}{note}Respond in specified JSON format.\n\nTEXT TO ADAPT:\n<STORY>{story}</STORY>\n\n"
                  + FULL_TEXT.format(last=plan_lint.last_line(story)))
        screenplay = canonical_people(fit_scenes(llm.make_json(prompt, schema), panel_count_options),
                                      character_info or {})
        issues = ledger.screenplay_issues(screenplay or {}, character_info, detour_ids)
        script = plan_lint.plan_issues(screenplay, story, episodes_count, keep, sex_of)
        if not issues and not script:
            return screenplay
        for issue in issues:
            logger.warning(f"  ⚠️  Continuity: {issue}")
        for issue in script:
            logger.warning(f"  ⚠️  Script: {issue}")
        if fast_play():
            return screenplay
        blocks = '\n\n'.join(filter(None, (issues and ledger.issues_block(issues), plan_lint.block(script))))
        retry = llm.make_json(f"{prompt}\n\n{blocks}", schema)
        retry = retry and canonical_people(fit_scenes(retry, panel_count_options), character_info or {})

        def other(sp: dict | None) -> int:
            return len(ledger.screenplay_issues(sp or {}, character_info, detour_ids)) + len(plan_lint.form_issues(sp, story, sex_of))

        if plan_lint.better(retry, screenplay, story, other(retry), other(screenplay)):
            logger.info(f"  🔁 Screenplay retry: {len(issues) + len(script)} → "
                        f"{other(retry) + len(plan_lint.beat_issues(retry, story, episodes_count, keep))} issue(s)")
            return retry
        return screenplay

    screenplay = plan(text)
    for _ in range(CONTINUATIONS):
        if not (screenplay or {}).get('episodes') or not (rest := plan_lint.uncovered(screenplay, text)):
            break
        last, n = screenplay['episodes'][-1], len(screenplay['episodes'])
        logger.warning(f"  ⚠️  The plan stops at episode {last.get('episode_id')} with {len(rest)} characters of the "
                       "text left: asking for the rest")
        more = plan(rest, CONTINUE.format(last=plan_lint.last_told(screenplay, text), first=n + 1,
                                          exit=last.get('visual_continuity_rules') or last.get('rewritten_condensed_narrative', ''))
                    + '\n\n') or {}
        grown = {**screenplay, 'episodes': [*screenplay['episodes'],
                                            *({**e, 'episode_id': i} for i, e in enumerate(more.get('episodes') or [], n + 1))],
                 'characters': list(dict.fromkeys([*(screenplay.get('characters') or []), *(more.get('characters') or [])]))}
        if plan_lint.uncovered(grown, text) == rest:  # it got no further
            break
        screenplay = grown
    if screenplay and (left := plan_lint.uncovered(screenplay, text)):
        logger.error(f"  ❌ The plan leaves {len(left)} characters of the text unadapted, from «{left[:80]}…»")
    if screenplay and (lost := plan_lint.beat_issues(screenplay, text, episodes_count, keep)):
        logger.error(f"  ❌ The plan's panels voice {plan_lint.voiced(screenplay, text)} of the text's "
                     f"{len(plan_lint.beats(text))} spoken and thought paragraphs: {len(lost)} issue(s) left")
    if screenplay and episodes_count and len(screenplay.get('episodes') or []) < episodes_count:
        logger.warning(f"  ⚠️  The plan has {len(screenplay['episodes'])} episode(s), {episodes_count} configured")
    return screenplay


def detour_ids_of(scope: dict | None) -> set[str] | None:
    """The bible detour ids a detour scene may name; None when the bible lists none (an older bible: no check)."""
    detours = (scope or {}).get('detours')
    return None if detours is None else {d['id'] for d in detours}


def _room_for(n: int, counts: list[int]) -> int:
    """The smallest allowed count that holds n panels, else the largest: a plan's panel is never cut to fit."""
    return min((c for c in counts if c >= n), default=max(counts))


def _clamp(scene: dict, counts: list[int], where: str) -> None:
    """panel_count: its P-blocks' count when allowed (an editor that adds a panel block forgets the count), else the
    nearest allowed count that holds them all (a grid style has layouts only for its own). A detour may also be a
    short insert; a long one (Learning: most of the chapter a flashback) is a scene like any other, never cut to an
    insert's count."""
    options = sorted({*DETOUR_PANEL_COUNTS, *counts}) if detour(scene) else counts
    blocks = len(plan_lint.P_BLOCK.findall(scene.get('scene_instructions') or ''))
    count = blocks if blocks in options else scene.get('panel_count')
    if count is not None and count not in options:
        count = min(options, key=lambda option: (abs(option - count), -option))
    if count is not None and count < blocks:
        count = _room_for(blocks, options)
    if count != scene.get('panel_count') and blocks not in options:
        logger.warning(f"  ⚠️  {where}: panel_count {scene.get('panel_count')} not in {options} → {count}")
    if count is not None:
        scene['panel_count'] = count


def _setting(scene: dict) -> tuple:
    """What makes two scenes one: place, places, corners, world and time (the present, or one detour)."""
    return (scene.get('location'), tuple(ledger.scene_places(scene)), tuple(street_turns(scene)),
            scene.get('setting') or '', timeline(scene))


_P_REF = re.compile(r'\bP(\d+)\b')


def _joined(a: dict, b: dict, counts: list[int]) -> dict | None:
    """b continues a — same setting, no time cut — as one scene of their panels together, when that count is allowed:
    b's P-blocks renumbered after a's, its header (opening disposition, sonic arc of its own panels) dropped."""
    n, m = a.get('panel_count') or 0, b.get('panel_count') or 0
    text = b.get('scene_instructions') or ''
    first = plan_lint.P_BLOCK.search(text)
    if (b.get('transition_in') == 'time_skip' or _setting(a) != _setting(b) or n + m not in counts
            or not first or len(plan_lint.P_BLOCK.findall(a.get('scene_instructions') or '')) != n):
        return None
    tail = _P_REF.sub(lambda r: f"P{int(r[1]) + n}", text[first.start():])
    requests = {json.dumps(r, sort_keys=True): r for r in [*(a.get('cast_requests') or []),
                                                           *(b.get('cast_requests') or [])]}
    return {**a, 'panel_count': n + m, 'scene_instructions': f"{(a.get('scene_instructions') or '').rstrip()}\n{tail}",
            'exit_state': b.get('exit_state', a.get('exit_state')), 'cast_requests': list(requests.values())}


def _split(scene: dict, counts: list[int]) -> list[dict]:
    """A scene of more P-blocks than any allowed count, as the fewest scenes going on from one another, cut at a
    change of place when one fits, else evenly. Clamped, it would lose its end."""
    text = scene.get('scene_instructions') or ''
    blocks, most = list(plan_lint.P_BLOCK.finditer(text)), max(counts)
    n = len(blocks)
    if n <= most:
        return [scene]

    def place(i: int) -> str:
        return text[blocks[i].start():].partition(']')[0].rpartition('|')[2].strip()

    parts = math.ceil(n / most)
    k = min(counts, key=lambda k: (n - k > (parts - 1) * most, max(0, _room_for(n - k, counts) - (n - k)),
                                   place(k - 1) == place(k), abs(k - n / parts)))
    cut = blocks[k].start()
    first = {key: v for key, v in scene.items() if key != 'exit_state'}  # who is where at the cut is not declared
    rest = {key: v for key, v in scene.items() if key not in ('entry_state', 'cast_requests')}
    return [first | {'panel_count': k, 'scene_instructions': text[:cut].rstrip()},
            *_split(rest | {'panel_count': n - k, 'scene_instructions': text[cut:], 'transition_in': 'continuous'}, counts)]


def fit_scenes(screenplay: dict | None, counts: list[int]) -> dict | None:
    """Each scene's panel_count fitted (`_clamp`), one over the largest split (`_split`); a scene that continues
    the one before it in the same setting joined to it (`_joined`); a new_location that stays where it was is continuous (else the ledger skips the cut).
    A scene is a unit of place and time, not of length (`prompts.SCENE_GROWS`)."""
    for episode in (screenplay or {}).get('episodes') or []:
        where = f"Episode {episode.get('episode_id')}"
        scenes: list[dict] = []
        for scene in [part for s in episode.get('scenes') or [] for part in _split(s, counts)]:
            if scene.get('environment') and ledger.environment_kind(scene) == 'single':
                scene['environment']['places'] = ledger.scene_places(scene)  # not its corners: each would be cast
            _clamp(scene, counts, f"{where} scene {scene.get('scene_local_id')}")
            prev = scenes[-1] if scenes else None
            if prev and (joined := _joined(prev, scene, counts)):
                logger.info(f"  🔗 {where}: scene {scene.get('scene_local_id')} continues scene "
                            f"{prev.get('scene_local_id')} at {prev.get('location')}: one scene of "
                            f"{joined['panel_count']} panels")
                scenes[-1] = joined
                continue
            if prev and scene.get('transition_in') == 'new_location' and _setting(prev) == _setting(scene):
                logger.warning(f"  ⚠️  {where} scene {scene.get('scene_local_id')}: new_location at the same "
                               f"{scene.get('location')} → continuous")
                scene['transition_in'] = 'continuous'
            scenes.append(scene)
        if 'scenes' in episode:
            episode['scenes'] = [{**s, 'scene_local_id': i} for i, s in enumerate(scenes, 1)]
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


def _extract_episode_exit(scenes_data: dict, line: str = '') -> dict | None:
    """
    Extract exit context from the last panel of the last scene of an episode data dict.
    Returns {'visual_end': str, 'state': dict | None} or None if no panels found.
    visual_end → injected into Pass 1 (visual continuity anchor).
    state      → injected into Pass 1A (structural state bootstrap: actor positions, poses, props).
    """
    scenes = [s for s in scenes_data.get('scenes', []) if timeline(s) == line]  # the present resumes after a detour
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
