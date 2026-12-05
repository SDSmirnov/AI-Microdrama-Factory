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
import re
from typing import Iterable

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


CRITICAL_TAGGING = f"""## CRITICAL TAGGING
Prefix an artifact with "{CRITICAL_MARKER} " when it is one of these HARD-FAIL classes,
because they leave the numeric scores high and would otherwise pass the panel with broken geometry:
  - PERSPECTIVE / SCALE: the shot scale is not what was requested (WS instead of MS, CU instead
    of MS), judged for this frame's aspect ratio (a BLOCKING block's Shot size and Bottom edge lines
    win); a character or object is at the wrong relative size or distance; the camera position
    implies an impossible geometry
  - CHARACTER PRESENCE: a character who should be in frame is completely absent; a character
    appears twice; the wrong number of people are present
  - PROP PRESENCE: a required prop is missing; a prop is duplicated; an extra limb, duplicate
    weapon or duplicated object appears
Write the artifact text so the class is obvious, e.g.
  "{CRITICAL_MARKER} wrong shot scale: rendered as a full-body Wide Shot (WS) instead of the requested Medium Shot (MS)"
  "{CRITICAL_MARKER} missing character: Character B is completely absent from the right foreground."
When you tag an artifact {CRITICAL_MARKER}, set needs_refinement=true and write a
refinement_prompt that says exactly what to change.
"""

# A free 0-10 made the judge guess: fidelity 7 under a pass mark of 8 with no defect named and praise for reasoning.
# Each score now means a count of defects of a stated severity, so the score follows from the artifacts it lists.
SCORE_SCALE = """## SCORE SCALE
Score by counting the defects you list in artifacts, not by impression. Severities:
  minor     visible to a careful viewer, but the shot still says the same thing: a button, a strand of hair, a shade.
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
  must stand somewhere else or change posture (stand, sit, kneel, lie): refinement_prompt lists what the re-render
  MUST enforce, one concrete statement each from the description. edit_instructions stays empty.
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


def _score(value) -> float:
    try:
        return float(value if value is not None else 10)
    except (TypeError, ValueError):
        return 10.0


def unexplained_scores(result: dict, threshold: int) -> list[str]:
    """Fidelity or character consistency under the pass mark in a verdict that names no defect."""
    if not isinstance(result, dict) or result.get('api_error') or result.get('shot_impossible') \
            or result.get('artifacts'):
        return []
    return [f'{k}={result.get(k)}' for k in ('fidelity', 'character_consistency') if _score(result.get(k)) < threshold]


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


def apply_score_gate(result: dict, threshold: int, floor: int = DRAMA_FLOOR) -> dict:
    """needs_refinement from the scores, not the judge's say-so: the judge passed twelve panels at fidelity 7 under
    threshold 8 and failed one with the same scores and no defect (WWIMF S01E01). A fail the judge backs with a listed
    artifact (frontal trap, POV violation) stands; critical artifacts are added after this."""
    if not isinstance(result, dict) or result.get('api_error') or result.get('shot_impossible'):
        return result

    def score(key: str) -> float:
        try:
            return float(result.get(key, 10))
        except (TypeError, ValueError):
            return 10.0

    low = [f'{k}={result.get(k)}' for k, floor in (('fidelity', threshold), ('character_consistency', threshold),
                                                   ('dramatic_intensity', min(threshold, floor)))
           if score(k) < floor]
    result['needs_refinement'] = bool(low) or bool(result.get('needs_refinement') and result.get('artifacts'))
    if low and not (result.get('refinement_prompt') or '').strip():
        # the defects, never the reasoning: it praised the panel it failed ('aligns well with blocking, characters,
        # wardrobe'). With none named the prompt stays empty, and refine_plan re-renders instead of editing.
        if fix := '; '.join(map(str, result.get('artifacts') or [])):
            result['refinement_prompt'] = f"Raise {', '.join(low)}. Fix: {fix}"
    return result


def apply_critical_artifact_gate(result: dict) -> dict:
    """Promote critical artifacts to a hard needs_refinement=True.

    Mutates and returns `result`. If the panel was already flagged, nothing
    changes. If the panel passed but carries a critical artifact, it is
    failed and a refinement prompt is synthesised from the artifact text
    (the judge's own refinement_prompt is kept when it exists, because it
    is more specific).
    """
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
        prompt = (result.get("refinement_prompt") or "").strip()
        if not prompt:
            result["refinement_prompt"] = (
                "Fix these defects: " + "; ".join(crit))
        else:
            result["refinement_prompt"] = prompt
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
