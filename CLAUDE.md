# CLAUDE.md

Guidance for Claude Code in this repository. This file is a map. The detailed rules live in `docs/` and in module docstrings; read the relevant one before changing a stage.

| Topic | Doc |
|-------|-----|
| Environment variables, A/B switches | [docs/environment.md](docs/environment.md) |
| Views, rooftops, landmarks, sun, terrain, raised stations, anchors, truth chain, room QA bands, 3D sketch shapes, complexes, one level one room | [docs/places.md](docs/places.md) |
| Blocking: placement, facing, panel camera, view turns, who is drawn, cars | [docs/blocking.md](docs/blocking.md) |
| Book prep, story bible, casting, `detail-rooms`, `room-plan`, `room-views`, `refs` | [docs/bible-and-refs.md](docs/bible-and-refs.md) |
| Screenplay passes, scenes and environments, REFS, continuity retries | [docs/screenplay.md](docs/screenplay.md) |
| Panel render and QA loop, video prompt, post-production | [docs/images-video.md](docs/images-video.md) |

## Overview

The project turns a Russian novel (episode files `s01e01.txt`, …) into cinematic keyframe images and video clips.

```
book ─split-book─► episodes ─logic─► fixed prose ─bible─► story bible
     ─casting─► reference cards (characters, rooms, vehicles, places) ─refs / room-views─► reference PNGs
     ─screenplay─► scenes + panels (animation_metadata.json) ─storyboard / panel-by-panel-with-qa─► panel PNGs
     ─animation─► clips ─autocut / tts / dub / subtitles─► finished video
```

| Job | Backend | Selected by |
|-----|---------|-------------|
| Text | OpenRouter (default), Gemini, `debug` (logs prompts), `manual` (you type the reply), or local `opencode` / `openai-compat` | `--llm`; `AI_TEXT_LLM` overrides text calls |
| Images | OpenRouter or Gemini | `--llm` |
| Video | Veo, Grok (xAI SDK), Grok via OpenRouter | `animation <provider>` |

## Everyday commands

```bash
make help                                    # every target with a one-line description
make production NOVEL=s01e01.txt             # recommended end-to-end chain
make symlink-lib DIR=../my-series            # link cli.py, lib, web, Makefile.base into a series dir
python cli.py --llm gemini --style vertical_9_16_long_arc <command> ...   # --llm and --style go BEFORE the command
make test                                    # full suite (~1580 tests, ~4 min)
make test-fast                               # skip slow Blender render tests (~15 s)
make lint                                    # ruff check
```

- **Makefile defaults**: `LLM=openrouter`, `STYLE=action_movie_16_9_wide/`, `PROVIDER=grok-openrouter`, `NOVEL=s01e001.txt`, `TARGET_LANGUAGE=English`, `SCENE=all`, `PANEL=all`, DeepSeek text and QA models (`AI_*_MODEL`), `AI_RENDER3D=pyvista`. The CLI's own `--style` default is `vertical_9_16_microdrama`.
- **Variables to flags**: make variables become CLI flags (`FORCE=1` → `--force`, `ROOMS=a,b` → `--rooms a,b`, `DRY_RUN=1` → `--dry-run`); the target in `Makefile` has the exact mapping. `AI_*` variables are exported as environment variables.
- **API keys**: `OPENROUTER_API_KEY`, `IMG_AI_API_KEY` (Gemini, Veo, TTS), `XAI_API_KEY`, `ELEVEN_API_KEY`. Everything else is in [docs/environment.md](docs/environment.md).

**Docker**: the image holds the code at `/app`; a series dir is mounted at `/project`. It has no Blender: `AI_RENDER3D=auto` renders sketches with pyvista (headless EGL).

```bash
docker build -t ai-microdrama-factory:latest .
docker compose run --rm factory <command> [args]
docker compose up webserver                  # viewer: http://localhost:5005/web/index.html
```

## Key concepts

- **Ref**: `ref_thriller/<name>.json` plus `<name>.png`, one per character, room view, vehicle, outdoor view and recurring object. Panels name the refs they show.
- **Variation**: a separate ref `<Name>-<Variant-Label>` (a costume, an injury, a later look), linked by `character_ref`; the base lists them in `variations`. A panel actor picks one through `visual_ref`.
- **Views**: one ref per camera, rendered empty.
  - A room has 10 views; VFE (`View-From-Entrance`) is truth.
  - An outdoor place has 6 views: Primary, Opposite, the two Ortho views and their wide three-quarter views (`view_catalog.WIDE_VIEWS`); `View-Primary` is truth. A rooftop has 9.
  - A vehicle has `Exterior` plus two interior views.
- **Anchors**: `anchor_points` on the truth view's JSON, with ids from `room_vocabulary`. They are the place's geometry; sketches, positions and cameras are computed from them. **The screenplay is placed on anchor ids: never regenerate anchors of a place that has a screenplay.**
- **Coordinates**: x runs image-left → image-right from the entrance; y runs entrance → far wall.
- **Truth chain**: truth view → derived views, each QA'd. A view is truth only after it passes.
- **`needs_regenerate`**: a stale-PNG flag. `refs` and `room-views` re-render flagged refs.
- **3D sketch**: a flat-colour render of the anchors from a camera. It fixes geometry; materials come from the truth images.
- **Story bible**: `story_bible/story_bible.json`, every entity with facts and looks per story period. Refs cast from it carry `bible_hash`.
- **Complex**: a building or vessel grouping several places, with one shared `design` and a style anchor.
- **Panel**: one shot. Panels per scene come from the style's `panel_count_range` (any count, panel-by-panel styles) or `panel_count_options` (grid layouts).
- **Blocking**: who stands where and the camera, computed in code. The screenplay never writes coordinates, lens or view.
- **Ledger** (`ledger.py`): tracks each character's place, seat and wardrobe across panels and flags unexplained changes.
- **Lost and found** (`lost_found.py`): a prop with a ref left lying at an anchor, or a body, stays at its place in later panels until picked up; `positions` writes `ref_thriller/.lost_and_found/<Place>.json`, renders inject it.

## Shared prompt rules

A rule that the render, critique and QA prompts must all agree on is one constant used everywhere. **Change the constant, not one prompt.**

| Constant | Rule |
|----------|------|
| `room_geometry.BEHIND_CAMERA` | what each view cannot see |
| `room_geometry.LEVEL_OPENING` | one walkable level is one room; stairs up end at an opening, the floor beyond is not drawn (`view_rule`) |
| `room_geometry.LANDMARKS` | an outdoor place has a distinct landmark every 15 m of each side; zones lie by one (`landmark_issues`) |
| `room_geometry.STREET_FRONTAGE` | a built side is one facade per building, near end to far, frontages covering its length (`detail-rooms` street vocabulary; `frontage_issues`) |
| `prompts.DOOR_HANDEDNESS` | door mechanism, hinge side and state; a wrong-handed door is high severity |
| `prompts.NO_LABEL_TEXT` | anchor ids never appear as lettering |
| `room_geometry.FUNCTIONAL_LAYOUT` | nothing hides what is watched or bars what is opened; seats face what they are used with (vocabulary, its critique, `PLAN_RULES`; `room_plan._front_issues`) |
| `room_geometry.SERVICE_COUNTER` | a counter served across stands out from the wall, a staff aisle and zone behind it (vocabulary, its critique, `PLAN_RULES`; `room_plan._service_issues`) |
| `room_geometry.DRESSED_SET` | a room is furnished as a real one of its kind and era: about a piece per 4 m², a table with its seats; a wall is bare only of invented openings (vocabulary, its critique; `room_geometry.dressing_issues`) |
| `room_geometry.CABIN` | a booth, cubicle or lift car is one `custom_shape` object, its zone inside and its door on its face (vocabulary, its critique, `PLAN_RULES`; `room_plan._cabin_issues`) |
| `prompts.AGENTS` | whatever acts on its own (a person, an animal, a robot) is a Character and an actor; a thing handled or used is an Object and a prop; what is worn is the wearer's look (its states are looks), a place's furniture is the place's (`archivist.part_of_another`) |
| `prompts.MANNEQUIN_LEGEND` | the mannequin's face and hair cap mark direction only; its pose is neutral, and actions come from the text |
| `prompts.POSTURE_CLASSES` | a posture is a base class (a runner is standing) |
| `prompts.JUST_BEFORE` / `JUST_BEFORE_QA` | `visual_start` is the moment before the motion (the fist raised, not the punch landed), never its end state (`panel_lint.done_issues`); Pass 3 performs it; QA accepts the anticipation pose |
| `prompts.DIALOGUE_ADAPTATION` | drop a minor beat whole, keep each kept line whole, never a fragment; a speech over the word cap splits at sentence ends over panels, only a single over-cap sentence is condensed; a question keeps its answer; a reveal's line is never minor; speech the source reports may be staged as the line it reports (`plan_lint.reported`) |
| `prompts.NARRATIVE_KEPT` | the condensed narrative is the passage tightened, never a summary; a thought that drives the story, quoted or in plain narration, is a beat, kept and voiced by a 4–5 word VO; too few panels is never less text, up to the style's `keep_beats` share (`plan_lint.beat_issues`) |
| `prompts.SCENE_GROWS` | a scene is one place in one continuous time: more beats raise its panel_count; a new scene only at a cut of place or time (`episodes.fit_scenes`) |
| `prompts.PANEL_IS_SHOT` | a panel is a shot, not a line: a quick exchange shares one panel's seed, `Name: “…” / Name: “…”`; a reaction gets a panel only when stated or after a reveal (plan schema `panel_count`, episode prompts; `plan_lint.speaker_issues`) |
| `prompts.VOICE_BUDGET` | dialogue and voiceover fit the clip at `VOICE_CHARS_PER_SEC` (15) characters, about `WORDS_PER_SEC` (2.5) words, a second; over it, lengthen or move a line, never speed the speech (screenplay prompts, Pass 3; `panel_lint.motion_issues`, `plan_lint.crowded_issues`) |
| `prompts.FULL_TEXT` | said after the chapter text: the plan covers it to its last line, which it quotes; a plan that stops short is asked for the rest (`plan_lint.uncovered`) |
| `prompts.IMPLIED_PEOPLE` | an act done with an unnamed someone (buying, being served) shows them as a role-word extra; a public place in use has its staff |
| `prompts.EVERYDAY_CARRY` | what a person surely carries for their era, sex, job and occasion is a bible feature, `source: inferred`; casting may draw its visible carrier (bible enrichment; `archivist.carry_gaps` logs a person with none) |
| `prompts.OPEN_FRONT` | a business open onto a street is part of that Outdoor place; its indoor hall is a Room (names merge, casting) |
| `prompts.SCALE_RHYTHM` | at most 3 panels in a row at one scale, 3 scales in a long scene, a scene cuts to another scale than the last one ended on (Pass 1, critic; `panel_lint.scale_issues`) |
| `prompts.INTENSITY_FIRST` | panels go to the most intense moments; a spectacle is shown, its performers actors, its watchers extras; each physical beat of a climax is a panel, a full scene condenses its talk instead; a show's acts one at a time, two fighters at most on the floor, a cut to a later act sets `state.time_cut` (episode plan, Pass 1, Pass 1A; `ledger.panel_issues`) |
| `prompts.VENUE_STAGING` / `STREET_STAGING` | camera grammar of a venue with rows of watchers (show and watchers cut apart, one eyeline) and of a ground street (along its depth, screen direction kept, passers-by clear the frame) (Pass 1, Pass 1B; `passes.staging_block`) |
| `prompts.REMOTE_PARTY` | the far end of a call is in another place: shown only in a crosscut of both places, else heard only, as voiceover (episode plan, Pass 1A; `panel_lint.call_issues`) |
| `prompts.SECRET_KEPT` | what a reveal shows on a body stays hidden in every earlier panel of its bearer, across episodes |
| `prompts.CAR_SEATED` | car seat posture: belted front seats (`BELTED_SEATS`) keep the body square, only the head turns; a rear passenger may turn and lean |
| `prompts.RAKED_SEATING` | rows rise ~0.5 m in a lecture theatre, entrance at the top, ceiling ~3 m over the top row; stands round an arena are one ring block (facing −1, `inner_x`/`inner_y`); nothing stands in the rows; a show floor has performers' marks as zones (casting, vocabulary, `PLAN_RULES`; `room_geometry.resolve_room_height_m`) |
| `prompts.HALL_SCALE` | a hall is as high and big as a real one of its kind (`HALL_SCALES`: a cinema 5 m over 150 m², an arena 12 m over 1500 m²); a gallery seen from its floor is wall (casting, vocabulary, its critique, `PLAN_RULES`; `room_geometry.scale_issues`) |
| `prompts.STOREYS` | a stairwell is one storey drawn once; a panel there names its `state.storey`, a change of storey is a walk down the flights (Pass 1A; `room_blocking.storey_line`, `ledger.panel_issues`) |
| `prompts.NEAR_SIDE` | beside someone states whose left or right; the near arm goes around the other's back (Pass 1A, `room_blocking.side_line`, `seating.hand_issues`) |
| `prompts.REVEAL_REACTION` | a revelation is followed by the face that recognises it |
| `prompts.MINOR_VIOLENCE` | a child struck is staged around the blow (threat, reaction, aftermath), never the blow landing nor a held wide shot |
| `blocking.BLOCKING_OVERRIDES` | the blocking block wins over any lens, shot-size or side wording |
| `blocking.SHOT_SIZES` | the panel scale in words, in every blocking block |
| `qa_gate.CRITICAL_TAGGING` | which panel defects are `[CRITICAL]`: scale, presence, props, frame inventory (`EXTRAS`), anatomy and pose; a close shot one step loose is minor (`NEAR_SCALE`) |
| `qa_gate.SCORE_SCALE` | scores as counts of defects by severity; the dramatic intensity formula |
| `qa_gate.QA_FIX_RULE` | the judge reports, then writes the fix: an `edit` (`schemas.EDIT_OPS` strokes), a `regen` (`must` end states, `not_in_frame`) or `none` |
| style `qa_frame_scale.md` (fallback `qa_gate.FRAME_SCALE_RULE`) | scale is measured against the block's Shot size and Bottom edge for the frame's aspect, never tighter |

Prompt files use them through `{{PLACEHOLDER}}`s substituted in `prompts._substitute`.

## Pipeline stages

Most stages are a `cli.py` subcommand and a `make` target of the same name. The exceptions:

- `quick-play` is `make quick-and-dirty-play`.
- Book-mode `logic` is `make logic-book`.
- `master-shot` and `stress-refs` have no make target.

| Stage | Module | Purpose |
|-------|--------|---------|
| `spirit` | `spirit` | whole-novel guides for the screenwriter and the archivist (`custom_prompts/*_guide.md`) |
| `split-book` | `bookbinder` | novel → episodes of ~6000 words |
| `logic` | `fixer` | makes prose filmable; writes setup appendices |
| `bible` | `archivist` | story bible: entities, looks per period, complexes |
| `styles` | `stylist` | writes the style's `custom_prompts/` overrides |
| `casting` | `bible_casting` | which refs exist, and their JSON |
| `detail-rooms` | `artist.room_detail` | room vocabulary and view descriptions; a street's facades |
| `room-plan` | `room_plan` | VFE anchors from a floor plan, checked in code |
| `room-views` | `room_qa` | truth chain renders with QA |
| `refs` | `artist.ref_render` | renders missing or stale ref PNGs |
| `screenplay` / `scenes` | `screenwriter` | episodes → scenes → panels |
| `positions` | `positions`, `room_blocking` | resolves positions and cameras; `--write` saves them |
| `blocking-sketches` | `blocking_sketch` | blocking text plus mannequin sketch per panel |
| `panel-by-panel-with-qa` | `artist.panels`, `critic`, `qa_gate`, `editor` | render, judge, refine |
| `animation` | `lib/animation` | image-to-video per panel |

Commands that fail on a truth view, a lost scene or a failed panel exit 2 (non-zero for panels), which stops make chains. `screenplay` exits 3 when its plan needs refs cast first (`ref_thriller/.requested/`).

## Make chains

| Target | Steps |
|--------|-------|
| `production` | `init` → `styles`¹ → `spirit`¹ → `bible`² → `casting` → `detail-rooms VIEWS=truth` → `room-plan` → `room-views VIEWS=truth` → `screenplay RESUME=1` (on a casting stop: `cast-requested` → `screenplay RESUME=1`) → `positions` → `detail-rooms VIEWS=used` → `room-views VIEWS=used` → `refs NO_ROOMS=1` → `panel-by-panel-with-qa SKIP_EXISTING=1` |
| `draft-with-sketches` | `bible` → `casting` → `detail-rooms VIEWS=truth` → `room-plan` → `room-views VIEWS=truth` → `refs NO_ROOMS=1` → `screenplay` → `detail-rooms VIEWS=used` → `room-views VIEWS=used` → `storyboard` |
| `book` | `spirit`¹ → `split-book` → `logic-book` → `bible` → `logic-book LOGIC_BIBLE=1` → `bible` |

¹ Only when its output is missing. ² Only when `book-split/*.txt` exist.

Rooms run before `screenplay` because the screenplay reads their anchors. Derived views are rendered after it, and only the ones panels use.

`pipeline_state.json` stores the novel's `source_sha256`; running `screenplay` on another novel drops resume progress.

## Code layout

```
cli.py           # entry point; commands registered from lib/commands/
lib/core/        # project.py (config, models), prompts.py (style loader, shared rules), schemas.py, state.py, utils.py
lib/llm/         # backends (OpenRouter, Gemini, debug, manual, text_only), routing, seeds
lib/prompting/   # style presets
lib/studio/      # pipeline stages, one module per stage, plus:
  artist/        #   ref and panel rendering (catalog, ref_render, room_views, room_detail, panels, grids, …)
  screenwriter/  #   episodes, passes, enforce, scenes, pipeline, cast, renumber
  critic.py, qa_gate.py, promotion.py, editor.py
  render3d/      #   sketch scenes, meshes, Blender and pyvista engines
  room_geometry.py, room_models.py, room_blocking.py, blocking.py, positions.py, vehicle_geometry.py
  vehicle_templates/  # walk-in vehicle floor plans, and one storey of a stairwell
lib/animation/   # video providers, prompt builder, ref selection
lib/audio/       # TTS, SFX, dubbing, ducking, subtitles
tests/           # unittest suite
docs/            # detailed rules (see top)
```

## Prompt system

- **Locations**: `lib/prompting/<style>/` holds the style's `*.md` prompts and `config.json`. `custom_prompts/` holds per-project overrides, applied last: a `*.md` replaces the file, `config.json` deep-merges.
- **Styles**: `vertical_9_16_microdrama`, `vertical_9_16_long_arc`, `vertical_9_16_generic`, `action_movie_9_16`, `action_movie_16_9_wide`.
- **`config.json`** sets:
  - format, panel counts, aspect, resolution, captions, transitions and `episodes_count`;
  - `dialogue.max_words_per_line` (default 8);
  - `qa.drama_floor` (default 5);
  - `screenplay.keep_beats` (default 0.7): the share of the source's lines and thoughts the plan's panels must voice (`plan_lint.beat_issues`, `prompts.NARRATIVE_KEPT`);
  - `blocking.scale_frame_m.{portrait,landscape}` (`load_project` → `blocking.configure`);
  - `film.mode` (`single` | `multi-episode`) and `film.prev_summary_doc`: one film, or one chapter of a longer one ([docs/screenplay.md](docs/screenplay.md)).
- **Inheritance**: `"extends": "<parent>"`; prompts resolve from the root ancestor down (`prompts.resolve_style_file`). A child's `name.md` replaces the parent's file. A `name.patch.md` edits it: `<!-- replace: ## Exact Heading -->` replaces that section (an empty body deletes it), `<!-- append -->` appends. Bad patches raise at load. An `episode_type_<type>.md` is the type block of episodes of that type; action styles add `format.framing_note` and `animation_prohibitions.md`. **Renaming a heading in a parent breaks its children's patches**; run `tests/test_style_extends.py`.

## Outputs

```
book-split/          episodes, raw/, appendix/, .logic/
story_bible/         story_bible.{json,md}, .cache/
ref_thriller/        <name>.{json,png}; .room_qa/, .blocking_sketches/, .requested/, .lost_and_found/, *.plan.png, *.sketch.png
cinematic_render/    animation_metadata.json (source of truth), animation_episodes{,.draft,.critique}.json, blocking_sketches.json,
                     panels/NNN_PP_{static,start,end}.png + .qa.json, clips/, cut/, refined/, voiceover/
```

**Schemas** (`lib/core/schemas.py`): `SCREENPLAY_SCHEMA`, `SCENE_SCHEMA`, `PANEL_STATE_SCHEMA`, `DRAMA_REQUIREMENTS_SCHEMA`, `CHARACTER_SCHEMA`, `ROOM_VOCABULARY_SCHEMA`, `ROOM_DETAIL_SCHEMA`, `PANEL_QA_SCHEMA`, `SCRIPT_CRITIQUE_SCHEMA`, `EDIT_OPS`.

**API errors**:
- Rate limits: OpenRouter 20 RPM text, 10 images, 5 video; Gemini 30 RPM.
- Retried with backoff (3 attempts): 429, 500, 502, 503 and timeouts.
- OpenRouter 402 `in_flight_budget_exhausted` waits 30–60 s, up to 10 times.
- Other 401s and 402s and spend-limit 403s stop the command; other 403s fail only that call.

## Keeping this file usable

- A fix goes into the docs only when it changes a contract other code or prompts rely on: a shared constant, a field, a CLI flag, a file layout, a stage's order.
- Write the rule, not the incident. "Sniper S2P1 drew a giant" belongs in the commit message and the test name.
- New rules go into the matching `docs/*.md`, as a short bullet naming the symbol. Only a new concept, command or shared constant goes here.
- Delete a rule when the code that enforced it is gone.

## Code style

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
