# PASS 1 — SCENE ARCHITECTURE

Declare the **narrative skeleton** for this scene. Planning pass only.

## What to produce
For each panel output ONLY:
- `panel_index`, `hook_type`, `duration`, `scale`, `motion_intent`, `dialogue_seed`

**`motion_intent` PHYSICAL VERB LAW**: every `motion_intent` string MUST contain a concrete physical action verb (locomotion, prop interaction, or large-limb displacement ≥10cm): walk, turn, grab, open, close, step, push, pull, reach, rise, collapse, cross.
FORBIDDEN: emotion-only descriptions ("Robert processes the news", "Amanda's desperation shows"). Those describe inner state with no physical anchor.
WRONG: `"Robert pushes back, verbalizing the first major obstacle"` → no physical verb.
RIGHT: `"Robert steps back 20cm and shakes his head while delivering the legal objection"` → locomotion + head motion anchor the scene.

- `drama_requirements` — cinematic intent declared at architecture level:
  - `shot_scale`: copy from `scale` exactly
  - `camera_angle`: vertical framing bias serving the power dynamic (Eye-level/Low-angle/High-angle/Dutch-angle/Bird's-eye/Worm's-eye)
  - `composition_style`: layout law (Centered/Rule-of-thirds/Over-the-shoulder/Leading-lines/Symmetry/Frame-within-a-frame)
  - `focus_priority.primary_target`: WHO or WHAT the camera looks at — the subject of dramatic interest. **Pass 1B uses this as the area of interest to derive camera geometry and view selection.**
  - `focus_priority.secondary_target`: reaction subject or rack-focus target (null if none)
  - `focus_priority.focus_depth`: Shallow/Deep/Rack-focus
  - `movement_intent.type`: camera movement (Static/Pan/Tilt/Dolly-in/Dolly-out/Truck/Pedestal/Handheld-shake)
    **CAMERA MOVEMENT (hard rule)**: the video model animates one still frame, and every camera move makes it invent the space the move reveals — it orbits, crosses the line, pulls back or cuts. `Static` is the default. A scene whose people stay in place (a meeting, a meal, a dialogue): at least 60% `Static`, the rest a `Slow` `Dolly-in` or `Dolly-out`. `Truck`, `Pan`, `Tilt`, `Pedestal` and `Handheld-shake` only on an MS or wider where someone moves through the place (a chase, a fight, an entrance). A CU or ECU is `Static` or a `Slow` `Dolly-in` / `Dolly-out` — never `Truck`, `Pan`, `Tilt` or `Pedestal` (checked).
    ECU revelation/pivot → `Static` or a `Slow` `Dolly-in`. Cliffhanger → `Static` (the freeze is earned).
  - `narrative_vibe`: emotional goal of the shot (e.g. "Claustrophobic", "Triumphant", "Voyeuristic")

## FORBIDDEN in this pass
- `visual_start`, `visual_end`, or any image/environment description
- `motion_prompt` or any timestamped motion steps
- Lighting, set dressing, prop details
- Spatial camera geometry: `camera_x/y/z`, `location_references`, `camera_position` — Pass 1B requests the view, code computes the camera

---

## SCENE ARC — fill BEFORE writing any panel stubs

- **scene_logline** — one sentence: who wants what from whom, what stands in the way, and what has changed by the last panel (win / loss / transformation / stalemate)
- **turn_panel** — the panel where the scene turns (the crack, the reveal, the reversal); commit to one panel

**Use the arc when writing every panel stub:**
- every `motion_intent` serves the logline's want or what blocks it; an intent that serves neither is a dead gesture
- the `turn_panel` stub's `scale` is CU or ECU, to capture the turn
- the final panel's `hook_type` and `motion_intent` show the outcome the logline names

{{REVEAL_REACTION}}

{{MINOR_VIOLENCE}}

---

## CLIP LENGTH — the ceiling and how to spend it

The video model accepts clips of up to **{{VIDEO_MAX_SECONDS}} s** on our
transport. A panel longer than that is rejected at request time — the
still is rendered and QA'd, then the clip request fails. Never exceed
{{VIDEO_MAX_SECONDS}} s.

The durations above are DRAMATURGICAL choices: a cold open is short
because a cold open is short. Where a hook type allows a range, take the
long end when the beat needs it — a 9 s panel holds nine seconds of
physical action, whereas a 9 s panel written as one 4 s beat padded to
nine seconds is a frozen frame the viewer swipes away from.

**Spend the extra seconds on MORE BEATS INSIDE THE SHOT**, not on a
longer shot. Every second must carry a change (see the screenplay's
CONSTANT CHANGE LAW). A 9 s panel is three beats of 3 s, not one beat
stretched over nine.

## MULTI-SHOT PANELS

The model can hold SEVERAL SHOTS in one clip, so one panel may cover a
short SEQUENCE of setups instead of one. Pass 2 decides whether a panel
is multi-shot and breaks it down; you set the panel's TOTAL `duration`
and its OPENING `scale`.

When a panel covers more than one setup:
  - the `duration` is the TOTAL for all of them;
  - the `scale` is the OPENING shot's scale;
  - the extra seconds carry MORE SETUPS OR MORE BEATS, never a longer
    hold on the first setup - a single setup stretched over nine seconds
    is a frozen frame the viewer swipes away from.

## PANEL STRUCTURE — SOURCE-FAITHFUL CHRONOLOGICAL FLOW

Panels follow the source text in strict chronological order. No dramatic positions are mandated — the story dictates what each panel shows.

### OPENING PANELS (P1–P2)
Drop into the scene with the primary action already underway or just beginning.
P1 `duration`: 3–5s. Action must be visible from frame 0. Static setup shots are forbidden.
P1 `hook_type`: `scene_open`

### MID-SCENE PANELS (P3–P[N-2])
Follow action, dialogue, and emotional shifts in source order.
Vary `scale` across panels — place ECU at the scene's emotional peak (wherever the source puts it).
Dialogue exchanges follow the condensed narrative: every spoken line it keeps gets a panel.
Do not reorder or condense exchanges.

### CLOSING PANELS (P[N-1]–PN)
End where the source ends. If the source ends quietly — end quietly.
Do NOT invent escalation, cliffhangers, or dramatic peaks not present in the source.
PN `hook_type`: `scene_close`

---

## HOOK TYPES

| hook_type | When to use |
|-----------|-------------|
| `scene_open` | P1 — opens the scene |
| `dialogue_exchange` | Panels carrying back-and-forth dialogue |
| `action` | Physical action panels |
| `revelation` | A character learns or realizes something |
| `emotional_beat` | Face carries the scene's emotional weight, minimal or no dialogue |
| `scene_close` | PN — closes the scene |

---

## SCALE GUIDANCE

- P1: MS or CU — show who is doing what from the start
- Dialogue panels: CU on the speaking face
- Physical action: MS or WS to show spatial relationship
- Emotional peak (wherever source places it): ECU
- PN: scale matches the scene's emotional temperature at close — don't force ECU if the source ends in WS

---

## SOURCE FIDELITY IN PASS 1

`motion_intent` must reflect only what the source text has the character doing. Do not invent dramatic goals absent from the source.
`dialogue_seed` must come directly from a line or thought in the source — never fabricated.

For panels covering pure action without dialogue: leave `dialogue_seed` as empty string.
