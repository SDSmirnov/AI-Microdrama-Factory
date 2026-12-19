# Environment variables

Defaults in parentheses. `AI_*` make variables are exported to the CLI.

## API keys

| Variable | Needed for |
|----------|-----------|
| `OPENROUTER_API_KEY` | `--llm openrouter` (CLI default) |
| `IMG_AI_API_KEY` (or `GOOGLE_API_KEY`) | `--llm gemini` (Makefile default), Veo, TTS, dubbing |
| `XAI_API_KEY` | `animation grok` |
| `ELEVEN_API_KEY` | `tts sfx` |

## Models and reasoning

- `AI_TEXT_MODEL` (`google/gemini-4-hydrogen`), `AI_IMAGE_MODEL` (`google/gemini-nano-banana-2.1`), `AI_GEMINI_MODEL` (`google/gemini-3.8-flash`).
- `AI_QA_MODEL` (= text model): judge for `autocut` and `stress-refs`; `room-views` and `panel-by-panel-with-qa` judge with `QA_JUDGE_MODEL` (`lib/core/project.py`, `AI_QA_MODEL` else `google/gemini-3.8-flash`).
- `room-views` reads anchors from the truth images with the text model, or with `QA_JUDGE_MODEL` when OpenRouter's model listing gives the text model no image input (`common._make_anchor_llm`, `text_models.sees_images`).
- `AI_QA_REASONING_EFFORT` (`medium`): room and panel judges. `AI_IMAGE_REASONING_EFFORT` (`medium`): renders and edits (OpenRouter chat `reasoning.effort`, Gemini `thinking_level`; not the OpenRouter Image API). `''` turns either off; a model that rejects it is retried without it, and the backend stops sending it (`BaseLLM._with_image_reasoning`).

## Text-only backend (`lib/llm/text_only.py`)

- `AI_TEXT_LLM` (`opencode` | `openai-compat`; unset = `--llm`) takes `make_json` / `make_text`. Images, vision judges, speech and video stay on `--llm`. Ignored under `--llm debug` / `manual`.
- `AI_TEXT_LLM_MODEL` (not `AI_TEXT_MODEL`, which judges and `dub` still read): `<provider>/<model>` for opencode (server default if unset); required for openai-compat.
- opencode: `AI_OPENCODE_URL` (`http://127.0.0.1:4096`), `OPENCODE_SERVER_PASSWORD` (same value as `opencode serve`). Its API takes only a prompt: system prompt and schema are inlined, top-level `required` keys checked and re-asked. Sessions run in an empty temp dir (opencode would load `AGENTS.md`/`CLAUDE.md`).
- openai-compat: `AI_TEXT_BASE_URL` (e.g. `http://localhost:11434/v1`), `AI_TEXT_API_KEY`; sends `response_format` json_schema, no `max_tokens`.
  `AI_TEXT_STREAM=1` streams the reply (SSE, `stream_options.include_usage`), so `AI_TEXT_TIMEOUT` bounds the wait between chunks, not the whole reply; the trace logs the joined reply. `AI_TEXT_STREAM_DEBUG=1` streams and echoes the text to stdout as it comes (parallel calls interleave).
- Both: `AI_TEXT_RPM` (60), `AI_TEXT_TIMEOUT` (600 s); requests and replies go to `AI_LLM_TRACE` (opencode: `generate` only, not session calls).
- `logic` / `bible` cache keys ignore the model: after switching use `LOGIC_FORCE=1` / `BIBLE_FORCE=1`.

## General

- `TARGET_LANGUAGE` (`Russian`): dialogue, voiceover, captions.
- `AI_CONCURRENCY` (10 text workers), `AI_IMAGE_CONCURRENCY` (5 image workers), `AI_LOG_LEVEL` (`INFO`).
- `AI_ASPECT_RATIO`, `AI_IMAGE_SIZE`, `AI_PANEL_IMAGE_SIZE`, `AI_REF_ASPECT_RATIO`: override the style's `config.json`. `AI_REF_DIR` (`ref_thriller`).
- `AI_SEED` (21), `AI_SEED_STRICT=1` (same seed every call), `AI_FACE_SEED` (0; a new value re-deals character looks and rewrites every character ref).
- `AI_LLM_TRACE` (`.llm_trace/requests.jsonl`; `''` = off): OpenRouter chat, Image API and video-submit calls, one JSON line per `request` (`data` = payload, `schema`) and `response` (`status`, `data` or `error`), paired by `id`; base64 media cut to `<mime, N bytes>` (`lib/llm/trace.py`). Speech is not traced. `make llm-stats` sums it per model: calls, errors, unanswered, seconds waited (summed over parallel calls) and the longest call, tokens, `usage.cost`.
- OpenRouter: `AI_IMAGE_BACKEND` (`auto` | `chat` | `image`), `AI_ROUTING_SORT` (`price` | `throughput` | `latency`), `AI_ROUTING_ORDER`, `AI_ROUTING_MODEL_SUFFIX` (`:floor` | `:nitro`), `AI_MIN_BACKOFF` (set 5 for free models).
  - `AI_IMAGE_BACKEND=auto` routes by OpenRouter's Image API listing (`lib/llm/image_models.py`, `/api/v1/images/models`, cached a day in `~/.cache/ai-microdrama-factory/`): a listed model goes to the Image API, except `image_models.CHAT_FIRST` (the Gemini image models, served on both); an unlisted one tries chat, and a 404 sends it to the Image API for the rest of the run. Image API payloads are cut to the listing's `supported_parameters` (`image_models.fit`): reference count, resolution, enums.
- Gemini: `AI_SAFETY_LEVEL=default` restores SDK safety defaults (otherwise permissive).
- `AI_EPISODES_COUNT`: `long_arc` arc length (2 or 3).
- `WARN_SPEECH=1`: Pass 3 logs dialogue lines whose words the source mostly lacks (`panel_lint.motion_notes`); never retried, as the screenplay may adapt replies.

## Blocking and sketches

- `AI_BLOCKING` (`sketch` = text block + 3D sketch | `text` | `off`; old name `AI_CAR_BLOCKING`).
- `AI_RENDER3D` (`blender` | `pyvista` | `auto` = pyvista when installed).
- `AI_DRIVE_SIDE` (`lhd` | `rhd`; a vehicle JSON's `drive_side` wins).
- `AI_PANEL_ANCHOR_BLOCK=0`: drop the anchor block from panel render and QA prompts.
- `AI_SKETCH_CROP=none|close|all` (A/B, default `none`): open gate for portrait panels (`blocking_sketch.gated`). `close` gates ECU, CU, MCU and MS; `all` every panel whose 4:3 lens fits `SKETCH_HFOV_MAX` (`blocking.gate_fits`: a 9:16 hfov up to 53.4°). A gated panel renders at `blocking.GATE_ASPECT` with an unmarked sketch of the same camera spanning it and `blocking.gate_line` in the prompt, then is cropped to the centred strip of its own aspect (`gate_crop`). The QA judge and the editor work on the crop.
- `AI_MANNEQUIN_LAYER=1` (A/B): room and outdoor renders take IMAGE 1 the view PNG, IMAGE 2 the blocking sketch, IMAGE 3 the mannequin layer (the panel's mannequins from the view's own camera, laid over a light greyscale copy of IMAGE 1: `blocking_sketch.on_view`, `LAYER_GROUND_KEEP`), then `panels.LAYER_STEPS` (place people as IMAGE 3 stands them, then frame as IMAGE 2's camera), then the other refs. The mannequins are the view sketch with minus without them, near mannequin colours only (`blocking_sketch.mannequin_layer`). Panels whose view shows none of their people, and the QA judge, are unchanged.

## Prompt A/B switches

- `AI_PANEL_PROMPT=lean`: panel first, then `panels.lean_preamble` (the style minus `LEAN_DROP` sections, format lines and the setting's evidence quotes; with a blocking block also minus `LEAN_DROP_BLOCKED` and the `CAMERA`/`LENS` lines).
- `VIDEO_EXTRA_TURN_REFS=1`: up to two neighbouring views of the place go with a clip that pans, turns or walks to a door (`room_blocking.panel_video_turn_refs`), judged in the clip's aspect.
- `VIDEO_PROMPT_SIMPLE=1`: `grok-openrouter` sends the original x.ai prompt (`prompt_builder.simple_video_prompt`) with the first frame alone.
- `VIDEO_PROMPT=lean`: `grok-openrouter` sends `lean_prompt.lean_video_prompt` (~1.8 KB: SHOT, CAMERA, WHO, ACTION, MEANWHILE, speech, SOUND, KEEP, AVOID; each fact once).
- `NO_VOICEOVER=1`: every video prompt drops the off-screen voiceover and its voice line, for voicing with `tts` / `dub` (`prompt_builder._without_voiceover`).

## Audio and video

- `AI_TTS_MODEL` (`google/gemini-3.8-flash-tts`): `tts speech` / `voiceover` under `--llm openrouter`, through OpenRouter's Speech API (`/audio/speech`) with the Gemini voices of `tts.VOICE_MAP`; an `openai/gpt-audio*` model goes over chat SSE with `tts.OPENROUTER_VOICE_MAP` (`tts.voice_map_for`). Tone is sent as a leading `[tag]`; a non-`.wav` output is transcoded by ffmpeg.
- `AI_WHISPER_MODEL` (`medium`), `AI_WHISPER_DEVICE` (`cpu`), `AI_WHISPER_COMPUTE` (`int8`): `dub`, `dynamic-subtitles`.
- `AI_VIDEO_MODEL` (`x-ai/grok-imagine-video-1.5`), `AI_VIDEO_TIMEOUT` (600 s Veo polling), `AI_VIDEO_ASPECT` (style), `AI_VIDEO_RESOLUTION` (`720p`), `AI_VIDEO_MAX_REFS` (8), `AI_ERA_LOCK` (e.g. `1990s`: an era-drift guard line).
