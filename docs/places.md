# Places: views, anchors, sketches, truth chain

## Views

A place is several refs, one per camera, all rendered empty.

- **Room**, 10 views (`artist/view_catalog.py`): `View-From-Entrance` (VFE), `View-To-Entrance` (VTE), `View-From-Left-Wall`, `View-From-Right-Wall`, `View-Center-To-Far`, `View-Center-To-Entrance`, `View-Center-To-Left`, `View-Center-To-Right`, `View-By-Far-Wall`, `View-By-Entrance`.
  - Center and By-* (`view_geometry.CUT_STATIONS`) cut the room at their station, as wall views cut `WALL_INSET_M` in (`view_inset_m`); the reference's lens stands back behind the cut (`_view_rig`), outside the room if it must. A By-* station lies `by_run_m` from its wall (`BY_CUT_M`, `BY_DEPTH_SHARE` of a shallow room).
  - An object centred before a station's cut whose far face reaches over `CUT_STRADDLE_M` past it is partial: the sketch keeps it sliced (`room_sketch._cut`, `sliced_ids`) and the anchor block lists it under OBJECTS PARTIALLY VISIBLE, pointing at the sketch. Both sides apply the same rule. A wall view's cut still hides whole what stands against its wall.
  - Panel cameras on a station stand at its spot with its in-room lens (`room_blocking._panel_rig`): the reference's cut would strike people behind the station.
- **Vehicle**: `Exterior`; `Interior-From-Entrance` (from the rear-view mirror, looking back); `Interior-To-Entrance` (from behind the rear seat, looking at the windshield). These are the cameras of the car shots `mirror-back` and `rear-center-forward`.
- **Outdoor place**, 6 views:
  - `View-Primary` stands at the anchors' *station* (`anchor_points.station`, about a quarter in), looking ahead.
  - `View-Opposite` stands three quarters along, looking back.
  - `View-Ortho-Primary` (right) and `View-Ortho-Opposite` (left) stand at the side edges at mid-depth, in the facade; the sketch cuts the facade 0.5 m past its street face (`view_geometry.view_camera`, `room_sketch._edge_cut`). A facade whose back stops up to `CLEAR_M` short of the edge still holds the camera.
  - `View-Primary-Ortho-Wide` (the right side) and `View-Primary-Opposite-Ortho-Wide` (the left side) show a long run of one side: from the other side's curb, `CLEAR_M` off its facades' street face (`WIDE_KERB` in without one), `WIDE_ALONG` in from the end behind the camera, turned `WIDE_YAW_DEG` off square toward the far end, on a 24 mm lens (`WIDE_HFOV`); off the edge, so nothing is cut (`view_geometry.wide_camera`, `view_catalog.WIDE_VIEWS`). Frame-side and direction tables read each as its ortho view (`VIEW_ALIKE`). Their headings are diagonal unit vectors in metres; the anchor block measures depth in metres. Older casts get them from `room-views`. Not on rooftops; `positions` never moves them.
  - A non-Primary camera inside any other solid taller than the eye, or within `CLEAR_M` of its face, steps forward until clear; one standing in a pool steps back behind it, to see across it (`view_geometry._out_of_solids`). Facades are `room_models.is_facade`: a facade word that names the thing, not one after a preposition ('table against facade' is a table).
  - A raised station's views all turn in place on its deck.
  - A view with an `anchor_points.custom_stations[suffix]` entry (`[x, y, fdx, fdy]`, x and y within `STATION_SPAN`, the heading normalised; anything else is warned and ignored) stands there (`view_geometry.custom_station`). `positions` sets one for each derived view not yet rendered (no PNG, or `needs_regenerate`), never View-Primary: the default heading, centred on where the place's panels show people (in-frame `pos`, else the placement anchor's middle, plus `ACTIVE_MARGIN_M`), as near as that fits the view's lens, at least `STATION_NEAR_M` off, never farther than the default, out of solids (`view_geometry.active_station`, `positions.active_stations`). It applies in memory for the cameras and is saved only with `--write`; the views it wrote are listed in `auto_stations`, and only those are replaced: a station set by hand is kept.
- **Rooftop** (`utils.rooftop`: an Outdoor place whose name says roof), 9 views laid out on `room_geometry.roof_box_m`, not on the place's box (which spans the street). The roof box is the decks under the station plus the building's own roof surfaces within 0.5 m of them (never one named adjacent or neighbouring).
  - `View-Primary`: high oblique aerial from behind the rear edge, as high as it stands back (1.5 × the roof's longer side, ≥ 10 m). Rendered from the anchors' sketch when they exist; judged as an aerial (`critic.analyze_outdoor_description(rooftop=True)`).
  - Per edge (Front = +y, Rear, Left, Right): `View-<Edge>-Edge-Out` (2.5 m in, 3 m up, pitched 25° down past the parapet) and `View-<Edge>-Edge-In` (4 m out, 5 m up, aimed at the deck's middle). See `view_catalog.ROOFTOP_EDGE_VIEWS`, `view_geometry.rooftop_rig`. Frame-side and direction tables read an edge view as the street view of its heading (`ROOFTOP_ALIKE`, in `VIEW_ALIKE`).
  - Panels use only the edge views. A panel on the aerial or a station view starts from the edge view seeing the most faces (`room_blocking._end_view`), then turns as any panel does.
  - A panel camera 2 m or more from its edge view's camera gets a block line: take materials, light and objects from the reference, never its framing, lens or scale (`room_blocking.view_apart_line`).

## Landmarks

An outdoor place is told apart by its landmarks (`room_geometry.LANDMARKS`): a landmark is an object at least `LANDMARK_HEIGHT_M` (2 m) tall, marking at most `LANDMARK_GAP_M` (15 m) of depth, and not something every stretch has (a door, a window, a curb).

- Casting writes the rule into the View-Primary slot; the View-Primary render gets it (not an aerial, not a place without ground); the View-Primary QA (`critic.analyze_outdoor_description`, not a rooftop) treats a side without them, marks too alike to tell, or mirrored sides as a high-severity architecture issue. It gets the render's own frame (`anchor_prompt._anchor_visibility_block`, `frame_block`, from `room_qa.evaluate_view`): what lies outside the frustum or behind the lens is never asked for, and a side's landmarks count only in frame. Derived views never get it: they copy the truth view.
- The anchor reading (`room_anchors.run_room_anchors`) asks for a height on every object, one object per building, and zones named after the landmark they lie by. `room_geometry.landmark_issues` checks the result: a built side with a stretch over 15 m unmarked, a tall object running further (split it), more than half the landmarks twinned across the street, a missing height, a zone over `LANDMARK_REACH_M` (6 m) from every landmark or not named after the nearest. A failing reading is retried once with its issues; what is left is saved as `landmark_issues` on the JSON and logged: the image lacks them, re-render View-Primary.
- Blocking names the nearest landmark within 15 m after the anchor, outdoors only (`room_blocking.landmark_clause`): in the block's actor and prop lines and in `visual_disposition` ("at [zone], 3 m from [tram-pole]").
- Places that already have a screenplay keep their anchors; the check only reports on them.

## Sun

One sun per Outdoor place: `anchor_points.sun` (`azimuth_deg` in `facing_degrees_y` terms, `elevation_deg`); default behind View-Primary over its left shoulder at 40°. Every view's render and QA text and every outdoor panel's blocking gets a `SUN:` line for its own camera (`blocking.sun_line`), overriding camera-relative sun wording. The light text (View-Primary's description for views; `lighting_master` + `lights_and_camera` for panels) adjusts it: overcast, rain, fog drop the sun; night or moonlight too unless a time of day is named; dawn, sunset, golden hour → 15°; noon → 65°.

## Terrain

- Outdoor view cards carry `ground` (`false` for open sky, space or water) and `medium` (`air` | `water` | `vacuum`); missing = ground under air (`ledger.terrain`). Casting writes one value per place (`bible_casting.terrain_of`) and backfills older cards without a rewrite (`_backfill_terrain`).
- No ground: no anchors, sketches or blocking (`room_qa.places_without_anchors`); station views render from View-Primary alone as a backdrop plate.
- Water: no sun line. Vacuum: the sun stays, shadows pitch black.
- `annotate` writes a panel's `terrain` when it is not ground under air; `prompts.place_physics` turns it into a motion line and a sound line for render and video prompts; Pass 3 gets both per place (`passes.terrain_block`).

## Raised station

A station above the ground around it (rooftop, balcony, bridge deck, cliff edge).

- `anchor_points.station_level_m` (clamped to 300; `room_geometry.level_check` logs one above storeys × 3 m) and a `level` (`station` | `ground`) per object and zone. z = 0 is the station floor; a ground object's z and `height_m` are from the ground.
- Always read anchors through `room_geometry.rebased`. It fills a missing `level` (station when the footprint overlaps the station's decks), and rebases anchors that put z = 0 on the street with the station's deck over 1 m up.
- The sketch lays the ground at −level with a building mass under the decks. People at a ground anchor stand at −level; solids block only their own level; a ground object in the background reads "below, N m down".
- A `motion_action` to the other level is a camera conflict unless it falls (no stairs between levels are modelled).
- A roof, balcony, terrace, bridge or cliff place without the field logs `re-run room-plan ROOMS=<place> FORCE=1`.

## Coordinates and anchors

- x runs image-left → image-right as seen from the entrance; y runs entrance → far wall. "Left wall" is the left wall in VFE.
- `anchor_points` on the VFE (outdoor: `View-Primary`) JSON: positioned, sized doors, windows, furniture and standing zones. Sketches, positions and panel cameras are computed from them. Ids come from `room_vocabulary` (`detail-rooms`).
- The screenplay is placed on anchor ids: never regenerate anchors of a place that already has a screenplay; make the rest fit them.

## Truth chain

- Room: VFE is truth; VTE renders from VFE; every other view from VFE + VTE + a 3D sketch. Outdoor: `View-Primary` is the only truth.
- A view is truth only after it passed QA.
- A new VFE image invalidates VTE and the derived views and drops VFE anchors, except anchors from the floor plan and an anchored rooftop's aerial (`room_qa._vfe_changed`). A new VTE invalidates the derived views. A sketch change never stales VTE; a changed plan sketch stales VFE.
- A passed view is skipped while its PNG hash matches `qa.png_sha256`.
- `needs_regenerate` on a ref JSON marks its PNG stale; `refs` and `room-views` re-render it.

## QA bands (room views)

- Scores: style, architecture, geometry; the minimum decides (`critic.decide_room_view_action`): `< 5` re-render, `5–7` re-render with corrections, `8` targeted edit, `≥ 9` accept. `≥ 7` with only low-severity issues, or with nothing to act on (no issue, edit or re-render asked), is accepted too (`critic.normalize_room_view_qa`). After failed targeted edits, a `≥ 7` view with no high-severity issue keeps its image rather than re-rendering (`room_qa.run_view_qa_loop`).
- A candidate replaces the live PNG only when it scores better; the live PNG is judged once.
- A view out of attempts is `accepted` (`qa.warnings: [stop_after_max_attempts]`, best image kept) and not judged again while its PNG is unchanged; `FORCE=1` re-renders. Old `failed` records are settled the same way (`room_qa._settled`).
- An accepted truth view is not truth. By default an accepted truth view with overall >= `ROOM_QA_FULL_REGEN_BELOW` is treated as usable (`unverified_truth`, warning logged) and does not block the chain; `--strict-truth` blocks any accepted (not passed) truth view. `--allow-unverified-vfe` / `--allow-unverified-vte` continue past a non-usable truth view. An API error marks a view `blocked`.
- Views along an `axial` room get `room_qa.LONG_SPACE_RULE` (past mid-depth, wall fixtures judged by side, order, presence).

## 3D sketch

A flat-colour render of the anchors from the view's camera (Blender, or pyvista). It fixes camera, perspective and placement; materials come from truth images. Where it exists (VFE from the plan, derived views, panels) it is image 1 in the render prompt and geometry-only truth in QA. VTE renders from VFE alone.

Camera (`view_geometry._view_rig`):

- A wall view (VFE, VTE, side walls) stands behind its removed wall, level at mid-wall height (`room_geometry.room_eye_m`), far enough back that at the `WALL_INSET_M` cut the frame just fills the room's cross-section: floor, side walls and ceiling enter at the cut, nothing past them. `ROOM_LENS_HFOV` (75°), widened up to 90° when the setback hits `MAX_SETBACK_M`.
- The entrance wall's doorway is cut at its door anchor; a closed leaf keeps the wall whole (`shapes._build_room`).
- A floor anchor whose stated foot is within `_RESTING_TOL_M` of a floor piece's stated top under it stands on that top (`room_sketch._resting_top_m`).

Shape rules (`render3d/shapes.py`, `room_models.py`):

- Office, desk, swivel, executive chair or armchair (`room_models.is_swivel`): chair on a five-star base. A sofa under 1 m is one seat.
- **Raked seating** (`prompts.RAKED_SEATING` in casting, the vocabulary and `PLAN_RULES`; `room_models.tiers`, `shapes._tiered_seats`): seats in rows are one object per block with `tiers` and `tier_rise_m` (unstated: its kind's, `room_models._KIND_RISES`: cinema `CINEMA_RISE_M`, theatre `THEATRE_RISE_M`, lecture theatre or "raked" `RAKE_RISE_M`; flat pews 0), facing what they watch, row 1 at the front; the sketch draws a riser, a bench and a back per row, ignoring the block's `custom_shape`. An object with `tiers` is a chair block one seat high whatever its category (`room_geometry.seats_in_rows`, in `rebased`); a landing, pedestal or flight over the rake no higher than its top row is neither drawn nor stood on (`stepped_by_rake`). A named seat in a block's aisle fails the plan (`room_plan._aisle_seats`). The plan takes the rows its vocabulary description counts (`room_plan.rows_described`); a rake is floor, never an obstacle in the plan's checks, so anything else standing in the rows under the top row fails the plan (`room_plan._stand_issues`; a ring's arena floor and the strip behind its top row are free), as does a row rising over `prompts.ROW_RISE_MAX_M` (`_steep_rows`, `custom_shape` steps included) or shallower than `ROW_TREAD_MIN_M` (`_shallow_rows`). A show floor's marks (centre, toward each stand, the performers' gate) are vocabulary zones (`RAKED_SEATING`). An outdoor place's stands are seating blocks too, never facades (`STREET_FRONTAGE`; `RAKED_SEATING` in the street vocabulary and the outdoor anchor prompt); its plan takes each block's rows, stated rise and opening (`inner_x 40 m`) and each object's stated height (`heights_described`, `_HEIGHT_SAID`) from the vocabulary when the anchors drop them (`room_plan.rows_described`, `_SEAT_ROWS`, `_RISE_SAID`), reads a z given in metres as a share of `room_height_m` and drops a room-wide entry planned as one object over the place (`room_plan.described`) and gets the same checks (`room_plan.stand_checks`), plus a block its vocabulary describes in rows planned with none (`_solid_stands`) and a wire planned corner to corner or under `WIRE_LOW_M` (`_wire_issues`; the height its vocabulary states, "14 m above", is taken, `_ABOVE`). A high wire is never a deck a station stands on (`room_geometry._deck`). An awning, canopy or roof over the rows is never them; a mast or box reaching the top row at the back, or a wall within `STAND_EDGE_M` of the front, is not in them. A zone on a show floor (a patch named arena, sand, ring, pitch, stage, or a ring's opening) needs no landmark beside it (`room_geometry.landmark_issues`).
- **Rings** (`RAKED_SEATING`'s arena sentence; `room_models.is_ring`, `is_oval`): stands all around an arena, circus ring or pitch are one block with `tiers`, `facing_degrees_y` −1 and an opening `inner_x` × `inner_y` (shares of the block); an opening given in metres (`inner_x` 40) is read as its share; without one, `room_geometry.ringed` (in `rebased`) takes the largest patch, else fence, centred inside, else opens it by its rows' depth (`RING_TREAD_M` a row each side, leaving at least `RING_OPENING_MIN_M`), else warns and keeps one flat block. `ring_shape` rect or oval (else oval when its words say round, circus, amphitheatre); `aisles_deg` cut `RING_AISLE_M` gangways. The sketch draws per row a riser and a bench, four sides or `RING_SEGMENTS` pieces (`shapes.ring_boxes`), and the lens meets those pieces, so a lens over the arena strikes nothing. The plan treats a ring as walked through and holding what stands on its arena floor; a seat in any block in rows is held, not a clash; a non-tiered walkable platform over `HALL_DECK_SHARE` of the floor and `HALL_DECK_M` up fails (`room_plan._slab_stands`); a fence is its walls (`_parted`); the entrance sill is reached by the rows' top landing.
- **Hall scale** (`prompts.HALL_SCALE`, `HALL_SCALES`): the first clause of the room-wide description names the kind in whole words (`room_geometry.hall_scale`: a cinematic shot is no cinema); a hall lower or smaller than its kind's least height and floor goes back to the vocabulary critique with the numbers, and fails the plan (`scale_issues`); a lecture theatre is sized by its rows, a warehouse checked for height only.
- **Raked hall** (`room_geometry.rake_floor_m`, `room_sketch._rakes`, `shapes._rake`): the rows' steps span the room's width (aisles step with them) and a landing at the top row's floor runs behind it to the wall, when that wall is no farther than `RAKE_LANDING_MAX_M` (4 m) or the rows' own depth (a stand in an open arena has none); the room is at least `RAKE_HEADROOM_M` over the top row (`resolve_room_height_m`); a hall raised past its stated `room_height_m` keeps its anchors' planned metres, wall objects standing on the rake floor under them, doors exactly on it (`room_geometry.raked_up`, in `rebased`). A rake rising toward the entrance raises the entrance floor (`entrance_floor_m`); VFE's lens stands at the landing's rail (`rake_rail_m`), the cut just ahead of it. A view across a rake aims at `_AIM_HEAD_M` over the floor at its far end (`room_sketch.across_rake`): down at the stage, up at the last row. Every other view and panel camera stands on the rake floor under it (`raked_floor_m`).
- **Bed facing** (`PLAN_RULES`, `room_plan._stated_head`): a bed's, gurney's or stretcher's facing points to its foot; notes putting its head end at a wall must agree.
- **Bedside tables** (`room_plan._bedside_issues`): stand within `BEDSIDE_GAP_M` of the nearest bed, beside its head half; else the plan is retried.
- **Fronts** (`room_plan._front_issues`, `room_geometry.FUNCTIONAL_LAYOUT`): `FRONT_CLEAR_M` before a screen, cabinet or shelf against a wall (its front is the side away from that wall) holds nothing taller than `LOW_M` or the face's lower edge; seats, a worktop before storage, the support and an object the vocabulary puts `in front of` it are exempt. The vocabulary, its critique and `PLAN_RULES` state the same rule.
- **Service counters** (`room_plan._service_issues`, `room_geometry.SERVICE_COUNTER`): a bar, shop, checkout or reception counter (by its id, label or vocabulary; a kitchen worktop is not) keeps `STAFF_AISLE_M` of floor between its long side nearer a wall and that wall or what stands before it; one with a zone behind it is left to the zone's aisle check. The vocabulary, its critique and `PLAN_RULES` ask for `SERVICE_AISLE_M`.
- **Long seats** (`room_sketch.long_seat_facing`): a bed, sofa or bench turns by its facing (`FACING_ALIGNED`), snapped to its footprint: a bed's foot along its length, a sofa's front across it.
- **Cabins** (`room_geometry.CABIN` in the vocabulary, its critique and `PLAN_RULES`; `room_models.is_cabin`): a booth, cubicle, kiosk or lift car people stand in (its head noun: a `phone-booth-door` is a door) is a generic object drawn by its `custom_shape`, glass in tone `glass`. A door or zone within `CABIN_FACE_M` of its footprint is in its own walls: no partition across the room, no wall check (`room_geometry.cabin_at`), and drawn as a glass pane in its frame when the cabin's shape has glass, as is any door whose id or label names glass (`room_geometry.glazed`); the plan fails a cabin without operations, under `CABIN_INSIDE_M` deep, or with its door or zone off it (`room_plan._cabin_issues`); its footprint is stood in, not an obstacle to zones and paths.
- The lens clears its space: an object around the lens or across the first 0.5 m toward the subject (stopping 0.15 m short) is struck from sketch, section cut and frame inventory (`shapes.blocks_lens`); a `custom_shape` is met by its parts (`shapes.custom_parts`).
- A door, archway or portal off every wall indoors is an interior doorway inside a built partition; an opening with no `opens` has no leaf (`room_models.partition_pieces`, `door_opens`).
- Parapet / breastwork: solid low wall under a coping. Pitched, gabled, sloping or hipped roof: a gable. Balustrade: balusters, only when railed.
- Glazed walls are windows; glass is translucent (`shapes.GLASS_OPACITY`) and hides no line.
- Outdoors: a tree's trunk reaches its crown, sized for its height (a palm's anchor is its trunk), the trunk at most `shapes.TRUNK_MAX_R_M`; a parasol is a pole and canopy; a pool is coping round water at ground level whatever height its anchor states; a flower bed is a low hedge; a facade, building or pavilion is the generic block whatever it houses. Text after `beyond` is a place, not the head noun ('palm-beyond-wall' is a palm).

## Complex

A building, apartment, office, ship, station or estate several places belong to: `bible['complexes']` (`{key: {name, kind, members, vehicle, design, anchor}}`).

- `design` (era, materials, palette, fixtures, signage, wear; `archivist.shared_design`) is read by casting, `detail-rooms`, renders and QA (`room_qa.with_design`; never baked into `visual_desc`).
- **Style anchor**: the Room member with the most references, else such an Outdoor member. Other members of its type render and are judged with its passed truth image as look-only (`room_qa.style_anchor_png`); a clear departure caps `style_score` at 7.
- `custom_prompts/config.json` `complexes` (`{name: [member, …]}` or `{name: {members, anchor}}`) wins over the model.
- A complex never enters `bible_hash`: regrouping relinks cards, never rewrites them.

## Stairwell

- One storey of a dog-leg stairwell is the `stairwell` template (`vehicle_templates/build.py`, `kind` building): floor landing with the storey door and two flat doors, a lower flight to a half landing under the window, an upper flight to the ceiling opening where the next storey begins; `room_height_m` is `STOREY_M`.
- Every storey is the same module: a descent from the roof to the basement walks it storey by storey (upper flight down, half landing, lower flight down, floor landing), the roof's stair door and the basement door being the ends. The storey a shot is on is not geometry: it is the panel's `state.storey` (`prompts.STOREYS`, `docs/screenplay.md`), on `storey-sign`.

## One level, one room

- One walkable level is one room: an attic, loft, mezzanine, gallery or theatre balcony is its own place of the complex (bible rule 5), the stairs part of the lower room.
- `room_geometry.LEVEL_OPENING` reaches detail, render, QA and casting prompts through `view_rule`: stairs up end at an opening, the floor beyond is not drawn.
- `room_plan._level_issues` rejects a flat walkable floor above `shapes.HEADROOM_M` in a new plan; a step, stage, podium or half landing below it stays. Rooms planned before the rule keep their anchors (and decks on posts) until re-planned.
