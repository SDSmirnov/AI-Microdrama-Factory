# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

The project turns a Russian novel (episode files `s01e01.txt`, …) into cinematic keyframe images and video clips.

```
book ─split-book─► episodes ─logic─► fixed prose ─bible─► story bible
     ─casting─► reference cards (characters, rooms, vehicles, places) ─refs / room-views─► reference PNGs
     ─screenplay─► scenes + panels (animation_metadata.json) ─storyboard / panel-by-panel-with-qa─► panel PNGs
     ─animation─► clips ─autocut / tts / dub / subtitles─► finished video
```

Three model backends:

| Job | Backend | Selected by |
|-----|---------|-------------|
| Text | OpenRouter (default), Gemini, `debug` (logs prompts, no API), `manual` (you type the reply); or a local server for text only: `opencode`, `openai-compat` | `--llm`; `AI_TEXT_LLM` overrides text calls |
| Images | OpenRouter or Gemini | `--llm` |
| Video | Veo, Grok (xAI SDK), Grok via OpenRouter | `animation <provider>` |

## Everyday commands

```bash
make help                                    # every target with a one-line description
make production NOVEL=s01e01.txt             # recommended end-to-end chain (see "Make chains")
make symlink-lib DIR=../my-series            # link cli.py, lib, web, Makefile.base into a series dir (its Makefile: `include Makefile.base`)
python cli.py --llm gemini --style vertical_9_16_long_arc <command> ...   # --llm and --style go BEFORE the command
python -m pytest                               # test suite (~1060 tests, ~4 min)
make test                                      # same, via the Makefile
make test-fast                                 # skip the slow Blender render tests (~15 s)
make lint                                      # ruff check
```

Makefile defaults: `LLM=gemini`, `STYLE=vertical_9_16_long_arc`, `PROVIDER=grok`, `NOVEL=s01e23.txt`, `SCENE=all`, `PANEL=all`. The CLI's own `--style` default is `vertical_9_16_microdrama`. Make variables map to CLI flags (`FORCE=1` → `--force`, `ROOMS=a,b` → `--rooms a,b`, `DRY_RUN=1` → `--dry-run`); read the target in the `Makefile` for the exact mapping. `AI_*` make variables are exported to the CLI as environment variables.

## Environment

API keys (only the ones your backends need):

| Variable | Needed for |
|----------|-----------|
| `OPENROUTER_API_KEY` | `--llm openrouter` (CLI default) |
| `IMG_AI_API_KEY` (or `GOOGLE_API_KEY`) | `--llm gemini` (Makefile default), Veo, TTS, dubbing |
| `XAI_API_KEY` | `animation grok` |
| `ELEVEN_API_KEY` | `tts sfx` |

Optional overrides, grouped. Defaults in parentheses.

- **Reasoning effort:** `AI_QA_REASONING_EFFORT` (`medium`; room and panel QA judges), `AI_IMAGE_REASONING_EFFORT` (`medium`; image renders and edits: OpenRouter chat `reasoning.effort`, Gemini `thinking_level`; not the OpenRouter Image API). A model that rejects it is called again without it, and the backend stops sending it (`BaseLLM._with_image_reasoning`). `''` turns either off.
- **Models:** `AI_TEXT_MODEL` (`google/gemini-4-hydrogen`), `AI_IMAGE_MODEL` (`google/gemini-nano-banana-2.1`), `AI_GEMINI_MODEL` (`google/gemini-3.8-flash`), `AI_QA_MODEL` (= text model; judge for `consistency`, `autocut`, `stress-refs`). `room-views` and `panel-by-panel-with-qa` ignore `AI_QA_MODEL`: they always judge with `QA_JUDGE_MODEL` = `google/gemini-3.8-flash` at `AI_QA_REASONING_EFFORT` (medium) (`lib/core/project.py`).
- **Text-only backend** (`lib/llm/text_only.py`): `AI_TEXT_LLM` (`opencode` | `openai-compat`; unset = `--llm`) takes `make_json` / `make_text`; images, vision judges (`_make_vision_llm`), speech and video stay on `--llm`, built on first use. Ignored under `--llm debug` / `manual`. `AI_TEXT_LLM_MODEL` (not `AI_TEXT_MODEL`, which the judges and `dub` still read): `<provider>/<model>` for opencode (server default if unset), the server's name for openai-compat (required). opencode: `AI_OPENCODE_URL` (`http://127.0.0.1:4096`), `OPENCODE_SERVER_PASSWORD` (start `opencode serve` with the same value); its `generate` API takes only a prompt, so system prompt and schema are inlined and top-level `required` keys are checked and re-asked; sessions open in an empty temp dir because opencode loads a session directory's `AGENTS.md`/`CLAUDE.md`. openai-compat: `AI_TEXT_BASE_URL` (e.g. `http://localhost:11434/v1`), `AI_TEXT_API_KEY`; sends `response_format` json_schema and no `max_tokens`. Both: `AI_TEXT_RPM` (60), `AI_TEXT_TIMEOUT` (600 s). `logic` / `bible` cache keys do not include the model: use `--force` (`LOGIC_FORCE=1` / `BIBLE_FORCE=1`) after switching.
- **Language:** `TARGET_LANGUAGE` (`Russian`) — language of dialogue, voiceover and captions.
- **Throughput:** `AI_CONCURRENCY` (10 text workers), `AI_IMAGE_CONCURRENCY` (5 image workers), `AI_LOG_LEVEL` (`INFO`).
- **Image format:** `AI_ASPECT_RATIO`, `AI_IMAGE_SIZE`, `AI_PANEL_IMAGE_SIZE`, `AI_REF_ASPECT_RATIO` (default to the style's `config.json`; when set they override it); `AI_REF_DIR` (`ref_thriller`).
- **Seeds:** `AI_SEED` (21), `AI_SEED_STRICT=1` (same seed on every call instead of per-call variation).
- **OpenRouter:** `AI_IMAGE_BACKEND` (`auto` | `chat` | `image`), `AI_ROUTING_SORT` (`price` | `throughput` | `latency`), `AI_ROUTING_ORDER` (provider list), `AI_ROUTING_MODEL_SUFFIX` (`:floor` | `:nitro`).
- **Gemini:** `AI_SAFETY_LEVEL=default` restores SDK safety defaults (otherwise permissive).
- **Story:** `AI_EPISODES_COUNT` (`long_arc` arc length, 2 or 3).
- **Blocking and 3D sketches:** `AI_BLOCKING` (`sketch` = text block + 3D sketch, `text`, `off`; old name `AI_CAR_BLOCKING` still read), `AI_RENDER3D` (`blender` | `pyvista` | `auto` = pyvista when installed), `AI_DRIVE_SIDE` (`lhd` | `rhd`; a vehicle JSON's `drive_side` wins), `AI_PANEL_ANCHOR_BLOCK=0` (drop the anchor block from panel render and QA prompts).
- **Audio:** `AI_WHISPER_MODEL` (`medium`), `AI_WHISPER_DEVICE` (`cpu`), `AI_WHISPER_COMPUTE` (`int8`) for `dub` and `dynamic-subtitles`; `dub` uses `AI_TEXT_MODEL`.
- **Video:** `VIDEO_PROMPT_SIMPLE=1` (`grok-openrouter` sends the old pre-`prompt_builder` x.ai prompt, `prompt_builder.simple_video_prompt`: `ANIMATION_PROHIBITIONS`, fixed genre and lens lines, raw `visual_start`, `lights_and_camera`, `motion_prompt`, dialogue or off-screen voiceover; and the first frame alone, image-to-video), `NO_VOICEOVER=1` (every `animation` provider's prompt drops the panel's off-screen voiceover and its voice line, for voicing it separately with `tts` / `dub`; dialogue stays: `prompt_builder._without_voiceover`), `AI_VIDEO_TIMEOUT` (600 s Veo polling), `AI_VIDEO_MODEL` (`x-ai/grok-imagine-video-1.5`), `AI_VIDEO_ASPECT` (style aspect), `AI_VIDEO_RESOLUTION` (`720p`), `AI_VIDEO_MAX_REFS` (8 refs per clip), `AI_ERA_LOCK` (e.g. `1990s`; adds an era-drift guard line, off by default).

## Docker

The image contains the code (`/app`); a series directory (`docker-compose.yml`, `.env`, `custom_prompts/`, `ref_thriller/`, `cinematic_render/`, novel `.txt` files) is mounted at `/project`.

```bash
docker build -t ai-microdrama-factory:latest .                                              # once, from repo root
docker run --rm -v $(pwd):/project --env-file .env ai-microdrama-factory:latest <command> [args]
docker compose run --rm factory <command> [args]                                            # same, via compose
docker compose up webserver                                                                 # viewer: http://localhost:5005/web/index.html
```

The image has no Blender; it sets `AI_RENDER3D=auto`, so 3D sketches render through pyvista (headless EGL).

## Key concepts

Read these first; the stage descriptions below rely on them.

- **Ref (reference card).** A `ref_thriller/<name>.json` description plus its `<name>.png` image. Every character, room, vehicle, outdoor place and recurring object has refs; panels name the refs they show so faces and places stay consistent.
- **Character variation.** A separate ref `<Name>-<Variant-Label>` (a costume, an injury, a later look) linked to the base by `character_ref`; the base lists them in `variations`. Each panel actor picks one through `visual_ref`.
- **Views.** A place is several refs, one per camera position, all rendered empty (no people):
  - Room — 8 views: `View-From-Entrance` (**VFE**), `View-To-Entrance` (**VTE**), `View-From-Left-Wall`, `View-From-Right-Wall`, `View-Center-To-Far`, `View-Center-To-Entrance`, `View-By-Far-Wall`, `View-By-Entrance` (`artist/view_catalog.py`).
  - Vehicle — `Exterior`, `Interior-From-Entrance`, `Interior-To-Entrance`.
  - Outdoor place — 4 headings from one camera *station*: `View-Primary` (ahead), `View-Ortho-Primary` (right), `View-Opposite` (behind), `View-Ortho-Opposite` (left). One sun lights the place: `anchor_points.sun` (`azimuth_deg` in `facing_degrees_y` terms, `elevation_deg`), by default behind the View-Primary camera over its left shoulder at 40°. Each view's render and QA description and each outdoor panel's blocking get a `SUN:` line for their own camera — where the sun stands, which way and how long shadows fall — overriding camera-relative sun wording in `lighting_master` (`blocking.sun_line`). Its light text is View-Primary's description for views, the scene's `lighting_master` + `lights_and_camera` for panels: overcast, rain or fog drop the sun, night or moonlight too unless a time of day is named; dawn, sunset or golden hour lower it to 15°, noon raises it to 65°.
- **Room coordinates.** x runs image-left → image-right as seen from the entrance; y runs entrance → far wall. "Left wall" always means the wall on the left in VFE.
- **Anchors.** `anchor_points` on the VFE (or outdoor `View-Primary`) JSON: positioned, sized doors, windows, furniture and standing zones. They are the room's geometry; sketches, actor positions and panel cameras are computed from them. Their ids come from the room's `room_vocabulary` (kebab-case named positions such as `bar-counter`, written by `detail-rooms`).
- **Truth chain.** VFE is the base truth for a room, VTE is rendered from VFE, and every other view is derived from VFE + VTE + a 3D sketch. A view may only be used as truth after it passed QA. A new VFE image invalidates VTE and the derived views, and drops VFE anchors that did not come from the floor plan; a new VTE invalidates the derived views. A sketch change never marks VTE stale; a changed plan sketch marks VFE stale. A passed view is skipped only while its PNG hash matches `qa.png_sha256`, so a hand-edited PNG is QA'd again. Outdoor places work the same way with `View-Primary` as the only truth.
- **3D sketch.** A flat-colour render of the anchors (Blender, or pyvista in Docker) from the view's camera. It fixes camera, perspective and object placement; materials come from the truth images. Where a sketch exists (VFE from the floor plan, derived views, panels) it is image 1 in the render prompt and geometry-only truth in QA; VTE renders from VFE alone.
- **QA bands.** Room views are scored on style, architecture and geometry; the *minimum* decides: `< 5` full re-render, `5–7` re-render with corrections, `8` targeted image edit, `≥ 9` accept (`critic.decide_room_view_action`). A candidate replaces the live PNG only when it scores better; an API error marks the view `blocked`.
- **`needs_regenerate`.** A flag on a ref JSON whose PNG is stale; `refs` and `room-views` re-render flagged refs.
- **Story bible.** `story_bible/story_bible.json`: every entity of the whole book with facts, visual features and look variants tied to story time (periods), plus continuity conflicts between chapters.
  - A period has a `detour` kind (`none`, `flashback`, `foresight`, `vision`) and a `setting` (its era or world when not the book's; '' otherwise). A detour passage inside a chunk (located by its verbatim first and last words) gets its own detour period, and the facts inside it take that period.
  - An entity's base look is its first present one; an earlier, later or other-world look is a variant. Code sets each entity's `setting` from its base period and each variant's from its first period, so one entity can have looks in several worlds (a T-800 in human skin in 1984, bare metal in the 2029 war). Casting writes that `setting` into each ref's JSON and prompt, `refs` prepends it to the render description, and the screenwriter's REFS list shows it.
  - A chapter covers the set of its periods, flashbacks included (`chapter_window`), not the range between them.
  - Refs created from the bible carry `bible_hash`; a changed bible makes `casting` rewrite them.
  - Entity names: the model copies proper names in the text's own script (nominative), never transliterating; code romanizes them (`archivist.latin_name`, same table as `ref_key`), so one name gives one key in every chunk.
- **Panel.** One shot of a scene. The screenplay picks each scene's panel count from the style's `panel_count_options` (e.g. 4, 6, 9, 10, 12); each panel has a static frame and optional start/end frames for image-to-video.
- **Blocking.** Who stands where in a panel, and from which camera, computed in code from the anchors; see [Blocking](#blocking).
- **Shared prompt rules.** A rule that the render, critique and QA prompts must all agree on is one constant used everywhere. Change the constant, not one prompt:
  - `room_geometry.BEHIND_CAMERA`: what each view cannot see.
  - `prompts.DOOR_HANDEDNESS`: door mechanism, hinge side, state; a wrong-handed door is a high-severity QA issue.
  - `prompts.NO_LABEL_TEXT`: anchor ids must never appear as lettering in images.
  - `qa_gate.CRITICAL_TAGGING`: which panel defects the judge tags `[CRITICAL]`; appended to every style's panel-QA prompt.
  - `qa_gate.SCORE_SCALE`: what each panel-QA score means — a count of listed defects by severity (minor, major, critical; 10 none, 8 two minor, 7 one major, 3-4 one critical), and dramatic_intensity = 2 + 2 × the number of conflict, emotion, stakes and staging shown; in every panel-QA prompt after `CRITICAL_TAGGING`.
  - `qa_gate.QA_FIX_RULE`: the panel judge is QA and developer in one call — it reports (scores, numbered artifacts; every lost point is one), then writes the fix with the same refs in view: `fix_action` `edit` with art-supervisor `edit_instructions` strokes (`schemas.EDIT_OPS`: flip, turn, move, resize, dress, open/close, replace, …; one stroke may fix several artifacts; implications resolved, end state concrete, `ref` = the ref whose look it copies, sent with the edit and named in its note: `editor.edit_refs`, `_op_line`; a head or body turned in place is an edit, a person moved or a posture change a re-render), `regen` with `refinement_prompt` as the MUST list, or `none`. Appended to every panel-QA prompt after `CRITICAL_TAGGING`; `PANEL_QA_SCHEMA` keeps report before fix, and the Gemini backend keeps declared property order (`property_ordering`).
  - `prompts.MANNEQUIN_LEGEND`: the sketch mannequin's face and hair cap mark direction only; its limbs are a neutral pose, actions come from the text.
  - `prompts.POSTURE_CLASSES`: a blocking posture is a base class (a runner, fighter or jumper is listed as standing); in the legend and the panel QA judge's blocking block.
  - `blocking.BLOCKING_OVERRIDES`: a room or car blocking block wins over any lens, shot-size or side wording, including the style's lens rule.
  - `blocking.SHOT_SIZES`: the panel scale in words, in every blocking block.
  - Frame-scale rule: the panel QA judge measures scale against the block's Shot size and Bottom edge lines for the frame's aspect, and never asks for a tighter crop, a narrower group or another camera than the block gives. Worded per aspect in the style's `qa_frame_scale.md` (9:16 in `vertical_9_16_generic`, 16:9 in `action_movie_16_9_wide`); `qa_gate.FRAME_SCALE_RULE` is the aspect-neutral fallback.
- **Ledger.** `ledger.py` tracks each character's place, seat and wardrobe from panel to panel and scene to scene, and flags changes the story does not explain.

## Blocking

Who stands where in a panel is computed in code, not left to prose: car seats (`vehicle_position`) or room and outdoor positions (anchor + relation + posture, resolved to coordinates by `positions.resolve`). `room_blocking` projects them through the panel camera into:

- **a left-to-right line** naming the faces in frame in order (`order_line`: two people in one third both read `frame-right`);
- **a bottom-edge line** for ECU/CU/MCU: the body line the frame's bottom edge crosses on the subject (`blocking.bottom_edge_line`, `BODY_EDGES`), computed from the camera, so a 9:16 close-up that the width sets to the upper chest is not judged against a landscape 'collarbones up' crop. Tight scales fit `blocking.scale_frame_m` across the short side — the width in portrait, the height in landscape — from one table per orientation, so a CU ends at the collarbones in both;
- **a text block** per actor: frame side, depth, facing and eyeline (up/down, frame side, or just beside the lens when they stand by the camera), plus the background behind the subject. In a room that is the standing objects the axis crosses, then the wall and its distance, the ceiling height and each hanging object in frame or "do not draw" (`overhead_line`); outdoors, the anchors it crosses to the edge of the place, minus underfoot and overhead ones;
- **a mannequin sketch** from the same camera (head tilt capped at 35° so the face shows; the eyeline text keeps the true angle; each person's colour is fixed for the scene). It keeps the frame's height and lens but widens to the location view PNG's proportions (at most a 100° lens: `room_blocking.sketch_width`), so a close-up keeps the room around the subject; the frame is its undimmed central band, and the block says so;
- **`visual_disposition`**, camera-independent (`room_blocking.world_disposition`: each actor's `[anchor]`, whom they face — the person their gaze resolved to, else the landmark it names, else whoever stands ahead — distance to the nearest person). The panel render prompt then omits its `Disposition:` line.
- **`screen_directions`**, for the video prompt's LOCATION MAP (`room_blocking.screen_directions`, written by `annotate`; none on reversed panels): where the straight walk to each actor's spot in the next panel crosses the frame edge ("enters from the left foreground, past the camera", "walks out of frame deeper into the background and off-screen right; the camera holds and does not follow"), and where a look at someone or something off-frame goes. Screen side and depth from camera-space coordinates, so a point behind the lens keeps its side; up/down only for a look; off-frame places stay unnamed.

A panel with no placed in-frame actor (an empty establishing or atmosphere shot) gets no blocking: the view PNG and text carry it.

### Placement (`positions.resolve`)

- `at`/`on` a zone stands at the zone's own point.
- `in-front-of`/`behind` a zone without its own `facing_degrees_y` is nearer to / farther from the entrance, as `left-of`/`right-of` are the entrance view's.
- `on` a structure people stand on (stairs, landing, stage, terrace, ramp: `room_models.WALKABLE`; never a door, even one labelled "Entrance") stands on it, raised (`Pose.floor_m`; heads, eyelines, cameras and mannequins include it); `at` it stands beside it. Everyone stands at the height of what is under them (`_underfoot`).
- Stairs and ramps rise from their foot, the side `facing_degrees_y` points to. `on` them stands `distance_m` up the flight (mid-flight when 0); an `at` whose own position or pose says "on the treads", "climbing" or "top landing" counts as `on`. A climber faces up the flight, anyone else down it.
- `on` a chair, sofa or bed sits, turned at most 60° from the seat's facing toward whom they look at; the eyeline turns the rest. A look more than 120° behind the seat logs a warning to check its `facing_degrees_y`.
- Anchored people are settled first: kept apart and out of `positions.solids` (furniture, and wall slabs ≤ 1 m thick such as a facade or partition; not stairs, landings or doors), pushed out on the side that stays inside the place, then turned to their gaze. People placed relative to someone (`target`) are placed from that settled, gaze-facing position ("toward [X] from him" names the target).
- A person whose pose says they are carried ("cradled", "in his arms", "bridal carry", "piggyback": `positions._CARRIED`) lies across their carrier's front at carrying height (head 1.2 m), `carried_by` the carrier (their target, else the person the pose names). The text says "carried in X's arms"; the two never block, hide or over-the-shoulder each other.

### Facing and eyeline

- Facing follows the gaze: a person looked at, or the holder of a prop looked at; else an anchor the `gaze_target` names (looking at the thing one stands on means looking along it); a gaze at one's reflection — or at oneself, when the place has a mirror — faces the mirror anchor. "…, back (turned) to X" or "away from X" in the position or pose turns them away from X, and beats a gaze at X. Looking along an anchor within 0.5 m applies only to the one they stand at or on, not a wall object (a mirror) in front of them.
- The eyeline names the person the stated gaze resolved to. A stated gaze at no placed person (a lens, a landmark) names nobody, not whoever stands in line.

### Panel camera

- **Subject:** the framed actor the primary focus target names, or who holds that prop (`positions.prop_holder`: "in the Bride's left fist"), unless its position names the framed secondary target ("in Man's hand at Evelin's shoulder" frames Evelin).
- **Tight lens:** a close shot's lens is refitted to the distance its camera ends at (stepped back past someone in front, or out of a solid), so an ECU stays an ECU.
- **Close shot at a wall:** a CU/ECU whose dolly distance runs out of the place keeps it, behind the wall, with a section cut just past the wall's inner face (`cut_back`), as the wall views do.
- **Wide shot:** backs off until the nearest framed person fits the frame height (also a camera named at someone's own spot). A camera inside a solid moves out along its axis (`_clear_view`).
- **Medium shot:** frames as a group only the in-frame people within 3 m of its subject (`_group`); a crowd farther off is background, and the shot is a close shot on the subject. Side by side in a portrait frame a group shows head to the knees or to the toe, and the shot-size line says so (`room_blocking._framed_scale`), so the QA judge does not fail it as a WS.
- **Feet:** a CU/ECU whose focus targets name feet or shoes frames the feet from above (`blocking.feet_shot`, shot size `FEET`).
- **Over-the-shoulder:** the shoulder is the nearest in-frame person within 1.3 m on the camera side, or the one the subject looks at within 2.2 m, or, at any distance, a deep-focus partner (named in the focus targets, or anyone in frame when `focus_depth` is `Deep`: `_deep_partners`); only `Deep` keeps the scale's own lens (the subject small behind the shoulder), otherwise a long lens keeps the scale. An `in_frame: false` partner is never the shoulder: the camera steps around them. The camera stands on the entrance-camera side of the line between the two (`room_blocking._line_side`), so a shot and its reverse never cross the line, at the subject's eye level but no lower than a taller partner's shoulder. A camera that loses the shoulder (moved off a blocked line, or against a wall) is no over-the-shoulder: the partner goes out of frame. A shoulder that faces the lens (walking out toward it) is described by its face, not its back, and stands nearer the frame centre.
- **Screen insert:** a close or medium shot whose primary focus target (or an over-the-shoulder's secondary target) names a screen device — phone, laptop, monitor, car display; a face before it ("eyes lit by the monitor") is not one (`blocking.screen_device`). The camera stands over the right shoulder of whoever holds it or looks at it (`positions.screen_viewer`), aimed at the screen (a matching anchor within 3 m, else held in front of the eyes), on the view that looks the way they read; the shot-size line asks for the screen flat-on and legible (`blocking.screen_line`). In a car it is the `screen-<seat>` / `screen-dash-<seat>` shot.
- **Height:** `camera_z` is a human-scale ladder (0.55 = standing eye level) in metres of a 3 m room (`room_geometry.camera_z_scale_m`), so a tall hall (`room_height_m` up to 40 m) keeps eye level at eye level.
- **Dutch angle:** a `Dutch-angle` panel rolls the sketch camera 10° clockwise and says so in the block (`DUTCH_DEG`); its location reference images are rolled and cropped to match (`panels._dutch`).

### View turns (`room_blocking.facing_view`)

The panel's view is replaced by another view of the place when:

- a close shot's view camera would see the subject's back — or, in dialogue (they look at someone or a mirror, or an over-the-shoulder is asked) with no `profile` in `camera_position`, their profile. It turns to the view that sees the face, unless, at MCU or MS, that loses someone in frame the panel's own view shows (`_shown`: head, chest or a body at the frame edge). A CU or ECU always turns to the face;
- the subject looks at a landmark the panel wants in the shot: the focus targets name it (not a prop someone holds, even when a room anchor shares its name), or `camera_position` asks for their back ("from behind", "back to camera": `_REAR`) and names an anchor on the far side of them (`_wants_landmark`; an anchor alone is no intent). The landmark stays ahead of the lens, behind them: the view within 40° of it that sees the most of the face;
- the view camera frames none of the panel's people (all behind it): the view that frames the most, same heading first;
- in a group or wide shot one framed body covers another's head (`_hidden`: two people down the lens axis): the view that shows the most of them uncovered, on the entrance-camera side of their line.

Candidates are views whose ref JSON exists — QA status, PNG and `needs_regenerate` are not checked: the camera is computed from the anchors, and a view's PNG is for `room-views` to (re-)render, so a screenplay written while rooms are still detailed and rendered turns the same way (`usable_views`); ties go to the view camera nearest the shot's. Pass 2 gets the turned view, the camera and the computed disposition in its CAMERA PLACEMENT (`passes._turn_views`); `annotate` (`screenplay`, `positions --write`) writes the view into `location_references`. Both repoint `camera_position` and the `cam@` header of `visual_start`/`visual_end` to the anchor nearest the computed camera where they named one more than 2.5 m from it (`room_blocking.repoint_camera`), so the anchor block never puts the lens on an object across the room.

### Who and what gets drawn

- An out-of-frame actor whose position puts them outside the place ("outside …", "beyond [door]", "in the outer hallway", "on the hallway side of [door]": `positions._OFFSTAGE`) is not placed.
- Image prompts and the panel judge drop `CONTEXT:` clauses about what is out of frame (`prompts.spell_orientation`): the image model drew what they named.
- People marked `in_frame: false` are never drawn (text line "do not draw", no mannequin). `annotate` sets `in_frame: false` (and `out_of_shot`, so its next call restores the story's flag) on in-frame people the computed camera misses, unless it misses everyone, and keeps `references` to the framing: their `visual_ref` out, every in-frame actor's in. `visual_disposition` is written from the story's flags first. The Pass 1B position check annotates a copy, so its flags never reach Pass 2.
- A prop whose state position rests at an anchor ("scattered flat on [carpet] at [photos-zone]"; the verb, not an anchor id such as `[fallen-dress-zone]`; held or worn props excepted, by position or `prop_change`: "gripped by Evelin", "on Max's left wrist", "set in Evelin's updo") and whose floor point is in frame gets a "lies at [anchor], frame-side, draw it" line (`room_blocking.resting_props`).
- A CU, ECU or MCU drops from its `references` a prop whose state position's first clause rests low (on a knee, in a pocket, planted on the floor: `blocking.below_frame_props`) and that no focus target names, and its block says not to draw it or raise it into the frame: listed, the image model raised the knife from a knee to the throat. `canonical_panel_refs` and `annotate` apply it.
- A door a panel prop puts in another state than its `leaf_state` ("sealed flush across the [inner-double-doors] opening") is drawn in the panel's state in the sketch and gets a line saying the location reference shows it otherwise (`room_blocking.door_states`; panels without blocking get the line too).
- An outsized being — `human_scale: false` on its ref, a crowd (by name or a description opening with one), or a description opening with it colossal, airborne or ≥ 3 m tall (`room_blocking.outsized`) — gets no pose or mannequin; the panel text places it, and a panel with only such beings gets no blocking.
- A wide shot from above (`blocking.is_aerial`: bird's-eye angle, aerial/drone/crane `camera_position`, `camera_z` ≥ 0.8) keeps its `visual_disposition` but gets no blocking block or sketch: the view camera is eye-level and the block would override the text's camera.

### Cars

Car blocking applies to panels whose location ref ends in `-Interior-From-Entrance` / `-Interior-To-Entrance`. It reads `body` (`sedan` | `suv` | `suv3` | `minivan`) and `drive_side` from the vehicle JSON. Its VEHICLE BLOCKING block replaces the anchor block in render, refinement and QA and overrides the panel text's lens and frame sides; its sketch goes only to full renders, not image edits.

## Pipeline stages

Most stages are a `cli.py` subcommand and a `make` target of the same name. Exceptions: `quick-play` is `make quick-and-dirty-play`; book-mode `logic` is `make logic-book` (`make logic` is single-file only); `master-shot` and `stress-refs` have no make target. The tables give the purpose; the detailed rules (thresholds, retries, cache keys) are in each module's docstring and code, so read the module before changing a stage.

### 1. Book preparation (once per book)

| Command | Module | What it does | Writes |
|---------|--------|--------------|--------|
| `split-book` | `bookbinder` | Cuts a full novel into filmable episodes (sliding window of whole chapters, ~6000 words; the model returns verbatim split anchors). Drops back matter (`Примечания`, `Notes`, …) first. | `book-split/s<SS>eNNN.txt` |
| `logic` (book mode: `make logic-book`) | `fixer` | Makes the prose filmable: fixes physical, spatial, temporal and causal errors, scales superhero action down to what actors can do, and writes a setup appendix (room sizes, required objects, distances, state before the scene). | file mode: `<novel>_fixed.txt`; book mode: `book-split/<ep>.txt` + `book-split/appendix/<ep>.md` (setup) + `<ep>.claims.md` (review) |
| `logic --bible` (`make logic-book LOGIC_BIBLE=1`) | `fixer` | Rewrites only the sentences the bible flagged as contradicting earlier chapters. Applied once per conflict set. | same episode files |
| `bible` | `archivist` | Whole-book story bible (see Key concepts). Multi-pass: extract entities per chunk and re-read for missed ones → build a timeline → merge names → write each entity's look per period. Setup appendices fill gaps the story leaves open but never override the story. | `story_bible/story_bible.{json,md}` |

`make book BOOK=fullbook.txt` runs the whole chain: `split-book` into `BOOK_RAW` = `book-split/raw/` (skipped when it already has episodes) → `logic-book` → `bible` → `logic-book LOGIC_BIBLE=1` → `bible`. `logic` and `bible` cache every LLM call by content hash (`book-split/.logic/`, `story_bible/.cache/`), so re-runs only redo what changed; `split-book` has no cache. Failed episodes or entities exit 2.

### 2. References

| Command | Module | What it does |
|---------|--------|--------------|
| `styles` | `stylist` | Analyzes the novel and writes `custom_prompts/` overrides for the style. Overwrites existing overrides. |
| `casting` | `bible_casting` / `artist.catalog` | Writes ref JSONs. When the bible has a chapter whose id is the novel's file stem (`s01e001.txt` → `s01e001`), or with `--all`: code decides which refs exist (`archivist.needs_ref`: 3+ facts, 2+ chapters, or a character or object named 5+ times; base look + one variation per variant in the chapter's story time, every view of every place), the model writes each entity's content. Up-to-date refs are skipped; stale ones are rewritten and their derived data dropped (`--no-update` keeps them). Otherwise (no bible, stem not in it, or a bible from an older `archivist.VERSION`) it only logs a warning and falls back to text casting, which names refs differently. |
| `detail-rooms` | `artist.room_detail` | Names the furniture and positions of each room (`room_vocabulary`; each entry an `object`, a `zone` or `room-wide` — the room itself, its size or light, never placed) and rewrites every view description to use them; one self-critique round per step. A hand prop with its own Object ref that someone holds, carries or throws is no `object` entry (`HAND_PROP_RULE`, `_drop_hand_props`): baked into the empty-room views it shows where the story has not put it yet. A zone id names the place, not a person: code drops people's names from zone ids (`_impersonal_zones`: `evelyn-mirror-zone` → `mirror-zone`), since a zone named after one person draws them back to it. Marks PNGs `needs_regenerate`. Creates a room's missing views first (`remake_room_refs`), and writes views added after a room was detailed from its saved vocabulary. `--force` redoes rooms already done. |
| `room-plan` | `room_plan` | Floor plan before any image: the model writes VFE `anchor_points`; code checks them (overlaps, objects through walls, missing named positions, zones standing on furniture, an entrance door, a walkable path to every zone and door, door swings, a `facing_degrees_y` more than 45° from the facing its notes state) and sends failures back once. Writes `*.plan.png` (top-down, for humans only). |
| `room-views` | `room_qa` | The truth chain for rooms and outdoor places: VFE (QA'd against its description) → VTE → anchors and sketches → derived views, each with the QA loop. A passed VFE is locked unless `--force`. A failed truth view (VFE, VTE, outdoor `View-Primary`) leaves the rest of its place unrendered; `--allow-unverified-vfe` / `--allow-unverified-vte` override. Exits 2, stopping make chains, when a truth view fails or fails to render (a failed VTE QA is excused by `--allow-unverified-vte`, a failed VFE / View-Primary by `--allow-unverified-vfe`). A derived view that fails QA or render (`render_failed`) is only reported. |
| `refs` | `artist.ref_render` | Renders missing or stale ref PNGs. `--no-rooms` leaves rooms and outdoor places to `room-views`; `--types Outdoor,Vehicle` filters. |

`detail-rooms`, `room-plan` and `room-views` first split a single-image place ref into its view JSONs (`remake_room_refs`); `room-views` writes anchors and sketches itself.

### 3. Screenplay

| Command | Module | What it does |
|---------|--------|--------------|
| `screenplay` | `screenwriter` | Episodes → scenes → panels, written into `cinematic_render/animation_metadata.json` (the single source of truth for later stages). `--resume` skips finished phases. Exits 2 before any call when a room VFE or outdoor View-Primary has no `anchor_points` (`--allow-missing-anchors` / `ALLOW_MISSING_ANCHORS=1` writes those scenes without blocking; `positions --write` places them once the place has anchors); `scenes` does the same. An episode that lost a scene is written but not checkpointed (a resumed run redoes it whole) and the command exits 2; `scenes` does the same. |
| `scenes` | `screenwriter` | The scene part of `screenplay` for chosen episodes (`SCENE` is the episode id); upserts into the metadata. The first chosen episode continues from how the one before it ends in the metadata. |
| `reverse-refine` | `screenwriter` | Re-runs only the reversal pass on an episode's raw JSON. |
| `continuity-check` | `ledger` | Reports unexplained moves, seat swaps, wardrobe changes and unseen entrances. `--strict` exits 1. |
| `positions` | `positions`, `room_blocking` | Resolves actor positions and panel cameras from anchors; replaces model cameras that contradict their view. An actor with no Pass 1B placement is placed from the `[anchor]` or person their Pass 1A `position` names (`positions.legacy_placement`). `--write` saves them: run it after anchoring a place whose scenes were written with `--allow-missing-anchors`. |
| `blocking-sketches` (`car-sketches`) | `blocking_sketch` | Blocking text block + cached mannequin sketch per panel (cars and anchored places). `--dry-run` prints blocks; `--export DIR` writes A/B test packs. |
| `consistency` | `director` | Enriches ref JSONs from how scenes use them (rooms excluded) and aligns panel visuals to the refs. CLI default `--dry-run` writes JSON only (follow with `refs`); **`make consistency` without `DRY_RUN=1` passes `--no-dry-run` and re-renders the stale PNGs through `refs --no-rooms`.** |

How a scene is written:

1. **Pass 1 — architecture:** panels and their shot requirements (`drama_requirements`).
2. **Pass 1A — state:** who is in frame, where, wearing which `visual_ref`. Whoever holds a prop the shot focuses on is put in frame (`enforce.frame_focus_holders`).
3. **Pass 1B — placement:** each actor gets an anchor + relation + posture (never coordinates), one of the anchors their Pass 1A `position` names; code resolves them to positions.
4. **Pass 2 — visual:** the frame description, given the computed blocking so text and render agree on frame sides.
5. **Pass 3 — motion and audio.**
6. **Reversal pass:** for panels marked `is_reversed` (a reveal that is filmed backwards: fog clearing, a reflection forming) writes `motion_prompt_reversed` and an explicit start frame `visual_start_explicit`. With `animation.reversal_pass: false` in the style config there are no reversed panels: Pass 3 gets neither its IS_REVERSED rule nor the two fields (`reversal.without_reversal`), and `is_reversed` is cleared.

A scene is one setting: one place, one time, one reality; any change of setting starts a new scene. A detour — `detour: flashback` (an earlier time), `foresight` (a premonition, prophecy, plan played out) or `vision` (dream, fantasy, hallucination); `flashback: true` is the older form, read by `utils.detour` — is its own scene (own location, `new_location`, 2–4 panels: `DETOUR_PANEL_COUNTS`, outside the 1–3 scene limit); the next present scene continues from the last present scene, and the ledger and scene chaining skip the detour. A scene's `setting` (era, place, technology, dress, rules of reality; '' = the book's) and detour kind become one SCENE SETTING block (`prompts.scene_setting`) in screenplay Passes 1, 1A, 2, 3, panel, grid and full-frame renders and grok-openrouter video prompts, where it replaces the `AI_ERA_LOCK` guard. A panel count with no grid layout is rendered panel by panel; `storyboard` and `rebuild-storyboard` skip it.

The episode pass and Passes 1 and 1A read one REFS block (Pass 2's visual baseline is scoped the same way) (`screenwriter/cast.py`) of units — a person (base + variations), a place (its views, truth view first), a thing — each with its ref name, the bible's name in the text's script, aliases and story role (`screenplay` / `scenes` add the bible fields in memory). Prompts show only the novel's bible chapter (by file stem, else text hash; refs the bible lacks stay in), and scene passes only the scene, per kind: the units its contract lists, its text mentions (Russian inflections too) or the previous scene ended with outrank the chapter; a kind with none keeps the chapter's. Checks still see every ref. Code rewrites to ref names: people in actor `name`, contract `character`, Pass 1B `character`, `gaze_target`, Pass 1 `focus_priority` targets (people and props), the screenplay's `characters` / `pov_character` (extras keep theirs); props; panel `references` (plus every in-frame actor's `visual_ref`, minus their other looks) and `location_references` (a place's name gives its truth view). Scene `location` stays free text.

An episode may hold several scenes. `scene_id` is global, 1..N in story order (episodes in order, each episode's scenes in order; `scene_local_id` lives only in `animation_episodes.json`). When `screenplay` or `scenes` changes an episode's scene count, every later scene is renumbered and its files named by scene id (`panels/`, `refined/`, grids, `clips/`, `cut/`, `image_prompts/`, `voiceover/`, `blocking_sketches.json`) are renamed with it; old files of a rewritten episode and of dropped scenes go to `<dir>/orphaned/`, since `--skip-existing` trusts any panel that passed QA (`screenwriter/renumber.py`).

Continuity is enforced in code between passes:

- **Episodes.** A `pov` episode with no `pov_character`, or `visual_continuity_rules` with `ACTIVE LIGHTING:` but no `CHARACTER STATE LEDGER:` (cut off), retries the episode pass once.
- **Scene contract.** Every scene declares `transition_in` (`continuous` | `time_skip` | `new_location`) and its entry and exit state. A `new_location` into the place of the previous present-day scene is a screenplay continuity error, retried once. Pass 1A sees the previous scene's last panel, except after a `new_location` cut.
- **Pass retries.** A pass is retried once, keeping the better answer, when the ledger finds an unexplained change, a placement matches no anchor, or `panel_lint` finds a hard-rule violation, including:
  - a `dialogue` line whose 6-letter word stems are under 75% in the episode's `raw_narrative` + `rewritten_condensed_narrative` (invented speech; voiceover may invent);
  - a `motion_prompt` that never names the `[anchor]` its `motion_action` moves to;
  - a `motion_prompt` with no posture verb for the sitting, kneeling, lying or rising its `motion_action` names;
  - a Pass 1 panel that repeats the previous one's shot scale, angle and primary focus (a jump cut);
  - an ECU `motion_prompt` that moves a body part below the chin or shifts weight;
  - a `visual_start` PROP line hiding out of frame a prop the action uses.
- **After Pass 1B** the ledger runs on resolved positions in metres: a placement off its Pass 1A anchors, or a first panel away from where the previous scene ended or from the declared `entry_state`/`exit_state` place, retries Pass 1B. Someone who still moves across a continuous cut after the retry keeps the previous scene's last placement, in every opening panel that keeps their first spot (`enforce._carry_over`). Wardrobe issues stay with Pass 1A.
- **Opening look.** A panel's `visual_ref` is its opening look: a look its action changes (cut, unpinned, taken off: `ledger._WARDROBE`) shows from the next panel or scene, so an `exit_state` look the last panel performs is no wardrobe issue.
- **Voices.** `screenplay` and `scenes` (`merge_scenes`) keep each character's first voiceover gender and age across episodes and shrink dialogue gender tags to one letter (`(муж.)` → `(м)`: `pipeline.steady_voices`).

### 4. Images

| Command | What it does |
|---------|--------------|
| `storyboard [scene] [panel]` | Renders scene grids or single panels. |
| `panel-by-panel-with-qa <scene\|all> [panel]` | Renders each panel, QA's it, refines up to `--max-attempts` (3). Pass/fail is computed in code (`qa_gate.apply_score_gate`): fidelity or character consistency below `--threshold`, dramatic intensity below `min(threshold, qa.drama_floor)` (config, default 5), a judge fail backed by a listed artifact, or a critical artifact. The record keeps the kept image's scores, artifacts and refinement prompt. A shot-scale, framing or `BLOCKING:` defect goes to a full re-render, not an edit (`editor._regen_reason`). A refinement never replaces a better earlier attempt; a full re-render uses the panel's own render prompt plus the QA correction (`editor._regenerate_t2i`), and a judge's `BLOCKING:` artifact fails the panel like a `[CRITICAL]` one. Results in `panels/NNN_PP_static.qa.json`; `--skip-existing` skips passed, unchanged panels and only QA's (no re-render) existing panels that never passed. A judge failure is not refined. The judge's `fix_action` decides edit or re-render, and code overrules it only toward a re-render (`editor.refine_plan`); the judge also sees the earlier fixes on the panel and how they ended. Up to `MAX_PANEL_EDITS` (3) local `edit_instructions` ops make a targeted edit: the ops alone under a keep-everything-else lock, with only the refs they name (an edit call that fails re-renders with every ref and the ops as its correction); a hard scale or `BLOCKING:` artifact, fidelity < 3 or more ops re-render. A verdict that scores fidelity or character consistency under the pass mark and names no defect is put back to the judge once with that contradiction (`qa_gate.UNEXPLAINED_QUESTION`): name the defects and their fix, or score at the pass mark; a second answer that still names none is re-rendered, never edited with its reasoning. An edit that was rejected or did not raise the score escalates the next attempt to a re-render; the record's `refinements` lists each action and whether it was kept. Exits non-zero if any panel failed. |
| `rebuild-storyboard` | Rebuilds grids from `panels/`. |
| `sheets-sketch-background-render [scene]` | `scene_NNN_sketch_background_render.png`: grids of blocking sketches, background views (`location_references`) and `panels/NNN_PP_static.png`, a row per panel, grey where missing. |
| `full-frame --scene N --panel N [--aspect-ratio 16:9]` | Re-renders a panel at a wider aspect ratio. |
| `extra-panel` | Renders an extra shot not in the screenplay (e.g. a reaction shot). |

### 5. Video and post-production

`animation <veo|grok|grok-openrouter>` (image-to-video per panel), `quick-play` (multi-ref clip plan), `master-shot` (experimental), `stress-refs` (identity stress test), `autocut`, `voiceover`, `tts`, `dub`, `duck`, `srt` (Whisper, split at sentence ends), `dynamic-subtitles` (karaoke subtitles, burned in or as an overlay), `suno-prompt`, `summary`, `imgedit`.

Every `animation` provider writes the exact prompt of a clip's latest take beside it (`clips/clip_SS_PPP.prompt.txt`) and appends one line per paid attempt to `clips/takes.jsonl` (take number, model, seconds, images, estimated cost — `null` for models without a price in `capabilities.MODELS` — elapsed time, status/error, prompt hash and full prompt). It is a report: the next take is still built from `animation_metadata.json`. The video prompt drops screenplay notes from `motion_prompt` (`MATCH CUT:`, `OFF-FRAME:`, "X is off-frame.": `prompt_builder.clean_motion`); its POSITIVE LOCKS keeps `in_frame=false` actors out of the shot (not the POV/OTS source, not anyone the cleaned motion or the end frame's on-screen text names, not multi-shot clips: `prompt_builder.off_screen`), and the clip's character refs follow the same rule. FORMAT MODE holds the first frame's exposure and, at ECU, the brow-to-chin frame. SCENE CONTEXT gives each known `emotional_beat` both edges (`prompt_builder.EMOTION_RANGE`). A voiceover on a panel without dialogue gets its narrator's gender, age and tone from `voiceover_settings` (`voices.resolve_voice`).

## Make chains

Each chain stops at the first failing step (for example `room-views` exiting 2). `bible` runs only when `CHAPTERS` (default `book-split/*.txt`) is non-empty.

| Target | Steps |
|--------|-------|
| `production` (recommended) | `init` → `styles` (only if `custom_prompts/style.md` is missing) → `bible` (if `book-split/*.txt` exist) → `casting` → `detail-rooms` → `room-plan` → `room-views` → `screenplay RESUME=1` → `consistency DRY_RUN=1` → `refs NO_ROOMS=1` → `panel-by-panel-with-qa SKIP_EXISTING=1` |
| `draft-with-sketches` | `bible` → `casting` → `detail-rooms` → `room-plan` → `room-views` → `refs NO_ROOMS=1` → `screenplay` → `storyboard` |
| `book` | see Book preparation |

Rooms run before `screenplay` because the screenplay reads their anchors.

`cinematic_render/pipeline_state.json` stores the novel's `source_sha256`; `screenplay` with another novel drops all resume progress.

## Code layout

```
cli.py           # entry point; commands registered from lib/commands/
lib/core/        # project.py (config, model defaults), prompts.py (style loader, shared prompt rules), schemas.py,
                 # state.py (pipeline_state.json), utils.py
lib/llm/         # backends (OpenRouter, Gemini, debug, manual; text_only.py: opencode, openai-compat), routing.py, seeds.py
lib/prompting/   # style presets (see Prompt system)
lib/studio/      # pipeline stages (module per stage, named in the tables above), plus:
  artist/        #   ref and panel rendering (catalog, ref_render, room_views, room_detail, panels, grids, fullframe, …)
  screenwriter/  #   episodes, passes (1–3), enforce (ledger/lint/positions), scenes, reversal, pipeline
  critic.py      #   QA judges for panels, room views and descriptions; qa_gate.py (hard geometry defects), promotion.py (best attempt wins)
  render3d/      #   3D sketch scenes, furniture/mannequin meshes, Blender and pyvista engines
  room_geometry.py, room_models.py, blocking.py, vehicle_geometry.py   # shared geometry
  editor.py, retoucher.py, cutter.py, quickplay.py
lib/commands/    # argparse registration per area
lib/animation/   # Veo, Grok, Grok-via-OpenRouter animators; video prompt builder; per-clip ref selection
lib/audio/       # TTS, SFX, dubbing, ducking, subtitles
tests/           # unittest suite
```

## Prompt system

| Location | Role |
|----------|------|
| `lib/prompting/<style>/` | The style's prompts (`*.md`) and `config.json`, shipped with the code |
| `custom_prompts/` | Per-project overrides (written by `styles`), applied last: a `*.md` replaces the whole file, `config.json` is deep-merged per key |
Styles: `vertical_9_16_microdrama`, `vertical_9_16_long_arc`, `vertical_9_16_generic`, `action_movie_9_16`, `action_movie_16_9_wide`. `config.json` sets format (`single_grid_animation` | `single_grid`), panels per scene, aspect ratio, resolution, dialogue, captions, transitions and `episodes_count`; also `qa.drama_floor` (dramatic intensity below it fails a panel, default 5) and `blocking.scale_frame_m.{portrait,landscape}` (subject size in metres each tight scale fits across the short side; applied by `load_project` → `blocking.configure`).

A style dir holds the stage prompts (`casting.md`, `screenplay.md`, `pass1_architecture.md`, `pass1a_state.md`, `pass2_visual.md`, `pass3_motion_audio.md`, `qa.md`, `book-shrinker.md`, …) and `episode_type_<type>.md` files: an episode whose `episode_type` has a matching file gets it as its type block.

**Inheritance.** `config.json` may set `"extends": "<parent>"`; configs deep-merge and prompts resolve from the root ancestor down (`prompts.resolve_style_file`). In a child style:
- `name.md` replaces the inherited file;
- `name.patch.md` edits it: `<!-- replace: ## Exact Heading -->` replaces that section (empty body deletes it), `<!-- append -->` appends.

A patch heading that matches no section or several, a missing or cyclic parent, or both `name.md` and `name.patch.md` in one dir raise at load time. **Renaming a heading in a parent style breaks its children's patches** — run `tests/test_style_extends.py`.

Action styles also use `format.framing_note` (grid prompt framing) and `animation_prohibitions.md` (replaces the default prohibitions in grok-openrouter video prompts).

## Outputs

```
book-split/                   # episodes (s01eNNN.txt), raw/ split, appendix/ setup notes, .logic/ cache
story_bible/                  # story_bible.json, story_bible.md, .cache/
ref_thriller/                 # <name>.json + <name>.png per ref (views as <place>-View-*.{json,png});
                              # .room_qa/ staged candidates, .blocking_sketches/ cached sketches, *.plan.png, *.sketch.png
cinematic_render/
  animation_episodes.json             # episode breakdown
  animation_episode_scenes_NNN.json   # raw keyframes per episode (+ _refined.json)
  animation_metadata.json             # merged scenes — single source of truth
  blocking_sketches.json
  scene_NNN_grid_combined.png
  panels/NNN_PP_{static,start,end}.png, NNN_PP_static.qa.json
  clips/clip_SS_PPP.{mp4,prompt.txt}, clips/takes.jsonl
  refined/, cut/, voiceover/, extra_panels/, full_frames/
chapter_summary.txt, suno_prompt.txt, voiceover.sh
```

## Schemas

Structured-output schemas live in `lib/core/schemas.py`. The ones you meet most:

- `SCREENPLAY_SCHEMA` — episodes and their scenes, including the scene contract (`transition_in`, `initial_disposition`, `entry_state`, `exit_state`; `_merge_scene_passes` copies it into `animation_metadata.json`) and required `background_activity` (`density` must be `none` for private places, non-`none` for public ones).
- `SCENE_SCHEMA` — scene keyframes: camera and lighting masters, per-character trajectories, panel fields (motion, audio, voiceover, transitions, `state`, `drama_requirements`).
- `PANEL_STATE_SCHEMA` — who is where in a panel: actors (pose, gaze, `in_frame`, `visual_ref`, `vehicle_position` — `none` outside vehicles), props, anchors (Pass 1A → Pass 2).
- `DRAMA_REQUIREMENTS_SCHEMA` — shot scale, angle, composition, focus (Pass 1 → later passes).
- `CHARACTER_SCHEMA` — ref descriptions, including `variations`, `character_ref`, `context`.
- `ROOM_VOCABULARY_SCHEMA`, `ROOM_DETAIL_SCHEMA` — `detail-rooms` outputs.
- `REVERSAL_SCHEMA`, `SCENE_REWRITE_SCHEMA` — reversal pass and continuity enforcer.

## API errors

Token-bucket rate limits: OpenRouter 20 RPM text, 10 RPM images, 5 RPM video; Gemini 30 RPM. 429/500/502/503 and timeouts retry with exponential backoff (3 attempts in total, waits `b`, `b²` s; `b` = 2, floored by `AI_MIN_BACKOFF` — set 5 for OpenRouter free models). An OpenRouter 402 `in_flight_budget_exhausted` (credits reserved by concurrent requests) waits 30–60 s, up to 10 times, outside that count (`IN_FLIGHT_WAITS`). Other 401s and 402s, and spend-limit/disabled-key 403s, stop the command (`SystemExit`); other 403s (e.g. a blocked request) fail only that call.

## Code Style Guidelines

Code must be idiomatic, concise, precise and terse, self-documenting.

## Протокол проверки: «ПРИДИРА»
- Используй этот блок вопросов перед выкладкой:
  - **КАКОГО ХУЯ? (Причинность/данные)** — процитируй участок кода; отметь отсутствие валидации входа, магические константы, неучтённые edge-case, скрытые зависимости. Решение: валидируй URL/ID, задокументируй константы, добавь тест.
  - **НАХУЯ? (Мотивация решений)** — процитируй выбор алгоритма/флага; спроси, оправдана ли сложность и дефолты. Решение: обоснуй в комментарии/PR или упростить.
  - **СХУЯЛИ? (Обоснованность возможностей)** — процитируй доступ к ресурсу/TTL/контракту; убедись, что соблюдены права, схемы, лимиты. Решение: навеси проверку, явный API/фича-флаг, соблюдай договорённости.
  - **ДАНУНАХУЙ (Deus Ex Machina)** — процитируй «всё сработало» без ошибок; отметь отсутствие таймаутов/ретраев/фоллбеков/логирования. Решение: добавить таймауты, ретраи, деградацию, логировать и всплывать ошибки.
- Для каждой претензии: Цитата → Претензия → Решение. Просто жалобы без поправки не принимаются.

## Протокол «Говно, переделывай»
1. Перепроверь свой ответ, пойми, почему он «говно», выпиши все замечания.
2. Переделай ответ, перепроверь, почему он снова «говно».
3. Выдай улучшенный ответ, ещё раз проверь, почему он «говно».
4. Устрани все замечания, выдай финальный ответ.

Протоколы "ПРИДИРА" и "Говно, переделывай" использовать всегда
