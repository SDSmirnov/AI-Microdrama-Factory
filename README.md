# AI-Story-to-Movie Factory

**AI-Story-To-Movie** is a Python pipeline that turns a text story (a book, a script) into a cinematic video.

A text model writes the screenplay and designs characters and places, an image model renders the frames, and a video model animates them.

Text, image and video models run through the OpenRouter API by default; Gemini, Veo and Grok can also be called directly.

```
TARGET: INPUT(Story.TXT) | OUTPUT(Movie.MP4)
```

## Why anti-agentic?

The project has no SKILL.md and no MCP: just a plain CLI and a good old Makefile pretending to be a DSL.

Frontier agents (Astra, Fable, Opus) take your goal, match it to patterns they know, then test, watch and fix the output until they are fully satisfied with themselves. They can build and animate a city in Blender: pixel-perfect, with physics, lighting, the whole nine yards.

Ask them for a 20-episode series, though, and they will invent their own framework for prop ledgers and reference variants. Next time, they will rewrite it from scratch, and it will be different again.

Here, deterministic code is the director. Spatial blocking, continuity ledgers and QA gates live in versioned Python; LLMs are just replaceable tools called behind strict schemas.

## Limitations

- This is an experimental pipeline, not a magic "Make me an Oscar-winning movie while I drink my coffee" red button. Be prepared for manual edits, re-generations, and unexpected API costs.

- The project works, but it requires time, patience, and money for API calls. If you want a movie "at the snap of a finger" — this isn't for you, go to Netflix, or Higgsfield.

- If the project doesn't work for you, then "Keep sawing, Shura, keep sawing" (Russian idiom meaning: keep grinding/debugging until it works).

- Project Status: Experimental, solo development.

---

## Key Features

* **Book preparation:** splits a full novel into filmable episodes, fixes physical and logical errors in the prose, and builds a story bible of every character, place and object with how each one looks at each point of the story.
* **Style Master:** picks the genre, atmosphere and visual style from the text.
* **Auto-Casting:** creates reference cards and images for characters, rooms, vehicles and outdoor places, so faces and sets stay the same from shot to shot.
* **Consistent sets:** rooms get a floor plan first, then views from several camera positions, each checked by an AI judge against the views before it.
* **Season, weather and time of day:** a place is rendered once and edited into the states the story needs (snow, a crowd, ruins); an outdoor place whose image shows daylight gets a night version for night scenes.
* **Cinematic Storyboarding:** breaks the text into scenes and panels, with start and end frames for animation.
* **Spatial Blocking:** who sits or stands where is tracked as data, not prose. Code places each person in the room, picks the camera and room view that shows the shot (faces, not backs; nobody hidden behind someone else), and draws a 3D mannequin sketch of it; a continuity ledger flags unexplained moves, seat swaps and wardrobe changes.
* **Video Generation:** animates frames with Google Veo, Grok (xAI SDK) or Grok via OpenRouter.
* **Speech in clips:** dialogue, inner voiceover, and off-screen voices the people in the scene hear and answer (a shout from a roof, the other end of a phone call).
* **Sound:** voiceover and dubbing with distinct voices, ElevenLabs sound effects, karaoke subtitles, Suno music prompts.
* **Flexible Styling:** five built-in style presets; a style can extend another, and a project can override any prompt in `custom_prompts/`.

## How it works

```mermaid
flowchart LR
    book[Full book] --> episodes[Episodes] --> prose[Fixed prose] --> bible[Story bible]
    bible --> cards[Reference cards and images]
    prose --> screenplay
    cards --> screenplay[Screenplay: scenes and panels]
    screenplay --> panels[Panel images, checked by AI QA]
    cards --> panels
    panels --> clips[Video clips] --> film[Cut, voice, subtitles]
```

The book steps are optional: a single text file can go straight to casting and the screenplay.

Every step is a command of `cli.py`, and most have a `make` target. The book steps cache their LLM calls, and finished refs, room views and panels are skipped on re-runs. See [Documentation](#documentation) for the internals.

## Install

```bash
pip install -r requirements.txt
```

This includes the audio libraries and PyVista, which draws the 3D sketches (`room-views`, `blocking-sketches`) and runs headless; skip room sketches with `NO_SKETCHES=1`. System tools, needed only by some commands:

| Tool | Used by |
|------|---------|
| `ffmpeg` | `autocut`, audio/video work |
| `pdftotext` (poppler-utils) | a screenplay given as `.pdf` |

## API keys

| Variable | Needed for |
|----------|-----------|
| `OPENROUTER_API_KEY` | `--llm openrouter` |
| `IMG_AI_API_KEY` (or `GOOGLE_API_KEY`) | `--llm gemini`, Veo animation |
| `XAI_API_KEY` | `animation grok` |
| `ELEVEN_API_KEY` | `tts sfx` |

`make init` checks the key for the selected `LLM` (Makefile default `openrouter`; use `make init LLM=gemini` for Gemini).

Set `TARGET_LANGUAGE` (default `English` through `make`, `Russian` for a bare `cli.py`) before generating: it is the language of dialogue, voiceover and captions. Model names, concurrency, image size, seeds, OpenRouter routing and video settings can be overridden with `AI_*` variables; the full list is in [docs/environment.md](docs/environment.md).

## Quick Start

The `Makefile` defaults are `LLM=openrouter`, `STYLE=action_movie_16_9_wide`, `PROVIDER=grok-openrouter`, `NOVEL=s01e001.txt`, `TARGET_LANGUAGE=English`, with DeepSeek text and QA models (`AI_*_MODEL`). Override them on the command line (or in a project Makefile).

**One command:**

```bash
make production NOVEL=s01e01.txt
```

`production` resumes the screenplay from `cinematic_render/pipeline_state.json`. The state records the novel's hash (`source_sha256`), so running it with another novel starts that screenplay from scratch instead of resuming the old one.

**From a whole book:**

```bash
make book BOOK=fullbook.txt          # split → fix → story bible; episodes land in book-split/s01eNNN.txt
make production NOVEL=book-split/s01e001.txt
```

**A quick try** writes the screenplay in one pass, with no script critic, editor or corrective retries:

```bash
make screenplay NOVEL=s01e01.txt WRITE_FAST_PLAY_YOUNG=1
```

It is faster and cheaper, and gives decent results with a strong text model (`AI_TEXT_MODEL=… AI_TEXT_REASONING_EFFORT=high`). A weak one needs the full run. It works with `production` too; details in [docs/screenplay.md](docs/screenplay.md#fast-play).

**Step by step** (what `production` does, roughly):

```bash
make init                                    # check API key, create directories
make styles NOVEL=s01e01.txt                 # optional: project prompt overrides in custom_prompts/
make spirit BOOK=s01e01.txt                  # optional: screenwriter and archivist guides in custom_prompts/
make bible                                   # optional: story bible from book-split/*.txt
make casting NOVEL=s01e01.txt                # reference cards in ref_thriller/*.json
make detail-rooms NOVEL=s01e01.txt VIEWS=truth   # name furniture and positions in each room
make room-plan                               # floor plans (review ref_thriller/*.plan.png)
make room-views VIEWS=truth                  # the main image of each place, checked by QA
make screenplay NOVEL=s01e01.txt             # scenes and panels
make positions                               # who stands where; props left lying about
make detail-rooms NOVEL=s01e01.txt VIEWS=used    # the other views the panels use
make room-views VIEWS=used
make refs NO_ROOMS=1                         # character, vehicle and object images
make render-variations WRITE=1               # night, snow, crowd… versions of the places
make panel-by-panel-with-qa SCENE=all        # panel images with QA and refinement
make animation PROVIDER=veo                  # clips (veo | grok | grok-openrouter)
```

Do not skip `render-variations`: a panel whose place needs a version that is not rendered stops with an error naming the command. `screenplay` exits with code 3 when its plan needs references that are not cast yet: run `make cast-requested`, then `make screenplay RESUME=1` (`production` does this itself).

Open the results in the web viewer: `make webserver` → http://localhost:5005/web/index.html

**A series in its own directory** (without Docker): `make symlink-lib DIR=../my-series` links `cli.py`, `lib`, `web` and the repo `Makefile` (as `Makefile.base`) into it; its own `Makefile` starts with `include Makefile.base` and sets its defaults.

## Make chains

```mermaid
flowchart TD
    subgraph book [make book]
        direction LR
        b1[spirit, once] --> b2[split-book, once] --> b3[logic-book] --> b4[bible] --> b5[logic-book on bible conflicts] --> b6[bible]
    end
    subgraph production [make production]
        direction LR
        p1["init, styles*, spirit*, bible*"] --> p2[casting] --> p3["detail-rooms, room-plan, room-views (truth views)"] --> p4[screenplay] --> p5[positions] --> p6["detail-rooms, room-views (used views)"] --> p7[refs, render-variations] --> p8[panel-by-panel-with-qa]
        p4 -->|someone not cast| p9[cast-requested] --> p4
    end
    book -.-> production
```

\* `styles` and `spirit` run only when their output is missing, `bible` only when `book-split/*.txt` exist.

`make draft-with-sketches` is the cheaper variant: the same casting and truth views, then `refs`, `screenplay`, the used views, `render-variations` and a grid `storyboard` instead of panel QA. `production` stops at panel images; run `make animation` after reviewing them.

A chain stops at the first failing step: for example, a room whose truth view fails QA stops it before the screenplay uses that room. `casting` uses the bible only when the novel's file name matches a bible chapter (`book-split/s01e001.txt` → `s01e001`); otherwise it warns and casts from the text alone. `make help` lists every target.

## Docker

The image contains the code; each series lives in its own directory, mounted at runtime. One image, many series.

```bash
docker build -t ai-microdrama-factory:latest .     # once, from the repo root
```

```
my-series/
  docker-compose.yml   # copy from repo root
  .env                 # copy .env.example, fill in API keys
  custom_prompts/
  ref_thriller/
  cinematic_render/
  s01e01.txt
```

```bash
# --llm and --style go before the command
docker compose run --rm factory --llm gemini scenes 1
docker run --rm -v $(pwd):/project --env-file .env ai-microdrama-factory:latest --llm gemini scenes 1
docker compose up webserver                        # → http://localhost:5005/web/index.html
```

3D sketches render with PyVista, headless.

## Style presets

The screenplay picks each scene's panel count from the style's `panel_count_options` (4–12 panels) or, where the style sets it, `panel_count_range` (2–12 in `action_movie_16_9_wide`). Select a style with the global `--style` flag (CLI default `vertical_9_16_microdrama`; Makefile default `action_movie_16_9_wide`).

| Style | Format | Use |
|-------|--------|-----|
| `vertical_9_16_microdrama` | 9:16 | DramaBox/ReelShort-style serial drama: one POV, each episode a hook-to-cliffhanger unit, 3-episode series |
| `vertical_9_16_long_arc` | 9:16 | Arcs of 2–3 episodes (`episodes_count`) running open → mid → close as one hook-to-cliffhanger |
| `vertical_9_16_generic` | 9:16 | Neutral starting point; series of 1/2/3/5 episodes |
| `action_movie_9_16` | 9:16 | Action shorts: action, chase, dialogue, reveal episodes |
| `action_movie_16_9_wide` | 16:9 | Widescreen action short films |

Prompts live in `lib/prompting/<style>/`. A style can extend another (`"extends"` in `config.json`) and patch individual sections of its parent's prompts. A project's `custom_prompts/*.md` replace the style's files of the same name; `custom_prompts/config.json` is merged into the style config key by key.

## CLI reference

```bash
python cli.py --help
python cli.py --llm {openrouter|gemini|debug|manual} [--style <preset>] <command> ...
python cli.py <command> --help        # every flag of a command
```

`--llm debug` logs prompts to disk without calling any API; `--llm manual` prints each prompt and reads your reply, asking again (3 tries in all) when a JSON reply is broken or cut off.

`AI_TEXT_LLM=opencode` or `AI_TEXT_LLM=openai-compat` sends text calls to a local server while images and vision judges stay on `--llm`; that backend's key is checked only when an image is needed. Example with a free opencode model:

```bash
OPENCODE_SERVER_PASSWORD=secret opencode serve --port 4096 &
make bible AI_TEXT_LLM=opencode AI_TEXT_LLM_MODEL=opencode/seaglass-alpha-free OPENCODE_SERVER_PASSWORD=secret
make bible AI_TEXT_LLM=openai-compat AI_TEXT_BASE_URL=http://localhost:11434/v1 AI_TEXT_LLM_MODEL=qwen3:32b   # Ollama
```

`logic` and `bible` cache replies by prompt, not by model: add `BIBLE_FORCE=1` / `LOGIC_FORCE=1` (`make logic-book`) to redo cached calls with the new model.

**Book**
- `split-book <novel> [--output-dir book-split] [--season 1]`
- `logic <novel-or-dir> [--output path] [--bible] [--force] [--workers N]`
- `bible <chapter.txt ...> [--force] [--chunk-chars N] [--gleanings N]`

**References**
- `init`
- `spirit <text ...>` (whole novel → `custom_prompts/screenwriter_guide.md`, `archivist_guide.md`; overwrites them)
- `styles <novel> [--anchor-only]`
- `casting [<novel>] [--all] [--no-update]`
- `detail-rooms <novel> [--views all|truth|used] [--force]`
- `room-plan [--rooms a,b] [--no-outdoor] [--force]`
- `room-views [--rooms a,b] [--views all|truth|used] [--no-sketches] [--force] [--allow-unverified-vfe] [--allow-unverified-vte] [--strict-truth] [--pass-threshold N] [--max-attempts N] [--edit-attempts N]`
- `refs [--no-rooms] [--types Outdoor,Vehicle]`
- `render-variations [scene|all] [--views used|all|<ref,…>] [--write] [--force]` (without `--write` it only reports)
- `zoom-view <place> [--views …] [--crop-only] [--no-sketches] [--force]`
- `classify-shapes [--rooms a,b] [--sketches] [--force]`

**Screenplay**
- `screenplay <novel> [--episodes-only] [--resume] [--no-review] [--allow-missing-anchors] [--plan-missing-anchors]` (without the last two it stops before any call when a room has no anchors)
- `scenes [episode|all] [--resume] [--allow-missing-anchors] [--plan-missing-anchors]`
- `positions [scene|all] [--write]` (`--write` places scenes written with `--allow-missing-anchors` once their place has anchors)
- `blocking-sketches [scene|all] [--dry-run] [--force] [--export DIR]` (alias `car-sketches`)

**Images**
- `storyboard [scene|all] [panel|all]`, `rebuild-storyboard [scene|all]`
- `sheets-sketch-background-render [scene|all]` (per scene: blocking sketches, background views and rendered panels side by side)
- `panel-by-panel-with-qa <scene|all> [panel|all] [--threshold N] [--max-attempts N] [--skip-existing]`
- `full-frame --scene N --panel N [--aspect-ratio 16:9]`
- `extra-panel <narrative.txt> --scene N --index N_M`
- `imgedit <output> "<instruction>" <image> [ref_image ...] [--aspect-ratio 16:9] [--image-size 2K]`

**Video**
- `animation <veo|grok|grok-openrouter> [scene|all] [panel|all] [--force]` (`--force` also animates panels that failed QA)
- `quick-play [--json FILE] [--output FILE] [--workers N] [--target-seconds 6|8|10|15]`
- `master-shot <scene>` (experimental), `stress-refs <name> [--gens N] [--no-judge]`
- `autocut --json <metadata.json> --clips-dir <dir> --out-dir <dir> [--min-fidelity N] [--model NAME] [--edge-trim]`

**Audio and text**
- `voiceover [--out-dir <dir>] [--output <script.sh>]`
- `tts speech "<voice/tone text>" <output>`, `tts sfx "<prompt>" <duration> <output>`
- `dub <video.mp4> <output.mp3> [context.txt] [--plan-cache FILE] [--transcription-cache FILE]`
- `duck <video.mp4> <dubbed.mp3> <output.mp3> [--duck-db N] [--normalize] [--no-silence-windows]`
- `srt <video.mp4> <output.srt> [--language LANG] [--transcription-cache FILE]`
- `dynamic-subtitles <input> <output> --srt <file> [--no-whisper] [--language LANG] [--font-size N] [--margin-v N] [--word-srt-output FILE] [--ass-output FILE] [--overlay-only] [--overlay-fps N]`
- `suno-prompt`, `summary <novel> [--output chapter_summary.txt]`

## Outputs

| Path | Contents |
|------|----------|
| `book-split/` | episodes `s01eNNN.txt`; `raw/` split before fixing; `appendix/` setup notes and review of fixes |
| `story_bible/` | `story_bible.json` and a readable `story_bible.md` |
| `ref_thriller/` | reference cards `<name>.json` + `<name>.png`; places as one file pair per view (`<room>-View-From-Entrance`, `<car>-Exterior`, `<street>-View-Primary`, …); floor plans `*.plan.png`; cached sketches `.blocking_sketches/`; season, weather and night versions `.variations/` |
| `cinematic_render/animation_metadata.json` | the screenplay: all scenes and panels |
| `cinematic_render/panels/` | panel images `NNN_PP_{static,start,end}.png` and their QA results |
| `cinematic_render/scene_NNN_grid_combined.png` | storyboard grid per scene |
| `cinematic_render/scene_NNN_sketch_background_render.png` | sketch, background view and render of every panel, for review |
| `cinematic_render/clips/` | clips `clip_SS_PPP.mp4`, the exact prompt of each (`.prompt.txt`), and `takes.jsonl`: one line per paid attempt with model, cost estimate and status |
| `cinematic_render/cut/` | auto-trimmed clips |
| `cinematic_render/voiceover/`, `voiceover.sh` | voiceover audio and its script |
| `cinematic_render/extra_panels/`, `full_frames/` | extra shots, wide re-renders |
| `chapter_summary.txt`, `suno_prompt.txt` | context for the next chapter, music prompt |

## Documentation

| Doc | Read it for |
|-----|-------------|
| [CLAUDE.md](CLAUDE.md) | the map: terms, stages, modules, shared prompt rules |
| [docs/environment.md](docs/environment.md) | every environment variable |
| [docs/bible-and-refs.md](docs/bible-and-refs.md) | book preparation, story bible, casting, references |
| [docs/places.md](docs/places.md) | views, floor plans, 3D sketches, the truth chain |
| [docs/screenplay.md](docs/screenplay.md) | screenplay passes, fast play, continuity checks |
| [docs/blocking.md](docs/blocking.md) | who stands where, the panel camera, cars |
| [docs/images-video.md](docs/images-video.md) | panel QA, video prompts, post-production |

## Project layout

```text
cli.py, Makefile
lib/core/        # config, prompt loader, JSON schemas
lib/llm/         # OpenRouter, Gemini, debug, manual backends; text_only.py (opencode, OpenAI-compatible)
lib/prompting/   # style presets
lib/studio/      # pipeline stages
lib/commands/    # CLI command registration
lib/animation/   # Veo and Grok animators
lib/audio/       # TTS, dubbing, ducking, subtitles
tests/           # python -m pytest (make test-fast skips the slow 3D renders; make lint runs ruff)
web/             # static viewer (make webserver)
```

---

**License:** WTFPL
**(c) 2026, E.Z. AI-Story-to-Movie Project**
