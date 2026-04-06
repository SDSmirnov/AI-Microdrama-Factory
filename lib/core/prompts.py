"""
Prompt loading utilities — single definition used across all pipeline stages.
"""
import json
import logging
import os
import re
from pathlib import Path

from lib.animation.capabilities import caps_for, default_video_model
from lib.core.utils import detour

logger = logging.getLogger(__name__)

TARGET_LANGUAGE = os.getenv("TARGET_LANGUAGE", "English")

DOOR_HANDEDNESS = (
    "Every door, hatch, gate and vehicle door has a fixed mechanism, handedness and state. "
    "Mechanism: hinged single or double leaf opening inward or outward, bi-fold, sliding along the wall, "
    "sliding into a wall pocket (lift doors), roll-up or up-and-over (garage), revolving, or no leaf at all "
    "(open doorway, arch, curtain); vehicle doors are front-hinged, rear-hinged, sliding or lift-up. "
    "Handedness: the hinge edge and handle side, or the side a sliding leaf moves to. "
    "State: closed, ajar, open, or folded back flat against the wall. "
    "State all three wherever a door is described, in room-relative terms (left-wall side, "
    "right-wall side, entrance side, far side) or vehicle terms (front/rear edge, driver side). "
    "Keep them identical in every view: a mirrored view swaps image sides, never the physical hinge."
)

# Who acts: the bible typed CRAB's combat robots Object, so Pass 1A listed the crabs crawling ashore as props and their
# panels had nobody to block, sketch or aim at (S01E01 S3P2-P9). The bible's types, Pass 1A's actors and panel_lint's
# agent_prop_issues all read this.
AGENTS = (
    "WHO ACTS: a person, an animal, a creature, or a robot or machine that moves by its own will or program (a combat "
    "robot, a drone, a guard dog) is a Character, and in a panel an actor in state.actors with a position and a "
    "motion_action. A thing that is handled, carried, driven or used, or only falls, rolls or drifts, is an Object, "
    "and in a panel a prop. A machine people ride or drive is a Vehicle. What someone wears (clothing, armour, a mask, "
    "a jacket with a hidden holster) is part of the wearer's look, never an Object: each state of it the story shows "
    "(buttoned, deployed, torn, bloodied) is a look of the wearer. A place's furniture and fixtures (a couch, a coffee "
    "table, a door) are part of the place, never Objects."
)

# A ridden animal and its rider: the rider was placed beside the horse, on foot (`positions._mount`).
MOUNTED = (
    "MOUNTED: an animal someone rides is an actor of its own, and its rider's position is 'in the saddle of <Animal>' "
    "(astride it), pose seated, until a motion_action dismounts them. The two are in one spot and face one way: the "
    "animal's gaze_target is where it heads and its motion_action carries the move ('walks on toward [ridge-zone]'), "
    "the rider's says what the body does with it. "
    "Mounting and dismounting are motions of their own; who leads an animal walks beside its head."
)

GRAVITIES = ('normal', 'weightless', 'high-g')
GRAVITY = (
    "GRAVITY: `state.gravity` is what the people of this panel feel: normal; weightless (orbit, a "
    "parabolic flight, a spacecraft coasting): nothing stands, sits by its weight or drops: they float, hold on, push off "
    "or are strapped in, and an unfastened prop drifts; high-g (a launch, a re-entry, a hard pull-out, a "
    "centrifuge): pressed into the seat, limbs heavy, every move an effort. It changes only where the story changes "
    "it (engine cut-off, re-entry), the same for everyone aboard. A dive, a swim or a skydive is normal: its "
    "place says it.")

# The panel judge failed a hand of three fingers as anatomy; a render gave a one-armed man his arm back.
BODY_AS_CARD = (
    "BODY AS THE CARD: a limb, finger, eye or tooth a character's reference says is missing, an artificial one, a scar "
    "or a brand is shown so, on the stated side, in every frame that shows that part of the body; never made whole.")

# Posture words in blocking blocks are base classes; render (via the legend) and the panel QA judge both read this.
POSTURE_CLASSES = (
    "A blocking posture (standing, seated, kneeling, crouching, crawling, lying) is a base class, not the action: a person "
    "running, lunging, in a fighting stance, airborne or falling is listed and sketched as standing. Keep their place "
    "and facing from the blocking and draw the action from the description, off the ground when it says so; that "
    "action is not a wrong posture."
)

# Seated in a vehicle: Pass 1A, 2 and 3 all wrote Ruslan 'torso turned toward backseat, right elbow hooked on
# seatback', and every render, filmed from the mirror, turned his seat round to fit the twist (Billionaire-fresh S1P4,
# S1P8, S2P3). The car blocking turns a head at most car_people.HEAD_TURN_MAX_DEG; panel_lint holds the text to it.
# Learning S7: 'Dad sits beside Martin, hand on his shoulder' — which side, which hand, which shoulder? Code places
# the side (`positions`), the blocking block states it (`people_lines.side_line`), lint checks the hands
# (`seating.hand_issues`).
RAKE_RISE_M = 0.5  # one row of a raked lecture theatre over the one in front
THEATRE_RISE_M, CINEMA_RISE_M = 0.35, 0.2  # a theatre's and a cinema's rows, gentler for the sightline to a stage or screen
RAKE_HEADROOM_M = 3.0  # ceiling over a raked hall's top row
ROW_RISE_MAX_M = 0.7  # the steepest stand's row (stand_issues._steep_rows)
RAKED_SEATING = (f"RAKED SEATING: seats in rows that rise (a lecture theatre, an auditorium, a cinema, a stand) step "
                 f"up away from what they face, about {RAKE_RISE_M:g} m a row in a lecture theatre ({THEATRE_RISE_M:g} m in a "
                 f"theatre, {CINEMA_RISE_M:g} m in a cinema), aisles stepped with them. The entrance is usually at the top, "
                 f"onto a landing behind the last row, looking down over the rows to the stage or board. The ceiling "
                 f"stands about {RAKE_HEADROOM_M:g} m over the top row: a twelve-row lecture theatre is 8–10 m high, "
                 f"never a 3–4 m room. The room is long enough for them: about 0.85 m a row, 1 m of "
                 f"landing behind the last, the stage and the floor before it (twelve rows before an 8 m stage: "
                 f"22 m). Stands all around an arena, circus ring, pit or pitch are one seating block "
                 f"over the whole floor they and the arena take, with tiers and tier_rise_m, facing_degrees_y -1 "
                 f"(they face inward), inner_x and inner_y the arena floor's share of the block, ring_shape oval when "
                 f"round, aisles_deg the gangways' directions; never a platform under the arena. No row rises more "
                 f"than {ROW_RISE_MAX_M:g} m. Nothing else stands in the rows: a booth, mast, floodlight or flagpole "
                 f"stands in front of the first row, in a gap between blocks or behind the top row. A show floor (an "
                 f"arena, a ring, a stage) has its performers' marks as zones: its centre, a mark toward each side's "
                 f"stands and the performers' gate; an act overhead (a high wire, a trapeze) names its height and the "
                 f"towers at its ends.")
def article(noun: str) -> str:
    return 'an' if noun[:1].lower() in 'aeiou' else 'a'


# Shekley's Kino: a cinema planned 10 x 7 m under a 3.6 m ceiling, a screening room. Casting, the vocabulary, its
# critique and PLAN_RULES read HALL_SCALE; scale_issues checks the room against the same table.
HALL_SCALES = (  # (kind, its words, least ceiling height m, least floor m²); the first match wins
    ('lecture theatre', r'lecture|operating', 0, 0),  # sized by its rows (RAKED_SEATING)
    ('cinema', r'cinema|movie', 5, 150),
    ('theatre', r'theat(?:re|er)|opera house|concert hall', 8, 300),
    ('cathedral', r'cathedral|basilica', 15, 600),
    ('church', r'church', 7, 120),
    ('arena', r'arena|stadium|circus|ice rink|velodrome', 12, 1500),
    ('sports hall', r'sports hall|gymnasium|indoor (?:pool|court)', 7, 400),
    ('shopping mall', r'shopping (?:mall|cent(?:re|er))|mall', 10, 600),
    ('station hall', r'concourse|airport terminal|station hall|waiting hall', 10, 600),
    ('hangar', r'hangar', 12, 1500),
    ('factory hall', r'factory floor|assembly hall', 6, 300),
    ('warehouse', r'warehouse', 5, 0),  # a storeroom may be small, never low
    ('ballroom', r'ballroom|banquet hall', 5, 150),
)
HALL_SCALE = ("HALL SCALE: a hall is the size of a real one of its kind, never a room-sized set: "
              + '; '.join(f"{article(kind)} {kind} at least {h:g} m high" + (f" over {area:g} m²" if area else '')
                          for kind, _, h, area in HALL_SCALES if h)
              + ". A gallery, balcony or upper storey seen from its floor is part of its tall walls; walked on, it is "
                "a place of its own.")
# A descent from the roof to the basement: the stairwell is one storey drawn once (vehicle_templates stairwell), so
# the storey is the panel's state.storey; Pass 1A reads STOREYS, the blocking states it, the ledger holds its changes.
STOREYS = ("STOREYS: a stairwell is one storey of its building, drawn once; every storey looks the same. Each panel "
           "there gives state.storey, the floor whose landing is at the foot of the flights it shows, as the story "
           "counts floors (the fifth floor 5, the ground floor 1, a basement 0 or below). Going down from the fifth "
           "floor's landing, the upper flight, the half landing and the lower flight are storey 4, and so is the "
           "landing they end on. A change of storey is a walk down or up the flights in motion_action. Elsewhere "
           "state.storey is null.")
NEAR_SIDE = ("SIDE BY SIDE: someone beside another person states the side, as that person's own left or right "
             "('on Martin's left'). The near arm, hand and shoulder are the ones toward the other: an arm around the "
             "other's back or shoulders is the near arm, and the other's near shoulder is on that side; a far hand "
             "reaches across the chest only when the text says so.")

BELTED_SEATS = frozenset({'driver', 'front-passenger'})  # CAR_SEATED's square body; a rear seat is freer
CAR_SEATED = (
    "SEATED IN A VEHICLE: the driver and the front passenger, belted, keep hips, torso and shoulders square in a "
    "seat that faces the hood, so their chest faces the windshield. To look at someone beside or behind, only the "
    "head turns over the shoulder, about 100° at most, and the eyes do the rest. Never a torso or body turned, "
    "rotated or twisted toward the rear, never an arm draped or hooked over a seatback or headrest, never sitting "
    "sideways or turned round in the seat. Hands rest on the lap, an armrest, the console, a door handle or the "
    "wheel. A rear passenger may lean forward between the front seats, turn hips and torso toward a window or the "
    "person beside, rest an arm along the seatback or lean out of an open window; the seat itself never turns."
)

# Blocking-sketch legend shared by room and car blocking: the mannequin's face and hair cap are direction
# markers (render3d.shapes._head_template), never a look to copy.
MANNEQUIN_LEGEND = (
    "It carries NO materials, colours, clothing, hairstyles or faces: each coloured mannequin becomes the character "
    "named for its colour. The mannequin's eyes, nose and mouth only show where the head faces and looks; its dark "
    "cap only marks the back of the head. Face, hair, body and clothing come from the character reference. "
    "Mannequins fix disposition only: where each person is, the posture (standing, seated, kneeling, crouching, crawling, "
    "lying), which way body and head face. Their arms and legs are a neutral default pose, not the action: gestures, "
    "hand positions, running, jumping, falling and subtle pose details come from the panel description, and a "
    "difference from the mannequin's limbs is not a defect. " + POSTURE_CLASSES
)

NO_LABEL_TEXT = (
    "Kebab-case ids such as `guo-crate-seat` are reference labels, not lettering: never print them "
    "on anything. Show only text the description gives as real-world lettering (a crate stenciled "
    "\"FRAGILE\")."
)

# setting.md section written by `styles`: the real place and time a novel's world builds on. Every prompt that
# includes setting.md sees it; the story bible, which does not, gets it through world_anchor().
WORLD_ANCHOR_HEADING = '## Real-world anchor'


def world_anchor(setting: str) -> str:
    """The body of setting.md's real-world anchor section, '' when it has none."""
    m = re.search(rf'^{re.escape(WORLD_ANCHOR_HEADING)}[ \t]*$(.*?)(?=^## |\Z)', setting, re.M | re.S)
    return m[1].strip() if m else ''


# Pass 2's orientation token (pass2_visual.md ACTOR line): `SIDE→gaze:Man,chest->Man,head->Man`. Image models do not
# read it as "turned toward Man" (WWIMF S1P3 drew the Bride facing away from him), so prompts carry it in words.
_PROFILE_WORDS = {'FRONTAL': 'face toward the camera', '3Q-FRONT': 'three-quarter toward the camera',
                  'SIDE': 'in profile', '3Q-REAR': 'three-quarter from behind', 'BACK': 'back to the camera'}
_ORIENTATION = re.compile(r'\b(FRONTAL|3Q-FRONT|SIDE|3Q-REAR|BACK)\s*→\s*gaze:\s*([^,\n]*?)\s*,\s*chest\s*->\s*'
                          r'([^,\n]*?)\s*,\s*head\s*->\s*([^,\n]*?)\s*(?=,|$)', re.M)
_ACTOR_LINE = re.compile(r'^([^:\n]+):\s*frame-(left|center|right)\b', re.M | re.I)
_THIRDS = {'left': 0, 'center': 1, 'right': 2}


def _side_toward(name: str, target: str, sides: dict[str, str]) -> str:
    """'facing frame-right' when the visual's own ACTOR lines put the target in another third."""
    if name in sides and target in sides and sides[name] != sides[target]:
        return f"facing frame-{'right' if _THIRDS[sides[target]] > _THIRDS[sides[name]] else 'left'}"
    return ''


# an image model draws what a CONTEXT line says is out of frame
_OFF_FRAME = re.compile(r'\b(?:out of (?:frame|shot|sight)|off[- ](?:frame|screen)|behind the camera'
                        r'|below (?:the )?(?:(?:bottom|lower) (?:frame )?edge|frame(?: edge)?))\b', re.I)
_CONTEXT_LINE = re.compile(r'^CONTEXT:(.*)(\n|$)', re.M)


def _on_screen(m: re.Match) -> str:
    kept = [c for c in re.split(r'(?<=[;.])\s+', m[1].strip()) if not _OFF_FRAME.search(c)]
    return f"CONTEXT: {' '.join(kept).rstrip(';')}{m[2]}" if kept else ''


def on_screen(visual: str) -> str:
    """The visual without its CONTEXT clauses about what is out of frame."""
    return _CONTEXT_LINE.sub(_on_screen, visual or '')


def spell_orientation(visual: str, facings: dict[str, str] | None = None) -> str:
    """Pass 2's PROFILE→gaze/chest/head tokens as words: how the face turns in frame (the computed blocking's
    `facings`, else the PROFILE word and the side the target stands on in the same visual), whom body and head turn
    to, whom the eyes are on. CONTEXT clauses about what is out of frame are dropped."""
    facings = facings or {}
    visual = on_screen(visual)
    sides = {m[1].strip(): m[2].lower() for m in _ACTOR_LINE.finditer(visual)}

    def line(m: re.Match) -> str:
        actor = m.string[m.string.rfind('\n', 0, m.start()) + 1:m.start()].split(':', 1)[0].strip()
        profile, gaze, chest, head = m[1], m[2].strip(), m[3].strip(), m[4].strip()
        turn = next((f for n, f in facings.items() if actor == n or actor.startswith(f'{n}-')), '') or ', '.join(filter(None, [_PROFILE_WORDS[profile], _side_toward(actor, chest, sides)]))
        if gaze == chest == head:
            return f'{turn}, body and head turned toward {chest}, eyes on {gaze}'
        return f'{turn}, body turned toward {chest}, head toward {head}, eyes on {gaze}'

    return _ORIENTATION.sub(line, visual)


def visual_facings(panel: dict) -> dict[str, str]:
    """Name → frame facing `annotate` computed for each drawn actor."""
    return {a['name']: f for a in (panel.get('state') or {}).get('actors', []) if (f := a.get('frame_facing'))}


def actor_line(actor: dict, name: str) -> str:
    """One in-frame actor as a prompt sentence; a missing field drops its clause. A placed actor (`pos`) faces where
    the blocking turned them: Pass 1A's chest and head directions would contradict it."""
    authored = not actor.get('pos')
    return f"{name}: " + ', '.join(filter(None, [
        ' '.join(filter(None, [actor.get('pose'), actor.get('position')])),
        actor.get('frame_facing'),
        actor.get('gaze_target') and f"looking at {actor['gaze_target']}",
        # stored directions already read "toward X" / "away from X"
        authored and actor.get('chest_direction') and f"body facing {actor['chest_direction']}",
        authored and actor.get('head_direction') and f"head facing {actor['head_direction']}",
    ])) + '.'


_LIB_ROOT = Path(__file__).resolve().parent.parent.parent  # code repo root (stable even when lib/ is symlinked)

CUSTOM_PROMPTS_DIR = Path.cwd() / "custom_prompts"  # project-local overrides
PROMPTING_DIR = _LIB_ROOT / "lib" / "prompting"   # library presets (always from code repo)

PROMPT_FILES = ['style', 'casting', 'imagery', 'setting',
                'screenplay', 'screenplay_episodes', 'qa', 'qa_frame_scale',
                'episode_type_pov', 'episode_type_transition',
                'episode_type_arc_open', 'episode_type_arc_mid', 'episode_type_arc_close',
                'episode_type_duel',
                'refinement_arc_rule',
                'motion_dynamics',
                'animation_prohibitions',
                'pass1_architecture', 'pass1a_state', 'pass1b_disposition', 'pass2_visual', 'pass3_motion_audio',
                'script_critic',
                'screenwriter_guide', 'archivist_guide',  # the two guides: custom_prompts/ only, written by `spirit`
                'canon']  # custom_prompts/ only, written by hand: the story world beyond the text


def spirit_block(guide: str) -> str:
    """A `spirit` guide as a prompt block, '' without one."""
    return (f"\n\nSTORY SPIRIT — what this adaptation must keep, written from the whole novel; it outranks generic "
            f"rules where they would lose it:\n{guide.strip()}\n") if guide.strip() else ''


# "A handsome and commanding man of 55, strong jawline, fit" (Billionaire S1): an adjective renders the average of every
# romance cover, and the image model smooths a hooked nose away unless told not to. How attractive the cast is belongs to
# the style (cast_look): a vertical microdrama is glamorous, an action film is not.
OWN_FACE = (
    "OWN FACE: a person is told apart by features, never by praise or type. State the face shape, nose, eyes, brows, "
    "mouth, skin, hair, build and mark, with their asymmetry; never 'handsome', 'stunning', 'model-like', 'chiselled', "
    "'strong jawline', nor a stock figure (the silver-haired billionaire, the icy blonde). Wealth, power and menace show "
    "in clothes, grooming and bearing, not in better looks. The CAST LOOK sets how attractive people are: it may soften "
    "or sharpen a feature, never drop it; a beauty or ugliness the source states wins.")

# Prize S2-S6: 'the gang' was cast as its spokesman, so every shot of it drew the one man twice
GROUP_CARD = (
    "GROUP: an entity that is several people (a gang, the police, three children, an audience) is drawn as several "
    "people side by side, each with their own face, build, hair and clothes; headcount is how many the story says, else "
    "three (a crowd: as many as are drawn). The dealt LOOK is the first one's only. A member with an entry of their own "
    "is not in it: never draw or name them there. A faceless crowd behind its leaders: alike in dress and build, nobody stands out. One person: headcount 1.")

GANG_MAX, GANG_LEADS = 6, 3
# Prize: 'the Thompson gang' was one card, so its killers on the stairs, in the alley and at the grave had one look
GANG = (
    f"GANG: a group that acts together (a gang, a squad, a crew) of up to {GANG_MAX} is that many people, each told apart "
    "at a glance by build, hair, clothes and one mark; a frame holds no more. A bigger one is its leader and two "
    "henchmen, told apart the same way, before a faceless crowd, all alike. A person whose card has a `gang` is one of "
    "it: where the text says 'the gang', every member who is there is an actor under their own ref_name, in a place of "
    "their own, never the group as one actor; only the faceless crowd is one.")

CAST_LOOK_HEADING = '## Cast Look'
_CAST_LOOK = re.compile(rf'^{CAST_LOOK_HEADING}[ \t]*\n(.*?)(?=^## |\Z)', re.M | re.S)


def cast_look(style: str) -> str:
    """How the style wants people to look, the Cast Look section of its style.md, '' without one."""
    return m[1].strip() if (m := _CAST_LOOK.search(style or '')) else ''


def _with_cast_look(style: str, preset: str) -> str:
    """A project's style.md with the preset's Cast Look when it has none of its own."""
    if cast_look(style) or not (look := cast_look(preset)):
        return style
    return f"{style.rstrip()}\n\n{CAST_LOOK_HEADING}\n{look}\n"


def canon_block(canon: str) -> str:
    """custom_prompts/canon.md as a prompt block, '' without one."""
    return (f"\n\nSTORY CANON — facts about this story's world and people from outside its text (the series' other "
            f"books, the author's world, the real era): they fill what the text leaves open; where the text speaks, "
            f"it wins:\n{canon.strip()}\n") if canon.strip() else ''


# The shortest panel a clip holds a beat in. The 4 s floor and the fixed 6 s clip were Veo's and Grok's limits a
# year ago; the I2V models now take 1-15 s, and 15 s (video_max_seconds) is the cap for quality and consistency.
CLIP_MIN_SECONDS = 2


def video_max_seconds() -> int:
    """The longest clip the video model accepts on our transport.

    Reference-to-video caps per model: grok-imagine-video-1.5 allows 15 s
    (vendor doc), the older grok-imagine-video 10 s (MEASURED 2026-11-12:
    an 11 s request with input_references returns HTTP 400 "Duration 11s
    exceeds the maximum allowed for reference-to-video, which is 10s").

    The prompt files must not carry their own copy of the limit - a number
    in prose and a number in code drift, and the symptom is an HTTP 400
    mid-batch rather than a clamp.
    """
    return caps_for(default_video_model()).ref_max_seconds


# words in one spoken line unless the style's dialogue.max_words_per_line says otherwise: a vertical microdrama's
# staccato; a widescreen adaptation needs room for a whole sentence (8 cut Poe's lines to stubs: Amontillado)
DIALOGUE_WORDS = 8


# How the screenplay turns the source's speech into the film's: one rule for the episode pass, Pass 1 and Pass 3.
# Every line kept verbatim under a word cap left one move, cutting words, and Poe's lines lost their subjects
# ('And I must satisfy them', the doubts cut: Amontillado); select whole beats, then keep each line whole.
# Dahl's wife: a 25-word, three-sentence speech merged into one 16-word sentence («Это ужасно, я сама виновата: …»,
# «По правде, давно, я сама у него все выиграла…») — condensing was allowed for any line, so a weak model merged
# whole speeches; now only a single sentence over the cap is condensed.
DIALOGUE_ADAPTATION = (
    "DIALOGUE ADAPTATION: the film runs minutes, not the book's length. Keep the beats the story needs and drop a "
    "minor beat whole (a digression, a repeated joke, a pun) rather than trimming every line of it. A kept line is "
    "the source's own words, quoted or adapted (tightened, put in the speaker's voice) without changing "
    "what it says. A speech longer than a panel's word cap is split at its sentence ends over "
    "consecutive panels, each sentence whole, or loses a minor sentence whole; never merge its sentences into one. "
    "Only a single sentence itself over the cap is condensed, into one complete sentence in the speaker's voice and "
    "words. Never "
    "cut a sentence to a fragment whose subject, object or antecedent the viewer has not seen or heard, nor keep a "
    "joke without its setup. A question kept keeps its answer. A line that states the turn or the reveal (who owns "
    "what, who someone is, what was lost) is never a minor beat. Invent no line the source lacks. Speech the source "
    "reports ('my parents told me there was a jewel inside my skull', 'she ran in, shouting something in Spanish') "
    "may be staged as the speaker's line, saying only what the report says in the speaker's own person and tense "
    "('There is a jewel inside your skull.'; 'to let THEM know who was boss' → 'Let THEM know who's boss.'); "
    "unsaid words a short cry with no new fact ('Carlos! No!'). Narration no one speaks in the story stays voiceover.")

# A scene is the screenplay's unit of place and time, not of length: told to "add scenes" for unvoiced beats, the editor
# cut Learning E1's tutorial and lecture into 4+2-panel halves, each falsely a new_location (`episodes.fit_scenes`).
# Scenes past a dozen panels kept twice the blocking conflicts a panel (Prize S4: 20): a longer stretch is several.
SCENE_GROWS = ("A scene is one place, or the places of one environment, in one continuous time. Beats that need more panels raise its panel_count, up to "
               "the largest allowed, a ceiling, never a target. If its beats need more panels than that, "
               "split them, dropping none, into smaller scenes of similar length: each next one has the same location "
               "and environment, transition_in \"continuous\" and an entry_state equal to the previous exit_state, and "
               "starts at a new beat, never between a question and its answer, a blow and its fall or a reveal and its "
               "reaction. Otherwise a new scene starts only where the environment or the time cuts, a new episode only when its scenes are full.")

# Natural acted speech runs ~2.5 words a second; 24 chars/s, the old budget, let a 10 s clip hold 45 words
# (Sevens S3P13: four speeches in one shot), twice what an actor says in it
VOICE_CHARS_PER_SEC = 15
WORDS_PER_SEC = 2.5
VOICE_BUDGET = (f"VOICE BUDGET: {VOICE_CHARS_PER_SEC} characters a second × panel duration is the limit for dialogue and "
                f"voiceover combined (a 6 s panel holds {6 * VOICE_CHARS_PER_SEC}): natural speech, about {WORDS_PER_SEC:g} "
                "words a second. Over it, lengthen the panel up to the clip's maximum, or give a line to the next panel; "
                "never speed the speech.")

# Unforgiven S1: Pass 1 squeezed the rest of the chapter into the scene's last panel, the rifle handed over six panels early
PLANNED_PANELS = (
    "THE PLAN'S PANELS: where SCENE INSTRUCTIONS writes a P-block per panel, panel 1 is its first block, panel 2 its "
    "second, and so on, whatever their P numbers: each performs its own block's ACTION, in that block's place, with "
    "every line of its DIALOGUE SEED, and nothing of another block. The episode's narrative is context: a beat or a "
    "line of it that no block here holds belongs to another scene and has not happened yet, or already has.")

# DeepSeek read "one panel per beat (a spoken line, a reaction)" literally: Shekley «Janet.» / «Janet what?» /
# «Janet Patzig.» took a clip each, 14 source words a panel against Gemini's 30–50, every scene at the cap.
SEED_TURNS = 4  # speaker turns one shot plays (plan_lint.shot_issues): Sevens.07 S1.2 P6 had five
PANEL_IS_SHOT = (
    "A PANEL IS A SHOT, NOT A LINE: one camera setup and the clip it plays. A quick back-and-forth (a name and its "
    "answer, a question and a one-word reply, lines of a few words each) shares one two-shot or over-the-shoulder "
    "panel, its DIALOGUE SEED giving each line after its speaker's name, ' / ' between them (Frelaine: “Janet "
    "what?” / Janet: “Janet Patzig.”), as many as its clip can voice at about 2.5 words a second, "
    f"{SEED_TURNS} turns at most; one speaker's run of sentences is one part, a "
    "silent turn no part. A voiceover rides on a panel's action or under its lines: one thought is one VO in one "
    "panel, never split over panels sentence by sentence, nor a panel made only to carry it. A line takes a panel of its own when it is long, turns the scene, or needs the speaker's face alone. A reaction "
    "takes a panel of its own only when the text states it or it answers a reveal, never after every line.")

# Billionaire S1E1: a 1200-word chapter of two people's alternating thoughts condensed to 122 words, none of its 17
# thoughts kept; one 9-panel scene matched that summary and every check against it passed (`plan_lint.beat_issues`).
NARRATIVE_KEPT = (
    "NARRATIVE KEPT: rewritten_condensed_narrative is the passage itself, tightened, never a summary of it: its kept "
    "beats in their order, to the passage's last line. A thought that drives the story (a motive, a plan, a judgement "
    "of the other, a reaction to a turn) is a beat like a spoken line, quoted or not: narration that is the "
    "character's mind ('How could he be proud of this one?', 'It's too easy, he told himself', 'Secretly, he was "
    "amazed at her stupidity', 'He didn't know what he was going to do') is a thought too. Keep it as "
    "'<name> thinks: «…»', the verb and the thought in the source's language and words, and voice it in a panel's DIALOGUE SEED as a VO condensing it to its "
    "point in one short whole sentence. When two people think in turn, both are kept. Code counts the source's spoken lines and thoughts against the seeds: a plan "
    "whose panels voice fewer than {share}% of them is sent back; too few panels for them is never a shorter "
    "narrative. " + SCENE_GROWS)

# A reveal shown on a body (Dahl's wife reaches for the key with a two-fingered hand) is spoiled or contradicted by any
# earlier panel that shows that hand whole; the plan must hide it in every earlier panel, across episodes.
# Dahl's narrator «купил пива» at an empty bar: the text names no seller, the place's views are rendered empty, so a
# weak model showed a man paying an empty till.
IMPLIED_PEOPLE = (
    "IMPLIED PEOPLE: an act done with someone the text does not name (buying, paying, being served, a ticket checked, "
    "a door held, a car parked by a valet) shows that someone: an extra named by a role word ('Bartender', "
    "'Doorman'), visual_ref '', in the scene's entry_state and in state.actors of every panel the act happens in. A "
    "public place in use (a bar, a hotel desk, a shop at opening hours) has its staff at their posts unless the text "
    "says it is empty.")

# Shekley S2: Frelane phoned the B.E.K. office from a drugstore booth; with no office in the scene, its clerk stood
# behind the drugstore counter, handset to his ear, 5 m from the caller.
VENUE_STAGING = (
    "VENUE STAGING (a cinema, theatre, lecture hall, arena or stadium: watchers on rows): split the show and its "
    "watchers by cutting, never a crisp distant action behind a close face: one event of the arena, stage or screen "
    "per panel, then a cut to the rows for the reaction. Vary the camera over the scene: 1. high, over the hero's "
    "shoulder from their row down onto the arena, stage or screen (WS): where everyone is and how far; 2. along the "
    "row, from a seat or two aside on it (MS/MCU): talk, every watcher's eyes on the show, one on a neighbour; 3. low "
    "from the row below, up the rows (MCU/CU): the rising watchers and lights fill the background; in a cinema faces "
    "lit by the screen's flicker from the screen's side, the screen seen only over the backs of heads; 4. on the "
    "arena floor or stage, low, against the rising stands and floodlights (WS/MS/CU): the performers; 5. from the "
    "arena floor up at the stands (WS, low): the hero small in the crowd; 6. a hand on an armrest, knee or rail, a "
    "weapon in the sand, the projector beam, an emptying stepped aisle (ECU): to open or close the scene. "
    "camera_position names the row, stand or floor anchor the camera stands at: a bench, box, rail, gate or stands "
    "mark on the side it looks from, never the stands that ring the whole floor, which name no side; panels shot "
    "from different places name different anchors. Every seated watcher looks the same way, at the show, unless one "
    "deliberately looks at a partner."
)
STREET_STAGING = (
    "STREET STAGING (a street, sidewalk, alley, or a cafe open onto one; not a rooftop): shoot along the street, its "
    "facades, awnings, curb and landmarks receding (the place's Primary, Opposite and wide views), never flat against "
    "a wall; across it (the Ortho views) only to watch from afar or for a crossing. Vary the camera over the scene: "
    "1. along the sidewalk (WS): the built side, the curb, the traffic lane and a named landmark ahead; 2. a walk at "
    "three-quarters (MS/MCU): from ahead for talk or tension, over the shoulder from behind for what lies ahead; "
    "3. past a lamppost, the cafe railing, a parked car or a corner at the frame's edge, off the line to the people "
    "(MS/CU): depth; 4. from across the street, long lens, through passers-by (MS/CU): stalking, isolation, a cafe "
    "watched; 5. at a cafe table, over a shoulder diagonally along the facade (MCU/CU): the receding street behind "
    "one speaker, the storefront or awning behind the other, never two flat profiles; 6. low at the curb (MS/ECU): "
    "wheels braking, feet stopping, a hand hailing a cab, a corner turned, a traffic light or a shadow. Keep the "
    "screen direction of a walk or an approach until it stops or turns; never cross the sidewalk's line within a "
    "talk. Passers-by and staff cross and clear the frame or stay at a far doorway, never one cut by the frame's "
    "edge through a dialogue."
)
REMOTE_PARTY = (
    "REMOTE PARTY: the far end of a call or broadcast (telephone, radio, intercom, video link, television) is in "
    "another place, never in the caller's or listener's. What the source tells of the far end there (the host wipes his "
    "brow, winks at the audience) is a beat of its own, shown there. To show them, the scene is a crosscut of the two places (a place with no reference is "
    "requested and cast); otherwise (only their words are told) they are heard only: in no panel's state.actors and no initial_disposition, "
    "their lines OFF-SCREEN VOICE dialogue the listener hears: Clerk (female, off-screen, from the phone): “Hold on.”.")

# Shekley Sevens.07 S2: an answer from outside the shot had no form but voiceover, so Pass 3 moved it between panels
OFF_SCREEN_VOICE = (
    "OFF-SCREEN VOICE: a line spoken aloud in the scene by someone the shot does not show (a shout from behind, a voice "
    "through a door or from a roof, the partner's half of an exchange held on the listener's face). It is dialogue, "
    "never voiceover: the people in frame hear it and may react or answer. Its speaker label carries the mark and, "
    "when the story gives it, where the voice comes from: Voice (male, off-screen, from the roof): “Look at the "
    "roof!”. An exchange keeps its order and its panel; no line moves because its speaker is out of frame. Someone "
    "present at the place is an actor, in_frame false; a voice nobody sees or identifies is no actor and needs no "
    "reference or cast request until a panel shows its owner. Voiceover is only a thought or narration nobody in the "
    "scene hears.")

SECRET_KEPT = (
    "SECRET KEPT UNTIL ITS REVEAL: what a reveal shows on a body or in a hand (a maimed hand, a wound, a hidden weapon, "
    "a face) stays out of sight in every earlier panel its bearer appears in, in every episode: each such panel says "
    "how (behind the back, in a pocket, turned away, out of frame) and gives the action to the other hand. Only the "
    "reveal panel shows it.")


def dialogue_words(config: dict | None) -> int:
    """The style's word cap for one spoken line (config.json dialogue.max_words_per_line)."""
    return int(((config or {}).get('dialogue') or {}).get('max_words_per_line') or DIALOGUE_WORDS)


KEEP_BEATS = 0.7


def keep_beats(config: dict | None) -> float:
    """The share of the source's spoken and thought paragraphs the plan's panels must voice (config.json
    screenplay.keep_beats): a microdrama's fixed panel budget keeps fewer than a film's."""
    share = float(((config or {}).get('screenplay') or {}).get('keep_beats', KEEP_BEATS))
    if not 0 < share <= 1:
        raise ValueError(f"config screenplay.keep_beats {share}: expected a share in (0, 1]")
    return share


# Sevens.07 S5: a pivot slot 'VO mandatory' and empty panels filled from THREAD notes voiced 'Love is the trap', 'The
# trap snaps shut', and three rephrasings of one 'too easy' thought over S1 P3-P5.
VO_FROM_SOURCE = (
    "VOICEOVER FROM THE SOURCE: a voiceover is the source's own thought or narration at that panel's beat, condensed "
    "in its words to one short sentence of at most 10, whole as a person would say it aloud, never a string of key "
    "words ('He had two hundred thousand dollars to collect if he lived' → 'I only have to live to collect it.', not "
    "'Two hundred thousand. Live. Collect.'); a shorter limit set for the style or the panel still holds. It never states an idea, "
    "image or verdict the source does not ('Love is the trap'), never repeats or rephrases an earlier voiceover, and "
    "is never written from the plan's THREAD or EMOTION notes. A character's thought is in their own voice, first person, "
    "even where the source reports it in the third ('He loved her, he realised' → 'I love her.'). A panel or hook slot that asks for a voiceover voices "
    "the thought the source has there, else the narration of that beat; a thought beats narration of what the image "
    "already shows.")

# Sevens.07 S5: the 3-episode arc's 'pivot → twist → reversal → consequence → cliffhanger' stretched one source
# sentence (she squeezed the trigger) over five panels.
ARC_CEILING = (
    "ARC IS A CEILING: hook labels name the shape of the beats the source has, never a quota. One source moment is "
    "one panel; a scene never takes more panels than its beats to reach a label, nor stretches a moment over panels to "
    "fill the arc: missing labels are dropped, the last panel keeps its closing label.")


def narrative_kept(config: dict | None) -> str:
    return NARRATIVE_KEPT.format(share=round(100 * keep_beats(config)))


def captions_on(config: dict | None) -> bool:
    return bool(((config or {}).get('captions') or {}).get('enabled', True))


# Sniper S4 ended on the corpse, the hero's face never shown, nothing said it was his brother (panel_lint.reveal_*)
# violence a child suffers is staged, not shown landing (Learning S2P7: a 6 s wide shot of a 12-year-old beaten
# until he bled)
MINOR_VIOLENCE = (
    "VIOLENCE AGAINST A CHILD: when a minor is struck, beaten or hurt, keep the beat but stage it in short shots "
    "around the blow: the threat before it (a raised fist, the circle closing), a reaction (a face, a flinch, a "
    "witness looking away), sound off screen, and the aftermath (the child on the ground, blood on a sleeve). Never a "
    "panel or a clip of a blow landing on a child, nor a held wide shot of the beating.")

# Unforgiven's brothel employs a fifteen-year-old.
INTIMACY = (
    "INTIMACY: sex and nudity in the source are implied, never shown or described: the approach or a closing door, then "
    "the aftermath with everyone covered or dressed, or a reaction elsewhere. A minor (under 18, or of an age the text "
    "leaves near it) is never in a sexual, seductive or undressed staging, look or line, whatever the source says: "
    "fully dressed for their age, absent from any such scene; that part of the source is left out.")

# A look is drawn in every scene of its period: a cowboy first seen leaping from a bed was cast naked in the snow.
DRESSED = (
    "DRESSED: a person's look, base or variation, is always dressed. One the text first shows naked, half-dressed or "
    "in underwear has the clothes the text gives them next, else the everyday clothes of their era, sex, job and "
    "season (a boxer's trunks are his clothes); undress belongs to a scene: never a look, a variation or a phrase of "
    "a description. A minor is described as an ordinary child or teenager of their age in everyday clothes, with no "
    "word of a sexual trade or appeal, whatever the source calls them.")

# Casting once invented a watch for every man and a keycard for every office worker (e123d29: casting draws only what
# the bible gives); the bible infers what a person surely carries instead, as facts casting may draw.
EVERYDAY_CARRY = (
    "EVERYDAY CARRY: a person goes about with what their era, sex, age, job and the occasion make certain, unless the "
    "text says otherwise: a woman out of the house a handbag that suits her and the occasion (a clutch for an evening "
    "out, a tote at work) holding her wallet, keys, phone, pocket mirror, tissues and lipstick; a man his wallet, keys "
    "and phone, each in a named pocket; a smoker cigarettes and a lighter; a driver car keys; a job its tools, badge "
    "or pass. Only what the era and world have (no phone before the 1990s; a cigarette case in the 1950s). Each is a "
    "feature with source inferred and the era and role as its reason, saying where it is carried; visual_desc draws "
    "the carrier that shows (the bag, a holster, a bulging pocket), never what is inside it.")

# Shekley S1: the cafe on Lexington's side street was cast as a second street with another awning; the camera cut
# between the two.
OPEN_FRONT = (
    "OPEN FRONT: a business open onto a street or square (a sidewalk cafe's tables, a terrace, a market stall, a "
    "kiosk, a newsstand) is part of that Outdoor place, never a place of its own: its tables, awning and staff are "
    "the street's. Its indoor hall (a diner, a shop, a bar, a cafe's room) is its own Room.")

# Shekley S8: eight CUs in a row through a proposal, a twist and a reversal; six of nine scenes opened on an MS.
SCALE_RUN = 3  # panels in a row at one shot scale, no more (panel_lint.scale_issues)
SCALE_RHYTHM = (
    f"SHOT SCALE RHYTHM (checked): the scale moves with the drama. At most {SCALE_RUN} panels in a row at one scale; a "
    "scene of 6 or more panels uses at least 3 scales (a WS or MS that places the people, CUs on faces, an ECU at the "
    "peak). The scene's first panel cuts to another scale than the previous scene's last panel (an arc_pickup's match "
    "cut keeps it), and its sequence of scales is not the previous scene's.")

# Shekley S7: the Gladiatorium's duels, bulls and lions were one line of environment behind two seated people.
INTENSITY_FIRST = (
    "INTENSITY FIRST: panels go to the source's most intense moments: the spectacular (a show, a fight, a chase, a "
    "disaster), the emotionally hard (a loss, a cruelty, a confession), the active (a struggle, a pursuit, an escape). "
    "A spectacle the text describes is shown, never a backdrop: its performers (a duellist, a lion, a dancer) are "
    "actors in panels of their own, cut against the watching faces; a watching crowd is drawn, the people in the next "
    "seats extras named by a role word. A scene's panels go to its climax first, its "
    "every physical beat a panel of its own (the draw, the shot, the fall, the aim), however many panels the scene "
    "has; when the scene is full, its talk before the climax is condensed instead. A show of several acts (bouts, "
    "numbers, races) stages one act at a time: only its performers are on the floor, at most two fighters or a "
    "fighter and his beast; the next wait off it, at the performers' gate or behind a barrier, the finished leave by "
    "the gate or lie where they fell. A panel that cuts on to a later act sets state.time_cut: whoever the cut skips "
    "past may be elsewhere, or gone, without a move.")

PANEL_MOMENTS = (
    "ONE PANEL, THREE MOMENTS (checked). START, before the panel's first action: `position`, `pose`, a placement's "
    "`posture`, `visual_ref`, a prop's `position`, `visual_start`. MOTION, from that start to the end: `motion_intent`, "
    "`motion_action`, `prop_change`, `motion_prompt`. END: `visual_end`, and the next panel's START. The aftermath never "
    "stands in a START field: whoever falls in the panel starts it standing, or thrown off balance and beginning to "
    "fall, never lying, sprawled or on the floor; the gun they drop starts in their hand. A LOOK the action changes (a "
    "bullet wounds, a werewolf transforms, a coat tears) follows the same moments: `visual_ref` and `visual_start` have "
    "the look before it; `motion_action` names the change and the look it ends in, `into <variation ref_name>`; "
    "`motion_prompt` shows the change happening, step by step; `visual_end` has the new look, which is the "
    "`visual_ref` from the next panel on.")

# Sevens.07 S6P9-10: the shot at 2.4 s of a 5 s clip, then a frozen flinch; the fall itself got 2 s and opened lying.
IMPACT_HOLD_SECONDS = 1
CUT_ON_IMPACT = (
    "CUT ON IMPACT (checked): when a blow, shot or crash in one panel makes someone fall in the next, the first panel "
    f"ends with the hit: at most {IMPACT_HOLD_SECONDS} s after it, never a held flinch or drifting smoke; its duration is "
    "what comes before the hit. The seconds go to the next panel, which performs the whole fall: it opens with them "
    "still on their feet, thrown off balance, then the stagger, the fall, the landing, 3–4 s. A fall seeded silent "
    "stays silent: no voiceover naming what the picture shows. No panel holds both the hit and the fall it causes, a "
    "scene's last one included: a scene short of panels merges two quieter ones.")

# Sevens.07 S3P4: 'High-angle' on fighters flying 14.7 m up, the lens under them at 6.9 m
CAMERA_ANGLE = (
    "the lens's height against the subject's eyes, serving the power dynamic (Eye-level/Low-angle/High-angle/"
    "Dutch-angle/Bird's-eye/Worm's-eye): High-angle looks down on the subject, Low-angle up. A subject who is above "
    "the floor (flying, on wires, on a balcony, a roof edge) seen from below is Low-angle or Worm's-eye; High-angle "
    "only when the shot is meant from above them")

REVEAL_REACTION = (
    "REVEAL AND REACTION (checked): a `revelation` panel whose primary_target is a thing, or a person someone "
    "recognises, is followed by — or is itself — a CU, ECU or MCU whose primary_target is the person who recognises "
    "it: the viewer reads the discovery on that face, not on the thing found.")
REVEAL_LINE = (" With no captions, the revelation panel or that reaction panel carries one line of voiceover or "
               "dialogue (`dialogue_seed`) that names what is recognised: the face alone does not say whom.")


def reveal_reaction(config: dict | None) -> str:
    return REVEAL_REACTION + ('' if captions_on(config) else REVEAL_LINE)


# config `film.mode`: `single` films the whole source as one film; `multi-episode` films one chapter of a book told in
# several runs, where a "complete film" frame makes the screenwriter invent an opening and an ending for each chapter.
FILM_MODES = ('single', 'multi-episode')
FILM_SCOPE = {
    'single': "ONE FILM: a complete short film with a beginning, a middle and an ending. Episodes and scenes are "
              "production units, not dramatic resets.",
    'multi-episode': "ONE PART OF A FILM: the source is one chapter of a longer film; the viewer has seen the chapters "
                     "before it. Episodes and scenes are production units, not dramatic resets.",
}
_FILM_UNITS = ("A short-story-length source yields roughly 3–5 scenes (3–5 minutes of screen time); a longer source "
               "yields more. Each episode holds 1–3 scenes; write as many episodes as the text needs. Episodes are "
               "production units only — there are no hooks, recaps or cliffhangers at their boundaries.")
FILM_SHAPE = {
    'single': (f"**One short film.** The whole source becomes a single film with a beginning, a middle and an ending. "
               f"{_FILM_UNITS}\n\n**Shape.** Map the source onto setup → confrontation → resolution without adding or "
               "reordering events. The opening scene establishes place, people and the threat inside the first "
               "panels. The film ends where the source ends; its last panel is a closing image, not a hook for a next "
               "part."),
    'multi-episode': (f"**One part of a film.** The source is one chapter of a film told in several parts; PREVIOUS "
                      f"CHAPTER, when given, is what the viewer has already seen. {_FILM_UNITS}\n\n**Shape.** Follow "
                      "the source's own course without adding or reordering events. The part opens where the source "
                      "opens, on the state the previous chapter left: people, places, stakes and terms it established "
                      "are known, so they are neither re-introduced nor restated in invented lines. The part ends "
                      "where the source ends, on its last event, even mid-conflict: no invented resolution, no "
                      "invented hook."),
}


# Muse Ember planned one episode of a nine-thousand-character chapter and stopped; said after the text, the rule names
# the text's own last sentence, so "the end" is something the model can check its last episode against.
FULL_TEXT = ("THE SCREENPLAY MUST COVER THE FULL CHAPTER TEXT: its episodes adapt the text above from its first line to "
             "its last, «{last}» — an episode plan that stops before that line loses the rest of the story.")


def film_mode(config: dict | None) -> str:
    mode = ((config or {}).get('film') or {}).get('mode', 'single')
    if mode not in FILM_MODES:
        raise ValueError(f"config film.mode {mode!r}: expected one of {', '.join(FILM_MODES)}")
    return mode


# The first frame is the instant before the motion: Pass 2 writes it, Pass 3 starts its motion from it, the panel
# judge accepts it ({{JUST_BEFORE}}, {{JUST_BEFORE_QA}}). A still of the blow itself blurs or reads wrong, and a strike
# already landed leaves the video model nothing to perform; the mannequin sketch's neutral pose cannot carry it either.
JUST_BEFORE = (
    "JUST BEFORE ACTION: `visual_start` is the moment BEFORE the panel's first action, never the action itself (the "
    "motion may chain several; none has begun): the wind-up "
    "whose potential energy the video model converts into motion. Bad: \"The robot punches the table\" (a still of the "
    "blow comes out blurred or illogical). Good: \"The robot has raised its fist above the table in a fit of rage, a "
    "split second before the strike.\" The fist cocked, the weight loaded, the finger on the trigger, the hand on the "
    "door handle — not the punch landed, the shot fired, the door flung open. Never the motion's end state (checked): "
    "for 'lowers the handset' the handset still at the ear, not 'handset lowered'; for 'collapses' still on their "
    "feet, not lying. `visual_end` is the settled state just after the motion, not its blur. Exception: a `cold_open` "
    "first panel may open mid-action.")
JUST_BEFORE_QA = (
    "JUST BEFORE ACTION: the panel is the start frame of a video clip and shows the instant BEFORE its motion (a fist "
    "raised, a finger on the trigger). That anticipation pose is correct: never flag the action as missing or "
    "unfinished, nor lower a score because the strike, shot or fall has not happened yet; flag a frame that already "
    "shows the completed action the motion is still to perform.")


def _substitute(text: str, config: dict | None = None) -> str:
    """Fill the runtime placeholders a prompt file may carry."""
    return (text
            .replace("{target_language}", TARGET_LANGUAGE)
            .replace("{{VIDEO_MAX_SECONDS}}", str(video_max_seconds()))
            .replace("{{CLIP_MIN_SECONDS}}", str(CLIP_MIN_SECONDS))
            .replace("{{DIALOGUE_WORDS}}", str(dialogue_words(config)))
            .replace("{{DIALOGUE_ADAPTATION}}", DIALOGUE_ADAPTATION)
            .replace("{{JUST_BEFORE}}", JUST_BEFORE)
            .replace("{{AGENTS}}", AGENTS)
            .replace("{{JUST_BEFORE_QA}}", JUST_BEFORE_QA)
            .replace("{{REVEAL_REACTION}}", reveal_reaction(config))
            .replace("{{SECRET_KEPT}}", SECRET_KEPT)
            .replace("{{MINOR_VIOLENCE}}", MINOR_VIOLENCE)
            .replace("{{INTIMACY}}", INTIMACY)
            .replace("{{MOUNTED}}", MOUNTED)
            .replace("{{GRAVITY}}", GRAVITY)
            .replace("{{IMPLIED_PEOPLE}}", IMPLIED_PEOPLE)
            .replace("{{GANG}}", GANG)
            .replace("{{REMOTE_PARTY}}", REMOTE_PARTY)
            .replace("{{OFF_SCREEN_VOICE}}", OFF_SCREEN_VOICE)
            .replace("{{NARRATIVE_KEPT}}", narrative_kept(config))
            .replace("{{SCENE_GROWS}}", SCENE_GROWS)
            .replace("{{VO_FROM_SOURCE}}", VO_FROM_SOURCE)
            .replace("{{ARC_CEILING}}", ARC_CEILING)
            .replace("{{PANEL_IS_SHOT}}", PANEL_IS_SHOT)
            .replace("{{VOICE_BUDGET}}", VOICE_BUDGET)
            .replace("{{SCALE_RHYTHM}}", SCALE_RHYTHM)
            .replace("{{OPEN_FRONT}}", OPEN_FRONT)
            .replace("{{INTENSITY_FIRST}}", INTENSITY_FIRST)
            .replace("{{CUT_ON_IMPACT}}", CUT_ON_IMPACT)
            .replace("{{CAMERA_ANGLE}}", CAMERA_ANGLE)
            .replace("{{PANEL_MOMENTS}}", PANEL_MOMENTS)
            .replace("{{NEAR_SIDE}}", NEAR_SIDE)
            .replace("{{RAKED_SEATING}}", RAKED_SEATING)
            .replace("{{HALL_SCALE}}", HALL_SCALE)
            .replace("{{FILM_SCOPE}}", FILM_SCOPE[film_mode(config)])
            .replace("{{FILM_SHAPE}}", FILM_SHAPE[film_mode(config)]))


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge dicts — override wins on scalar values."""
    result = dict(base)
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


_PATCH_OP = re.compile(r'^<!--\s*(replace:\s*(#+ .+?)|append)\s*-->[ \t]*\n', re.M)


def style_chain(style: str) -> list[Path]:
    """Style dirs from the root ancestor down to `style`, following config.json `extends`."""
    chain = []
    while style:
        style_dir = PROMPTING_DIR / style
        if style_dir in chain or not style_dir.is_dir():
            raise ValueError(f"Style '{style}': missing or cyclic `extends` ({' -> '.join(d.name for d in chain)})")
        chain.append(style_dir)
        style = _read_config(style_dir).get('extends')
    return chain[::-1]


def _read_config(style_dir: Path) -> dict:
    path = style_dir / 'config.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def apply_patch(base: str, patch: str, source: str = 'patch') -> str:
    """Apply `<!-- replace: ## Heading -->` / `<!-- append -->` blocks to an inherited prompt.

    A section runs to the next heading of the same or higher level; an empty body deletes it.
    """
    head, *ops = _PATCH_OP.split(patch)
    if head.strip() or not ops:
        raise ValueError(f"{source}: expected only replace/append blocks")
    for _, heading, body in zip(*[iter(ops)] * 3):
        body = body.strip('\n')
        if heading is None:
            base = f"{base.rstrip()}\n\n{body}\n"
            continue
        level = len(heading) - len(heading.lstrip('#'))
        section = re.compile(rf'^{re.escape(heading)}[ \t]*\n.*?(?=^#{{1,{level}}} |\Z)', re.M | re.S)
        base, hits = section.subn(lambda _: f"{body}\n\n" if body else "", base)
        if hits != 1:
            raise ValueError(f"{source}: heading {heading!r} matches {hits} sections, expected 1")
    return base


def resolve_style_file(style: str, name: str) -> str | None:
    """Raw `<name>.md` through the style chain: `<name>.md` replaces the inherited text, `<name>.patch.md` edits it."""
    text = None
    for style_dir in style_chain(style):
        full, patch = style_dir / f'{name}.md', style_dir / f'{name}.patch.md'
        if full.exists() and patch.exists() or patch.exists() and text is None:
            raise ValueError(f"{style_dir.name}/{patch.name}: needs an inherited {name}.md and no sibling {full.name}")
        if full.exists():
            text = full.read_text(encoding='utf-8')
        elif patch.exists():
            text = apply_patch(text, patch.read_text(encoding='utf-8'), f'{style_dir.name}/{patch.name}')
    return text


def resolve_style_config(style: str) -> dict:
    config = {}
    for style_dir in style_chain(style):
        config = _deep_merge(config, _read_config(style_dir))
    config.pop('extends', None)
    return config


def prompt_names(style: str) -> list[str]:
    """PROMPT_FILES plus the episode_type_* prompts shipped by the style chain or custom_prompts/."""
    dirs = style_chain(style) + [CUSTOM_PROMPTS_DIR]
    extra = {p.name.split('.')[0] for d in dirs for p in d.glob('episode_type_*.md')}
    return PROMPT_FILES + sorted(extra - set(PROMPT_FILES))


def load_prompts(style: str = 'vertical_9_16_microdrama') -> tuple[dict, dict]:
    """
    Load prompts from lib/prompting/<style>/, then overlay custom_prompts/ overrides.

    Returns (prompts_dict, config_dict). Raises ValueError for an unknown style.
    """
    style_dir = PROMPTING_DIR / style
    if not style_dir.is_dir():
        known = ', '.join(sorted(p.name for p in PROMPTING_DIR.iterdir() if p.is_dir()))
        raise ValueError(f"Unknown style {style!r}; known: {known}")

    logger.info(f"📂 Loading prompts from {style_dir}/")

    config = resolve_style_config(style)
    if not config:
        logger.warning(f"  ⚠️  config.json not found in {style_dir}, using defaults")
        config = get_default_config()

    # Deep-merge custom_prompts/config.json on top (custom wins per key)
    custom_config_path = CUSTOM_PROMPTS_DIR / 'config.json'
    if custom_config_path.exists():
        custom_config = json.loads(custom_config_path.read_text(encoding='utf-8'))
        logger.info("  📝 Override: config.json from custom_prompts/")
        config = _deep_merge(config, custom_config)

    # Load base prompts through the style's `extends` chain
    names = prompt_names(style)
    prompts = {}
    for name in names:
        text = resolve_style_file(style, name)
        if text is None:
            logger.debug(f"  {name}.md not in {style_dir.name}/ (expected from custom_prompts/)")
        prompts[name] = _substitute(text or "", config)

    preset_style = prompts['style']

    # Apply custom_prompts/ overrides (complete replacement per file)
    if CUSTOM_PROMPTS_DIR.exists():
        for name in names:
            override_path = CUSTOM_PROMPTS_DIR / f"{name}.md"
            if override_path.exists():
                logger.info(f"  📝 Override: {name}.md from custom_prompts/")
                prompts[name] = _substitute(override_path.read_text(encoding='utf-8'), config)

    prompts['style'] = _with_cast_look(prompts['style'], preset_style)

    # every screenwriting call's system; spirit, styles and casting share it
    prompts['screenplay'] += spirit_block(prompts.get('screenwriter_guide', '')) + canon_block(prompts.get('canon', ''))
    _apply_env_overrides(config)
    return prompts, config


def _apply_env_overrides(config: dict) -> None:
    """Apply env overrides in-place.

    Supported vars:
      AI_ASPECT_RATIO, AI_IMAGE_SIZE, AI_REF_ASPECT_RATIO — image generation
      AI_EPISODES_COUNT — arc length for long_arc style (2 or 3)
    """
    ig = config.setdefault("image_generation", {})
    if v := os.getenv("AI_ASPECT_RATIO"):
        ig["aspect_ratio"] = v
    if v := os.getenv("AI_IMAGE_SIZE"):
        ig["resolution"] = v
        ig["image_size"] = v
    rc = config.setdefault("reference_characters", {})
    if v := os.getenv("AI_REF_ASPECT_RATIO"):
        rc["ref_aspect_ratio"] = v
    if v := os.getenv("AI_EPISODES_COUNT"):
        config["episodes_count"] = int(v)


def get_default_config() -> dict:
    """Default configuration for vertical microdrama."""
    return {
        "format": {
            "type": "single_grid_animation",
            "panel_count_options": [4, 6, 9, 10, 12],
            "panel_aspect_ratio": "9:16",
            "panel_duration_s": 6
        },
        "image_generation": {
            "aspect_ratio": "9:16",
            "resolution": "2K",
            "image_size": "2K"
        },
        "vertical": {
            "safe_zone_top_pct": 15,
            "safe_zone_bottom_pct": 20
        },
        "animation": {
            "enabled": True,
            "keyframe_type": "start_end"
        },
        "slicing": {
            "enabled": True,
            "frame_types": ["static"]
        },
        "dialogue": {
            "enabled": True,
            "voiceover": True,
            "max_words_per_line": 8
        },
        "captions": {
            "enabled": True
        },
        "reference_characters": {
            "enabled": True,
            "auto_cast": True,
            "ref_aspect_ratio": "9:16"
        }
    }


DETOUR_KINDS = {
    'flashback': 'a flashback: an earlier time',
    'foresight': 'a foresight: a future the story foresees (a premonition, a prophecy, a plan played out)',
    'vision': 'a vision: a dream, fantasy or hallucination, not real in the story',
}


def scene_setting(scene: dict | None) -> str:
    """The SCENE SETTING block every scene-level prompt (screenplay passes, panel, grid and video) gets when a scene
    leaves the book's present or setting; '' otherwise."""
    kind, setting = detour(scene or {}), ((scene or {}).get('setting') or '').strip()
    if not kind and not setting:
        return ''
    what = f"This scene is {DETOUR_KINDS[kind]}. " if kind else ''
    return (f"SCENE SETTING — {what}{setting or 'The book setting, at that time.'} It overrides the book setting for "
            "era, place, dress, hair, technology and the rules of reality; everyone appears in their look of that time.")


MEDIA = ('air', 'water', 'vacuum')  # an Outdoor place's medium (casting); with `ground`, its terrain

# under water there is no sun line (blocking.sun_line): this is the light instead
_WATER_LIGHT = (" No sunlight: light is only what the scene names (floodlights, bioluminescence), fading with distance "
                "into the water's colour, particles hanging in every beam.")
_MOTION = {
    (False, 'vacuum'): "Open space: no gravity, no up or down. People and objects drift with full inertia, keep "
                       "turning once turned and stop only by grabbing or pushing off something or by thrusters; loose "
                       "cloth, cables and hair stay where they float.",
    (True, 'vacuum'): "An airless low-gravity surface: slow, high, bounding steps; dust flies in clean arcs and drops "
                      "without drifting; no wind moves anything.",
    (False, 'water'): "Open water, no bottom in sight: people and craft hang and drift, buoyant; drag slows every move, "
                      "hair and cloth float and sway, bubbles rise from breath." + _WATER_LIGHT,
    (True, 'water'): "Under water on the bottom: drag slows every move, hair and cloth float and sway, bubbles rise "
                     "from breath and vents; a step lifts silt that hangs in the water." + _WATER_LIGHT,
    (False, 'air'): "Nothing underfoot: people and craft fly or fall through the air; nobody stands.",
}
_GRAVITY = {
    'weightless': "Weightless: no up or down for a body. People float at any angle, feet off the floor, held only by a "
                  "hand, a foothold or a strap; they move by pushing off and drift on until something stops them. Hair, "
                  "straps, cables and loose things float; nothing falls, pours or lies by its weight.",
    'high-g': "High G: everyone is pressed hard into the seat, cheeks and lips drawn back, arms too heavy to lift "
              "quickly, breath forced in short grunts; loose things are pinned where they lie.",
}
_SOUND = {
    'vacuum': "Vacuum carries no sound: outside a hull or helmet nothing is heard; only what a helmet or cabin carries "
              "— breath, suit hum, radio voices, a knock felt through a hull touched.",
    'water': "Under water: every sound muffled and low; sonar pings, hull creaks, breathing gear and bubbles carry; no "
             "airborne sound.",
}


def place_physics(ground: bool = True, medium: str = 'air', gravity: str = 'normal') -> tuple[str, str]:
    """(motion, sound) rules of a place's terrain and a panel's gravity for panel renders, their judge, Pass 3 and
    video prompts; ('', '') on ground in air, a street's: the video prompt's grounded PHYSICS RULES stand."""
    motion = _MOTION.get((bool(ground), medium), '')
    return motion if medium != 'air' else _GRAVITY.get(gravity, motion), _SOUND.get(medium, '')


def scene_arc(scene: dict | None) -> str:
    """scene_logline and turn_panel as one line; '' when absent."""
    logline, turn = ((scene or {}).get('scene_logline') or '').strip(), (scene or {}).get('turn_panel')
    return ' '.join(filter(None, [logline, f"The scene turns at P{turn}." if turn else '']))
