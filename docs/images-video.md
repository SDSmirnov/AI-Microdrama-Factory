# Panel images and video

**Contents**: [Commands](#commands) · [Reference resolution](#reference-resolution) · [Panel QA loop](#panel-qa-loop) · [Clips](#clips) · [Video prompt](#video-prompt-libanimationprompt_builderpy) · [Post-production](#post-production)

## Commands

| Command | What it does |
|---------|--------------|
| `storyboard [scene] [panel]` | Renders scene grids or single panels. |
| `panel-by-panel-with-qa <scene\|all> [panel]` | Renders, judges and refines each panel, up to `--max-attempts` (3; Makefile 2), against `--threshold` (5; Makefile 7): [Panel QA loop](#panel-qa-loop). Exits non-zero if any panel failed. |
| `rebuild-storyboard` | Rebuilds grids from `panels/`. |
| `sheets-sketch-background-render [scene]` | Per scene: grids of blocking sketch, background views and panel, one row per panel. |
| `full-frame --scene N --panel N [--aspect-ratio 16:9]` | Re-renders a panel at a wider aspect. |
| `render-variations [scene\|all] [--views used\|all\|refs] [--write] [--force]` | Reports or generates location view variants (season, weather, time, density, damage); see [bible-and-refs.md](bible-and-refs.md#location-render-variants). |
| `extra-panel` | An extra shot not in the screenplay. |

## Reference resolution

Panel render, scene grids, QA, edit and blocking-sketch A/B packs resolve refs through one resolver (`lib/studio/refs/ref_resolver.py`):

- `resolve_panel_refs(panel, scene, project, purpose)` returns the panel's refs in order (characters/props, location refs, a composite inset, then at most one `prior_shot` details ref), keeping base ref names. A location variation swaps the PNG for its variant; a missing, stale or failed variant raises `MissingRefAsset` unless `AI_VARIANT_FALLBACK=1` explicitly falls back to the base (marked in `info['variation_fallback']`).
- `resolve_scene_refs(scene, project, purpose)` resolves refs across a scene for grids and rejects conflicting base/variant/inset uses of one ref. Per-panel prior-shot refs are not included in a shared grid.
- **Prior shot** (`ref_resolver.select_prior_shot`): an earlier panel of the scene as a details-only reference; the rules are in [bible-and-refs.md](bible-and-refs.md#panelplace-details-continuity-prior-shot).
- Variant labels (`VARIATION ...`), inset labels (`INSET REFERENCE ...`) and prior-shot labels (`PRIOR SHOT — DETAILS REFERENCE ...`) differ from base labels so the render/QA/edit prompts know which asset they see. `unrendered_views` checks both `location_references` and `composite.inner_ref`.
- A look the panel's action changes (`ledger.end_look`) is a video ref of role `end_look`, last in the budget: the clip starts in the still's look and ends in it. Without a PNG it is dropped, never replaced by the base.
- Video refs (`lib/animation/refs.py`) take a location's variant through `ref_resolver.location_variant`, under the same missing-variant rule: the panel's clip fails, the rest animate, the run exits non-zero. A varied panel gets no extra turn views, and Veo no view of its place: neither looks up a variant, and the base view would show the wrong state. A composite's inner ref is not sent: the first frame already shows it.
- **Reference weight** (`openrouter._compact`): a reference image over `REF_IMAGE_BYTES` (1.5 MB) without transparency is sent as JPEG (quality 92): OpenRouter refuses more than 30 MB of images per request (413). Video references too (`build_video_payload`); the image an edit changes, and the frames a clip starts and ends on, go as they are. A video submit waits `VIDEO_SUBMIT_TIMEOUT` (180 s): it uploads every image.

## Panel QA loop

```mermaid
flowchart TD
    render[Render the panel] --> judge[Judge scores and names defects]
    judge --> gate{"Score gate, in code"}
    gate -->|pass| keep[Keep the best image]
    gate -->|fail| left{Attempts left?}
    left -->|no| failed[Keep the best image, panel failed, exit non-zero]
    left -->|yes| fix{Fix choice}
    fix -->|small defects| edit[Targeted edit]
    fix -->|scale, blocking or many defects| regen[Re-render under a MUST brief]
    edit --> judge
    regen --> judge
    edit -.->|rejected or no better| regen
```

### Judging

- **Pass/fail is computed in code** (`qa_gate.apply_score_gate`). A panel fails on any of:
  - fidelity or character consistency below `--threshold`;
  - dramatic intensity below `min(threshold, qa.drama_floor)`;
  - a judge fail backed by an artifact;
  - a `[CRITICAL]` or `BLOCKING:` artifact.
- **What the judge sees** (`critic._qa_sketch`): the refs, then the panel's blocking sketch as geometry truth, then the panel, plus earlier fixes and how they ended.
- **Nobody in frame** (no actor `in_frame`): only fidelity gates; the judge gets `qa_gate.NOBODY` (character consistency 10, an atmospheric panel is not failed on drama), and a style's `qa.md` never says an empty panel scores 0.
- **Unexplained low scores**: a sub-pass score with no named defect goes back to the judge once (`qa_gate.UNEXPLAINED_QUESTION`). If the answer still names none, the panel is re-rendered.
- **Missing scores** (`qa_gate.unscored`): a verdict without a gating score is asked for again once, then is an `api_error`: never a pass.
- **Render and QA prompts** (`panels._build_panel_prompt`, `critic` judge): the frame text loses the own lines (ACTOR, and PROP lines of what they carry: `prompt_builder.own_line`) of whom the blocking framed out, as the clip's does (`prompt_builder.without_unseen`); both list `FAR FIGURES`. A clip sends no reference image for a `far_refs` person (`refs._character_region_slugs`) and lists them as `FAR FIGURES`, kept as `<IMAGE_0>` draws them (`prompt_builder.far_figures`).

### Fixing

- **Fix choice** (`editor.refine_plan`): the judge's `fix_action` decides; code overrules only toward a re-render. Up to `MAX_PANEL_EDITS` (3) `edit_instructions` ops make a targeted edit: the ops alone, under a keep-everything-else lock, with only the refs they name. A re-render is forced by:
  - a hard scale or `BLOCKING:` artifact, or a shot-scale or framing defect (`editor._regen_reason`);
  - fidelity < 3;
  - more ops than the edit limit.
- **Re-render** (`editor.regen_brief`, `_regenerate_t2i`): the panel's own render prompt under a MUST brief, placed first and checked again last. The brief holds:
  - the shot size and the not-drawn people;
  - the seat gate's seats;
  - the judge's `must` end states.

  "remove X" becomes X not in frame. A change phrased against the failed panel is dropped and logged. Artifact text never enters a prompt; only a free-text edit sees artifacts (`editor.edit_correction`).
- **Attempts**: a refinement never replaces a better earlier attempt. A rejected or non-improving edit escalates to a re-render. `refinements` records each action and whether it was kept. A refine that raises (an API error, an empty image) costs its attempt only and is listed in `refine_errors`.

### Files and re-runs

- **Results** go to `panels/NNN_PP_static.qa.json`, holding the kept image's scores, artifacts, `seats_seen` and fix (`must`, `not_in_frame`).
- **`--skip-existing`**: passed, unchanged panels are skipped; existing panels that never passed are only judged again, not re-rendered. To force a re-render of a passed panel, move its PNG and `.qa.json` aside.
- **One run per scene**: `panel-by-panel-with-qa` holds `panels/.scene_NNN.lock` (`storyboard._scene_lock`); a second run skips a held scene and exits non-zero.
- **Open gate** (`AI_SKETCH_CROP`, [environment.md](environment.md)): a gated render keeps its uncropped image as `panels/NNN_PP_static.gate.png` (`blocking_sketch.gate_path`); a re-render or promoted refinement of the panel drops it.

## Clips

`animation <veo|grok|grok-openrouter>` runs image-to-video per panel. Each provider:

- skips a panel whose `.qa.json` says `failed` (`animation.base.qa_failed`); `--force` (`FORCE=1`) animates it;
- writes the latest take's exact prompt to `clips/clip_SS_PPP.prompt.txt`;
- appends every paid attempt to `clips/takes.jsonl` (model, seconds, images, estimated cost (`null` without a price in `capabilities.MODELS`), status, prompt).

These files are a report only: the next take is rebuilt from metadata.

## Video prompt (`lib/animation/prompt_builder.py`)

### Blocks, in brief

- **Opening**: every prompt (full, lean and simple) opens with `prompt_builder.SFX_ONLY`.
- **FORMAT MODE** holds the first frame's exposure, ECU framing and Static framing.
- **CAMERA** opens with `Camera move:` from `movement_intent` (`CAMERA_MOVES`), then `lights_and_camera`.
- **SCENE CONTEXT** gives place and logline, names the turn only on the turn panel (`_scene_setup`), and gives both edges of the emotional beat (`EMOTION_RANGE`).
- **ACTIVE REFERENCES** use `video_visual_desc` (`refs._descriptor_for`). They do not restate Pass 1A's pose.
- **SPATIAL BLOCKING** starts with the place's landmarks (`build_spatial_map`).
- **LOCATION MAP** keeps only travelling `motion_action` clauses (`_TRAVEL`).
- **Other blocks**:
  - PHYSICS RULES names footfall only when someone walks.
  - The STYLE PREFIX keeps whole sentences within 1400 characters and drops image-only and camera lines.
  - There is no ACTING block: habits reach the video only through `motion_prompt`.
- **Cleaning**: `motion_prompt` loses screenplay notes (`clean_motion`).

### Who moves and who does not

- **POSITIVE LOCKS**:
  - keep `in_frame=false` actors out, unless the clip lets them in through `screen_directions`, the end frame or the motion (`enters`, `off_screen`); someone the blocking placed out of frame (`pos`) enters only by `screen_directions` or an end frame whose start frame does not draw them, and their ACTOR lines and the motion clauses they lead leave the prompt (`without_unseen`);
  - an off-screen voice (a speaker the clip does not show, or a label marked `Voice (male, off-screen, from the roof)`: `utils.off_screen_source`) is spoken from its source while the lips in frame stay still; an actor in frame overrides the mark (`voices.resolve_voice`);
  - a Silence lock with no speech, and a Lip lock with only off-screen speakers;
  - no camera motion of their own.

Off-frame fixtures and far figures are blocking's: [blocking.md](blocking.md#who-and-what-gets-drawn).

### Speech and voice

- **Speech**:
  - One line per speaker (`utils.speaker_lines`).
  - Laughter and stage marks become delivery cues (`utils.delivery`); a line of only a sound has no speaker, and TTS skips it.
  - A speaker binds to the ref their nick names (`cast.person`) and gets its `voice`. An unbound nick is never given the narrator's voice.
  - A speaker the clip does not show speaks off-screen (`kind: off_screen`).
- **Voice** (`voices.resolve_voice`): a line's gender tag beats `voiceover_settings`, which is used only when it names that speaker. A ref's stated age beats the screenplay's (`voices.ref_look`).

## Post-production

| Command | What it does |
|---------|--------------|
| `autocut` | trims clips against the panel metadata, into `cut/` |
| `voiceover`, `tts` | writes the voiceover script; generates speech or sound effects |
| `dub`, `duck` | dubs a video; lowers its audio under the dubbed track |
| `srt`, `dynamic-subtitles` | transcribes with Whisper (split at sentence ends); burns karaoke subtitles |
| `suno-prompt`, `summary` | music prompt; context for the next chapter |
| `imgedit` | edits an image |
| `quick-play` | multi-ref clip plan |
| `master-shot`, `stress-refs` | experimental static scene clip; identity stress test of a character ref |

**`duck`** mutes the music under speech. It also mutes it over panels whose `sound_design` asks for silence (`ducking.SILENCE_RE`), with 0.4 s fades (`SILENCE_FADE_MS`):

- The windows come from the cut: autocut's `cut/` clips, else `clips/`, laid end to end at their probed lengths.
- The lower gain wins (`combine_gains`).
- `--no-silence-windows` turns the silence windows off.
