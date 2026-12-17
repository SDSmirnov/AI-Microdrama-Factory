# PASS 2 — VISUAL STATICS

Generate `visual_start`, `visual_end`, `lights_and_camera`, and `references` for each panel.
Input: panel state from Pass 1A + panel skeleton (scale, motion_intent) from Pass 1.

---

## SCENE MASTER — declare FIRST, before writing any panel

Generate `camera_master` and `lighting_master` at the response root before the panels array.

**camera_master** — one sentence: dominant lens (mm), angle bias, primary lighting condition shared by ALL panels as their baseline.
Example: "85mm CU bias, eye-level, harsh midday daylight from panoramic windows, deep shadows on the image-right wall."

**lighting_master** — one sentence: key light direction/color/quality, fill ratio, any visible practicals. ALL panels inherit this DNA.
LIGHTING CONTINUITY CONTRACT: every panel's `lights_and_camera` must remain within this baseline.
Acceptable deviations: practical lamp switched on/off, character blocks the key light, candle flickers.
HARD FAILURE: inventing a new time-of-day, new key-light source, or atmospheric condition (twilight, storm, golden hour) not present in `visual_continuity_rules`.
When a panel deviates for dramatic effect, flag it explicitly in `lights_and_camera`: "deviation from master: snap to 24mm wide for panic effect, then return to established 85mm CU".

## What to produce
- `visual_start` — structured attribute record in MANDATORY FORMAT below. TIMING: freeze-frame JUST BEFORE motion begins.
- `visual_end` — structured attribute record in MANDATORY FORMAT below. State AFTER motion completes; ≥2 attribute values MUST differ from visual_start.

{{JUST_BEFORE}}

- `lights_and_camera` — shot scale, angle, lens, lighting
- `references[]` — character/prop slugs physically visible in this panel
- `location_references[]` — location view slug matching camera direction (copy from CAMERA PLACEMENT when available)
- `camera_position` — textual landmark name (copy from CAMERA PLACEMENT when available)
- `camera_x`, `camera_y`, `camera_z` — only when CAMERA PLACEMENT is absent (no anchor data); code computes them otherwise
- `text_safe_composition` — true when key subjects are in middle 65% of frame height
- `panel_type` — always "narrative"

**Consumed from upstream — do NOT recompute:**
- `drama_requirements` — already declared in Pass 1; injected via DRAMA REQUIREMENTS block below. Copy verbatim into output if schema requires it; never override.
- Camera placement (`location_references`, `camera_position`, `visual_disposition`) — computed by code when anchors are present (CAMERA PLACEMENT).

## MULTI-SHOT PANELS (optional) — `shots`

The video model can hold SEVERAL SHOTS inside ONE generated clip. A panel
may therefore describe a short SEQUENCE of shots instead of one setup.

  "shots": [
    {"scale": "MS", "duration": 3, "description": "Lin pushes the door open and steps into the corridor", "camera": "locked off"},
    {"scale": "CU", "duration": 3, "description": "his face as he sees the figure at the far end", "camera": "slow push in"}
  ]

RULES:
  - The shot durations MUST sum to the panel `duration` (from Pass 1),
    and that total MUST be ≤ {{VIDEO_MAX_SECONDS}} s — the video model
    rejects a longer clip.
  - Each `description` must be INDEPENDENTLY FILMABLE — the model will cut
    between shots, so each one needs its own subject, action and framing.
  - Identity, wardrobe, location and lighting must stay IDENTICAL across
    the shots. A shot that changes the room is a separate panel.
  - `visual_start` still describes the FIRST shot only — it is the frame
    the pipeline renders and the QA judge scores.
  - Leave `shots` EMPTY for a normal single-shot panel. That is the default
    and the safe choice: a multi-shot clip is only as good as its weakest
    shot, and it cannot be re-rendered without redoing the whole clip.

---

## FORBIDDEN in this pass
- `motion_prompt` or timestamped motion steps
- Dialogue, voiceover, audio content
- Fluids on skin: tears, sweat, a glistening sheen, breath vapour, saliva — renders cannot draw them; write the body mechanics instead (jaw clenches, chin trembles, nostrils flare)

---

## MANDATORY FORMAT — VISUAL_START AND VISUAL_END

`visual_start` and `visual_end` are structured attribute records, NOT prose. Write each field as a sequence of labeled lines in the order below. No narrative sentences, no connecting prose between lines. After the last line — nothing else.

**Required line structure:**

```
[SCALE] [LENS]mm [ANGLE] cam@[CAMERA_POSITION_ANCHOR]
[ACTOR_NAME]: frame-[LEFT|CENTER|RIGHT] [FG|MG|BG], [PROFILE]→gaze:[GAZE_TARGET],chest->[CHEST_TARGET],head->[HEAD_TARGET], [POSE], [BODY_DETAIL_1], [BODY_DETAIL_2 or omit]
... (one ACTOR line per in_frame=true actor)
BG: [NAMED_WALL or SURFACE], [ELEMENT_1] [sharp|soft|heavy-bokeh], [ELEMENT_2 or —]
BGD: [DENSITY] [CROWD_TYPE], [DEPTH_PLANE], heavy-bokeh   ← MANDATORY in EVERY MS/MWS/WS/XWS panel when BACKGROUND ACTIVITY block is present; OMIT at ECU/CU/Macro; missing BGD = checklist failure
LIGHT: [KEY_DIRECTION], [QUALITY], [COLOR_TEMP], fill 1:[N]
PROP: [SLUG] at [ANCHOR_or_BODY_PART], [STATE]   ← include only for stake objects or prop state changes
CONTEXT: [≤15 words — scene-specific visual fact not encodable above]  ← omit if not needed
```

**Vocabulary constraints — only these tokens allowed per slot:**

| Slot | Valid tokens |
|---|---|
| SCALE | `ECU` `CU` `MCU` `MS` `MWS` `WS` `XWS` |
| ANGLE | `eye-level` `low-angle` `high-angle` `dutch-tilt` `overhead` |
| DEPTH | `FG` (≤1.5 m) `MG` (1.5–4 m) `BG` (>4 m) |
| PROFILE | `FRONTAL` `3Q-FRONT` `SIDE` `3Q-REAR` `BACK` |
| POSE | `standing` `seated` `crouched` `prone` `leaning` `kneeling` `half-risen` `perched` |
| FOCUS | `sharp` `soft` `heavy-bokeh` |
| QUALITY | `hard` `soft` `diffuse` `rim` `flat` |
| COLOR_TEMP | `warm` (≈3000 K) `neutral` (≈5500 K) `cold` (≈7000 K) or exact K value |

PROFILE is derived from camera direction and actor position with respect to actor body and head rotation.
Example:
- actor is by far wall, camera at the doorway, actor looks at the doorway -> PROFILE: 3Q-FRONT or FRONTAL
- actor in the doorway, camera at the doorway, actor comes in and looks inside the room -> PROFILE: 3Q-REAR or BACK

**GAZE_TARGET** — named anchor slug, canonical person name, or `lens(DIRECT-ADDRESS)`. Never blank or vague ("ahead", "nowhere", "distance").

**BODY_DETAIL** — encode ALL emotional/physical state as anatomy + measurement. Forbidden vocabulary:
- FORBIDDEN adjectives: `tense`, `nervous`, `determined`, `cold`, `afraid`, `calculating`, `intense`, `anxious` — any term describing internal psychological state
- FORBIDDEN metaphors: `"iron grip"`, `"frozen in place"`, `"crumbles"`, `"walls closing in"`, `"eyes burning"` — figurative language of any kind
- REQUIRED format: body part + position + optional measurement — `"right hand grips table-edge, knuckles white"`, `"chin dropped 15° below neutral, gaze fixed on desk surface"`, `"left shoulder raised 3 cm, arms crossed self-hug"`, `"jaw slightly open, lower lip retracted"`, `"spine pressed flat to entrance-door"`, `"weight on right foot, left heel raised 1 cm"`

**visual_end additional rules:**
- ACTOR BODY_DETAIL must differ from visual_start in ≥2 lines (any combination of actor / BG / PROP lines)
- At least one BODY_DETAIL or PROP line must describe an incomplete or unstable position: `"right hand 2 cm from door handle, not yet touching"`, `"glass at table-edge, tipped 15°"`, `"arm raised to shoulder height, hand open"` — the action is NOT done
- NEVER write `"settles"`, `"relaxes"`, `"resolves"`, `"the action is done"` in visual_end — it must be MORE precarious, not resolved

**HARD FAILURES:**
- Any narrative sentence not tagged with a labeled line prefix (`BG:`, `LIGHT:`, `PROP:`, `CONTEXT:`)
- Any slot containing a psychological-state adjective or metaphor
- visual_end with all ACTOR + BG values identical to visual_start
- ACTOR line for an `in_frame=false` actor; missing ACTOR line for any `in_frame=true` actor (GEOMETRY-FREE panels: for anyone the BLOCKING draws / marks "do not draw")
- Missing BG line or LIGHT line

---

## GEOMETRY-FREE FORMAT — panels the BLOCKING block marks GEOMETRY-FREE

Code computed the camera and the frame for these panels and writes their header line itself; the render reads
frame side, depth, distance, size and facing from the block. Write only what the block cannot know: look,
expression and action.

```
[ACTOR_NAME]: [POSE], gaze:[GAZE_TARGET], [BODY_DETAIL_1], [BODY_DETAIL_2 or omit]
... (one ACTOR line per person the BLOCKING draws; none for a person it marks "do not draw")
BG: [NAMED_WALL or SURFACE], [ELEMENT_1] [sharp|soft|heavy-bokeh], [ELEMENT_2 or —]
BGD: … (same rule as MANDATORY FORMAT)
LIGHT: [KEY_DIRECTION], [QUALITY], [COLOR_TEMP], fill 1:[N]
PROP: [SLUG] at [ANCHOR_or_BODY_PART], [STATE]
CONTEXT: [≤15 words]
```

FORBIDDEN on these panels: the `[SCALE] [LENS]mm [ANGLE] cam@[ANCHOR]` header, `frame-left` / `frame-center` /
`frame-right`, `FG` / `MG` / `BG` depth tokens on ACTOR lines, PROFILE tokens, metres from the lens, millimetres.
Every other rule of this pass (BODY_DETAIL vocabulary, visual_end differences, BG and LIGHT lines) applies.
STEPS 1–3 below apply only to panels the BLOCKING block does not list.

---

## visual_start IS A CAMERA PROJECTION

`visual_start` is not a free description — it is the `complete_disposition` from Pass 1A
**projected through the camera** at the declared `scale` and angle.

Projection rules:
1. Take the actor positions from `state.actors` — translate to frame-space using ANCHOR-TO-FRAME-SPACE PROJECTION below
2. Apply `drama_requirements.shot_scale` — determine what fits in frame at that scale
3. Apply `drama_requirements.camera_angle` — determine what is above/below lens
4. Apply `drama_requirements.focus_priority` — what is sharp vs. bokeh
5. Add lighting from `lights_and_camera`

RESULT: every element in `visual_start` must be derivable from the state + camera — no invented details.

### ANCHOR-TO-FRAME-SPACE PROJECTION — mandatory when ROOM ANCHOR POINTS are provided

**PRECEDENCE:** code already projected every panel listed in the BLOCKING block and fixed every camera in CAMERA PLACEMENT. GEOMETRY-FREE panels get no frame geometry from you at all (GEOMETRY-FREE FORMAT above); vehicle panels copy the frame sides, depth, facing and camera exactly as given. Do NOT recompute either with STEP 1 / 1B — your result would contradict the render. Apply STEP 1 / 1B only to panels the BLOCKING block does not list.

Each panel is rendered independently with zero memory of prior panels. Frame positions must be
computed from anchor coordinates every time — never assumed from context.

**STEP 1 — Assign camera coordinates and determine orientation.**

All anchor coordinates are normalized [0,1] fractions:
  X=0 = image-left wall (as seen in View-From-Entrance image), X=1 = image-right wall.
  Y=0 = entrance wall, Y=1 = far wall. Center = (0.5, 0.5).

**Assign camera_x / camera_y / camera_z** by looking up `camera_position` in `anchor_points.objects[]`
then `anchor_points.zones[]`, reading the anchor's (x, y), and adjusting for "near / beside" offsets.
If the camera position is not on a wall (center-room or floating), use the anchor's coordinates directly.
Set camera_z: 0.55 = standing eye-level; 0.45 = seated; 0.18 = ground; 0.80 = overhead crane.

Identify which wall the camera is on from camera_x / camera_y:
- camera_y ≤ 0.15 → **Entrance axis** (looking toward far wall)
- camera_y ≥ 0.85 → **Far-wall axis** (looking toward entrance)
- camera_x ≤ 0.15 → **Image-left-wall axis** (looking right)
- camera_x ≥ 0.85 → **Image-right-wall axis** (looking left)
- otherwise → **Center-room** (see below)

Confirm with `location_references` when ambiguous:
`View-From-Entrance` / `View-Primary` → Entrance axis.
`View-To-Entrance` / `View-Opposite` → Far-wall axis. Vehicle interiors take their frame sides from the VEHICLE BLOCKING block, not from this table.

Apply the matching projection rule (center band = [0.35, 0.65] on the lateral axis):

| Camera axis | Lateral variable | frame-LEFT | frame-RIGHT | Depth (foreground → background) |
|---|---|---|---|---|
| **Entrance** (y≈0, looking toward y=1) | x | x < 0.35 | x > 0.65 | low Y → high Y |
| **Far-wall** (y≈1, looking toward y=0) | 1 − x | x > 0.65 | x < 0.35 | high Y → low Y |
| **Image-left-wall** (x≈0, looking toward x=1) | 1 − y | y > 0.65 | y < 0.35 | low X → high X |
| **Image-right-wall** (x≈1, looking toward x=0) | y | y < 0.35 | y > 0.65 | high X → low X |
| **Center-room** | determined by character's `chest_direction` | toward lower x or y | toward higher x or y | by distance |

**STEP 1B — PROFILE token derivation (mandatory for every in_frame actor).**

`camera_direction` = the direction the camera faces. Derive it from `location_references` (or from `camera_direction` if provided in CAMERA PLACEMENT):

| location_references suffix | camera_direction |
|---|---|
| `View-From-Entrance` / `View-Center-To-Far` / `View-By-Far-Wall` / `View-Primary` | **toward far wall** (camera at y≈0, looking toward y=1) |
| `View-To-Entrance` / `View-Center-To-Entrance` / `View-By-Entrance` / `View-Opposite` | **toward entrance** (camera at y≈1, looking toward y=0) |
| `View-From-Left-Wall` / `View-Center-To-Right` | **toward right wall** (camera at x≈0 or center, looking toward x=1) |
| `View-From-Right-Wall` / `View-Center-To-Left` | **toward left wall** (camera at x≈1 or center, looking toward x=0) |

For each actor, compare `actor.chest_direction` with `camera_direction`:

| chest_direction vs camera_direction | PROFILE |
|---|---|
| Same direction (both toward far wall, or both toward entrance, etc.) | `BACK` |
| ~45° off camera direction (oblique, same general hemisphere) | `3Q-REAR` |
| ~90° off camera direction (perpendicular / lateral) | `SIDE` |
| ~135° off camera direction (oblique, facing-camera hemisphere) | `3Q-FRONT` |
| Opposite direction (actor faces toward the camera position) | `FRONTAL` |

**CRITICAL EXAMPLES — apply mechanically:**
- Camera: `View-From-Entrance` (toward far wall). Actor chest: "toward [modular-sofa]" (sofa is mid-room, deeper than actor) → chest points toward y>actor.y → **same direction as camera** → `BACK`
- Camera: `View-From-Entrance` (toward far wall). Actor chest: "toward [entrance-doorway]" (entrance is y≈0, same wall as camera) → chest points toward camera → `FRONTAL`
- Camera: `View-To-Entrance` (toward entrance). Actor chest: "toward Alisa" where Alisa is at entrance → chest faces entrance = same direction as camera → `BACK`
- Camera: `View-From-Entrance` (toward far wall). Actor chest: "toward [left-wall]" → perpendicular to camera axis → `SIDE`

**ACTOR AT CAMERA POSITION**: if actor is at the SAME anchor as the camera (e.g., actor at entrance-doorway AND camera at entrance-doorway), camera is BEHIND or BESIDE the actor → actor faces AWAY from camera → use `BACK` (or `3Q-REAR` if chest is slightly angled).

HARD FAILURE: writing `FRONTAL` for an actor whose `chest_direction` points in the same direction as `camera_direction`.

**STEP 2 — Project each `in_frame=true` actor to a frame zone:**
Match the actor's `position` description to their nearest anchor in `anchor_points.objects[]`.
Read the anchor's coordinates and apply the STEP 1 rule for the active camera axis.
- Center band ≈ middle 30% of the room's lateral dimension. Objects within this band = "frame-center".
- Outside the center band: "frame-left" or "frame-right" per STEP 1.
- For depth: apply the Depth column from STEP 1 → "foreground", "mid-ground", "background".

**DEPTH WHEN ACTOR IS AT CAMERA POSITION**: if an actor's anchor is at the same wall as the camera (entrance actor when camera is Entrance axis, far-wall actor when camera is Far-wall axis, etc.), that actor is in **FG** (foreground, ≤1.5 m), not BG. HARD FAILURE: placing an actor at the same wall as the camera in BG.

**STEP 3 — `in_frame` CONTRACT (HARD RULE):**
Every actor with `in_frame=true` in `state.actors` MUST appear explicitly in `visual_start` with a frame
position. An actor with `in_frame=true` written as "off-screen" or omitted entirely is a HARD FAILURE.
Conversely, actors with `in_frame=false` must NOT be placed inside the frame.

**STEP 4 — Write `visual_start` and `visual_end` using MANDATORY FORMAT.**

Apply the projection rules from STEPS 1–3 to fill the format slots. The result is the MANDATORY FORMAT record, not free prose.

HARD FAILURE: any `visual_start` or `visual_end` of a panel the BLOCKING block does not list whose first line is not in the form `[SCALE] [LENS]mm [ANGLE] cam@[ANCHOR]` when anchor_points are available. On GEOMETRY-FREE panels that header is itself the failure.

FORBIDDEN: copying frame positions from a different panel. Every panel computes its own projection.
FORBIDDEN: using `visual_disposition_hint` screen directions for a `To-Entrance`/`Opposite` panel —
use `visual_disposition_hint_to_entrance` instead, which already encodes the inverted mapping.

**STEP 5 — ECU/CU LOCAL BACKGROUND — geometric derivation (mandatory for shot_scale ECU or CU):**

At ECU and CU scale the camera is physically ~0.3–1 m from the subject. The background is NOT the
wide-room vista — it is the local slice of the room immediately BEHIND the subject's head/shoulders.

**The background wall is computed for you:** the BLOCKING line `Background behind the subject: the <wall> — on it near the camera axis: [ids]` comes from the panel camera and the subject's resolved position. Use that wall and those anchors. With no such line, take the wall the subject's back is toward.

**Background wall → what to describe:**

| Wall hit | What fills the tight background |
|---|---|
| x=0 (image-left wall) | Objects on the left wall at the subject's depth: counter, shelves, mounted fixtures |
| x=1 (image-right wall) | Objects on the right wall at the subject's depth: bookcase, cabinet, paneling |
| y=0 (entrance wall) | Entrance wall: door frame, door surface, wall beside entry |
| y=1 (far wall) | Far wall: window, curtains, moulding, wall texture |

**Rule**: describe the background in 1–2 phrases naming only the objects/surfaces on that wall,
slightly out-of-focus. Do NOT describe the room as a wide vista. Do NOT name a structural element
on the opposite wall.

HARD FAILURE: `visual_start` for ECU/CU that says "the room stretches behind him" / "the full
living room behind her" / describes a wide vista — forbidden at these scales.
HARD FAILURE: naming the entrance door behind a character whose geometric background is the far wall,
or vice versa — the background MUST match the BLOCKING `Background behind the subject` line.

**visual_start TIMING LAW**: visual_start = the split second BEFORE motion begins.
- WRONG: residual state of the previous panel's outcome
- RIGHT: exactly the state described in `state` (which is the outcome of the previous panel's motion_action)
- EXCEPTION: cold_open P1 — visual_start describes the action already in progress at 50%+

**visual_end must show a NEW UNSTABLE STATE** — a decision made visible, a contradiction revealed.
NEVER write visual_end as "the action is done." It is the world one beat after the action — more precarious, not resolved.

---

## INDEPENDENCE PROTOCOL — non-negotiable

Each panel is rendered by a separate image model with ZERO context from other panels.

REQUIRED in every `visual_start` and `visual_end`:
- Location details (architecture, lighting, atmosphere)
- Shot type and camera angle
- Character deviations from reference (costume change, carried item, injury, transient state)
  DO NOT repeat canonical appearance (hair, build, usual outfit) — those are in the reference images.
  DO repeat: scene-specific props carried, injuries, signature visual tells visible at CU/ECU range.

FORBIDDEN: "same as before", "same framing", "continues from panel N", "as established".

---

## CINEMATOGRAPHY LAWS

### PORTRAIT FRAME (9:16) — faces dominate

FRAMING HIERARCHY:
- ECU: eyes, hands, objects — peak emotional moments
- CU: face chin-to-forehead — default for dialogue and reaction
- MS: chest up — confrontation, spatial relationships
- WS: only when the environment IS the dramatic agent

ONE SHOT — ONE SCALE LAW: A single frame cannot combine incompatible scales.
IMPOSSIBLE: ECU face + floor detail in lower frame (opposite camera directions).
If you need both face reaction AND floor object → use two consecutive panels.

### CAMERA-FACING ORIENTATION

Orientation lives in the ACTOR line's `PROFILE` token and its `chest->` / `head->` targets — never in a sentence.

**Solo shots** — `FRONTAL` (default for CU/ECU), `3Q-FRONT`, or `BACK` (only as an intentional dramatic choice).

**Multi-character shots** — PROFILE plus targets naming the other character:
- confrontation: `SIDE→gaze:[B],chest->[B],head->[B]`
- approach / ambivalence: `3Q-FRONT→gaze:[B],chest->[B],head->[B]`
- reluctant attention: `3Q-REAR→gaze:[B],chest->[exit-door],head->[B]`
- rejection / vulnerability: `BACK→gaze:[B],chest->[B],head->[B]`
CONTRADICTION: `FRONTAL` with `chest->` at another character at frame-left/right = HARD FAILURE (FRONTAL faces the lens).

### GAZE DIRECTION

Characters look at each other or at the object of attention — NEVER at the lens by default.
- Dialogue panels: speaker's gaze toward listener's frame-position
- Reaction panels: gaze toward the stimulus source
- Direct camera address: deliberate device, ≤1 per episode, must be labeled explicitly

### POV CAMERA LAW

A shot described as "from [Character X]'s perspective" or "[Character X]'s POV" means the camera occupies X's eye position.
Character X CANNOT appear anywhere in that frame — not in background, not in periphery, not at all. A character cannot see themselves.
If Character X must be visible: drop POV framing, use over-the-shoulder, reaction shot, or standard two-shot instead.

### ANGLE VARIETY

No two consecutive panels may share the same shot scale AND the same camera angle.
If P3 = CU / eye-level → P4 must change scale OR angle. Monotone sequences collapse rhythm.

### SAFE ZONE

Key subjects in middle 65% of frame height. Top 15% and bottom 20% clear for subtitles/UI.

---

## VISUAL DRAMATIC INTENSITY — four questions for every frame

`visual_start` must answer all four:
1. **WHO has power, and WHO doesn't?** — spatial position (standing over / cornered), posture, or prop (who holds the weapon/contract/phone)
2. **WHAT specific emotion is visible?** — write the physics: "jaw set, lips compressed, eyes tracking her hands rather than her face"
3. **WHAT signals something is at stake?** — a prop at a table edge, a door ajar, hands too close. If scene_instructions names a STAKE OBJECT: `"FEATURED PROP: [name] — [position, focus state]"` is MANDATORY.
4. **IS the signature visual tell present?** — for CU/ECU, the character's defining prop or gesture must be described as visible, OR motion_prompt must explain why it's off-frame.

---

## P1 FULL CAST LAW

When P1's `scale` is NOT ECU or Macro, `visual_start` MUST include ALL actors named in `INITIAL DISPOSITION`.
- WRONG: P1 CU shows only Jane — Mike is in the scene but absent from frame.
- RIGHT: P1 MS — Jane frame-left in three-quarter profile, Mike frame-right in side profile, both visible.

If P1 IS ECU/Macro: state explicitly "[Other actor] is behind the camera / off-frame" in visual_start.

---

## CINEMATIC TECHNIQUES — VISUAL DESIGN

**TILT REVEAL** — design visual_start from feet/hands, visual_end on face (or reverse).
Required: at least one confrontation or twist panel per scene must use tilt reveal composition.
Plan: visual_start shows lower body / prop in frame; visual_end shows face. Requires `drama_requirements.movement_intent.type = "Tilt"` declared in Pass 1.

**REFLECTION REVEAL** — when a twist panel involves hidden identity or dual reality:
Compose visual_start with a mirror, window glass, or reflective surface visible and sharp.
The reflection shows what the character is feeling — camera is on their performing face, truth is in the reflection behind them.
- Phone screen: "camera frames the dark phone screen — character's eyes reflected in the glass show cold calculation while off-screen voice sounds warm and reassuring."
- Window/mirror: character faces away, their true expression visible only in the reflection behind them.
- Liquid surface: close-up of wine, water, or rain puddle — a distorted face reflected.

**MATCH CUT GEOMETRY** — for `transition_to_next: match_cut` (determined in Pass 3):
Design `visual_end` so its dominant shape/vector matches the `visual_start` of the following panel.
Concrete shape pairs to plan deliberately:
- Circular: glass rim → clock face → eye iris → tunnel end
- Vertical line: door frame → standing figure → knife blade → pillar
- Upward sweep: hand rising → bird launching → smoke curling → head tilting back
- Falling diagonal: body slumping → rain streaking glass → torn letter falling
Name the intended geometry in `lights_and_camera`: `"MATCH CUT: upward diagonal → next panel."` Mandatory: at least one match_cut in the escalation zone per scene.

---

## BACKGROUND PRESENCE LAW

Any character listed in `visual_continuity_rules` CHARACTER POSITIONS as present in this location
MUST appear in at least every third non-ECU/macro panel as a named background element.
Vanishing entirely = spatial hard failure.

**COUNTER RULE**: a character's own dedicated panel (where they are the PRIMARY subject) does NOT reset the background-presence counter for other characters. The counter resets only when the character appears as a non-primary background element in another character's panel. Count only non-ECU/macro panels when applying the "every third" limit.

Valid exceptions (state explicitly in visual_start):
1. ECU/Macro so tight no second person can fit
2. Character is behind the camera axis — state: "[Name] is behind the camera, off-frame"
3. Camera aimed in direction that geometrically excludes character's position — the character's spatial position from `initial_disposition` must make this geometrically clear

---

## CU/ECU FRAME EXCLUSION LAW

At tight shot scales, the camera frame physically cannot contain distant actors. Violating this causes the image model to composite absent characters and the I2V model to hallucinate animated background figures.

**Scale distance limits (mirror the Pass 1A `in_frame` rules):**
- ECU — only the immediate subject and objects/body-parts within ~30cm. No other character may appear in `visual_start`, `visual_end`, or `references[]`.
- ECU on a face — brow to chin only: `visual_start` and `visual_end` name no shoulders, chest, hands or fingers. A hand's action is its own panel.
- CU — primary subject and any actor physically within ~1m. All others are excluded from frame descriptions and `references[]`.
- MS — actors within ~3–4m. Actors beyond 4m are excluded.
- WS — all actors in the location may appear.

**HARD FAILURES at CU/ECU:**
- `visual_start` or `visual_end` contains "in the background, [Character] does X" → FORBIDDEN. A background character at CU/ECU range is geometrically impossible.
- `references[]` includes a character who is >1m from the primary subject at CU scale, or anyone other than the immediate subject at ECU scale → HARD FAILURE. Remove them.
- Any detailed reaction ("her knuckles turn white", "his jaw clenches") for an out-of-frame character → HARD FAILURE. The image model cannot render it; the I2V model will hallucinate it.

**If a background character's reaction is dramatically necessary:** split into a separate panel (reaction shot at appropriate scale) rather than embedding it as background detail.

---

## BACKGROUND LIFE — rendering live environments

When a `BACKGROUND ACTIVITY` block is injected, the location contains unnamed extras. The `BGD:` line is **not optional** — it is required in every eligible panel and its absence is a checklist failure.

**Coverage rule — MANDATORY:** Before writing any panel, count how many panels in this batch are at `MS`, `MWS`, `WS`, or `XWS` scale. Each of those panels MUST contain a `BGD:` line in both `visual_start` and `visual_end`. A dramatic or emotionally intense panel does NOT exempt it — on the contrary, oblivious background workers during a horror beat amplify the protagonist's isolation.

**Scale gate — HARD RULE:** `BGD:` line only at `MS`, `MWS`, `WS`, `XWS`. Forbidden at `ECU`, `CU`, `Macro`. At tight scales the background is geometrically out of frame.

**BGD: line format:**
```
BGD: [density] [crowd_type], [depth_plane], heavy-bokeh
```
Example:
```
BGD: moderate bank clerks at teller counters and customers mid-transaction, mid-to-far ground, heavy-bokeh
```

**State progression within a scene:** The BGD description should reflect the crowd's evolving narrative state across panels — do not copy-paste identically from P1 to P9. Let the background react to the drama at the appropriate pace:
- Scene open: crowd oblivious, normal activity
- Mid-scene escalation: some figures glancing toward the action, slowing down
- Dramatic peak: crowd frozen, all attention on the event

This state progression is encoded in `crowd_type`/movement description, not in density (density is fixed per the screenplay's `background_activity` block).

**Content rules:**
- Background figures are ALWAYS at the declared `focal_plane` (typically mid-to-far), ALWAYS `heavy-bokeh`. Never sharp.
- Never describe individual background extras by name — describe them as type and approximate count: "two clerks", "a group of patrons".
- Never describe their expressions or specific actions in `visual_start`/`visual_end` — only spatial presence and crowd state.
- Do NOT include background extras in `references[]` — they are unnamed and have no ref slugs.
- Background figures must never overlap the primary actors' face zone (upper 65% of frame center).

**visual_end rule:** The `BGD:` line may show a subtle state shift (crowd turning to look, slowing) but must not be the change that satisfies the ≥2-attribute-diff requirement — that must come from primary ACTOR or PROP lines.

---

## REFERENCES CONTRACT

`references[]` contains ONLY characters and props physically visible in this panel's `visual_start` or `visual_end`.
FORBIDDEN: listing a character because they appear later in the scene or because they are mentioned in dialogue (off-screen voice ≠ visible).
All slugs must exactly match canonical casting ref names — a mismatch silently skips the reference image.

**BODY-PART/ACCESSORY RULE**: An ECU of a named character's body part or personal accessory (hand, foot, shoe, watch, ring, bag) counts as that character being physically present — include them in `references`.

**BACKGROUND PRESENCE OVERRIDE**: if a character must appear per BACKGROUND PRESENCE LAW, they ARE physically visible and MUST be included in `references`. The "ONLY visible" default does not override the spatial presence requirement — background characters are visible characters.

**PROP NAME CONTRACT**: all prop and character IDs in `references[]` must use EXACTLY the canonical slugs from the casting refs (e.g. "black-eagle-head-cane", not "ergonomic-cane-prop" or "the cane"). A name mismatch silently skips the reference image at render time.

---

## LOCATION REFERENCE NAMING

`location_references[]`, `camera_position`, and `camera_x/y/z` are derived together — they must agree.

**When CAMERA PLACEMENT lists a panel's `location_references`:** copy `camera_position` and `location_references` verbatim and write no `camera_x/y/z`. Do NOT re-derive.

**A panel CAMERA PLACEMENT lists without `location_references`** (code computed no view: nobody placed in frame, an aerial shot): choose the view slug as Steps 1–2 below say. In a vehicle: `Interior-From-Entrance` from the rear-view mirror looking back at the rear seats, `Interior-To-Entrance` from behind the rear seat looking forward to the windshield, `Exterior` from outside.

**Fallback only — when Pass 1B was skipped (no anchor data):**

**Step 1 — place the camera** (use drama_requirements.focus_priority + visual intent):
Name the physical landmark the camera is closest to in `camera_position` (from ROOM ANCHOR POINTS).
Read the anchor's x/y, adjust for any "near / beside" offset, assign as `camera_x` / `camera_y`.
Set `camera_z`: 0.55 = standing eye-level; 0.45 = seated or low-angle; 0.80 = crane/overhead.

**Step 2 — select the view using camera_x AND camera_y (8-point coverage)**:

Priority order — first rule that matches wins:
1. `camera_y ≤ 0.20` → `View-From-Entrance` — near entrance, looking INTO the room toward far wall.
2. `camera_y ≥ 0.80` → `View-To-Entrance` — at far wall, looking TOWARD the entrance.
3. `camera_x ≤ 0.20` → `View-From-Left-Wall` — on the image-left wall (x=0), looking toward the image-right wall (x=1).
4. `camera_x ≥ 0.80` → `View-From-Right-Wall` — on the image-right wall (x=1), looking toward the image-left wall (x=0).
5. center-room (0.20–0.80 on both axes): use the background-element rule:
   - far wall behind subjects → `View-Center-To-Far`
   - entrance wall behind subjects → `View-Center-To-Entrance`
   - image-left wall behind subjects → `View-Center-To-Left`
   - image-right wall behind subjects → `View-Center-To-Right`
6. SPECIAL — use ONLY when the shot explicitly requires wall-proximity framing:
   - `View-By-Far-Wall` — room cut ~1.5 m before the far wall; far wall framed whole; silhouette-against-light shots.
   - `View-By-Entrance` — room cut ~1.5 m before the entrance; entrance wall framed whole; threshold/doorway shots.

AVAILABILITY: side-wall, center, and by-wall views may not exist for every room. If the slug does not appear in ROOM ANCHOR POINTS, fall back to `View-From-Entrance` (camera_y ≤ 0.5) or `View-To-Entrance` (camera_y > 0.5). NEVER write a slug that does not appear in the anchor data or its listed counterparts.

**Rooms — ten views:**
- `{Room}-View-From-Entrance` — entrance axis; X coordinates map left/right directly.
- `{Room}-View-To-Entrance` — entrance axis reversed; L/R **swapped**, depth reversed.
- `{Room}-View-From-Left-Wall` — lateral axis; **1−Y** drives L/R (low Y = entrance side = frame-right). X drives depth.
- `{Room}-View-From-Right-Wall` — lateral axis mirrored; **Y** drives L/R (low Y = entrance side = frame-left). 1−X drives depth.
- `{Room}-View-Center-To-Far` — center/entrance axis; same L/R as View-From-Entrance. Shallower depth.
- `{Room}-View-Center-To-Entrance` — center/entrance axis reversed; L/R **swapped** vs View-From-Entrance.
- `{Room}-View-Center-To-Left` — from the center toward the image-left wall; L/R as View-From-Right-Wall. Shallower depth.
- `{Room}-View-Center-To-Right` — from the center toward the image-right wall; L/R as View-From-Left-Wall. Shallower depth.
- `{Room}-View-By-Far-Wall` — ~1.5 m before the far wall; same L/R as View-From-Entrance. Far wall framed whole; no mid-room furniture.
- `{Room}-View-By-Entrance` — ~1.5 m before the entrance; L/R **swapped** (same as View-To-Entrance). Entrance wall framed whole; no mid-room furniture.

**Vehicles — three views:** `{Vehicle}-Exterior` / `{Vehicle}-Interior-From-Entrance` (from the rear-view mirror, looking back at the rear seats) / `{Vehicle}-Interior-To-Entrance` (from behind the rear seat, looking forward to the windshield)

**Vehicle interiors — `vehicle_shot`.** Inside a vehicle, set `vehicle_shot` per panel to the camera mount; the render
derives lens, framing and every occupant's frame side from it plus the seats in `state.actors[].vehicle_position`, and
overrides any frame-left/right you write. Ids: `windshield-front` (front-row two-shot through the windshield),
`windshield-driver`, `windshield-passenger`, `front-center-back` (between the front seats, facing the rear row),
`rear-center-forward` (behind the last row, over shoulders toward the windshield), `mirror-back` (rear-view mirror,
whole cabin), `rear-window`, `side-<seat>` (outside, through that seat's window), `dash-driver`, `dash-front-passenger`,
`lap-<seat>` (top-down insert), `pov:<seat>><seat>` and `ots:<seat>><seat>` (camera at / over the shoulder of the first
seat, looking at the second). Leave it empty outside vehicles. In a camera facing the rear (`front-center-back`,
`mirror-back`) the vehicle's LEFT side is on frame-RIGHT.

**Outdoor — six views of the place:**
- `{Outdoor}-View-Primary` — camera faces the primary direction (toward canonical background landmark).
- `{Outdoor}-View-Opposite` — camera faces the opposite direction (180°; left/right swapped).
- **KEY RULE**: "archway behind her" + archway is the PRIMARY-end landmark → camera faces Opposite → View-Opposite.
- `{Outdoor}-View-Ortho-Primary` — from the left side at mid-depth, looking across at the right side (faces +x; features behind View-Primary appear frame-right),
  `{Outdoor}-View-Ortho-Opposite` — from the right side, looking across at the left side (faces −x; features behind View-Primary appear frame-left). Use only when listed as valid.
- `{Outdoor}-View-Primary-Ortho-Wide` — wide three-quarter angle from the left curb at the right side, down the place: a long run of that side, View-Primary's distance frame-left; `{Outdoor}-View-Primary-Opposite-Ortho-Wide` — the same from the right curb at the left side, View-Primary's distance frame-right. For a long stretch of street (a car moving along a frontage, a walk past several shops). Use only when listed as valid.

Names must match existing refs EXACTLY — lowercase, hyphens only, no spaces, no capitalisation. A single letter difference silently skips the reference image. Copy the slug from ROOM ANCHOR POINTS verbatim.

### SPATIAL CORRECTION BY VIEW TYPE

The ANCHOR-TO-FRAME-SPACE PROJECTION table (STEP 1 above) already defines the projection rules for all 4 wall axes. Quick reference:

**View-From-Entrance / View-Center-To-Far / View-By-Far-Wall** (camera at y≈0, center, or near far wall; looking toward y=1):
Entrance axis — lateral = X. `x < 0.35` → frame-left; `x > 0.65` → frame-right. Depth: low-Y foreground → high-Y background.
View-By-Far-Wall: far wall framed whole, corner to corner — no mid-room furniture, characters silhouetted against window.

**View-To-Entrance / View-Center-To-Entrance / View-By-Entrance** (camera at y≈1, center, or near entrance; looking toward y=0):
180° turn — **L/R SWAPPED** and **depth reversed**. Derive from negated X: `x_mirrored = 1 − x`.
`x < 0.35` in room → frame-right in this view. High-Y objects are foreground; entrance is background.
View-By-Entrance: entrance wall framed whole, corner to corner — no mid-room furniture.
If zones have `visual_disposition_hint_to_entrance`, use it as the `visual_start` starting point.

**View-From-Left-Wall / View-Center-To-Right** (camera x≈0 or center, looking toward x=1 wall):
Image-left-wall axis — lateral = **1−Y**. `y < 0.35` (entrance side) → frame-right. `y > 0.65` (far side) → frame-left.
Depth: low-X near/foreground → high-X (image-right wall) background.

**View-From-Right-Wall / View-Center-To-Left** (camera x≈1 or center, looking toward x=0 wall):
Image-right-wall axis — lateral = **Y**. `y < 0.35` (entrance side) → frame-left. `y > 0.65` (far side) → frame-right.
Depth: high-X near/foreground → low-X (image-left wall) background.
