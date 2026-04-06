# Screenplay

`screenplay` (`screenwriter`) turns episodes into scenes and panels, written to `cinematic_render/animation_metadata.json`, the single source of truth for later stages.

```mermaid
flowchart TD
    text[Chapter text] --> plan[Episode plan]
    plan --> lint{Plan checks}
    lint -->|issues, once| replan[Ask again, keep the better plan] --> review
    lint -->|clean| review[Script critic and editor]
    review --> gate{Everyone cast?}
    gate -->|no| stop[Blank cards in .requested, exit 3]
    gate -->|yes| p1
    subgraph scene [Each scene, in story order]
        p1[Pass 1: architecture] --> p1a[Pass 1A: state] --> p1b[Pass 1B: placement] --> p2[Pass 2: visual] --> p3[Pass 3: motion and audio]
    end
    p3 --> merge[Merge, compute blocking] --> meta[(animation_metadata.json)]
```

Every pass is checked in code and asked again when a check fails ([Continuity enforcement](#continuity-enforcement)). [Fast play](#fast-play) skips the review and those retries.

## Commands

### `screenplay`

| Flag | make | Effect |
|------|------|--------|
| `--resume` | `RESUME=1` | skips finished phases |
| `--episodes-only` | `EPISODES_ONLY=true` | stops after `animation_episodes.json` |
| `--no-review` | `NO_REVIEW=1` | skips the script critic and editor |
| `--allow-missing-anchors` | `ALLOW_MISSING_ANCHORS=1` | writes scenes of unanchored places without blocking; `positions --write` places them later |
| `--plan-missing-anchors` | `AI_AUTO_PLAN_ANCHORS=1` | plans missing anchors first (`room-plan`, outdoor places included) |
| – | `WRITE_FAST_PLAY_YOUNG=1` | one pass: [Fast play](#fast-play) |

| Exit code | Meaning |
|-----------|---------|
| 2 | A room VFE or outdoor View-Primary has no `anchor_points` (before any call), an episode lost a scene, or the previous chapter's summary does not fit |
| 3 | The plan features someone or some place with no ref (**Casting requests**, below) |

- **Checkpoints**: a scene whose passes fail or raise is lost alone. An episode that lost a scene is written, with its other scenes, but not checkpointed. Each finished scene of an unfinished episode is kept in `animation_episode_scenes_NNN.partial.json`; `--resume` reuses a scene whose spec and entry state are unchanged (`scenes.analyze_scenes_for_episode`).
- **Reply size**: OpenRouter JSON replies default to `openrouter.REPLY_TOKENS` (164k): OpenRouter holds that price before answering. Reasoning stays uncapped; `AI_TEXT_REASONING_EFFORT` sets how hard the model thinks.

### Other commands

- **`scenes`** runs the passes for chosen episodes (`SCENE` is the episode id) and upserts them. It continues from how the previous episode ends.
- **`positions`** resolves positions and cameras and reports conflicts; `--write` saves the result. An actor without a Pass 1B placement is placed from their Pass 1A `position` (`spatial_claims.legacy_placement`). A placement that reaches no anchor falls back to the first anchor the `position` sets them at, not one it aims at ('toward', 'facing'); in a ring, the actor whose text names that anchor before anyone else (`spatial_claims._ground_claims`).
- **`blocking-sketches`** writes the block and cached sketch per panel. `--dry-run` prints the blocks; `--export DIR` writes A/B packs.

## Screenplay sources

`lib/core/source_reader.py` reads the source of every text stage (`read_source`). Prose passes unchanged. A text with an INT./EXT. heading and speaker cues on at least 5% of its lines is a screenplay and becomes prose, one paragraph per line, so the plan checks, the bookbinder and the bible read it like a novel:

| Script | Prose |
|--------|-------|
| `INT. BAR - NIGHT` | `# INT. BAR - NIGHT` (a chapter start to `split-book`) |
| `KATE` / `(quietly)` / `Go.` | `“Go.” Kate says (quietly).` |
| `KATE (O.S.)`, `KATE (V.O.)` | `“Go.” Kate says, off-screen.`, `“Go.” Kate says, unseen.` |
| page and scene numbers, `(CONTINUED)`, `(MORE)`, revision marks, `CUT TO:` | dropped; a speech or sentence over the page is one again |

- Give the `.pdf` (read with `pdftotext -layout`, package poppler-utils) or a `.txt` that kept its columns. In a flush-left `.txt` where a speech ends is a guess by line width; the run warns.
- The source's sha256 is of the converted text.

## Fast play

`WRITE_FAST_PLAY_YOUNG=1` (`fast_play.fast_play`) writes the screenplay in one pass. Use it with a strong text model, or for a quick try.

```bash
make screenplay NOVEL=s01e01.txt WRITE_FAST_PLAY_YOUNG=1 AI_TEXT_MODEL=google/gemini-4-hydrogen AI_TEXT_REASONING_EFFORT=high
```

| Step | Normal | Fast play |
|------|--------|-----------|
| Script critic and editor | one critic call per episode, up to `review.EDITS` rewrites of a faulted one | skipped |
| Episode plan with issues | asked again once | kept, issues logged |
| Pass with issues | asked again, once or twice | kept, issues logged |
| Answer missing panels or its focus person | asked again | asked again |
| Plan that stops before the end of the text | asked for the rest | asked for the rest |

- An answer misses panels when Pass 1A returns another number of them than Pass 1: still short, the scene is lost. It misses its focus person when Pass 1B leaves them in no camera (`enforce._enforce_lint(vital=)`): still so, the scene is kept and the panel logged as an error, to fix by hand and run `positions --write`.
- Code repairs (names, places, placements, voices) and the casting stop still run. It covers `screenplay` and `scenes`; panel QA is not affected.
- A fast plan is checkpointed like any other, and `--resume` keeps it. Run `screenplay` without `--resume` to get a reviewed one.

## Script review (`review.review`)

Runs between the episode plan and the scenes.

- **Critic**, one call per episode (`script_critic.md`, `SCRIPT_CRITIQUE_SCHEMA`): at most 5 `{problem, fix}` issues judged as drama, never as source coverage.
  - It gets the BIBLE DETOURS (`cast.story_block`) and the panels a scene takes (`panel_counts_text`): a flashback fix only for one of them; a fix never takes a scene past its most panels, never drops a voiced line and never merges separate events into one panel.
  - Microdrama's critic (`script_critic.patch.md`) takes the style's form as given: hard cuts, the pivot and last-panel hooks, close scale; its fixes add no scene.
- **Editor**: rewrites only the faulted episodes, and those with script errors (`plan_lint`), under the plan's own rules (`episodes.episodes_brief`). It also gets the text's lines and thoughts its panels lose (`plan_lint.episode_beat_issues`, against the chapter text, not `raw_narrative`).
- **A rewrite is refused** when it:
  - adds continuity issues or form errors (`plan_lint.form_issues`);
  - voices fewer of the text's beats or gets less far (`plan_lint.voiced`, `reach`);
  - speaks a line neither the draft nor the source has (`plan_lint.added_lines`; voiceover exempt);
  - loses the draft's `cliffhanger` panel (`review._cliffhanger`).

  It is asked for again with that reason (`review.EDITS`); a second refused rewrite is dropped.
- **Record**: the draft and the report are kept as `animation_episodes.draft.json` and `.critique.json`. The report says per episode whether the draft or the rewrite was `kept` and why each refused rewrite was `rejected`.

## A film in several chapters

- `film.mode` is `single` (default: the whole source is one film) or `multi-episode` (one chapter of a longer film); the style fills `{{FILM_SCOPE}}` and `{{FILM_SHAPE}}` from it (`prompts.FILM_SCOPE`, `FILM_SHAPE`).
- `film.prev_summary_doc` names the `summary` of the chapter before, given as PREVIOUS CHAPTER to the episode plan (`cast.story_block`) and to the first episode's critic (`previously.load`).
- The summary is written in English and carries its `source_sha256`; one that is not the bible's previous chapter, or none for a later chapter in `multi-episode` mode, exits 2. Run `make summary NOVEL=<previous chapter>` after its screenplay.

## Passes

### Pass 1: architecture

The scene arc (`scene_logline`, `turn_panel`; the turn gets a CU or ECU), the panels, and `drama_requirements`.

- **Panel count**: a count other than the scene's `panel_count` is rewritten (`panel_lint.count_issues`), outweighing every other issue and retried twice (`enforce._enforce_lint(severe=)`), else logged as an error. The merged scene keeps only the panels Pass 2 drew (`passes._merge_scene_passes`).
- **Shot scale rhythm** (`prompts.SCALE_RHYTHM`, `panel_lint.scale_issues`): at most `SCALE_RUN` (3) panels in a row at one scale, 3 scales in a scene of 6+, the first panel on another scale than the previous scene's last (an `arc_pickup` excepted), never the previous scene's sequence. Pass 1 gets the previous scene's scales (`passes.scene_scales`).

### Pass 1A: state

Who is in frame and where, their `visual_ref`, `must_show` / `must_hide`, each state's `place`, and `parallel_action` for every non-focus entity.

- **One state per Pass 1 panel** (`panel_lint.count_issues`, severe, retried twice); a ledger retry short of panels is not kept (`enforce._enforce_ledger`); still short, the scene is lost.
- **Focused prop**: its holder is put in frame (`enforce.frame_focus_holders`).
- **Crossing**: a close shot's focus with a spoken line is not over `CROSS_M` (2 m) away in the next panel: the walk would leave the frame mid-line (`panel_lint.crossing_issues`).
- **Agents** (`prompts.AGENTS`): whatever moves by itself is an actor. A prop whose own clause walks, crawls, advances, emerges or turns its optics is retried as an actor (`panel_lint.agent_prop_issues`); a vehicle, a place, a thing worn or moved by someone and a passive form stay props.
- **Intensity** (`prompts.INTENSITY_FIRST`, episode plan and Pass 1A): panels go to the source's most intense moments. A spectacle the text describes is shown with its performers as actors and the watchers beside the leads as extras.
- **A show of several acts** stages one at a time: at most two fighters (or a fighter and his beast) on the floor, the next waiting off it at the gate or behind a barrier. A panel that cuts on to a later act sets `state.time_cut`; across it `ledger.panel_issues` owes no move.

### Pass 1B: placement

Anchor, relation and posture per actor, and `height_m` for someone with nothing underfoot, never coordinates, and a `camera_position` that requests the view ([blocking.md](blocking.md)).

A change between standing, seated and lying is performed by the panel before, or falls in a time cut or a change of place (`panel_lint.posture_issues`).

### Pass 2: visual

The frame description.

- Room and outdoor panels with blocking are geometry-free: no header, frame side, depth, PROFILE, metres or mm. `panel_lint` flags geometry words.
- Car panels copy their computed frame sides.
- Render and QA quote Pass 1A's directions only for unplaced actors.
- **`visual_start` is the instant before the motion**, never its end (`panel_lint.done_issues`, `prompts.JUST_BEFORE`): the motion's verb completed on its own object in the start frame ('handset lowered' for 'lowers the handset'), or lying for a fall, is a lint retry; a `cold_open` is exempt. Pass 1A poses and Pass 1B postures are held to the same start (`panel_lint.fall_issues`), as is the ACTOR line of whoever falls (`aftermath_issues`).

### Pass 3: motion and audio

- It gets each placed character's habits as CHARACTER MANNER (`passes.manner_block`) and writes them into `motion_prompt` as manner, never as an added move.
- Its dialogue contract is the scene's `dialogue_seed`s: the episode's condensed narrative gives wording and context only, and a line of it no seed holds is not added.
- The motion performs the action `visual_start` winds up (`prompts.JUST_BEFORE`).
- A clip ends within `IMPACT_HOLD_SECONDS` of a hit whose fall is the next panel's (`prompts.CUT_ON_IMPACT`, `panel_lint.impact_issues`).
- No panel holds both a hit and the fall it causes (`panel_lint.packed_fall_issues`, Pass 1).
- INSERTS (`passes.inserts_block`) names the close panels on hands, feet or a prop (`blocking.part_shot`, `insert_prop`): ECU FRAME LAW frames no face there, the motion moves only them. A prop insert held on a face behind it (`target_trajectory` names one) is a face shot.
- **Restrained fear**: a CU/ECU of dread or shock is stillness; `ANIMATION_PROHIBITIONS` and the Pass 3 idle table forbid a trembling chin, a knotted jaw and deeply drawn brows, which video models play as crying.
- `action_movie_16_9_wide` allows a HELD REACTION: up to 3 s of face, eyes and breath after a line lands, twice a scene at most.
- **Captions off** (`captions.enabled: false`): Pass 3 is told so and code blanks every `caption`.

## Scenes

**One setting per scene**: one environment, time and reality. A scene is a unit of place and time (`prompts.SCENE_GROWS`): only beats past its largest allowed panel count go on in a next scene of the same place, `transition_in` `continuous`; code splits one written over it (`episodes._split`). It is set in the innermost place that holds its people.

### Places

`environment` is `{kind, places}` (missing = `single`: `ledger.scene_places`, `environment_kind`):

| Kind | Places |
|------|--------|
| `single` | one place |
| `complex` | rooms of one building or vessel |
| `area` | open places in sight of each other, plus at most one interior; nobody changes place |
| `crosscut` | two or more places at one time, each with its own people, nobody in two; action cutting back and forth is one, whatever headings a script gives the cuts (`plan_lint.crosscut_issues`) |
| `route` | streets people go along one after another, the rooms they leave or enter, the vehicle they drive |

- `location` is the main place (`lighting_master`, `entry_state`, fallback view). Every pass gets a SCENE ENVIRONMENT block (`passes.environment_block`).
- **A panel's place** is its first `location_references`, else `state.place`, else the scene's location (`ledger.panel_place`). Code fills each Pass 1A state's `place` (`enforce.fill_places`); a wrong place is a lint retry (`panel_lint.place_issues`).
- **Route** (`ledger.street_turns`): `environment.turns` holds a corner per pair of streets, `{from, to, turn}`: the far end of `from` meets the near end of `to`, `turn` (`left`, `right`, `ahead`) is the walker's; the same corner walked back keeps the first scene's order (`episodes.canonical_places`). Every street after the first is reached by one, and a corner keeps its side in every scene (`ledger.screenplay_issues`). A street with no reference is cast as an Outdoor place.
- **Scope** (`panel_lint.scope_issues`): whoever is in frame stays in the panel's place (`state.place`, else any of the scene's): at no anchor of another place, a neighbour in the same scene included, on no vehicle seat when none is a vehicle; Pass 1's `primary_target` person is an actor.
- **Calls**: two people on a call at one place in one panel are its two ends put together (`prompts.REMOTE_PARTY`, `panel_lint.call_issues`).
- **Storeys** (`prompts.STOREYS`, Pass 1A only when a scene place is a stairwell, `ledger.stairwell`): `state.storey` is the floor whose landing is at the foot of the flights shown, null elsewhere; the blocking states it and its plate (`room_blocking.storey_line`); a storey change with no walk in `motion_action` is a ledger issue.
- **Staging grammar** (`prompts.VENUE_STAGING`, `STREET_STAGING`; Pass 1 and Pass 1B, per kind among the scene's places, `passes.staging_block`):
  - a venue is a place with raked rows (`room_models.tiers`) or a cinema, theatre, lecture theatre or arena (`furnishing_rules.hall_scale` of its truth card);
  - a street is an Outdoor place on the ground with facades among its anchors, not a rooftop.

  A foreground object stays in the sketch only off the line to the people (`background_lines.lens_clear_m`).

### Inside and outside

- People outside a vehicle or building are never set in its rooms (`episodes.DETOUR_RULE`).
- Riders' scenes may cut outside to the vehicle as an `area`, with no one out there; riding past a place is an `area` of the vehicle and that place, whose blocking puts the street behind the glass ([blocking.md](blocking.md#cars)).
- The bible makes open air or water an Outdoor place (`extraction._RULES` 5, 7).

### Detours

`detour` is `flashback`, `foresight` or `vision` (older `flashback: true`, read by `utils.detour`).

- A detour is its own scene with `new_location`, outside the 1–3 scene limit: a glimpse of 2–4 panels (`DETOUR_PANEL_COUNTS`) or a remembered scene of any style count.
- A memory the source shows in images is a detour, one per event, its thought as voiceover; an event only named stays voiceover in the present scene.
- With a bible that lists detours (`bible['detours']`), a detour scene names one in `detour_id` and is set in its `where`; `ledger.screenplay_issues(..., detour_ids)` flags any other detour scene. An older bible: no check.
- Each detour is its own timeline (`utils.timeline`): its scenes chain and are ledger-checked against each other; the present resumes from its own last scene.
- `plan_lint.detour_issues`: no `detour_id` on the present, one id under one kind, and no `new_location` into the place of the scene before in another timeline (one moment is one timeline; a time change is `time_skip`).

### Time and setting

- **`setting`** plus the detour kind becomes SCENE SETTING (`prompts.scene_setting`) in the screenplay passes, renders and grok-openrouter video prompts, replacing `AI_ERA_LOCK`.
- **Time cuts** (`plan_lint.cut_issues`): a panel after a scene's first whose ACTION cuts in time ('CUT TO', 'a year later', 'time has passed', 'later that evening') is a plan issue; the scene ends before it.

### Panel counts and numbering

- `format.panel_count_range` `[lo, hi]` allows any count in it (`utils.panel_counts`); without it, `panel_count_options`. A count with no grid layout is rendered panel by panel.
- **`episodes.fit_scenes`** (plan and editor): `panel_count` follows the scene's P-blocks when allowed; a scene continuing the previous one in the same place, world and timeline, with no `time_skip`, is joined to it when the sum is allowed; a `new_location` in the same setting becomes `continuous`.
- `scene_id` is global, 1..N in story order. A changed scene count renumbers later scenes and renames their files. Old files go to `<dir>/orphaned/` (`screenwriter/renumber.py`), since `--skip-existing` trusts passed panels.

### Panel extras (`enforce.panel_extras`)

Pass 2 may write `location_variations` (`[{place, variation}]`, [variants](bible-and-refs.md#location-render-variants)) and `composite` ([composites](blocking.md#composite-panels)).

- An unusable one (unknown word, a place not in the panel, an inner ref that does not exist) earns the lint retry, then is dropped with a warning.
- Variations are saved by place, never by view; the inner ref leaves `references` unless it is also in frame.

## Cast and names (`screenwriter/cast.py`)

### REFS block

Each unit lists its ref name, bible name, aliases, role and `look`: its `video_visual_desc`, not `visual_desc`, the image prompt its card renders from (`cast.look`).

- **Units**: a person (base and variations), a place (its name alone: code picks its views; a vehicle lists its own), a thing (base and variations).
- **Who sees what**:

| Reader | Gets |
|--------|------|
| Episode plan | this block, and its anchor points as names (`episodes.plan_anchors`: size, object ids, labels and notes, zone ids) |
| Scene passes | the full anchors, a custom shape as its one-line `shape` (`episodes.scene_anchors`: its mesh operations and `shape_key` are the sketch's) |
| Pass 2 | also every ref's full description (`cast.baseline`), without its empty-plate sentences (`cast.EMPTY_PLATES`); of a room or outdoor place with anchors, its truth view's only |

- **Scope**: prompts show the novel's bible chapter; scene passes show the scene. Contract units, mentioned units (Russian inflections too) and units carried over from the previous scene outrank the chapter. Checks still see every ref.
- **Episodics** (`cast.story_scope`, `cast.story_block`): the chapter's bible entities with no ref, and the chapter's bible detours, go to the episode plan and the script editor. An episodic is background unless a detour scene features it.

### Casting requests

A plan scene lists in `cast_requests` who and what it features with no ref (`cast.requested_casting`, `screenplay._cast_gate`). Those (but a `bible_query.part_of_another` garment or furniture, which casting refuses), and every place with no ref, get a blank card in `ref_thriller/.requested/` (outside `ref_jsons`, so no stage loads it), and `screenplay` exits 3 after the checkpointed plan. `make cast-requested`, then `screenplay RESUME=1`, continues.

- **Chapter**: every card names the bible chapter asking (`cast.chapter_of`, never the plan's numeric `chapter_id`).
- **Names the bible lacks** keep the plan's `source_quote` and, from a detour scene, the detour's `period`.
- **A place's type** (`cast.place_type`) is its `cast_requests` entry's, else `Vehicle` for `<X>-Exterior` (the card is `X`), `Outdoor` in an `area`, else `Room`.
- **Why it is needed**: a one-line `description` (a person's role, sex and age; a place's kind and use) and the `reason` (named, or implied by the quote: `prompts.IMPLIED_PEOPLE`); a card the bible lacks keeps both, and casting puts them in its entity's `role`.

### Names

- **Languages** (`episodes.FIELD_LANGUAGE`): only the narratives keep the source language; every other field is English, with ref and anchor ids verbatim, speaker labels included.
- **Rewriting**: code rewrites people, props, `references` and `location_references` to ref names; extras keep their names. Scene `location` stays free text.
- **Places** (`episodes.canonical_places`, run with `canonical_people` and before the casting gate): a place no ref resolves takes a ref's Title-Kebab form (`ref_names.ref_name`: "Martin and Daphne's Apartment" → `Martin-And-Daphnes-Apartment`) in locations, environments and `cast_requests` alike, so the card, its file and its views carry the name the scenes use; a resumed plan is rewritten once.
- **Looks**: a contract `visual_ref` that is another person's look becomes the character's base ref (`episodes.canonical_people`). `visual_ref: "none"` is no ref (`enforce.canonical_refs`).
- **Groups**: an actor keeps a group index (`Arena-Attendant-2`, `cast.actor_name`); two actors of one name in a panel are numbered (`enforce.canonical_refs`): people are keyed by name.
- **A vehicle seen from outside** (`cast.seen_from`): a vehicle prop or reference in a panel not set in it is its `Exterior`; a vehicle unit's head is an interior view. The panel's place decides (`ledger.panel_place`; Pass 1A's `state.place`, filled before refs are named), not the other places of its environment.
- **Implied people** (`prompts.IMPLIED_PEOPLE`, episode plan and Pass 1A): an act done with someone the text does not name shows them as a role-word extra (`visual_ref` ''), in `entry_state` and the panels of the act; a public place in use has its staff. Place views are rendered empty, so nobody else puts them there.

## Continuity enforcement

A pass is retried once, keeping the better answer, on any of the checks below. [Fast play](#fast-play) logs them instead.

**Patch retry** (`enforce._retry`): when every issue names a panel, only the panels from the first of them on are asked again and merged by `panel_index`. Pass 1, the episode screenplay and a scene-wide issue rewrite the whole answer. A retry whose call fails leaves the first answer standing.

### Episode plan: continuity (`ledger.screenplay_issues`)

- a `pov` episode without `pov_character`;
- truncated `visual_continuity_rules`;
- an empty `location` or `environment.places` entry (a place without a card keeps its own name);
- a single-place scene whose beats name two places;
- an environment scene whose places do not fit its kind (`ledger._setting_issue`, `_environment_issue`);
- an outdoor scene whose people are inside a vehicle, or whose `entry_state` seats someone, with no vehicle among its places (`ledger._rider_issue`; "cab" is a taxi: `seats.vehicle_kind`);
- an `entry_state` spot that is an anchor of a place the scene does not have (`ledger._spot_issues`): someone seen from it in another place makes the scene an `area`; an exit spot may lie outside (getting out of a taxi);
- panels whose ACTION shows a story vehicle (one some scene is set in, by its whole name) that is no place of the scene (`ledger._story_car_issues`): the scene becomes an `area` with it, else no car is drawn;
- a scene set in a vehicle alone whose ACTION or disposition sees out through its glass (`ledger._window_issues`): an `area` with the place outside, else no street behind the glass;
- an empty `entry_state` or `exit_state` of a scene whose disposition names a cast character (`ledger._state_issues`); an empty street keeps them empty.

Code also seats a driving character (`car_drivers.drives`: a cabbie, a chauffeur by role) who rides off the wheel while nobody holds it (`car_drivers.at_the_wheel`, in `episodes.canonical_people`); one the scene's text says drives (`said_driving`: the name, at most two words, then drives or behind the wheel) goes first.

### Episode plan: script (`plan_lint.plan_issues`)

These share the plan's one retry.

| Check | Issue |
|-------|-------|
| Panel count | a scene whose `P<n> [` blocks are not its `panel_count` |
| Coverage | a line `rewritten_condensed_narrative` gives a speaker (`X: «…»`) that, for most of its sentences, no DIALOGUE SEED speaks |
| Cut lines | a spoken seed that is the start of a longer source sentence (one speaker's consecutive parts of a seed read as one, `_seeds(runs=True)`; attributions cut, `plan_lint.source_sentences`). A cut before a relative or joined clause, and voiceover, are exempt |
| Speakers | a seed of several lines that leaves one without its speaker (`plan_lint.speaker_issues`, `prompts.PANEL_IS_SHOT`; a speaker is a name of up to three words, `_NAME`) |
| Shots | a P-block SCALE that is no shot scale, or a seed of more than `prompts.SEED_TURNS` speaker turns (`plan_lint.shot_issues`) |
| Presence | a panel whose ACTION names a cast character (`visual_ref` set) missing from the scene's entry and exit states, by id or by a name word no other character shares and the plan never writes in lower case (`plan_lint.presence_issues`): someone seen in another place makes the scene an `area` |
| Length | a seed with more words than the longest clip voices at `prompts.WORDS_PER_SEC` (`crowded_issues`) |
| Narration spoken | a speaker's line that is the source's narration, not speech: a thought said aloud (`narration_spoken_issues`; a line quoted or dashed inside narration is speech; a text marking no speech is not checked) |
| Attribution | a line given to the one its source attribution speaks to ('he told the driver'), or to a speaker of the other sex than its pronoun ('he asked', sex from the ref's look, `voices.ref_look`) (`attribution_issues`; only paragraphs opening with speech) |
| Voiceover | one sharing no content word with the source, restating an earlier one of the plan, or copying narration of the episode's `pov_character` in the third person (`vo_issues`, `prompts.VO_FROM_SOURCE`; Pass 3's voiceovers: `panel_lint.voiceover_issues`) |

- **Seeds** (`plan_lint._lines`): ` / ` separates lines; a line is unwrapped from `"…"`/`“…”` or read from `«…»`; a trailing word count `(4 words)` is dropped. In the source, the part after a spoken one ending in `,!?…` is its attribution, whatever its case.
- **Beats** (`plan_lint.beats`, `plan_lint._kind`) are:
  - lines: source paragraphs opening with `—` or `“`/`"`/`„` (outside the quotes is attribution, `_spoken_parts`);
  - thoughts: paragraphs opening with `«`, and narration that asks a question or names the thinking (`told himself`, `wondered`, `подумал`) outside its quotes. `prompts.NARRATIVE_KEPT` asks for them as beats.
- **Voicing a beat**: a seed voices a beat holding a whole sentence of it or most of the seed's word stems (a VO condenses a thought). Each seed line voices one beat, the longest whole-sentence match first (`_voiced`); a seed `A: “…” B: “…”` is one line per speaker (`_PARTS`).
- **Share of beats** (`prompts.keep_beats`, config `screenplay.keep_beats`, default 0.7; microdrama 0.5, its fixed panel budget dropping minor beats whole): fewer voiced, up to the plan's reach, gives one issue per lost beat, plus one when the panels are fewer than the beats to voice (`beat_issues`, naming `episodes_count`).
- **A retry is taken** when it gets as far, voices as many beats, has no more form and continuity issues and is ahead on one (`plan_lint.better`).
- **A plan that stops early** is asked for the rest, up to `episodes.CONTINUATIONS` times:
  - it stops early when more than a tenth of the text is left after the last beat its seeds voice (when unvoiced beats follow), else after the last long paragraph its `raw_narrative` holds (`plan_lint.uncovered`);
  - only the remaining text is sent, numbered on from the last episode and continuing from its exit;
  - a continuation that gets no further is dropped, and what is still left is logged as an error.

### Scene contract and ledger

- Every scene declares `transition_in` (`continuous` | `time_skip` | `new_location`) plus entry and exit states. A `new_location` into the previous present scene's place is an error.
- Pass 1A sees the previous scene's last panel, except after `new_location`.
- **Seat ends** (`ledger._moved`): a person at another end of the same seat ("the end toward [anchor]") across panels or a continuous cut has moved; with anchors the ends are compared along the seat, so two anchors at one end are one end.
- **Opening look**: `visual_ref` is the panel's opening look. A look its action changes shows from the next panel: `motion_action` names it, `into <variation ref_name>` (a wound, a transformation; `ledger.end_look`, `prompts.PANEL_MOMENTS`), or has a wardrobe word (`ledger._WARDROBE`). A next panel in another look than the one named is an issue.

### Placement, after Pass 1B

The ledger checks resolved positions in metres. Pass 1B is retried when:

- a placement is off its anchors, or reaches no anchor (`spatial_claims.ungrounded`: an id the place lacks, a ring of people placed on each other);
- the first panel is away from where the previous scene ended or from the entry/exit place;
- there is a camera conflict (`panel_checks.conflicts`): an unframed or covered focus, or a move to an unreachable anchor (`panel_checks.move_targets`, the `room_plan` walk check);
- a move runs into the lens (`panel_lint.lens_issues`).

Someone still moving across a continuous cut keeps the previous placement (`enforce._carry_over`). A carried placement off the anchor Pass 1A names counts against it; an anchor in Pass 1A text is any bracketed id, one word too (`utils.ANCHOR`: `[couch]`).

### Panel rules (`panel_lint`)

All of these retry the pass.

- **Motion**:
  - a `motion_prompt` missing its move's `[anchor]` or its posture verb;
  - a jump cut, i.e. the same scale, angle and focus as the previous panel;
  - placeholder text left in a Pass 2 field (`_STAND_IN`);
  - an ECU motion below the chin, or any CU action below the frame (`_BELOW_FRAME`), and ECU text describing a body below the chin (`_face_ecu`);
  - a CU/ECU with `Truck`, `Pan`, `Tilt` or `Pedestal`;
  - a PROP line hiding a used prop.
- **Unseen actors** (`unseen_actor_issues`, Pass 3): an actor who acts in `motion_prompt` is in the start frame, in `visual_end` (their ACTOR line), or entering in the motion itself ('X enters through …'); a look toward an off-frame actor is fine.
- **Reveals**: a revelation without a reaction close-up of the person it reveals to (`reveal_issues`, `prompts.REVEAL_REACTION`), or, with captions off, without speech (`reveal_speech_issues`).
- **Speech** (`speech_issues`):
  - two speakers on one line;
  - a line over `DIALOGUE_WORDS` (style `dialogue.max_words_per_line`, set by `style_limits.configure`; `{{DIALOGUE_WORDS}}` in prompts);
  - dialogue on a `pivot` panel;
  - a spoken `dialogue_seed` sentence dropped, made voiceover, or moved further than the next panel (`kept_issues`): it outweighs every other Pass 3 issue and is retried twice (`lost_line`, `speech_weight`). A seeded thought, or a line with no speaker named, may be condensed and voiced either way, but not dropped. A speaker out of frame is no issue: an off-screen voice (`prompts.OFF_SCREEN_VOICE`);
  - dialogue and voiceover over `prompts.VOICE_CHARS_PER_SEC` (15) characters a second of the clip (`prompts.VOICE_BUDGET`, `{{VOICE_BUDGET}}`): the retry is told which sentences no `dialogue_seed` holds; past `_SEVERELY_OVER` (1.5×) it is severe, after a lost line;
  - a line the plan gives another scene of the episode (`foreign_line_issues`; `generate_scene_4pass(other_scenes=)`).
- **Duration** (`duration_issues`): under `prompts.CLIP_MIN_SECONDS` (2 s), over the hook cap (`HOOK_MAX_SECONDS`) or the video model's clip cap (`prompts.video_max_seconds`, 15 s at most for quality). A panel runs as long as its beats take; no default length (Veo rounds up to its 4, 6 or 8 s).
- **Parallel action**: a `parallel_action` that moves the entity, or an actor's that is still or only looks (`state_issues`). A held posture is not a move.
- **Car seating**: a twisted seated body in a car (`twist_issues`).

**Logged, never retried** (`panel_lint.motion_notes`): millimetres in a `motion_prompt`; with `WARN_SPEECH=1`, a dialogue line under 75% of whose word stems are in the narratives (a translation, in another script, is not compared: `invented_lines`).

### Voices (`pipeline.steady_voices`)

A character's ref voice (gender, age) wins; without one, their first voiceover gender and age stay. Dialogue gender tags shrink to one letter.
