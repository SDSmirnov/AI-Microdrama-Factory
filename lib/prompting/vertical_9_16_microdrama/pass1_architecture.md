# PASS 1 — SCENE ARCHITECTURE

Declare the **narrative skeleton** for this scene. This is a planning pass only.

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

## 9-PANEL MICRO-ACT STRUCTURE

(TRANSITION episodes override this entirely — see episode_type block. All panels are environmental.)

- **P1 — cold_open** `duration ≤4s (hard cap)`: Drop INTO ongoing action. Something is already 50%+ complete at frame 0.
  Choose hook archetype: `cold_open/status_reversal` | `cold_open/impossible_situation` | `cold_open/hidden_identity` | `cold_open/ticking_clock` | `cold_open/revelation`
  FORBIDDEN: character sitting/standing/looking without active conflict; setup poses; anticipation poses.

- **P2 — verbal_hook** `duration ≤4s (hard cap)`: Central conflict stated in ≤8 words — ultimatum, threat, confession, or challenge. CU on speaker. NOT exposition — dialogue names stakes mid-confrontation.
  FORBIDDEN: character entering frame; turning to camera; setup before the line.

- **P3 — escalation** `duration 4–5s`: First pressure or obstacle. Self-contained power-dynamic image: power, primary emotion, and stake object readable without P1–P2 context.

- **P4 — emotional_capture** `duration 6–{{VIDEO_MAX_SECONDS}}s`: Point of no return — action, revelation, or commitment that makes finishing the episode feel necessary. Escalates from P3 in emotional temperature, not just plot.

- **P5 — crystallization** `duration 6–{{VIDEO_MAX_SECONDS}}s`: Stakes become visceral and irreversible. STRONGEST THUMBNAIL: CU/ECU face, recognizable ambiguous emotion, no key subject in text-overlay zone.

- **P6 — confrontation** `duration 6–{{VIDEO_MAX_SECONDS}}s`: Peak conflict, ECU on face.

- **P7 — pivot** `duration 3–4s`: ECU reaction at maximum pressure, before the twist. NO dialogue — `dialogue_seed` must be voiceover inner monologue of 4–5 words only. Hard failure if empty or >5 words.

- **P8 — twist** `duration 6–{{VIDEO_MAX_SECONDS}}s`: One fact changes everything.

- **P9 — intermediate episodes: tension_peak**: Maximum escalation, no resolution. Protagonist at peak pressure — threat is closest, choice is seconds away. `dialogue_seed` must be 4–5-word inner monologue voiceover: the held thought before the next episode's response.
- **P9 — final episode: cliffhanger**: RESPONSE PRESSURE FREEZE — protagonist has just received a devastating action, revelation, or demand. Freeze at the moment BEFORE their response. NEVER freeze on a revelation itself (satisfies the viewer) — freeze on the protagonist's face as they absorb it.
  SERIES THUMBNAIL: the final frame of `visual_end` is the series unlock card. Requirements: (1) protagonist face in CU/ECU — ambiguous emotion, readable as either fear OR determination; (2) a stake object visible in frame; (3) no key subject in bottom 20% text zone.
  Choose (rotate — never repeat same type twice in a row across series): `cliffhanger/response_freeze` | `cliffhanger/revelation` | `cliffhanger/emotional_rupture` | `cliffhanger/interrupted_action`

---

## SCALE GUIDANCE PER HOOK TYPE

| hook_type | default scale |
|-----------|---------------|
| cold_open | MS or CU (action in progress) |
| verbal_hook | CU (speaker's face) |
| escalation | MS (power dynamic + stake object readable) |
| emotional_capture | CU or MS |
| crystallization | CU or ECU (thumbnail quality) |
| confrontation | ECU |
| pivot | ECU |
| twist | CU or ECU |
| tension_peak / cliffhanger | ECU |

For 4–6 panel scenes: compress arc — P1=cold_open, P2=verbal_hook, middle panels=escalation/confrontation, penultimate=pivot/twist, final=tension_peak/cliffhanger.
