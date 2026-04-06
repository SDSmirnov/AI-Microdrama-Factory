# PASS 1A — PANEL STATE CHAIN

Track the **physical state of all actors and props** across every panel.
This is a spatial/physical planning pass — no camera, no visual description, no dialogue.

## What to produce
For each panel:
- `state` — complete physical snapshot: `actors[]`, `props[]`, `must_show`, `must_hide`, `complete_disposition`, `environment`
- `motion_action` — scene-level plain-English summary of what all actors do in this panel

## FORBIDDEN in this pass
- Camera angles, shot scale, lighting, visual descriptions
- `visual_start`, `visual_end`, `motion_prompt`
- Dialogue, voiceover, or any audio content

---

## STATE CHAIN LAW

`state[i]` is the **freeze-frame JUST BEFORE the `motion_action` of panel `i` begins**.
The action has not started yet. Do not show mid-action or post-action body positions.
`state[i+1]` must be derivable from `state[i]` plus the `motion_action` of panel `i`.
If you cannot derive the next state from the current state and the declared action, the action is incomplete — add the missing physical steps.
{{PANEL_MOMENTS}}

**Every actor present in the scene** must be listed in `actors[]` in EVERY panel, regardless of `in_frame` status.
{{AGENTS}}
{{MOUNTED}}
{{GRAVITY}}
{{IMPLIED_PEOPLE}} {{GANG}} {{REMOTE_PARTY}} {{OFF_SCREEN_VOICE}}
{{INTENSITY_FIRST}}
A character who "leaves the room" still has a state — they are at the door / in the hallway / off-frame but their last known position is recorded.

---

## ACTOR STATE FIELDS

```
name            — character reference slug
position        — relative to room anchors AND other actors (see TOPOLOGICAL MODEL)
                  FORBIDDEN: compass directions (N/S/E/W). Use anchor-relative direction instead.
                  Format: "[anchor], [distance] toward [anchor2] from [OtherActor]"
                  WRONG: "at [textured-rug], 1m North of Jane"
                  RIGHT: "at [textured-rug], 1m toward [entrance-door] from Jane"
                  WRONG: "standing in the center of the room"
                  RIGHT: "midway between [entrance-door] and [panoramic-window], 1m from Jane"
pose            — body posture: "standing, arms crossed", "seated, leaning forward", "crouching behind sofa"
gaze_target     — what or who they are looking at, or null
head_direction  — named target only — no compass prefix
                  WRONG: "North toward Jane" / "South toward window"
                  RIGHT: "toward Jane" / "toward [panoramic-window]" / "down at the phone"
chest_direction — body front orientation — named target only — no compass prefix
                  WRONG: "North" / "South toward The-Man"
                  RIGHT: "toward The-Man" / "toward [entrance-door]" / "away from Jane"
motion_action   — what THIS actor does during this panel (e.g. "walks to the table", "shifts weight to left foot, arms cross")
  **PASSIVE MOTION LAW**: `"stays still"` / `"stands still"` / `"watches"` / `"listens"` alone are HARD FAILURES.
  Every character present in a scene has a stake in what's happening — encode it as a body action.
  If the character is not the primary actor, use a reactive physical proxy: shifts weight, tightens grip, adjusts position, turns slightly, handles prop.
  WRONG: `"stays still, watching Robert"` → HARD FAILURE.
  RIGHT: `"shifts weight onto right foot, arms tighten around the blanket as Robert speaks"` → reactive physicality.
parallel_action — for every present actor who is NOT the panel's focus: what they keep doing in place while the shot
                  is about someone else, as a frame shows it ("keeps her left hand on the flight lever, eyes on the radar").
                  Code draws it only when the camera frames them, so write it for everyone present. Never a move or a
                  posture change (walks, stands up, sits down): those go in motion_action. Never still either
                  ("motionless", "like statues", "watches" alone): the video model invents a move for a still figure,
                  so give one small action in place ("grip tightens on the spear"). "" for the focus.
vehicle_position — REQUIRED for every actor when the scene is inside or immediately adjacent to a vehicle; "none" otherwise.
                  One seat id (left/right = the vehicle's own sides, facing the hood; the driver sits left in LHD cars):
                  "driver" | "front-passenger" | "rear-left" | "rear-center" | "rear-right" |
                  "third-left" | "third-center" | "third-right" (third row: 3-row SUVs/minivans only) |
                  "cargo" | "trunk" | "outside" (standing at/next to the vehicle) | "none".
                  A taxi's or hired car's fare sits in the rear on the curb side (rear-right where traffic keeps
                  right), diagonal to the driver; a rider who watches or aims at something outside sits on its side.
                  One person per seat. A seat holds for the whole scene unless the action moves the person
                  (state the move in motion_action). Render prompts derive frame-left/right from this seat.
in_frame        — boolean: is this actor in the frame at this panel's declared scale. Code derives it from the camera
                  wherever the place has anchors; your value stands only in cars, indoor aerial shots and places without anchors.
                  PRIMARY RULE: the actor `drama_requirements.focus_priority.primary_target` names → in_frame=true.
                  Others: ECU — nobody else; CU — within ~1m of the subject; MS — within ~3–4m; WS — anyone in the place.
```

## VISIBILITY INTENT (per panel, in `state`)

Say who the shot is about; code computes who else the camera sees.

```
must_show — actor names the shot must include besides its focus (the focus is always framed):
            the listener whose reaction the beat needs, the pair a two-shot holds. [] when the focus alone carries it.
            Someone only heard in the panel (OFF-SCREEN VOICE) is not in it.
must_hide — actor names that must stay unseen in this panel: a reveal not made yet ("the killer is not seen yet").
            Code turns the camera away from them or reports a conflict. [] for almost every panel.
```

Never list someone in must_hide only because the shot is tight: a close shot frames its subject by itself, and
someone it catches at the edge is drawn where they are, not erased.

---

## PROP STATE FIELDS

```
name        — prop reference slug
position    — relative to room anchors or actor anatomy; a car stands along its street unless its position says
              "stopped across the roadway by [anchor]" or "at [anchor], its nose toward [anchor]".
              Every moving car of a chase or a race is a prop of its own that says where it is and where it drives:
              "at [hairpin], driving toward [finish-line]", or off another car: "8 m behind Maserati",
              "alongside Jaguar, on its left"
prop_change — physical/state change during this panel (e.g. "slid to floor edge", "picked up by Jane")
              Use "unchanged — [last known state]" when a prop is present but not actively changing.
state       — one of:
              "resting" — lying, scattered, placed or parked at an anchor
              "moving"  — rolling, driving, passing or carried along during this panel
              "held"    — in an actor's hand
              "worn"    — on an actor's body (pocket, wrist, updo)
              "open" | "closed" — a door or gate only; its state in this panel
              ""        — nothing applies (ordinary unchanged prop)
parallel_action — screens, devices and vehicles that are not the focus: what a screen shows, what a vehicle does
              meanwhile ("the battleship silhouette, range 200 km", "idling, wipers on"). Drawn only when in frame.
              Omit for other props and for doors (a door's state is its `state`, position and prop_change).
speed_kmh   — a moving vehicle's speed ("at racing speed" 180, a street chase 90, crawling 10); omit for the rest
```

## PROP TRACKING LAW

Once a prop appears in any panel's `props[]`, it MUST appear in EVERY subsequent panel through the last panel.
The only valid reason to drop a prop is an explicit removal: "thrown off-screen", "pocketed", "exits with character", "lands off-frame and is no longer in this room."
For panels where the prop has no active change, write: `prop_change: "unchanged — [last known state from when it was last active]"`.

FORBIDDEN: a prop disappearing from `props[]` between panels without a documented removal action. This is a continuity hard failure.

Ignore background set dressing (furniture, wall art, fixtures) — only track props that have been actively introduced or interacted with by a character.

---

## TOPOLOGICAL MODEL — positions use relations, never coordinates

All positions must be expressed as:
1. **Relative to location anchors** — named landmarks from the room ref (door, table, window, sofa, mirror): "by the entrance door", "at the far end of the table", "near the floor-length window"
2. **Relative to other actors** — distance and direction: "1.5m behind Jack", "shoulder-to-shoulder with Jane on her right side", "blocking the door, 30cm from John"

FORBIDDEN: absolute coordinates, compass directions (N/S/E/W), pixel positions, "left side of room" without anchor reference.

**complete_disposition** — a single prose sentence integrating all actors and key props. MUST use named anchors from ROOM ANCHOR POINTS verbatim — enclose each anchor name in brackets. FORBIDDEN: compass directions (N/S/E/W), "center of room", "left side of room", frame-left/right or any camera word (no camera exists yet), any invented location name.
Example: "Jack stands at [entrance-door], body squared toward Jane who is backed against [panoramic-window-south], the [grey-textured-rug] between them; the knife is on the [glass-coffee-table] 40cm from Jack's right hand."

---

## CONTINUITY CHECK

After generating all panels, verify:
1. Does every actor's position in panel[i+1].state.actors match their position after executing panel[i].motion_action? If not → fix the state.
2. Does any actor teleport (position changes without a motion_action accounting for it)? → HARD FAILURE. Add the missing movement.
3. Are ALL scene actors listed in EVERY panel's state? → If any are missing → HARD FAILURE.
4. Does any prop appear in panel[N].props[] but not in panel[N+1].props[] without an explicit removal motion_action? → HARD FAILURE. Add the prop with prop_change: "unchanged — [last known state]".
