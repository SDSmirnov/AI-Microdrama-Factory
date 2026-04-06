"""Hard-artifact gate: geometry defects must FAIL the panel, not just be noted.

THE GAP (measured 2026-11-11, 36-panel storyboard QA):
  scale 22/27 fail, gaze 19/42 fail, pose 27/42 fail
  ... and the panels still PASSED, because the QA rule is
      needs_refinement = fidelity < threshold OR character_consistency < ...
                           OR dramatic_intensity < ... OR critical artifacts
  A perspective/scale/duplicate-character defect leaves the NUMBERS high
  (the face is perfect, the lighting is perfect) so the panel passes with
  broken geometry. The artifact is RECORDED but never GATES.

WHY IT MATTERS MORE NOW: with the video model taking the panel as its
first frame, a panel with a duplicated character or an impossible scale
does not fail loudly - it propagates into the clip, where the video model
faithfully animates the broken geometry.

The fix: tag artifacts with a machine-readable severity, and treat the
critical classes as hard `needs_refinement` triggers regardless of the
numeric scores. This lives in code (not only in the prompt) so it cannot
be forgotten by a weaker judge: the judge is asked to prefix a critical
artifact with "[CRITICAL]", and the gate promotes any such artifact, plus
any artifact whose text matches a known critical class.
"""
import logging
import math
import re
from typing import Iterable, NamedTuple

from lib.core.prompts import BODY_AS_CARD

logger = logging.getLogger(__name__)

# Artifact classes that are ALWAYS a hard failure. Matched case-insensitively
# against the artifact text (the judge writes free-form strings, so this is
# a safety net under the [CRITICAL] prefix, not a replacement for it).
CRITICAL_ARTIFACT_PATTERNS: tuple[str, ...] = (
    # perspective / geometry / scale - the defect classes that passed QA
    "wrong shot scale",
    "instead of the requested",
    "scale error",
    "size/scale",
    "relative size error",
    "perspective error",
    "impossible geometry",
    "broken geometry",
    "geometry error",
    # character presence
    "missing character",
    "character is completely absent",
    "character is absent",
    "completely absent from",
    "duplicated character",
    "duplicate character",
    "extra character",
    "wrong number of people",
    "wrong number of characters",
    # props
    "duplicated prop",
    "duplicate prop",
    "duplicated object",
    "duplicate object",
    "extra limb",
    "duplicate rifle",
    "extra arm",
    "missing prop",
    "missing object",
    "missing character",
    "blocking:",
)

CRITICAL_MARKER = "[CRITICAL]"

# The judge read shot sizes as landscape crops and asked a 9:16 frame for what it cannot give ('remove the waist' on
# an over-the-shoulder CU, 'collarbones up', a head-to-toe two-shot called a WS). The blocking block states the
# scale computed for the frame's own aspect; the judge measures against it and never asks past it. A style words it
# for its aspect in qa_frame_scale.md (9:16 in vertical_9_16_generic, 16:9 in action_movie_16_9_wide); this is the
# aspect-neutral fallback.
FRAME_SCALE_RULE = (
    "SHOT SIZE: judge the scale by the Shot size and Bottom edge lines above, computed for this frame's aspect "
    "ratio: the frame's short side sets the scale. A render whose bottom edge falls at the stated body line has "
    "the right scale; fail it only when it ends clearly looser or tighter. Never ask for a crop tighter than that "
    "line, for people to fit closer than the frame allows, or for another camera position than the block gives.")


def drama_floor(config: dict | None) -> int:
    """config.json qa.drama_floor (a style or custom_prompts/ sets it), else DRAMA_FLOOR."""
    return int(((config or {}).get('qa') or {}).get('drama_floor', DRAMA_FLOOR))


# Lincor S2P8: a tight close-up for an ECU (collar, not chin) failed as [CRITICAL] with fidelity 6, and the re-render
# it forced was worse: image models hold a face-filling close-up, not a brow-to-chin crop in 16:9.
NEAR_SCALE = ("a close shot one step looser than asked, its bottom edge one body line lower and the face still "
              "filling the frame (a tight close-up at the collar for an extreme close-up at the chin, a "
              "medium close-up for a close-up), is one minor defect: it lowers fidelity and composition_match by "
              "one point and needs no refinement on its own.")

# unnamed people a scene's background_activity puts in frame: no head-count error (Amontillado's carnival street)
EXTRAS = 'the background extras a BGD line asks for'

CRITICAL_TAGGING = f"""## CRITICAL TAGGING
Prefix an artifact with "{CRITICAL_MARKER} " when it is one of these HARD-FAIL classes,
because they leave the numeric scores high and would otherwise pass the panel with broken geometry:
  - PERSPECTIVE / SCALE: the shot scale is not what was requested (WS instead of MS, CU instead
    of MS), judged for this frame's aspect ratio (a BLOCKING block's Shot size and Bottom edge lines
    win); a character or object is at the wrong relative size or distance; the camera position
    implies an impossible geometry. Not this class: {NEAR_SCALE}
  - CHARACTER PRESENCE: a character who should be in frame is completely absent; a character
    appears twice; the wrong number of people are present ({EXTRAS} not counted)
  - PROP PRESENCE: a required prop is missing; a prop is duplicated; an extra limb, duplicate
    weapon or duplicated object appears
  - ANATOMY / POSE: ask whether the pose is one a human body can hold in this place.
    Limbs: trace every visible arm and hand back to its own shoulder, every leg to its hip; an arm
    that cannot belong to that body (reaching backward or across from a torso turned away, longer
    than the other arm, joined at the wrong side), an elbow, wrist or knee bent past its joint.
    Rotation: head, shoulders, hips and legs must chain together; a head turned more than about
    90 degrees from the shoulders, shoulders square to the camera over hips and knees in profile,
    feet pointing against the knees, both hands on one side of a body that faces the other way.
    Surroundings: a hand or leg passing through a console, desk, chair or another body, a hand on
    something beyond arm's reach, a seated body with no seat under it or floating above it, a foot
    standing on nothing (floating is right where the Physics line or the blocking says weightless, water or space).
    {BODY_AS_CARD} That part drawn whole is this class; its absence is correct, never a defect.
  - FRAME INVENTORY: against a BLOCKING block's Frame inventory line (and its sketch): a listed
    standing object (a chair, a table, a door, a console) missing, duplicated or on another frame
    side; a seat listed empty drawn occupied; an extra seat; more or fewer people than its count
    ({EXTRAS} not counted).
    Furniture it does not list is not this class.
Write the artifact text so the class is obvious, e.g.
  "{CRITICAL_MARKER} wrong shot scale: rendered as a full-body Wide Shot (WS) instead of the requested Medium Shot (MS)"
  "{CRITICAL_MARKER} missing character: Character B is completely absent from the right foreground."
  "{CRITICAL_MARKER} frame inventory: the empty [operator-chairs] seat listed frame-left is missing; Meta sits in it."
When you tag an artifact {CRITICAL_MARKER}, set needs_refinement=true and write the fix (REPORT, THEN FIX).
"""

# A free 0-10 made the judge guess: fidelity 7 under a pass mark of 8 with no defect named and praise for reasoning.
# Each score now means a count of defects of a stated severity, so the score follows from the artifacts it lists.
SCORE_SCALE = """## SCORE SCALE
Score by counting the defects you list in artifacts, not by impression. Severities:
  minor     visible to a careful viewer, but the shot still says the same thing: a button, a strand of hair, a shade,
            a close shot one step looser than asked.
  major     the shot says something else, or someone reads as another person: a wrong hand, a missing or misplaced
            prop, a face off its reference, a wrong look, a wrong frame side or facing, tears the panel does not have.
  critical  a CRITICAL TAGGING class.
fidelity counts every defect; character_consistency only face, hair, build and wardrobe defects; composition_match
only shot scale, framing, camera and blocking defects. Each of them:
  10   no defect
  9    one minor
  8    two minor
  7    one major, or three minor
  5-6  one major and some minor, or two major
  3-4  one critical, or three major
  0-2  another shot altogether
A score below 10 names its defects in artifacts; with no artifacts the score is 10.
dramatic_intensity: count which of these the frame shows — conflict (a visible power struggle, threat or
confrontation), emotion (readable on a face or in a body), stakes (something visibly at stake: a weapon, a wound, a
document, a secret), staging (depth, a diagonal, a strong foreground or silhouette, not a flat line-up); the score
is 2 + 2 × that count. The criteria above say what each score covers; this scale says what its number means.
"""

# QA and developer in one call: a second call would need the same refs and description to understand the fix. The
# judge reports first, then fixes what it reported, in schema order; code still decides edit or re-render
# (editor.refine_plan). The fix used to be one free-text refinement_prompt for both, and the edit got praise.
QA_FIX_RULE = """## REPORT, THEN FIX
You are this panel's QA and its developer, in that order.
REPORT: the scores and the artifacts. Every point fidelity or character_consistency loses is an artifact; a score
under the pass mark with no artifacts names nothing to fix. Artifacts are numbered by their order, from 1.
FIX, written after the report with the same references and description in view, as an art supervisor's notes to
a retoucher: the fewest, simplest strokes that make the panel right.
- fix_action "edit" when every artifact can be fixed in this image while the camera stays and every person stays on
  their spot: one edit_instructions op per stroke (one stroke may fix several artifacts, list them all in `issues`),
  with the one target (its ref name when it has one), the frame region it is in now, `to` = the end state, concrete
  from the description (never "as described"; a size as a real thing of that size: "a cigarette pack"), and `ref` =
  the reference the retoucher copies its look from, '' when none. The strokes:
    flip     mirror one object or person in place ("flip the sofa and the woman on it to face the fireplace")
    turn     rotate in place: a head, a gaze, a body, a chair ("turn the woman's head to the man, profile to camera")
    move     a prop from one place or hand to another ("the knife from The-Man's left hand to his right")
    resize   a wrong-size object ("the lighter on the table to the size of a cigarette pack")
    dress    put on or take off wardrobe, as on its ref ("put the helmets with clear visors on both men")
    open / close   a door, a lid, a window ("close the front door, open the rear passenger door")
    replace  an object by its ref ("the silver object on the table by Janets-Lighter-Pistol")
    remove / add / recolor / fix   an extra thing, a missing thing, a wrong colour, a local defect (tears, a hand)
  Resolve what the changes imply. Example — artifact 1 "The-Man holds the Photographs in his right hand; the
  description puts them in his left hand at his hip", while his left hand holds the Letter:
    {"issues": [1], "op": "move", "target": "Photographs", "region": "right hand, frame-left",
     "to": "in The-Man's left hand at his hip", "ref": "Photographs"}
    {"issues": [1], "op": "move", "target": "Letter", "region": "left hand, frame-right",
     "to": "in The-Man's right hand at his side", "ref": ""}
- fix_action "regen" when any artifact is global — shot scale, framing, camera angle, a BLOCKING defect, a person who
  must stand somewhere else or change posture (stand, sit, kneel, lie). The re-render is a fresh image from the
  description: it never sees this panel, so a change to it means nothing there. `must` lists the frame it draws,
  one end state each, true of the new frame on its own ("Alisa sits in the rear-left seat, her own side window on
  frame-right, head and shoulders filling the frame"); never re-render, remove, move, replace, instead of, no
  longer, still: what is wrong here is in artifacts. `not_in_frame` names each person or thing drawn here that the
  frame must not show at all ("Ruslan-Vikontov", "the steering wheel"); one drawn in the wrong place or state is
  no absence: its right place goes in must. edit_instructions stays empty.
- fix_action "edit": must and not_in_frame stay empty.
- fix_action "none" when the panel passes.
"""

# The judge scored fidelity 7 under a pass mark of 8, listed nothing, set fix_action none and praised the panel: a
# fail with nothing to fix. The rule above did not stop it, so the contradiction is put to it once (critic).
UNEXPLAINED_QUESTION = """
## YOUR VERDICT NAMED NO DEFECT
You scored {scores}, under the pass mark {threshold}, and listed no artifacts, so nothing can be fixed. Your reasoning
was: "{reasoning}". Look at the panel again against the description and the references: list each defect that costs
those points as an artifact and write its fix, or, if there is none, score them {threshold} or higher.
"""


_GATING = ('fidelity', 'character_consistency', 'dramatic_intensity')


def _score(value) -> float | None:
    """None for a score the judge left out: 38 panels 'passed' on verdicts with no score at all, read as 10."""
    try:
        return score if math.isfinite(score := float(value)) else None
    except (TypeError, ValueError):
        return None


def unscored(result: dict, people: bool = True) -> list[str]:
    """The gating scores a verdict lacks: it judged nothing. Without people only fidelity gates."""
    if not isinstance(result, dict) or result.get('api_error') or result.get('shot_impossible'):
        return []
    return [k for k in _GATING[:None if people else 1] if _score(result.get(k)) is None]


def unexplained_scores(result: dict, threshold: int, people: bool = True) -> list[str]:
    """Fidelity or character consistency under the pass mark in a verdict that names no defect. Without people
    (`people` False) character consistency has nothing to measure."""
    if not isinstance(result, dict) or result.get('api_error') or result.get('shot_impossible') \
            or result.get('artifacts'):
        return []
    return [f'{k}={result.get(k)}' for k in ('fidelity', 'character_consistency')[:2 if people else 1]
            if (_score(result.get(k)) or 0) < threshold]


# An atmospheric panel (CRAB 8.1-8.2: surf and breakwaters under a voiceover) has nobody to match and no face or
# confrontation to count: the judge scored it character_consistency 7, drama 5 and the old 'can score 0' line failed
# such panels outright. The judge is told so, and neither score gates it.
NOBODY = ("## NOBODY IN FRAME\nThis panel shows no person: character_consistency is 10, nothing to match. Score "
          "dramatic_intensity as the scale says; an atmospheric panel is not failed for it. A person in the image is "
          "an EXTRAS defect.\n")


# A negated class ("no missing object") is a pass note, not a defect.
_CRITICAL_RE = re.compile(
    r"(?<!\bno )(?<!\bnot )(?<!\bnot a )(?:" + "|".join(map(re.escape, CRITICAL_ARTIFACT_PATTERNS)) + ")")


def is_critical_artifact(text: str) -> bool:
    """True if this artifact string is a hard failure."""
    if not text:
        return False
    low = text.lower()
    if CRITICAL_MARKER.lower() in low:
        return True
    return bool(_CRITICAL_RE.search(low))


def critical_artifacts(artifacts: Iterable[str] | None) -> list[str]:
    """Filter a judge's artifact list down to the hard-failure ones."""
    return [a for a in (artifacts or []) if is_critical_artifact(a)]


# Dramatic intensity fails a panel only when it is flat: an edit cannot add tension on demand, and asking for it
# regressed the framing (WWIMF S2P4: fidelity 7, no defects, drama 5 -> 'increase tension' -> shot-scale defect).
DRAMA_FLOOR = 5


def apply_score_gate(result: dict, threshold: int, floor: int = DRAMA_FLOOR, people: bool = True) -> dict:
    """needs_refinement from the scores, not the judge's say-so: the judge passed twelve panels at fidelity 7 under
    threshold 8 and failed one with the same scores and no defect (WWIMF S01E01). A fail the judge backs with a listed
    artifact (frontal trap, POV violation) stands; critical artifacts are added after this. Without people (NOBODY)
    only fidelity gates."""
    if not isinstance(result, dict) or result.get('api_error') or result.get('shot_impossible'):
        return result
    gates = zip(_GATING[:None if people else 1], (threshold, threshold, min(threshold, floor)))
    low = any((_score(result.get(k)) or 0) < least for k, least in gates)
    result['needs_refinement'] = low or bool(result.get('needs_refinement') and result.get('artifacts'))
    return result


def apply_critical_artifact_gate(result: dict) -> dict:
    """Promote critical artifacts to a hard needs_refinement=True. Mutates and returns `result`. The fix is the
    judge's or code's (editor.refine_plan, edit_correction, regen_brief): no prompt is written from artifacts here,
    since a re-render never sees the panel they describe ('Raise fidelity=4. Fix: … seated in the rear row …')."""
    if not isinstance(result, dict):
        return result
    # A description-level impossibility is not a rendering defect; the judge
    # already handles it (shot_impossible -> needs_refinement=False).
    if result.get("shot_impossible"):
        return result

    crit = critical_artifacts(result.get("artifacts"))
    if not crit:
        return result

    if not result.get("needs_refinement"):
        result["needs_refinement"] = True
        result["critical_artifacts"] = crit
        result.setdefault("reasoning", "")
        if result["reasoning"]:
            result["reasoning"] += (
                " | Critical geometry/presence defects forced a fail: "
                + "; ".join(crit))
        else:
            result["reasoning"] = (
                "Critical geometry/presence defects forced a fail: "
                + "; ".join(crit))
    else:
        result["critical_artifacts"] = crit
    return result


SEAT_QUESTION = (
    "SEATS SEEN: fill seats_seen with one entry per person listed above, read from the PANEL alone — not from this "
    "list: row = the row they sit in (front = the driver's row, by the windshield and dashboard; rear = behind the "
    "front seat backs; third = behind the rear row) or 'not visible'; window = the frame side of the side door window "
    "right beside their own seat (the window they could touch, not one across the cabin or behind another person), "
    "or 'not visible' for a middle seat or when that window is not in the panel; seat_faces = which way the seat they "
    "sit in faces, by the seat, not by where they look or turn: 'away' when the lens sees their seat's rear shell — a "
    "seatback pocket, a vent, a screen, a grab handle or a hard back panel on it — or their own backrest or headrest "
    "stands between them and the lens, nearer it than their shoulders; 'camera' when the lens sees their seat's "
    "cushion top and the padded backrest face they lean on, the backrest behind them, farther from the lens than "
    "their shoulders; or 'not visible'. A person sitting sideways or twisted still sits in a seat that faces one way: "
    "read the seat; head = what of their head the lens sees, by the eyes, not by "
    "where the body points: 'face' when both eyes show, 'profile' when one eye shows and the nose is in silhouette, "
    "'back' when no eye shows (the back of the head, or the back three-quarter with only an ear and a cheek line), or "
    "'not visible'. Two people side by side on one seat cushion share a row.\n")


class SeatTruth(NamedTuple):
    """One seated person as the car blocking has them (car_prompt.seat_truth)."""
    row: str
    window: str = ''
    faces: str = ''
    heads: tuple = ()  # blocking.HEAD_VIEWS the judge may read the head as; () = not checked
    head: str = ''     # the block's head text: 'three-quarter from behind, turned to frame-right'


_HEAD_SEES = {'face': 'both eyes show', 'profile': 'one eye shows, the nose in silhouette',
              'back': 'no eye shows: the back of the head, an ear and a cheek line at most'}


def apply_seat_gate(result: dict, truth: dict[str, tuple]) -> dict:
    """A person the judge saw in another row, or beside a window on the other frame side, than the car blocking seats
    them is a CRITICAL BLOCKING artifact (truth: car_prompt.seat_truth; a '' side is not checked). The judge
    scored 9/9 Ruslan beside Alisa on the rear bench while the blocking had him in front (Billionaire S2P1), and 10
    Ruslan in the driver's seat, his window on frame-left, for the front passenger with his on frame-right
    (Billionaire-fresh S1P2), and 9-10 the front seats drawn reversed, backs to a camera they face (S1P4, S1P8),
    and 9 Ruslan's face in profile where the block turned his head three-quarter from behind (S1P4): asked what it
    sees, code compares. Each wrong person also gets their seat and head as the re-render's end state (must)."""
    if not truth or not isinstance(result, dict) or result.get('api_error'):
        return result
    want = {name.lower(): (name, SeatTruth(*seat)) for name, seat in truth.items()}
    wrong, seated = [], []
    for seen in result.get('seats_seen') or []:
        if not isinstance(seen, dict) or not (hit := want.get(str(seen.get('name') or '').strip().lower())):
            continue
        name, t = hit
        issue = ''
        if seen.get('row') not in (t.row, 'not visible', None):
            issue = f"{name} sits in the {seen['row']} row; the blocking seats them in the {t.row} row."
        elif t.window and seen.get('window') not in (t.window, 'not visible', None):
            issue = (f"{name}'s own side window is on {seen['window']}; the blocking seats them by the window on "
                     f"{t.window}: they sit on the wrong side of the car.")
        elif t.faces and seen.get('seat_faces') not in (t.faces, 'not visible', None):
            part = {'camera': 'front', 'away': 'back'}
            issue = (f"{name}'s seat shows its {part[seen['seat_faces']]} to the camera; every seat faces the hood, so "
                     f"here its {part[t.faces]} does: the seat is drawn reversed, and they sit facing the wrong way.")
        if issue:
            wrong.append(f'{CRITICAL_MARKER} BLOCKING: {issue}')
            seated.append(seat_line(name, t.row, t.window, t.faces))
        if t.heads and seen.get('head') in _HEAD_SEES and seen['head'] not in t.heads:
            want_view = t.heads[-1] if seen['head'] == 'face' else t.heads[0]  # the nearest view the head may show
            wrong.append(f"{CRITICAL_MARKER} BLOCKING: the lens sees {name}'s {seen['head']} "
                         f"({_HEAD_SEES[seen['head']]}); the blocking turns their head {t.head}, so "
                         f"{_HEAD_SEES[want_view]}.")
            seated.append(f"{name}'s head: {t.head}; {_HEAD_SEES[want_view]}.")
    seen_names = {str(s.get('name') or '').strip().lower() for s in result.get('seats_seen') or [] if isinstance(s, dict)}
    if missing := [name for key, (name, _) in want.items() if key not in seen_names]:
        logger.warning(f"  ⚠️  seat check: the judge reported no seat for {', '.join(missing)}: not checked")
    result['artifacts'] = [*(result.get('artifacts') or []), *wrong]
    # the re-render's end state, from the blocking: the judge's own fix was 'seat Alisa so that her door appears…'
    result['must'] = [*seated, *(result.get('must') or [])]
    return result


def seat_line(name: str, row: str, window: str, faces: str) -> str:
    """One seat as an end state of the frame: 'Alisa sits in the rear row, her own side window on frame-right, in a
    seat facing the camera (every seat faces the hood).'"""
    return (f"{name} sits in the {row} row" + (f", their own side window on {window}" if window else '')
            + (f", in a seat facing {'the camera' if faces == 'camera' else 'away from the camera'} (every seat "
               "faces the hood)" if faces else '') + '.')
