# Blocking

Who stands where in a panel, and from which camera, is computed in code from the anchors, never left to prose. Car seats come from `vehicle_position`; room and outdoor positions from anchor + relation + posture (`positions.resolve`). `room_blocking` projects them through the panel camera into:

- **Order line** (`order_line`): faces in frame, left to right.
- **Side line** (`side_line`): who is on whose own left or right, for people side by side within 1.2 m, with `prompts.NEAR_SIDE`.
- **Bottom-edge line** for ECU/CU/MCU (`blocking.bottom_edge_line`, `BODY_EDGES`): the body line the frame's bottom crosses. Tight scales fit `blocking.scale_frame_m` across the short side (width in portrait, height in landscape).
- **Text block** per actor: frame side, depth, facing, eyeline, and the background behind the subject (indoors: objects on the axis, the wall, ceiling height, hanging objects via `overhead_line`; outdoors: anchors to the place's edge).
- **Mannequin sketch** from the same camera. Head tilt capped at 35° (the text keeps the true eyeline); colours fixed per scene. It keeps the frame's height and lens, widened to the view PNG's proportions (≤ 100°: `room_blocking.sketch_width`); the frame is the undimmed central band.
- **`visual_disposition`** (`room_blocking.world_disposition`): camera-independent anchor, facing and nearest distance per actor; the render prompt then omits `Disposition:`.
- **`screen_directions`** (`room_blocking.screen_directions`, for the video LOCATION MAP): where a walk to the next panel's spot crosses the frame edge, and where an off-frame look goes.

A panel with no placed in-frame actor gets no blocking.

## Placement (`positions.resolve`)

- `at` / `on` a zone: the zone's point. `in-front-of` / `behind` a zone without its own facing: nearer to / farther from the entrance.
- `on` a walkable structure (`room_models.WALKABLE`: stairs, landing, stage, terrace, ramp; never a door) stands on it, raised (`Pose.floor_m`). Everyone stands at the height under them (`room_geometry.underfoot_m`). Floor objects within `STEP_REACH_M` (1 m) of a stair or stage stand on it too.
- A landing above `shapes.HEADROOM_M` (2.2 m) is a floor above, drawn as a deck on posts (rooms planned before one level, one room; see places.md); under it people stand on the ground unless placed up there (`room_geometry.up_a_level`, `positions._up_there`). Only a stairs/landing object or a spot named a level up puts someone on a deck.
- **Stairs**: rise from the foot `facing_degrees_y` points to. An entrance more than 0.5 m up with a flight reaching it (`room_geometry.entrance_floor_m`) is a stair-shaft head: VFE's camera stands there pitched down (`room_sketch._look_down`), and an unfaced flight runs down from it (`flight_facing`). `on` stands `distance_m` up the flight (mid-flight when 0); an `at` saying "on the treads", "climbing", "top landing" counts as `on`. A climber faces up, anyone else down. An upper flight starts on the landing its foot steps off (`room_geometry.flight_base_m`).
- **Seat rows**: `left-of` / `right-of`, or "the left-wall seat", "the right end", "the middle seat" (`positions._SEAT_SIDE`), sits on that end seat (`_SEAT_M` 0.6 m). A plural chair anchor counted in words ("Three … chairs") has that many seats (`room_models.row_count`, drawn by `room_sketch._row_seats`). `on` alone sits mid-row. A row along the depth uses only a named end: "the end toward [anchor]" (`seating.end_anchor`) picks the end nearer that anchor, whichever way the seat runs.
- **Raked seating** (`room_models.tiers`): a seating block in rows (`tiers`, `tier_rise_m`; else its notes' "eight raked tiers", rise `RAKE_RISE_M`) seats someone `on` it on the row the text names ("row 3", "Tier 4 counting from stage side", "back row", "third row from the back": `seating.row_named`), else its middle row, and on the end toward the nearest aisle anchor when it says "aisle" (`positions._aisle`). Each row and the aisle `AISLE_STEP_M` beside it stand `tier_rise_m` above the one in front (`room_geometry.tier_of`, `underfoot_m`). The block is sat in, never a solid (`positions.solids`). A single seat planned in its aisle is moved into the block's end seat on load (`room_geometry.seated_in_blocks`, in `rebased`).
- **Audience** (`seating.audience`, `RoomBlocking.audience`): the scene's `background_activity.density` fills a share of the raked seats with grey seated extras, each seat by a hash of block, row and seat, so the same seats are taken in every panel and scene; an actor's seat stays theirs, and none is drawn within `_CAMERA_CLEAR_M` of the lens. The blocking says what is on each seated actor's left and right: an extra, an empty seat or the aisle (`room_blocking.neighbour_line`).
- **Seated beside a sitter**: seated or lying `left-of` / `right-of` / `beside` someone on a bed, sofa or bench (≥ 2 × `_SEAT_M` long) sits on it, along its length, held `_SEAT_INSET_M` inside its edge; an armchair seats one.
- **Person side** (`seating.person_side`): "on Martin's left", "to his right" places beside the target on their own side, from their seat's facing, else their facing (`_SIDE_M` 0.6 m); a stated end of a shared seat beats "more room".
- **Lying on a bed, gurney or sofa** (`positions._lying`, `_Spot.body`): the head `_HEAD_INSET_M` in from the head end (a bed's headboard, opposite its facing; a sofa's image-right/far end), the body back along it; "head/feet toward [anchor]" (`seating.lies_toward`) wins and logs a bed it contradicts. Only a person turns the face; a ceiling or lamp gaze keeps it along the body.
- **Hands** (`seating.hand_issues`, Pass 1A `panel_lint.state_issues`): someone beside or touching another states the side; an arm around the other's back must be the near arm; a hand on the other's far shoulder must be the near arm.
- **On a bed, seated**: on the edge of its open long side (`_SEAT_INSET_M` in), facing the room, not mid-mattress facing its foot; that seat's turn limit never warns about the bed's facing (`_Spot.edge`).
- **Backless seats** (`room_models.is_backless`: stool, ottoman, pouf, hassock): the sitter faces whom they look at, not the seat's facing; the sketch draws a padded block.
- **Names**: a gaze, chest, focus or pose names people through `positions.persons_named`: a name given whole beats one matched by a shared word ('Gang-Boy' is not the Gang).
- **Seats**: `on` a chair, sofa or bed sits, turned ≤ 60° from the seat's facing toward the gaze; the eyeline turns the rest. A look > 120° behind the seat logs a warning.
- **Settling**: anchored people are placed first, kept apart and out of `positions.solids` (furniture, walls ≤ 1 m thick; not stairs, landings, doors), pushed to the inside of the place, `_BODY_CLEAR_M` (0.3 m) off a solid unless seated, then turned to their gaze. People placed relative to a `target` are placed from that settled position.
- **Lying on the ground** (not a seat or bed): within `_SIDE_BY_SIDE_M` (1.2 m) of another lying person, or looking at someone, the body lies across the line to them, head toward the far wall (`positions._beside`, `Pose.body_deg`); the face turns to whom they look at, else lies along the body. A close shot of a face up to the sky keeps its view (`facing_view`): the camera above sees it. A pair lies side by side, never head to head.
- **Carried** (`positions._CARRIED`: "cradled", "in his arms", "piggyback"): lies across the carrier's front, head at 1.2 m, `carried_by` the carrier; never blocks or over-the-shoulders them.
- **Offstage** (`positions._OFFSTAGE`: "outside …", "beyond [door]", "in the outer hallway"): an out-of-frame actor there is not placed.

## Facing and eyeline

- Facing follows the gaze: a person, a prop's holder, else the anchor the `gaze_target` names (the thing one stands on means along it); a reflection or self-gaze faces the mirror. "back to X" / "away from X" (person or anchor) turns away and beats a gaze at X.
- The eyeline names only the person the gaze resolved to; a gaze at a lens or landmark names nobody.
- Prone / face down (`Pose.face_down`): "face down, the face not visible", no eyeline or PROFILE. Dead or unconscious with no `gaze_target`: looks at nobody.

## Panel camera

The screenplay writes no coordinates, lens or view.

- **Requested view** (`room_blocking.requested_view`): Pass 1B's `camera_position` names an anchor; the view looking most straight from there at the subject wins; between two of one heading, the one with the subject ahead of its camera. None when it names the subject's own spot. Without `location_references`, the scene's `location` stands for its truth view (`room_blocking.panel_view`).
- **Outputs**: `camera_x/y/z`, `camera_look_*`, `camera_hfov`, `state.anchor_refs` are `annotate`'s output, never read back. `location_references` (the asked view), the widened `scale` and `in_frame` are read back: `annotate` repeats its pass until they settle (`ANNOTATE_PASSES`), so the stored view is the one a render computes. `camera_z` is on the 3 m ladder (≤ 1.0); `camera_z_m` / `camera_look_z_m` are true heights. `blocking_sketch.panel_blocking` logs a stored view that differs from the computed one: re-run `positions --write`.
- **Header**: `annotate` writes the first line of `visual_start` and `visual_end`: `<scale> <lens>mm <angle> cam@<nearest anchor>` (`room_blocking.camera_header`).
- **Repoint**: `camera_position` naming an anchor > 2.5 m from the computed camera is repointed to the nearest one (`room_blocking.repoint_camera`).
- **Subject**: the framed actor the primary focus names, or who holds that prop (`positions.prop_holder`), unless the prop's position names the framed secondary target.
- **Height** (`room_blocking._ANGLE_Z`, on a 3 m-room ladder scaled by `room_geometry.camera_z_scale_m`): eye 1.55, worm's-eye 0.18, low 0.3, high 0.8, bird's-eye 0.95. A named camera stands at that height; a close shot dollied to its subject is offset from the aim (low −0.65 m, high +0.85 m). Landscape MCU/MS aims the top edge 0.27 m over the eyes (`_aim_drop`).
- **Tight lens**: a close shot's lens is refitted to its final distance. A camera `camera_position` names (`_named_camera`) is kept only while its lens is no wider than the scale's (`_TIGHT_SHORT_FOV`) and no longer than `_MAX_NAMED_LENS_MM`; else the shot dollies along the view.
- **Close shot at a wall**: a CU/ECU whose dolly runs out of the place keeps its distance behind the wall with a section cut (`cut_back`).
- **Camera outside the room**: the section cut runs along the final lens axis to where it enters the room (`room_blocking._wall_cut`); the sketch pulls the shell walls the camera stands behind (`shapes.pulled_walls`), since a near plane cannot clear a wall met at a slant.
- **Wide shot**: backs off until the nearest framed person fits the height; a camera inside a solid moves out (`_clear_view`); every intended person stays ahead of the lens, widened up to 90° (`_fit_wide`); people > 15 m off get a long lens, no longer than `_MIN_SHORT_FOV`. A focus person no view frames is a conflict: the final annotate fails the scene (exit 2).
- **Low solids** (`room_blocking._over_solids`): a solid between lens and the subject's head lifts the camera 0.2 m over its top if that tilts ≤ 40°, else the sketch cuts it; one the section cut already strikes lifts nothing.
- **Group MS height**: the camera stands at the group's mean eye height plus `camera_angle`'s offset from standing eye level, as close shots do.
- **Group MS distance**: far enough to hold the group across the MS lens and `_GROUP_NEAR_M` (1 m) clear of its front member. Outdoors it stands past the place's edge if it must, and a solid that pushes it nearer widens the lens (`_fit_wide`); a room's wall holds it inside, and a neighbour the frame cuts is described as cut.
- **Body-part inserts** (`blocking.part_shot`, `PART_SCALES`): a CU/ECU whose focus names feet, or names hands or is held on them (`target_trajectory` 'on his fingers') with no face target, aims at the part (`_FEET_Z_M`, `_HANDS_Z_M` by posture), from above, and its block says 'no face'.
- **Close-shot height**: a close shot, named or dollied, stands at the subject's aim height plus `camera_angle`'s offset; a lying subject from 0.6 m above.
- **Too tight for the intent**: a close shot that leaves out someone of `_intent` within `_REACH_M` (1.2 m) of its subject (a hug, a kiss) widens ECU → CU → MCU → MS to the first scale that frames them (`room_blocking._WIDER`); `annotate` writes that scale back and lists it in `camera_fixed`. Farther off, or no scale frames them: the shot stands and the conflict is reported.
- **Medium shot**: a group is only in-frame people within 3 m of the subject (`_group`); farther people are background. In portrait, a side-by-side group shows head to knees or toes (`room_blocking._framed_scale`).
- **Feet**: a CU/ECU whose focus names feet or shoes frames them from above (`blocking.feet_shot`).
- **Over-the-shoulder**: the shoulder is the nearest in-frame person within 1.3 m on the camera side, or the one the subject looks at within 2.2 m, or a deep-focus partner (`_deep_partners`). Only `Deep` keeps the scale's lens; else a long lens. Only someone in the camera's input set can be the shoulder. A `camera_position` asking over a person's shoulder gets it even when it also names an anchor. The camera stays on the entrance side of the line between them (`room_blocking._line_side`), at the subject's eye level but not below a taller partner's shoulder. A lost shoulder drops the partner from frame; a shoulder facing the lens is described by its face.
- **Point of view** (`room_blocking._pov`): an MS/WS whose `camera_position` puts the lens over the subject's own shoulder or behind them toward an anchor looks past them at it (the anchor after "toward" first), unless another person the camera is built on is > 40° off that look. High angles rise from the subject's eye. A low solid between subject and target lifts the lens 0.2 m over it; a lens above the head backs off until the head is in the lower frame (`_over_look`, `_keep_head`).
- **Screen insert** (`blocking.screen_device`): a close or medium shot whose focus names a phone, laptop, monitor or car display stands over the right shoulder of its viewer (`positions.screen_viewer`), aimed at the screen, and asks for it flat-on and legible (`blocking.screen_line`).
- **Dutch angle**: rolls the sketch 10° (`DUTCH_DEG`); the location refs are rolled and cropped to match (`panels._dutch`).

## View turns (`room_blocking.facing_view`)

The panel's view is replaced when:

- a close shot's camera would see the subject's back (or, in dialogue without `profile` in `camera_position`, their profile): turn to the face, unless at MCU/MS that loses someone the panel's own view shows (`_shown`). CU/ECU always turn.
- the subject looks at a landmark the panel wants (`_wants_landmark`: the focus names it, or a "from behind" `camera_position` names an anchor beyond them): the view within 40° of it seeing most of the face.
- the camera frames none of the panel's people: the view framing the most, same heading first.
- in a group or wide shot one body covers another's head (`_hidden`): the view showing the most uncovered, on the entrance side.
- a close single of someone looking at an unshown partner within 4 m stands across their line (`_off_side`, `_axis_flipped`): the nearest view on the entrance side that still sees the face. A camera within `_AXIS_SLACK_DEG` (20°) of their eyeline, a reverse over the partner's head, crosses nothing.

An `axial` cabin (a vehicle template room, or a place ≥ 2× as deep as wide entered at an end) is filmed along its length: side-wall views (`SIDE_VIEWS`) are never candidates, and `room-views` does not render them.

Candidates are views whose ref JSON exists, whatever their PNG or QA (`usable_views`); ties go to the view camera nearest the shot's. Pass 2 gets the turned view in CAMERA PLACEMENT (`passes._turn_views`); `annotate` writes it into `location_references`. A `BG:` line naming an anchor wholly behind the camera was written for another view: `annotate` drops it (`stale_background`) and the block's background line stands.

## Who and what gets drawn

- **Intent vs visibility**: Pass 1A writes `must_show` and `must_hide`. The camera is built on the focus plus `must_show` (`room_blocking._intent`; fallback: the authored `in_frame`, written into `must_show` once). Who is drawn is derived (`_derived_framing`): intended people the camera shows plus anyone else shown by head, chest or body at the edge (not the over-the-shoulder partner, nor whose POV `camera_position` names: `_pov_of`; a bare mention there lists the frame, it is no POV), minus `must_hide`. A `must_hide` person in view turns the panel to a view hiding them. `annotate` writes `in_frame` and syncs `references`. Panels without blocking keep Pass 1A's `in_frame`.
- People not drawn get "do not draw" and no mannequin.
- An edge-cut person is foreground and soft only as the OTS partner or nearer than 0.7 of the subject's depth (`room_blocking._edge_text`).
- **Frame inventory** (`inventory_line`): head count plus every standing object on the frame (`room_models.FLOOR_STANDING` minus `WALKABLE_CATEGORIES`), left to right, with side and distance; chair rows seat by seat, empty seats marked. "Directly behind" for a head within 0.12 of the frame width and 0.6 m deeper (`_in_front_of`).
- **Table line** (`room_blocking.table_line`): two or more seated people within 0.8 m of one table: its run in frame, each one's edge, and how two sit. Its line starts `Table:`.
- **Resting props** (`room_blocking.resting_props`): a prop resting at an anchor with its floor point in frame gets "lies at [anchor], draw it". A CU/ECU/MCU > 4 m from it neither draws nor references it unless the focus names it (`_far`).
- **Low props**: a CU/ECU/MCU drops a prop resting low (knee, pocket, floor: `blocking.below_frame_props`) that no focus names, and says not to raise it into frame (`canonical_panel_refs` and `annotate` apply it).
- **Parallel activity** (`_parallel_actions`): Pass 1A's `parallel_action` reaches only framed entities; `annotate` writes a prop's `in_frame`; the video prompt's BACKGROUND MOTION lists them (`prompt_builder.background_motion`).
- **Doors** in another state than `leaf_state` are drawn so, with a line that the reference differs (`room_blocking.door_states`).
- **Outsized beings** (`room_blocking.outsized`: `human_scale: false`, crowds, colossal, airborne, ≥ 3 m): no mannequin; a panel of only them gets no blocking.
- **Aerial wide shots** (`blocking.is_aerial`: bird's-eye angle or an aerial/drone/crane `camera_position`, whole words only): keep `visual_disposition`, no block or sketch.
- `CONTEXT:` clauses about off-frame things are dropped from image prompts (`prompts.spell_orientation`).

# Cars

Car blocking applies when the location ref ends in `-Interior-From-Entrance` / `-Interior-To-Entrance`, or the scene's location is a vehicle with interior views.

- **Body** from the vehicle JSON (`sedan` | `suv` | `suv3` | `minivan` | `pickup` | `pickup1` | `truck` | `none`), else the first vehicle noun its descriptions name (`resolve_body`). Trains, buses, ships etc. get no car blocking.
- **View** is code's (`vehicle_geometry.Blocking.view`): `From-Entrance` when the seat camera looks rearward, `To-Entrance` otherwise; `annotate` rewrites `Interior-*` refs and keeps `Exterior`. Seated people's `in_frame` comes from the block (`room_blocking._car_shot`).
- The VEHICLE BLOCKING block replaces the anchor block in render, refinement and QA, and overrides lens and frame sides. Its sketch goes only to full renders; it widens to the interior PNG's proportions (`blocking.sketch_width`, `frame_band_line`). Seats are drawn without headrests.
- **Face turn** (`vehicle_geometry._face_turn`): a CU/ECU seeing the back of the head (or profile in dialogue) turns to the mount seeing the face. Only code-chosen shots turn; a written `vehicle_shot` is kept with a warning.
- **Speaker turn**: at MCU/MS/MWS, a mount seeing the back of the head of the panel's first speaker (`vehicle_geometry.speaker_seat`, from `dialogue`) turns too, a written `vehicle_shot` included; a profile is enough.
- **Car text** (`room_blocking._car_shot`): visual_start/end take the seat camera's header (`car_header`: scale, lens, angle, `cam@<shot>`); a car has no anchors, so `[ids]` lose their brackets and a seated occupant's position loses its anchor clauses and chest direction (`_in_cabin`).
- **Seat gate**: the judge reports `seats_seen` per person (row, window side, `seat_faces`, `head`: `qa_gate.SEAT_QUESTION`); `vehicle_geometry.seat_truth` holds it to the block, and a mismatch or a head view outside ±12° (`blocking.head_views`) is a `[CRITICAL] BLOCKING:` re-render (`qa_gate.apply_seat_gate`).
- **Seated posture**: one rule, `prompts.CAR_SEATED` (body square, only the head turns). Seats face the hood (`vehicle_geometry.seats_face`); a head turned > 90° reads "glancing back over the shoulder, the body square" (`_facing`). Heads turn at most `HEAD_TURN_MAX_DEG` (100°: `head_yaw`). `panel_lint.twist_issues` retries text that twists a seated body; Passes 2 and 3 get the rule when Pass 1A seats someone (`passes.car_seated`). `annotate` writes each drawn occupant's PROFILE token (`room_blocking._seated_line`, `vehicle_geometry.profile_tokens`).
- **OTS** in a car: the shoulder owner is beside the lens, out of frame (`Blocking.hidden`).
- **Implied driver** (`vehicle_geometry.seat_driver`): a moving car with riders and a free wheel gets a driver (`driver_ref`, else an extra `Driver`), unless parked, engine off or self-driving (`_PARKED`).
- A side shot of a sedan's rear seat steps forward past the C-pillar (`_side_camera_y`).

## Lost and found

- `lost_found.collect` (run by `positions`, written every run): each prop with a ref that `resting_props` puts at an anchor is recorded per place from its drop panel to its pick-up (held, at another anchor, listed at another place, or a line of the panel's state, visuals or motion naming it goes away: `lost_found.departure`, accelerating, driving / pulling / carried / dragged away or off, towed; not 'leaves'); a vaguer mention here keeps it lying. Bodies are picked up the same way. Detour scenes neither drop nor see.
- `lost_found.dress` (storyboard, panel-by-panel QA, blocking-sketches, sheets) adds the record's prop to each panel between, marked `lost_and_found`, unless the panel lists it; its ref joins `references` only when `room_blocking.prop_seen` says the shot shows it, and the block's "draw it" line is what QA expects. Records whose drop panel no longer lists the prop are skipped. A record may be edited by hand.
- The sketch draws a carried prop lying on a zone as a box sized by its kind (`RoomBlocking.carried`; a Vehicle ref gets a car's box, a thing too small for the sketch none); one on furniture keeps only its block line. Its box stands at one spot for all the panels it is carried in (`room_blocking.clear_spot`): the nearest to its zone, unturned or turned 90°, clear of every person those panels place (a lying body 1.1 m, others 0.5 m); the block then says it lies by the zone, clear of everyone there, and its frame side and visibility come from that spot. `room_blocking._RESTING` counts parked, abandoned, wrecked, overturned and crashed as lying. The resting verb may stand in the prop's `position` or its `parallel_action` (`resting_props`).
- **Bodies** (`lost_found._down`: lying, and its own pose or position says dead, lifeless, motionless, unconscious or lies/goes limp, or its action says lies dead/still): recorded at the resolved `pos` of the first panel it lies dead in (`positions` collects after `annotate`). Later panels at the place pin it there (`room_blocking.PINNED`, a pose `source: pinned`), since placements name the living; a panel that forgets it gets it back as an actor with `in_frame: False`, drawn and given its wardrobe ref only when the shot catches it. Listed alive or at another place, it is picked up.

