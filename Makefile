# The repo's own directory, even when a series dir includes this file through its Makefile.base symlink.
CODE_DIR := $(patsubst %/,%,$(dir $(realpath $(lastword $(MAKEFILE_LIST)))))
LINKS    := cli.py lib web Makefile
NOVEL          ?= s01e001.txt
TARGET_LANGUAGE ?= English
BOOK           ?= $(NOVEL)
BOOK_OUT       ?= book-split
BOOK_RAW       ?= $(BOOK_OUT)/raw
SPLIT_OUT      ?= $(BOOK_OUT)
CHAPTERS       ?= $(sort $(wildcard $(BOOK_OUT)/*.txt))
SPIRIT_TEXT    ?= $(or $(sort $(wildcard $(BOOK_RAW)/*.txt)),$(BOOK))
SEASON         ?= 1
STYLE          ?= action_movie_16_9_wide/
SCENE     ?= all
PANEL     ?= all
PROVIDER  ?= grok-openrouter
LLM       ?= openrouter
AI_QA_MODEL    ?= deepseek/deepseek-v4.1-flash-1214
AI_TEXT_MODEL  ?= deepseek/deepseek-v4.1-flash-1214
AI_IMAGE_MODEL ?= meta/muse-image-2
AI_VIDEO_MODEL ?= alibaba/wan-3.0
AI_TTS_MODEL   ?= google/gemini-3.8-flash-tts
# Project Makefiles set AI_* overrides as make variables; the CLI reads them from the environment.
# OPENCODE_SERVER_PASSWORD: the opencode text backend (AI_TEXT_LLM=opencode) logs in with it.
# VIDEO_PROMPT_SIMPLE=1: grok-openrouter sends the old (pre-3cb39d1) x.ai prompt and the first frame only.
# WRITE_FAST_PLAY_YOUNG=1: screenplay and scenes in one pass, without the script critic, editor and corrective retries.
# NO_VOICEOVER=1: video prompts carry no off-screen voiceover (voice it separately with tts/dub); dialogue stays.
export TARGET_LANGUAGE OPENCODE_SERVER_PASSWORD VIDEO_PROMPT_SIMPLE NO_VOICEOVER WARN_SPEECH WRITE_FAST_PLAY_YOUNG $(filter AI_%,$(.VARIABLES))

# Post-production defaults
JSON        ?= cinematic_render/animation_metadata.json
# quick-play: source episodes JSON and output; empty = the CLI defaults
EPISODES    ?=
QUICKPLAY   ?=
CLIPS_DIR   ?= cinematic_render/clips
OUT_DIR     ?= cinematic_render/cut
VIDEO       ?=
DUBBED      ?=
OUTPUT      ?= output.mp3
IMG_OUTPUT  ?= output.png
CONTEXT     ?=
TYPE        ?= speech
TEXT        ?=
DURATION    ?= 3
IMAGE       ?=
EDIT        ?=
FRAME      ?= both
THRESHOLD  ?= 7
MAX_ATTEMPTS ?= 2
REFS           ?=
VOICEOVER_DIR  ?= cinematic_render/voiceover
VOICEOVER_SH   ?= voiceover.sh
NARRATIVE      ?=
INDEX          ?=
AR             ?= 16:9

.PHONY: help init workdirs styles spirit book logic-book bible casting cast-requested detail-rooms refs room-plan car-sketches blocking-sketches positions room-views zoom-view render-variations screenplay scenes storyboard rebuild-storyboard sheets-sketch-background-render animation \
        autocut imgedit tts voiceover dub duck summary split-book panel-by-panel-with-qa extra-panel suno-prompt llm-stats logic draft-with-sketches production full-frame quick-and-dirty-play symlink-lib \
        srt dynamic-subtitles dynamic-subtitles-overlay webserver lint test test-fast test-cov

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-16s %s\n", $$1, $$2}'

symlink-lib:  ## Link cli.py, lib, web and Makefile.base from the repo into DIR (default: current dir); real files there are left alone
	@dir=$(abspath $(or $(DIR),$(CURDIR))); \
	test "$$dir" != "$(CODE_DIR)" || { echo "symlink-lib: run with DIR=<series dir>, not the repo itself" >&2; exit 1; }; \
	mkdir -p "$$dir"; \
	for f in $(LINKS); do \
	  dst="$$dir/$$f"; [ $$f = Makefile ] && dst="$$dir/Makefile.base"; \
	  if [ -e "$$dst" ] && [ ! -L "$$dst" ]; then echo "skip $$dst: not a symlink" >&2; continue; fi; \
	  ln -sfn "$(CODE_DIR)/$$f" "$$dst" && echo "$$dst -> $(CODE_DIR)/$$f"; \
	done

init:  ## Validate env (for LLM) and create directories
	python cli.py --llm $(LLM) init

workdirs:  ## Create video working directories
	mkdir -p video/scenes video/music video/sound video/clips

styles:  ## Generate custom_prompts/ for STYLE preset (ANCHOR_ONLY=1: only setting.md's real-world anchor)
	python cli.py --llm $(LLM) --style $(STYLE) styles $(NOVEL) $(if $(ANCHOR_ONLY),--anchor-only,)

spirit:  ## Whole novel (SPIRIT_TEXT: BOOK_RAW/*.txt, else BOOK) → custom_prompts/{screenwriter,archivist}_guide.md (overwrites)
	python cli.py --llm $(LLM) --style $(STYLE) spirit $(SPIRIT_TEXT)

bible:  ## Whole-book story bible → story_bible/ (CHAPTERS="a.txt b.txt", default BOOK_OUT/*.txt; BIBLE_FORCE=1 ignores cache; BIBLE_CHUNK=20000 BIBLE_GLEANINGS=2)
	python cli.py --llm $(LLM) --style $(STYLE) bible $(CHAPTERS) $(if $(BIBLE_FORCE),--force,) $(if $(BIBLE_CHUNK),--chunk-chars $(BIBLE_CHUNK),) $(if $(BIBLE_GLEANINGS),--gleanings $(BIBLE_GLEANINGS),)

casting:  ## Reference JSONs: planned from the story bible when it has NOVEL's chapter, else from the text (CAST_ALL=1 CAST_NO_UPDATE=1)
	python cli.py --llm $(LLM) --style $(STYLE) casting $(if $(CAST_ALL),--all,$(NOVEL)) $(if $(CAST_NO_UPDATE),--no-update,)

# screenplay's blank cards; make reports its exit 3 as 2, so production reads the stop from them
REQUESTED = $(or $(AI_REF_DIR),ref_thriller)/.requested

cast-requested:  ## Cast what screenplay stopped for (exit 3, ref_thriller/.requested/): casting → detail-rooms → room-plan → room-views (truth)
	$(MAKE) casting
	$(MAKE) detail-rooms VIEWS=truth
	$(MAKE) room-plan
	$(MAKE) room-views VIEWS=truth

detail-rooms:  ## Enrich room ref descriptions with named furniture, equipment, per-character anchors; streets with their facades (VIEWS=all|truth|used)
	python cli.py --llm $(LLM) --style $(STYLE) detail-rooms $(NOVEL) $(if $(VIEWS),--views $(VIEWS),) $(if $(FORCE),--force,)

refs:  ## Render missing/stale reference PNGs (NO_ROOMS=1 skips Room views; TYPES=Outdoor,Vehicle filters)
	python cli.py --llm $(LLM) --style $(STYLE) refs $(if $(NO_ROOMS),--no-rooms,) $(if $(TYPES),--types $(TYPES),)

room-plan:  ## Floor plan first: checked VFE anchors from the description, *.plan.png to review (ROOMS=a,b FORCE=1)
	python cli.py --llm $(LLM) --style $(STYLE) room-plan $(if $(ROOMS),--rooms $(ROOMS),) $(if $(FORCE),--force,)

room-views:  ## Truth-aware room + outdoor chains: truth view QA → anchors/sketch → derived views + QA (VIEWS=all|truth|used)
	python cli.py --llm $(LLM) --style $(STYLE) room-views $(if $(ROOMS),--rooms $(ROOMS),) $(if $(VIEWS),--views $(VIEWS),) $(if $(NO_SKETCHES),--no-sketches,) $(if $(FORCE),--force,) $(if $(ALLOW_UNVERIFIED_VTE),--allow-unverified-vte,) $(if $(ALLOW_UNVERIFIED_VFE),--allow-unverified-vfe,) $(if $(STRICT_TRUTH),--strict-truth,)

render-variations:  ## Render location view variants (SCENE=N|all VIEWS=used|all|refs [WRITE=1] [FORCE=1])
	python cli.py --llm $(LLM) --style $(STYLE) render-variations $(SCENE) --views $(or $(VIEWS),used) $(if $(WRITE),--write,) $(if $(FORCE),--force,)

zoom-view:  ## Create optional on-demand 2x zoom outdoor view(s) (PLACE=name [VIEWS=View-Ortho-Primary|all] [CROP_ONLY=1] [NO_SKETCHES=1] [FORCE=1])
	@[ -n "$(PLACE)" ] || (echo "❌ PLACE must be set, e.g. make zoom-view PLACE=Gladiatorials-Arena VIEWS=View-Ortho-Primary"; exit 1)
	python cli.py --llm $(LLM) --style $(STYLE) zoom-view $(PLACE) $(if $(VIEWS),--views $(VIEWS),) $(if $(CROP_ONLY),--crop-only,) $(if $(NO_SKETCHES),--no-sketches,) $(if $(FORCE),--force,)

book:  ## Whole book: spirit (once) → split-book into BOOK_RAW (once) → logic → bible → logic on bible conflicts → bible
	@[ -f custom_prompts/archivist_guide.md ] || $(MAKE) spirit
	@ls $(BOOK_RAW)/*.txt >/dev/null 2>&1 || $(MAKE) split-book SPLIT_OUT=$(BOOK_RAW)
	$(MAKE) logic-book
	$(MAKE) bible
	$(MAKE) logic-book LOGIC_BIBLE=1
	$(MAKE) bible

logic-book:  ## Book mode: BOOK_RAW episodes → BOOK_OUT prose + BOOK_OUT/appendix setup (cached); LOGIC_BIBLE=1 fixes bible conflicts; LOGIC_FORCE=1 ignores cache
	python cli.py --llm $(LLM) --style $(STYLE) logic $(if $(LOGIC_BIBLE),$(BOOK_OUT) --bible,$(BOOK_RAW) --output $(BOOK_OUT)) $(if $(WORKERS),--workers $(WORKERS),) $(if $(LOGIC_FORCE),--force,)

logic:  ## Fix logic/physics/space bugs and generate scene prerequisites appendix (NOVEL=file.txt)
	python cli.py --llm $(LLM) logic $(NOVEL) $(if $(OUTPUT),--output $(OUTPUT),) $(if $(WORKERS),--workers $(WORKERS),)

screenplay:  ## Run full screenplay + scene keyframe pipeline (EPISODES_ONLY=true → stop after animation_episodes.json; RESUME=1 → skip finished phases; ALLOW_MISSING_ANCHORS=1 → do not exit 2 on places without anchors; NO_REVIEW=1 → skip the script critic and editor; WRITE_FAST_PLAY_YOUNG=1 → skip corrective retries too)
	python cli.py --llm $(LLM) --style $(STYLE) screenplay $(NOVEL) $(if $(filter true,$(EPISODES_ONLY)),--episodes-only,) $(if $(RESUME),--resume,) $(if $(ALLOW_MISSING_ANCHORS),--allow-missing-anchors,) $(if $(NO_REVIEW),--no-review,)

scenes:  ## Generate keyframes for episode SCENE (or all; WRITE_FAST_PLAY_YOUNG=1 → no corrective retries)
	python cli.py --llm $(LLM) --style $(STYLE) scenes $(SCENE) $(if $(ALLOW_MISSING_ANCHORS),--allow-missing-anchors,)

storyboard:  ## Render scene grid images or individual panels
	python cli.py --llm $(LLM) --style $(STYLE) storyboard $(SCENE) $(PANEL)

blocking-sketches:  ## Blocking per panel (car seats, room/outdoor positions) + 3D sketches (SCENE=N|all [DRY_RUN=1] [FORCE=1])
	python cli.py --llm $(LLM) --style $(STYLE) blocking-sketches $(SCENE) $(if $(DRY_RUN),--dry-run,) $(if $(FORCE),--force,)

car-sketches: blocking-sketches

positions:  ## Resolve actor positions + panel cameras from anchors; writes ref_thriller/.lost_and_found (SCENE=N|all [WRITE=1])
	python cli.py --llm $(LLM) --style $(STYLE) positions $(SCENE) $(if $(WRITE),--write,)

sheets-sketch-background-render:  ## Per scene: sketch | selected background | render grids, from panels/ (SCENE=N|all)
	python cli.py --llm $(LLM) --style $(STYLE) sheets-sketch-background-render $(SCENE)

rebuild-storyboard:  ## Rebuild scene grid images from current panels/ (backup originals)
	python cli.py rebuild-storyboard $(SCENE)

animation:  ## Generate video clips using PROVIDER (veo|grok|grok-openrouter; VIDEO_PROMPT_SIMPLE=1 → grok-openrouter uses the old simple x.ai prompt, first frame only; NO_VOICEOVER=1 → no off-screen voiceover in the clip; FORCE=1 → animate panels that failed QA too)
	python cli.py animation $(PROVIDER) $(SCENE) $(PANEL) $(if $(FORCE),--force,)

autocut:  ## AI-trim clips in CLIPS_DIR using JSON metadata → OUT_DIR
	python cli.py autocut --json $(JSON) --clips-dir $(CLIPS_DIR) --out-dir $(OUT_DIR)

imgedit:  ## Edit IMAGE with EDIT instruction (+ optional REFS); save to IMG_OUTPUT
	python cli.py --llm $(LLM) imgedit $(IMG_OUTPUT) "$(EDIT)" $(IMAGE) $(REFS)

tts:  ## Generate audio: TYPE=speech TEXT="..." OUTPUT=out.wav  or  TYPE=sfx TEXT="..." DURATION=3
	@if [ "$(TYPE)" = "sfx" ]; then \
	  python cli.py tts sfx "$(TEXT)" $(DURATION) $(OUTPUT); \
	else \
	  python cli.py --llm $(LLM) tts speech "$(TEXT)" $(OUTPUT); \
	fi

voiceover:  ## Generate VOICEOVER_SH script with tts calls for all panel voiceovers
	python cli.py voiceover --out-dir $(VOICEOVER_DIR) --output $(VOICEOVER_SH)

srt:  ## Transcribe VIDEO with Whisper → OUTPUT SRT for manual editing
	python cli.py srt $(VIDEO) $(OUTPUT)

dub:  ## Smart-dub VIDEO → OUTPUT mp3 (optionally guided by CONTEXT file)
	python cli.py --llm $(LLM) dub $(VIDEO) $(OUTPUT) $(CONTEXT)

duck:  ## Duck original audio in VIDEO wherever DUBBED track speaks → OUTPUT mp3
	python cli.py duck $(VIDEO) $(DUBBED) $(OUTPUT) $(if $(NO_SILENCE_WINDOWS),--no-silence-windows,)

dynamic-subtitles:  ## Burn karaoke subtitles: INPUT=x.mp4 OUTPUT=x.sub.mp4 SRT=x.srt
	python cli.py dynamic-subtitles $(INPUT) $(OUTPUT) --srt $(SRT)

dynamic-subtitles-overlay:  ## Transparent subtitle overlay: INPUT=x.mp4 OUTPUT=x.overlay.mov SRT=x.srt
	python cli.py dynamic-subtitles $(INPUT) $(OUTPUT) --srt $(SRT) --overlay-only

summary:  ## Generate chapter_summary.txt context for the next chapter
	python cli.py --llm $(LLM) --style $(STYLE) summary $(NOVEL) --output chapter_summary.txt

suno-prompt:  ## Generate Suno instrumental prompt from animation_episodes.json → suno_prompt.txt
	python cli.py --llm $(LLM) suno-prompt

llm-stats:  ## Totals per model from the LLM trace: calls, errors, seconds, tokens, cost (TRACE=path, default AI_LLM_TRACE)
	python -m lib.llm.trace $(TRACE)

split-book:  ## Split BOOK into filmable 3-POV episode chunks → BOOK_OUT/s0SeNNN.txt (BOOK=file STYLE=... SEASON=N)
	python cli.py --llm $(LLM) --style $(STYLE) split-book $(BOOK) --output-dir $(SPLIT_OUT) --season $(SEASON)

full-frame:  ## Re-render panel at wider AR using source PNG as reference (SCENE=N PANEL=N [AR=16:9])
	@[ "$(SCENE)" != "all" ] || (echo "❌ SCENE must be set to an integer, e.g. make full-frame SCENE=1 PANEL=4"; exit 1)
	@[ "$(PANEL)" != "all" ] || (echo "❌ PANEL must be set to an integer, e.g. make full-frame SCENE=1 PANEL=4"; exit 1)
	python cli.py --llm $(LLM) --style $(STYLE) full-frame --scene $(SCENE) --panel $(PANEL) --aspect-ratio $(AR)

extra-panel:  ## Generate extra micro-panel not in screenplay (SCENE=N INDEX=4_5 NARRATIVE=file.txt)
	@[ -n "$(NARRATIVE)" ] || (echo "❌ NARRATIVE must be set, e.g. make extra-panel NARRATIVE=extra.txt SCENE=1 INDEX=4_5"; exit 1)
	@[ "$(SCENE)" != "all" ] || (echo "❌ SCENE must be set to an integer, e.g. make extra-panel SCENE=1"; exit 1)
	@[ -n "$(INDEX)" ] || (echo "❌ INDEX must be set in N_M format, e.g. make extra-panel INDEX=4_5"; exit 1)
	python cli.py --llm $(LLM) --style $(STYLE) extra-panel $(NARRATIVE) --scene $(SCENE) --index $(INDEX)

TARGET_SECONDS ?= 10

quick-and-dirty-play:  ## Synthesize quickplay.json for multi-ref clips (Seedance/Kling/Grok); TARGET_SECONDS=6|8|10|15
	python cli.py --llm $(LLM) quick-play $(if $(EPISODES),--json $(EPISODES),) $(if $(QUICKPLAY),--output $(QUICKPLAY),) $(if $(WORKERS),--workers $(WORKERS),) --target-seconds $(TARGET_SECONDS)

draft-with-sketches:  ## Geometry-first draft: rooms via room-plan → room-views, then screenplay → grid storyboard
	@[ -z "$(CHAPTERS)" ] || $(MAKE) bible
	$(MAKE) casting
	$(MAKE) detail-rooms VIEWS=truth
	$(MAKE) room-plan
	$(MAKE) room-views VIEWS=truth
	$(MAKE) refs NO_ROOMS=1
	$(MAKE) screenplay
	$(MAKE) detail-rooms VIEWS=used
	$(MAKE) room-views VIEWS=used
	$(MAKE) render-variations SCENE=all VIEWS=used WRITE=1
	$(MAKE) storyboard

panel-by-panel-with-qa:  ## Render panels one-by-one with inline QA+refine (SCENE=N|all [PANEL=N] [THRESHOLD=7] [MAX_ATTEMPTS=2] [SKIP_EXISTING=1])
	python cli.py --llm $(LLM) --style $(STYLE) panel-by-panel-with-qa $(SCENE) $(PANEL) --threshold $(THRESHOLD) --max-attempts $(MAX_ATTEMPTS) $(if $(SKIP_EXISTING),--skip-existing,)

# styles overwrites custom_prompts/, so it runs only on a fresh project. room-views renders and anchors rooms
# and outdoor locations before the screenplay (it reads their anchors) but only their truth views; the derived
# views the panels name are detailed and rendered after it; the other refs render after them.
production:  ## init → styles → spirit → bible → casting → detail-rooms → room-plan → room-views (truth) → screenplay → positions (lost and found) → room-views (used) → refs → render-variations → panel-by-panel QA
	$(MAKE) init
	@[ -f custom_prompts/style.md ] || $(MAKE) styles
	@[ -f custom_prompts/archivist_guide.md ] || $(MAKE) spirit
	@[ -z "$(CHAPTERS)" ] || $(MAKE) bible
	$(MAKE) casting
	$(MAKE) detail-rooms VIEWS=truth
	$(MAKE) room-plan
	$(MAKE) room-views VIEWS=truth
	$(MAKE) screenplay RESUME=1 || { ls $(REQUESTED)/*.json >/dev/null 2>&1 && $(MAKE) cast-requested && $(MAKE) screenplay RESUME=1; }
	$(MAKE) positions
	$(MAKE) detail-rooms VIEWS=used
	$(MAKE) room-views VIEWS=used
	$(MAKE) refs NO_ROOMS=1
	$(MAKE) render-variations SCENE=all VIEWS=used WRITE=1
	$(MAKE) panel-by-panel-with-qa SCENE=all SKIP_EXISTING=1

webserver:  ## Start static web server on :5005 and open Chrome at web/index.html
	@python3 web/gen_server_info.py $(STYLE)
	@echo "Starting server at http://localhost:5005/web/index.html"
	@(sleep 1 && google-chrome --new-tab "http://localhost:5005/web/index.html" 2>/dev/null &) &
	python3 -m http.server 5005 --bind 127.0.0.1 --directory .

lint:  ## Lint code (ruff: pyflakes + syntax errors)
	ruff check

# tests run on the code's own defaults, never the AI_* overrides exported above
TEST_ENV = env $(foreach v,$(filter AI_%,$(.VARIABLES)),-u $(v))

test:  ## Run the test suite (pytest; unittest-style tests included)
	$(TEST_ENV) python -m pytest

test-fast:  ## Run tests without the slow 3D renders
	$(TEST_ENV) python -m pytest -m "not render3d"

test-cov:  ## Run tests with a coverage report for lib/
	python -m pytest --cov=lib --cov-report=term-missing -m "not render3d"
