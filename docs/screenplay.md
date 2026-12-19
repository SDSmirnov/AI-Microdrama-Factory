# Screenplay

`screenplay` (`screenwriter`) turns episodes into scenes and panels, written to `cinematic_render/animation_metadata.json`, the single source of truth for later stages.

## Commands

- **`screenplay`**:
  - `--resume` skips finished phases. `ALLOW_MISSING_ANCHORS=1` is the make form of `--allow-missing-anchors`.
  - It exits 2 before any call when a room VFE or outdoor View-Primary has no `anchor_points`. `--allow-missing-anchors` writes those scenes without blocking; `positions --write` places them later.
  - An episode that lost a scene is written but not checkpointed, and the command exits 2.
  - Each finished scene of an unfinished episode is kept in `animation_episode_scenes_NNN.partial.json`; `--resume` reuses a scene whose spec and entry state are unchanged (`scenes.analyze_scenes_for_episode`).
  - **Script review** (`review.review`), between the episode breakdown and the scenes: a critic per episode (`script_critic.md`, `SCRIPT_CRITIQUE_SCHEMA`) reports at most 5 `{problem, fix}` issues judged as drama, never as source coverage; an editor rewrites only the faulted episodes, and those with script errors (`plan_lint`), under the breakdown's own rules (`episodes.episodes_brief`). The editor also gets the text's lines and thoughts its panels lose (`plan_lint.episode_beat_issues`, against the chapter text, not `raw_narrative`). A rewrite that adds continuity issues or form errors (`plan_lint.form_issues`), voices fewer of the text's beats or gets less far (`plan_lint.voiced`, `reach`), or speaks a line neither the draft nor the source has (`plan_lint.added_lines`; voiceover exempt), or loses the draft's `cliffhanger` panel (`review._cliffhanger`), is asked for again with that reason (`review.EDITS`); a second such rewrite is dropped. The critic gets the BIBLE DETOURS (`cast.story_block`) and the panels a scene takes (`panel_counts_text`): a flashback fix only for one of them, a fix never takes a scene past its most panels, and never drops a voiced line. Microdrama's critic (`script_critic.patch.md`) takes the style's form as given: hard cuts, the pivot and last-panel hooks, close scale; its fixes add no scene. The draft and the report are kept as `animation_episodes.draft.json` and `.critique.json`; the report says per episode whether the draft or the rewrite was `kept` and why each refused rewrite was `rejected`. The critic's fixes never merge separate events into one panel. `--no-review` (`NO_REVIEW=1`) skips it.
  - **A film in several chapters** (config `film`): `mode` is `single` (default: the whole source is one film) or `multi-episode` (one chapter of a longer film); the style fills `{{FILM_SCOPE}}` and `{{FILM_SHAPE}}` from it (`prompts.FILM_SCOPE`, `FILM_SHAPE`). `prev_summary_doc` names the `summary` of the chapter before, given as PREVIOUS CHAPTER to the episode plan (`cast.story_block`) and to the first episode's critic (`previously.load`). The summary carries its `source_sha256`; one that is not the bible's previous chapter, or none for a later chapter in `multi-episode` mode, exits 2. Run `make summary NOVEL=<previous chapter>` after its screenplay.
  - OpenRouter JSON replies default to `openrouter.REPLY_TOKENS` (164k): OpenRouter holds that price before answering. Reasoning stays uncapped.
- **`scenes`** does the same for chosen episodes (`SCENE` is the episode id) and upserts them. It continues from how the previous episode ends.
- **`positions`** resolves positions and cameras and reports conflicts. An actor without a Pass 1B placement is placed from their Pass 1A `position` (`positions.legacy_placement`). A placement that reaches no anchor falls back to the first anchor the `position` sets them at, not one it aims at ('toward', 'facing'); in a ring, the actor whose text names that anchor before anyone else (`positions._grounded`). `--write` saves the result.
- **`blocking-sketches`** writes the block and cached sketch per panel. `--dry-run` prints the blocks; `--export DIR` writes A/B packs.

## Passes

1. **Pass 1, architecture**: the scene arc (`scene_logline`, `turn_panel`; the turn gets a CU or ECU), the panels, and `drama_requirements`. A count other than the scene's `panel_count` is rewritten (`panel_lint.count_issues`), outweighing every other issue and retried twice (`enforce._enforce_lint(severe=)`), else logged as an error; the merged scene keeps only the panels Pass 2 drew (`passes._merge_scene_passes`).
   - Shot scale rhythm (`prompts.SCALE_RHYTHM`, `panel_lint.scale_issues`): at most `SCALE_RUN` (3) panels in a row at one scale, 3 scales in a scene of 6+, the first panel on another scale than the previous scene's last (an `arc_pickup` excepted), never the previous scene's sequence; Pass 1 gets the previous scene's scales (`passes.scene_scales`).
2. **Pass 1A, state**:
   - who is in frame and where, their `visual_ref`, `must_show` / `must_hide`, and `parallel_action` for every non-focus entity;
   - each state's `place`;
   - one state per Pass 1 panel (`panel_lint.count_issues`, severe, retried twice); a ledger retry short of panels is not kept (`enforce._enforce_ledger`); still short, the scene is lost;
   - a holder of a focused prop is put in frame (`enforce.frame_focus_holders`);
   - whatever moves by itself is an actor (`prompts.AGENTS`): a prop whose own clause walks, crawls, advances, emerges or turns its optics is retried as an actor (`panel_lint.agent_prop_issues`); a vehicle, a place, a thing worn or moved by someone and a passive form stay props.
   - The panels go to the source's most intense moments; a spectacle the text describes is shown with its performers as actors and the watchers beside the leads as extras (`prompts.INTENSITY_FIRST`, episode plan and Pass 1A). A show of several acts stages one at a time: at most two fighters (or a fighter and his beast) on the floor, the next waiting off it at the gate or behind a barrier. A panel that cuts on to a later act sets `state.time_cut`; across it `ledger.panel_issues` owes no move.
3. **Pass 1B, placement**: anchor + relation + posture per actor, never coordinates, and a `camera_position` that requests the view ([blocking.md](blocking.md)).
4. **Pass 2, visual**: the frame description.
   - Room and outdoor panels with blocking are geometry-free: no header, frame side, depth, PROFILE, metres or mm. `panel_lint` flags geometry words.
   - Car panels copy their computed frame sides.
   - Render and QA quote Pass 1A's directions only for unplaced actors.
   - `visual_start` is the instant before the motion, never its end: the motion's verb completed on its own object in the start frame ('handset lowered' for 'lowers the handset'), or lying for a fall, is a lint retry; a `cold_open` is exempt (`panel_lint.done_issues`, `prompts.JUST_BEFORE`).
5. **Pass 3, motion and audio**:
   - It gets each placed character's habits as CHARACTER MANNER (`passes.manner_block`) and writes them into `motion_prompt` as manner, never as an added move.
   - The motion performs the action `visual_start` winds up (`prompts.JUST_BEFORE`).
   - INSERTS (`passes.inserts_block`) names the close panels on hands, feet or a prop (`blocking.part_shot`, `insert_prop`): ECU FRAME LAW frames no face there, the motion moves only them. A prop insert held on a face behind it (`target_trajectory` names one) is a face shot.
   - `action_movie_16_9_wide` allows a HELD REACTION: up to 3 s of face, eyes and breath after a line lands, twice a scene at most.

## Scenes

- **One setting per scene**: one environment, time and reality.
- **`environment`** (`{kind, places}`; missing = `single`: `ledger.scene_places`, `environment_kind`) is one of:
  - `single`: one place;
  - `complex`: rooms of one building or vessel;
  - `area`: open places in sight of each other, plus at most one interior; nobody changes place;
  - `crosscut`: exactly two places, nobody in both.
- `location` is the main place (`lighting_master`, `entry_state`, fallback view).
- Code fills each Pass 1A state's `place` (`enforce.fill_places`); a wrong place is a lint retry (`panel_lint.place_issues`). Whoever is in frame stays in the scene's places: at no anchor of another place, on no vehicle seat when none is a vehicle; Pass 1's `primary_target` person is an actor (`panel_lint.scope_issues`). Two people on a call at one place in one panel are its two ends put together (`prompts.REMOTE_PARTY`, `panel_lint.call_issues`).
- Every pass gets a SCENE ENVIRONMENT block (`passes.environment_block`).
- **A panel's place** is its first `location_references`, else `state.place`, else the scene's location (`ledger.panel_place`).
- **Storeys** (`prompts.STOREYS`, Pass 1A only when a scene place is a stairwell, `ledger.stairwell`): `state.storey` is the floor whose landing is at the foot of the flights shown, null elsewhere; the blocking states it and its plate (`room_blocking.storey_line`); a storey change with no walk in `motion_action` is a ledger issue.
- **Staging grammar** (`prompts.VENUE_STAGING`, `STREET_STAGING`; Pass 1 and Pass 1B, per kind among the scene's places, `passes.staging_block`): a venue is a place with raked rows (`room_models.tiers`) or a cinema, theatre, lecture theatre or arena (`room_geometry.hall_scale` of its truth card); a street is an Outdoor place on the ground with facades among its anchors, not a rooftop. A foreground object stays in the sketch only off the line to the people (`room_blocking.lens_clear_m`).
- **Inside vs outside**:
  - People outside a vehicle or building are never set in its rooms (`episodes.DETOUR_RULE`).
  - Only the narratives keep the source language; every other field is English, with ref and anchor ids verbatim, speaker labels included (`episodes.FIELD_LANGUAGE`).
  - Riders' scenes may cut outside to the vehicle as an `area`, with no one out there; riding past a place is an `area` of the vehicle and that place, whose blocking puts the street behind the glass (docs/blocking.md, Cars).
  - The bible makes open air or water an Outdoor place (`archivist._RULES` 5, 7).
- **Detours** (`detour`: `flashback` | `foresight` | `vision`; older `flashback: true`, read by `utils.detour`):
  - A detour is its own scene with `new_location`, outside the 1–3 scene limit: a glimpse of 2–4 panels (`DETOUR_PANEL_COUNTS`) or a remembered scene of any style count.
  - A memory the source shows in images is a detour, one per event, its thought as voiceover; an event only named stays voiceover in the present scene.
  - Every scene names its place (`ledger.screenplay_issues`): an empty `location` or `environment.places` entry is an issue; a place without a card keeps its own name.
  - With a bible that lists detours (`bible['detours']`), a detour scene names one in `detour_id` and is set in its `where`; `ledger.screenplay_issues(..., detour_ids)` flags any other detour scene. An older bible: no check.
  - Each detour is its own timeline (`utils.timeline`): its scenes chain and are ledger-checked against each other; the present resumes from its own last scene.
  - `plan_lint.detour_issues`: no `detour_id` on the present, one id under one kind, and no `new_location` into the place of the scene before in another timeline (one moment is one timeline; a time change is `time_skip`).
- **`setting`** plus the detour kind becomes SCENE SETTING (`prompts.scene_setting`) in the screenplay passes, renders and grok-openrouter video prompts, replacing `AI_ERA_LOCK`.
- A panel count with no grid layout is rendered panel by panel. `format.panel_count_range` `[lo, hi]` allows any count in it (`utils.panel_counts`); without it, `panel_count_options`.
- **`episodes.fit_scenes`** (plan and editor): `panel_count` follows the scene's P-blocks when allowed; a scene continuing the previous one in the same place, world and timeline, with no `time_skip`, is joined to it when the sum is allowed; a `new_location` in the same setting becomes `continuous`. A scene is a unit of place and time (`prompts.SCENE_GROWS`).
- **Numbering**:
  - `scene_id` is global, 1..N in story order.
  - A changed scene count renumbers later scenes and renames their files.
  - Old files go to `<dir>/orphaned/` (`screenwriter/renumber.py`), since `--skip-existing` trusts passed panels.

## REFS block (`screenwriter/cast.py`)

- **Units**:
  - a person: base + variations;
  - a place: its views, truth first;
  - a thing: base + variations.

  Each unit lists its ref name, bible name, aliases, role and `look`: its `video_visual_desc`, not `visual_desc`, the image prompt its card renders from (`cast.look`). The episode plan sees only this block, and its anchor points as names (`episodes.plan_anchors`: size, object ids, labels and notes, zone ids); the scene passes keep the full anchors, a custom shape as its one-line `shape` (`episodes.scene_anchors`: its mesh operations and `shape_key` are the sketch's), and Pass 2 every ref's full description (`cast.baseline`).
- **Scope**:
  - Prompts show the novel's bible chapter; scene passes show the scene.
  - Contract units, mentioned units (Russian inflections too) and units carried over from the previous scene outrank the chapter.
  - Checks still see every ref.
- **Episodics** (`cast.story_scope`, `cast.story_block`): the chapter's bible entities with no ref, and the chapter's bible detours, go to the episode plan and the script editor. An episodic is background unless a detour scene features it.
- **Time cuts** (`plan_lint.cut_issues`): a panel after a scene's first whose ACTION cuts in time ('CUT TO', 'a year later', 'time has passed', 'later that evening') is a plan issue; the scene ends before it (`prompts.SCENE_GROWS`).
- **Casting requests** (`cast.requested_casting`, `screenplay._cast_gate`): a plan scene lists in `cast_requests` who and what it features with no ref; those, and every place with no ref, get a blank card in `ref_thriller/.requested/` (outside `ref_jsons`, so no stage loads it) and `screenplay` exits 3 after the checkpointed plan. Every card names the bible chapter asking (`cast.chapter_of`, never the plan's numeric `chapter_id`); a name the bible lacks keeps the plan's `source_quote` and, from a detour scene, the detour's `period`. A place gets a type (`cast.place_type`): its `cast_requests` entry's, else `Vehicle` for `<X>-Exterior` (the card is `X`), `Outdoor` in an `area`, else `Room`. A request carries a one-line `description` (a person's role, sex and age; a place's kind and use) and the `reason` it is needed (named, or implied by the quote: `prompts.IMPLIED_PEOPLE`); a card the bible lacks keeps both, and casting puts them in its entity's `role`.
- **Place names** (`episodes.canonical_places`, run with `canonical_people` and before the casting gate): a place no ref resolves takes a ref's Title-Kebab form (`archivist.ref_name`: "Martin and Daphne's Apartment" → `Martin-And-Daphnes-Apartment`) in locations, environments and `cast_requests` alike, so the card, its file and its views carry the name the scenes use; a resumed plan is rewritten once. A name a ref resolves is kept.
- **Ledger seat ends** (`ledger._moved`): a person at another end of the same seat ("the end toward [anchor]") across panels or a continuous cut has moved; with anchors the ends are compared along the seat, so two anchors at one end are one end.
- Place descriptions lose their empty-plate sentences (`cast.baseline`, `cast.EMPTY_PLATES`).
- **Name rewriting**: code rewrites people, props, `references` and `location_references` to ref names; extras keep their names. Scene `location` stays free text.
- **Implied people** (`prompts.IMPLIED_PEOPLE`, episode plan and Pass 1A): an act done with someone the text does not name shows them as a role-word extra (`visual_ref` ''), in `entry_state` and the panels of the act; a public place in use has its staff. Place views are rendered empty, so nobody else puts them there.
- **A vehicle seen from outside** (`cast.seen_from`): a vehicle prop or reference in a panel not set in it is its `Exterior`; a vehicle unit's head is an interior view. The panel's place decides (`ledger.panel_place`; Pass 1A's `state.place`, filled before refs are named), not the other places of its environment.
- **Looks**: a contract `visual_ref` that is another person's look becomes the character's base ref (`episodes.canonical_people`).
- **Captions off** (`captions.enabled: false`): Pass 3 is told so and code blanks every `caption`.

## Continuity enforcement

- **Unseen actors** (`panel_lint.unseen_actor_issues`, Pass 3): an actor who acts in `motion_prompt` is in the start frame, in `visual_end` (their ACTOR line), or entering in the motion itself ('X enters through …'); a look toward an off-frame actor is fine.

A pass is retried once, keeping the better answer, on any of the checks below.

- **Patch retry** (`enforce._retry`): when every issue names a panel, only the panels from the first of them on are asked again and merged by `panel_index`. Pass 1, the episode screenplay and a scene-wide issue rewrite the whole answer.
- `visual_ref: "none"` is no ref (`enforce.canonical_refs`).
- An actor keeps a group index (`Arena-Attendant-2`, `cast.actor_name`); two actors of one name in a panel are numbered (`enforce.canonical_refs`): people are keyed by name.

- **Episode level**:
  - a `pov` episode without `pov_character`;
  - truncated `visual_continuity_rules`;
  - a single-place scene whose beats name two places;
  - an environment scene whose places do not fit its kind (`ledger._setting_issue`, `_environment_issue`);
  - an outdoor scene whose people are inside a vehicle, or whose `entry_state` seats someone, with no vehicle among its places (`ledger._rider_issue`; "cab" is a taxi: `vehicle_geometry.vehicle_kind`).
  - an `entry_state` spot that is an anchor of a place the scene does not have (`ledger._spot_issues`): someone seen from it in another place makes the scene an `area`; an exit spot may lie outside (getting out of a taxi).
  - panels whose ACTION shows a story vehicle (one some scene is set in, by its whole name) that is no place of the scene (`ledger._story_car_issues`): the scene becomes an `area` with it, else no car is drawn.
  - a scene set in a vehicle alone whose ACTION or disposition sees out through its glass (`ledger._window_issues`): an `area` with the place outside, else no street behind the glass.
  - an empty `entry_state` or `exit_state` of a scene whose disposition names a cast character (`ledger._state_issues`); an empty street keeps them empty.
  - a scene state whose driving character (`vehicle_geometry.drives`: a cabbie, a chauffeur by role) rides off the wheel while nobody holds it is seated at it (`vehicle_geometry.at_the_wheel`, in `episodes.canonical_people`); one the scene's text says drives (`said_driving`: the name, at most two words, then drives or behind the wheel) goes first.

  A scene is set in the innermost place that holds its people.

  Script errors (`plan_lint.plan_issues`) share that retry: a scene whose `P<n> [` blocks are not its `panel_count`; a line `rewritten_condensed_narrative` gives a speaker (`X: «…»`) that, for most of its sentences, no DIALOGUE SEED speaks; a spoken seed that is the start of a longer source sentence (one speaker's consecutive parts of a seed read as one, `_seeds(runs=True)`; attributions cut, `plan_lint.source_sentences`; a cut before a relative or joined clause, and voiceover, are exempt); a seed of several lines that leaves one without its speaker (`plan_lint.speaker_issues`, `prompts.PANEL_IS_SHOT`; a speaker is a name of up to three words, `_NAME`); a P-block SCALE that is no shot scale, or a seed of more than `prompts.SEED_TURNS` speaker turns (`plan_lint.shot_issues`); a panel whose ACTION names a cast character (visual_ref set) missing from the scene's entry and exit states, by id or by a name word no other character shares and the plan never writes in lower case (`plan_lint.presence_issues`: someone seen in another place makes the scene an `area`); a seed with more words than the longest clip voices at `prompts.WORDS_PER_SEC` (`crowded_issues`); a speaker's line that is the source's narration, not speech: a thought said aloud (`narration_spoken_issues`; a line quoted or dashed inside narration is speech; a text marking no speech is not checked).
  - Seeds (`plan_lint._lines`): ` / ` separates lines; a line is unwrapped from `"…"`/`“…”` or read from `«…»`. In the source, the part after a spoken one ending in `,!?…` is its attribution, whatever its case.
  - **Beats** (`plan_lint.beats`): source paragraphs opening with `—` or `“`/`"`/`„` (a line; outside the quotes is attribution, `_spoken_parts`) or `«` (a thought), and narration that asks a question or names the thinking (`told himself`, `wondered`, `подумал`) outside its quotes (a thought, `plan_lint._kind`). A seed voices a beat holding a whole sentence of it or most of the seed's word stems (a VO condenses a thought); each seed line voices one beat, the longest whole-sentence match first (`_voiced`); a seed `A: “…” B: “…”` is one line per speaker (`_PARTS`). Up to the plan's reach, fewer than the style's share (`prompts.keep_beats`, config `screenplay.keep_beats`, default 0.7; microdrama 0.5, its fixed panel budget dropping minor beats whole) voiced gives one issue per lost beat, plus one when the panels are fewer than the beats to voice (`beat_issues`, naming `episodes_count`). `prompts.NARRATIVE_KEPT` asks for thoughts as beats.
  - A retry is taken when it gets as far, voices as many beats, has no more form and continuity issues and is ahead on one (`plan_lint.better`).

  A plan that stops before the end of the text (more than a tenth of it left after the last beat its seeds voice when unvoiced beats follow, else after the last long paragraph its `raw_narrative` holds: `plan_lint.uncovered`) is asked for the rest, up to `episodes.CONTINUATIONS` times: only the remaining text, numbered on from the last episode and continuing from its exit; a continuation that gets no further is dropped, and what is still left is logged as an error.
- **Scene contract**:
  - Every scene declares `transition_in` (`continuous` | `time_skip` | `new_location`) plus entry and exit states.
  - A `new_location` into the previous present scene's place is an error.
  - Pass 1A sees the previous scene's last panel, except after `new_location`.
- **`panel_lint` hard rules** (all retry the pass):
  - **Motion**:
    - a `motion_prompt` missing its move's `[anchor]` or its posture verb;
    - a jump cut, i.e. the same scale, angle and focus as the previous panel;
    - an ECU motion below the chin, or any CU action below the frame (`_BELOW_FRAME`), and ECU text describing a body below the chin (`_face_ecu`);
    - a CU/ECU with `Truck`, `Pan`, `Tilt` or `Pedestal`;
    - a PROP line hiding a used prop.
  - **Reveals**: a revelation without a reaction close-up of the person it reveals to (`reveal_issues`, `prompts.REVEAL_REACTION`), or, with captions off, without speech (`reveal_speech_issues`).
  - **Speech** (`speech_issues`):
    - two speakers on one line;
    - a line over `DIALOGUE_WORDS` (style `dialogue.max_words_per_line`, set by `panel_lint.configure`; `{{DIALOGUE_WORDS}}` in prompts);
    - dialogue on a `pivot` panel;
    - an out-of-frame speaker (Pass 3 gets the blocking's `in_frame`: `passes.framed_state`);
    - dialogue and voiceover over `prompts.VOICE_CHARS_PER_SEC` (15) characters a second of the clip (`prompts.VOICE_BUDGET`, `{{VOICE_BUDGET}}`);
    - a line the plan gives another scene of the episode (`foreign_line_issues`; `generate_scene_4pass(other_scenes=)`).
  - **Duration** (`duration_issues`): under `prompts.CLIP_MIN_SECONDS` (2 s), over the hook cap (`HOOK_MAX_SECONDS`) or the video model's clip cap (`prompts.video_max_seconds`, 15 s at most for quality). A panel runs as long as its beats take; no default length (Veo rounds up to its 4, 6 or 8 s).
  - **Parallel action**: a `parallel_action` that moves the entity, or an actor's that is still or only looks (`state_issues`). A held posture is not a move.
  - **Car seating**: a twisted seated body in a car (`twist_issues`).
- **`panel_lint.motion_notes`** (logged, never retried): millimetres in a `motion_prompt`; with `WARN_SPEECH=1`, a dialogue line under 75% of whose word stems are in the narratives (a translation, in another script, is not compared: `invented_lines`).
- **After Pass 1B**: the ledger checks resolved positions in metres. Pass 1B is retried when:
  - a placement is off its anchors, or reaches no anchor (`positions.ungrounded`: an id the place lacks, a ring of people placed on each other);
  - the first panel is away from where the previous scene ended or from the entry/exit place;
  - there is a camera conflict (`room_blocking.conflicts`): an unframed or covered focus, or a move to an unreachable anchor (`room_blocking.move_targets`, the `room_plan` walk check);
  - a move runs into the lens (`panel_lint.lens_issues`).

  Someone still moving across a continuous cut keeps the previous placement (`enforce._carry_over`). A carried placement off the anchor Pass 1A names counts against it; an anchor in Pass 1A text is any bracketed id, one word too (`ledger.ANCHOR`: `[couch]`).
- **Opening look**: `visual_ref` is the panel's opening look. A look its action changes (`ledger._WARDROBE`) shows from the next panel.
- **Voices** (`pipeline.steady_voices`): each character keeps their first voiceover gender and age, and dialogue gender tags shrink to one letter.
