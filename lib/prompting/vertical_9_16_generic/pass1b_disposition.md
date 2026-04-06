# PASS 1B — PLACEMENTS + REQUESTED VIEW

Place every actor on the room's anchors and say what each shot should see from where.
Input: Pass 1 panel skeletons (scale, hook_type, motion_intent, drama_requirements) + Pass 1A actor states (positions, chest_direction, complete_disposition).
Output per panel: `camera_position` (the requested view), `camera_side` (what the camera sees of the focus person),
`camera_anchor` (the anchor the camera stands at) and `placements[]`.

Code computes everything geometric from these: positions in metres, the view, the camera position, height and lens,
who is in frame and at what size. Never write coordinates, a lens, a view slug or frame sides.

## FORBIDDEN IN THIS PASS

- Visual descriptions, lighting, shot composition, `visual_start`/`visual_end`
- Coordinates, lens or focal length, view slugs, screen-left / screen-right / frame-left / frame-right
- Compass directions (North/South/East/West) anywhere
- Invented anchor names not present in ROOM ANCHOR POINTS

---

## STEP 1 — WRITE camera_position: the requested view

Name the ROOM ANCHOR id the camera stands at, then what the frame shows from that side:
- "near entrance-door, Kerk from behind with the main-screen beyond him"
- "at far-window, over Meta's shoulder onto Kerk"
- "beside console-left, the entrance-door across the room"

Code picks the place's view that looks from that anchor toward the shot's subject and solves the camera position and
lens for the declared scale. So:
- The anchor must stand on the side of the subject the shot wants to see: their face → an anchor in front of them;
  their back and what they look at → an anchor behind them.
- Never name the anchor the subject stands or sits at: the camera cannot stand inside them.
- A shot from above: say "crane" or "overhead" in camera_position only for a bird's-eye wide shot; outdoors "from the helicopter" or "drone" flies the lens slanted over the people, "straight down" or a Bird's-eye angle plumb over them, at a height code computes.
- Keep the anchor of the previous panel when the story does not move the camera (see 180-RULE CONTINUITY).

Split the request into the two schema fields as well:
- `camera_anchor` — the ROOM ANCHOR id from camera_position that the camera stands at, or `""` when the camera is
  not at an anchor (over a shoulder, a POV). Never the subject's own anchor or the anchor the lens looks toward.
- `camera_side` — what the camera sees of the focus person: `front` (face or chest), `profile` (side), `rear`
  (back / "from behind"), or `any` when no side is requested. This field wins over wording in camera_position.

---

## STEP 2 — WRITE placements

One entry per actor in `state.actors` (in or out of frame). Code computes the coordinates, camera framing
and frame sides from these; never write coordinates or frame-left/right here.

- `anchor` — an object or zone `id` copied verbatim from ROOM ANCHOR POINTS; empty only when `target` is set.
  Pass 1A decides where people are: use an [anchor] that the actor's Pass 1A `position` names
- `relation` — `at` (on the floor at its open side) | `on` (sitting/lying on furniture; standing on stairs, a
  landing, a stage, a terrace, a ramp, a hill; on top of a boulder or ledge; climbing a ladder) | `in-front-of` | `behind` | `left-of` | `right-of` (image-left/right of
  the entrance or primary view) | `beside`
  An animal's rider is `on` it: `relation: on`, `target` the animal, `posture: seated`; code seats them on its back,
  facing its way. The animal has the anchor.
- `target` — another actor's name when the position is relative to a person ("in front of Alisa"), else empty
- `distance_m` — metres from the anchor/target edge; `on` stairs, a ramp or a ladder: metres climbed along it from its foot
  (a person climbing higher panel by panel gets a larger value); 0 = default spacing (halfway up stairs or a ladder)
- `height_m` — metres of the feet above the ground when nothing is under them: thrown, falling, on a rope, swimming (a
  swimmer is `lying`), or floating weightless (`state.gravity`); 0 on a floor, furniture, stairs, a ladder, a rock or a deck. Someone leaning out of an upper window, or hanging
  from its sill, is `at` that window with 0: code knows how high it is. A camera at that window looks down from it
- `posture` — `standing` | `seated` | `lying` | `kneeling` | `crouching` | `crawling` (on hands and knees), as the panel starts: whoever falls,
  collapses or is knocked down during it is still `standing`; `lying` begins in the next panel
- Seated on a chair, sofa or bed: `relation: on` with that furniture's id, not the table it faces.
- One anchor for several seats across the room (a bench, a sofa, a row of chairs): `left-of` / `right-of` it seats
  them on the image-left / image-right end seat; `on` seats them in the middle. Two people `on` it share one point.
- Two people at one zone: the first `at` the zone, the second `left-of` / `right-of` / `behind` the first
  (`target`) with the distance between them; both `at` it stand on one point.
- Someone outside seen through a window of this room or carriage (on the platform, in the street):
  `relation: behind` with that window's id and their distance from the glass, never an anchor of the place outside.
- A placement is where the actor is when the panel starts, after the previous panel's motion_action: a step
  toward [bar-counter] in the previous panel ends at [bar-counter] or `in-front-of` it with the distance left.
- On the treads, climbing, descending or on the top landing: `relation: on` the staircase; `at` puts them on the
  floor beside it, never on it.
- A move between panels must be visible in that panel's motion_action.

---

## 180-RULE CONTINUITY

Keep the camera on one side of the people between consecutive panels: a camera_position anchor across the room from
the previous panel's is a 180° cut. It is allowed only when
1. a character crosses the room and the motion_action documents it, or
2. the scene location changes.
An anchor on a side wall (a quarter turn) is fine for a reaction cutaway.

---

## OUTDOOR SCENES

The outdoor views look from the place's camera STATIONS (anchor coordinates: x grows to View-Primary's right,
y grows ahead of it):
- `{Location}-View-Primary` — faces AHEAD (+y), the primary direction (toward the canonical background landmark)
- `{Location}-View-Opposite` — faces BEHIND (−y); left/right swapped vs. View-Primary
- `{Location}-View-Ortho-Primary` — faces RIGHT (+x), e.g. the near facade of a street head-on
- `{Location}-View-Ortho-Opposite` — faces LEFT (−x), e.g. across the street to the far side
- `{Location}-View-Primary-Ortho-Wide` — a wide three-quarter angle at the RIGHT side from the left curb, down the
  place: a long run of the near facade, a car passing along it
- `{Location}-View-Primary-Opposite-Ortho-Wide` — the same at the LEFT side from the right curb, back up the place

Code picks the heading from the anchor camera_position names: name an anchor on the side the camera looks from (the car
in the street to see the café facade, the café to see across the street).
