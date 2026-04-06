# Book preparation, story bible, references

```mermaid
flowchart LR
    novel[Novel] --> spirit[spirit: guides]
    novel --> split[split-book] --> logic[logic: filmable prose] --> bible[bible]
    canon[canon.md, by hand] --> bible
    spirit --> bible
    bible -->|conflicts| logic
    bible --> casting[casting: ref JSONs] --> detail[detail-rooms] --> plan[room-plan] --> views[room-views]
    casting --> refs[refs: people, vehicles, things]
    views --> variants[render-variations]
```

**Contents**: [Book preparation](#book-preparation) · [Story bible](#story-bible-archivist) · [Casting](#casting-bible_casting-artistcatalog) · [detail-rooms](#detail-rooms-artistroom_detail) · [room-plan](#room-plan-room_plan) · [room-views](#room-views-room_qa) · [Location variants](#location-render-variants) · [Prior shot](#panelplace-details-continuity-prior-shot) · [refs](#refs-artistref_render)

## Book preparation

- **`spirit`** reads the whole novel (`SPIRIT_TEXT`: `BOOK_RAW/*.txt`, else `BOOK`; long books go through per-part notes) and overwrites two guides:
  - `custom_prompts/screenwriter_guide.md` goes into the screenwriter's system prompt as STORY SPIRIT (`prompts.spirit_block`).
  - `custom_prompts/archivist_guide.md` goes into the bible's extraction and look prompts and their cache keys (`extraction._guide_block`).
- **Canon** (`custom_prompts/canon.md`, written by hand, never by a command): what the story's world and people are beyond its text — the heroes' looks from the series' other books, ships and worlds, the real era's material culture where films get it wrong. The text wins wherever it speaks.
  - The bible reads it as a setup note of the whole story (`extraction._CANON_NOTE`, origin `canon`): its facts fill only the entities the story has, each at the chapter and period of the first story chunk naming it; never a new entity, never a conflict. Its cast lists every story entity, so it is read alone, never in a setup batch.
  - Its text joins the screenplay system prompt as STORY CANON (`prompts.canon_block`), which `spirit`, `styles`, `casting` and `detail-rooms` share, and `logic`'s setting context. Write it before `styles` and `spirit` or re-run them (`styles ANCHOR_ONLY=1` for the real-world anchor).
- **`split-book`** (`bookbinder`) cuts the novel into episodes of ~6000 words of whole chapters, using verbatim split anchors. Back matter is dropped. No cache.
- **`logic`** (`fixer`) makes prose filmable: physical, spatial, temporal and causal fixes, and action scaled to what actors can do. It writes a setup appendix (`book-split/appendix/<ep>.md`) and claims (`<ep>.claims.md`). Appendices run after all fixes, in episode order, each given the earlier ones' room registry (`fixer.registry_lines`); they are cached apart from the fix, so an appendix prompt change never rewrites the prose. The prose keeps its source language (a translated fix is rejected, `fixer._translated`); the appendix and claims are English. A changed sentence run whose stated times, durations or deadlines differ is put back (`fixer._times`): the other episodes count on them. An appendix listing a place over `street_rules.OUTDOOR_MAX_M` is asked for once more, and so is one without its registry; a reply that states no size never counts. `--bible` rewrites only the sentences the bible flagged, once per conflict set.
- `logic` and `bible` cache every call by content hash (`book-split/.logic/`, `story_bible/.cache/`).

## Story bible (`archivist`)

`story_bible/story_bible.json` holds every entity of the book: facts, visual features, and look variants tied to story periods, plus cross-chapter conflicts.

**Passes**: extract per chunk (`extraction`), re-read for missed entities, build the timeline (`story_timeline`), merge names (`name_merge`), write each look per period (`enrichment`), tell a gang's people apart (`gangs`), group complexes (`complexes`). `bible_query` reads the result.

### Entities

- **Types**: a person, animal, creature, or robot or machine moving by its own will or program is a `Character`; a thing handled or used is an `Object` (`prompts.AGENTS`, rule 10).
- **Names** stay in the text's script and nominative case; code romanizes them (`ref_names.latin_name`, same table as `ref_key`).
- **Open front** (`prompts.OPEN_FRONT`, the names merge and casting): a business open onto a street (a sidewalk cafe, a stall, a kiosk) merges into that street's Outdoor place; its indoor hall is its own Room.
- **Everyday carry** (`prompts.EVERYDAY_CARRY`, enrichment rule 7): what a person surely carries for their era, sex, job and occasion (a woman's handbag with wallet, keys, mirror, lipstick; a man's wallet and keys in named pockets) is a feature with `source: inferred`; casting may draw it, as a bible fact (`unsourced_items` reads the features). A person with nothing carried is logged (`enrichment.carry_gaps`).
- **Setting**: each entity's `setting` comes from its base period, each variant's from its first. Casting writes it into the ref, `refs` prepends it to the render, and REFS shows it.
- **Gangs pass** (`gangs.cast_gangs`, rule `prompts.GANG`): one cached call over all characters, after names are merged.
  - Up to `GANG_MAX` (6) people: each is an entity with a `gang` key, those without a row added with an inferred look under a nickname alone (`origin: gang`; `people_names` finds people by any word of their name, so a shared `Thompson-Gang-` would name them all); the group keeps its `members` and gets no card (`bible_query.all_cast`).
  - More: the leader and henchmen (`GANG_LEADS`, 3) are entities, the group (`crowd`) keeps its card for the rest.
  - A member with a row keeps the chapters they are in; an added one is where the group is.
  - The screenplay's REFS show each member's `gang`; a scene that names the gang takes in all of them (`cast.scoped`).
- **Complexes pass** (`_complexes`) runs one call per 150 places, cached. It keeps existing members, one complex per key, 2+ members, and logs suspected duplicate places without merging them. See [places.md](places.md#complex).

### Looks and periods

- **Periods** have a `detour` (`none` | `flashback` | `foresight` | `vision`) and a `setting` ('' = the book's). A detour passage inside a chunk, located by its first and last words, gets its own period. So does a jump forward of a day or more (`utils.TIME_JUMP`: "Some months later"), which runs to the chunk's end and is no detour; the innermost passage holds a reference (`source_text._passage`).
- **Time of day** (`story_timeline._times_of_day`): a period's `time_of_day` is the one its fragments agree on, else ''; it is derived in code and never starts a period.
- **Base look** is the entity's look in its base period: the first present one; for a character whose adult age the facts state, the first present one where no fact states it a child (`enrichment._base_period`: a memoir's childhood may be present). Another age is a variant. Variants are:
  - earlier, later or other-world looks;
  - looks worn for a job, activity or place;
  - an item off or on, or a binding;
  - each stage of a thing built or destroyed.

  Image models cannot derive these from the base. In an entity enriched in parts, only the part holding the base period holds the base (`enrichment._OTHER_PART`).
- **Guards**:
  - `visual_desc` is cut at a dump of the answer's own fields (`_undumped`).
  - A clause another person's facts state is dropped from a person's look (`_drop_bleed`).
  - A fact copied from another person of the chunk is dropped (`_copied`).
  - A person and their horse or dog never merge (`name_merge._mounts`).

### Chapters and detours

- **Chapters**:
  - A chapter covers the set of its periods (`chapter_window`), not the range between them.
  - An entity with no facts gets the chapters whose text names it (`mentioned_chapters`).
  - Chapter text is read at its bible path, else by name in the working dir (`chapter_texts`).
- **Detours** (`bible['detours']`, `archivist.detour_envs`): each detour fragment or passage as `{id, period, chapter, starts_at, ends_at, what, where, who}`; `where` (places) and `who` (everything else) are the entities with a story reference inside its span, worked out in code. A detour with no place is logged and marked in `story_bible.md`.

## Casting (`bible_casting`, `artist.catalog`)

Bible casting runs when the bible has a chapter whose id is the novel's file stem, or with `--all`. Otherwise casting logs a warning and falls back to text casting, which names refs differently.

- **Which refs exist** (`bible_query.needs_ref`): 3+ facts, 2+ chapters, or a character named 2+ times or an object 5+ times (`MENTIONS`). Never an Object that is worn (its wearer's look) or a place's furniture (`bible_query.part_of_another`), requested or not (`prompts.AGENTS`). Each gets its base look plus one variation per variant in the chapter's story time, and every place gets every view.
- **Requested cards** (`bible_casting.requested_keys`): casting casts every card in `ref_thriller/.requested/`, whatever `needs_ref` says, and deletes it once its entity has every planned ref. A `part_of_another` card is deleted uncast, with a log line.
  - A name the bible lacks enters it as an entity with `origin: "screenplay"` and the card's `source_quote` as its one ref, in the card's chapter and period (else the chapter's first).
  - A known entity joins the card's chapter, so the chapter's next plan sees its ref. A card with no valid `type` stays for the user.
  - `make cast-requested` is casting → `detail-rooms VIEWS=truth` → `room-plan` → `room-views VIEWS=truth`.
- **Casting a look**: a character's entry gets the `spirit` guide's Essential looks for what the bible leaves open (`bible_casting.guide_looks`). A variation keeps the base's face and hair, aged when its age differs; its clothing and colours are its own (casting rule 3, `ref_render`'s SAME PERSON line).
- **Faces** (`FACE_AXES`, `face_traits`):
  - Code deals each character a LOOK (face shape, nose, eyes, brows, hair, build, a mark, clothing colour, mouth, skin), seeded by `AI_FACE_SEED` and the key and avoiding co-cast values. The bible and source override any trait they state.
  - An animal (`bible_casting.is_animal`) is dealt none.
  - Blood kin (`bible_casting.kin`) share heritable traits (`HERITABLE`).
  - A ref stores its look (`bible_face`, `bible_face_seed`) and keeps it on later runs. Older refs are stamped when an old rule reproduces their hash (`_kept`). A changed axis or wording goes through `_NEW_AXES`/`_REWORDED`, or every older ref is recast.
  - Grey hair is dealt only at a stated age of 40 or more.
  - A dark-haired region (`region_text`, `_DARK_REGION`) deals no light hair or eyes unless the character's text names another origin.
- **Cast Look** (`## Cast Look` in `style.md`, one `CAST:` line; `prompts.cast_look`): how attractive the style draws people. Microdrama and long arc are glamorous but distinctive, the action styles real people, generic as the source describes. Casting, the portrait render and the panel prompt read it; the clip prompt does not. A project's `custom_prompts/style.md` overrides it, and takes the style's when it has none. It is not in `bible_hash`: a changed look recasts nobody by itself.
- **Own face** (`prompts.OWN_FACE` in casting, `ref_render.KEEP_FACE` in the portrait render): features, never praise or a stock type; the cast look may soften or sharpen a trait, never drop it. `style.md` reaches image prompts, so its `CAST:` line names no sample feature: every face would get it.
- **Group card** (`prompts.GROUP_CARD`): an entity that is several people is cast and rendered as them side by side; `headcount` on every character card says how many (1 for a person, also when a card has none).
- **Portrait QA** (`portrait_critic`, run by `refs` with the QA judge): a new base portrait is compared with its card. One that lost a trait is rendered once more with the correction, and the better of the two stays; what is still missing is the card's `portrait_missing`. Eye colour alone is only noted.
- **Items**: draw only what the bible or source names (`unsourced_items` warns). Character refs have empty hands (`empty_hands` drops such sentences).
- **Climate** (`bible_casting.climate`): every casting slot gets its period's season, month, time of day and weather as a `CLIMATE:` line (base look and views: the entity's first period; a variant: its first); casting rule 12 dresses a character for it and lights a view by it; a character's or object's card is dry and in plain light, the panel adds the weather.
- **Dressed** (`prompts.DRESSED`): an undressed variant gets no card, and an entry that comes back undressed is asked for once more, then reported as failed (`bible_casting.undressed`; animals and creatures are exempt).
- **Vehicles**:
  - A vehicle with Room entities of its own (`<vehicle>-…`, or a saloon its text names: `bible_casting.vehicle_of`) gets only an `Exterior`; the rooms are its inside. The bible names compartments as Rooms under the vehicle (`extraction._RULES` 5), sized as the 4–8 m section where action happens (`vehicle_interior`).
  - A walk-in vehicle without compartments (bus, trolleybus, minibus, train carriage, tram, airliner: `seats.vehicle_kind`, `bible_casting.walk_in`) gets an `Exterior` plus a Room's ten views under its own name.
  - A passenger space of a known kind gets a **vehicle template** (`lib/studio/geometry/vehicle_templates/`, picked by `bible_casting.template_for`); a Room outside any vehicle whose own names or aliases say stairwell, back or fire stairs, лестничная клетка or подъезд (a bare staircase may be any shape) gets the `building` template `stairwell` (`vehicle_templates.match(text, kind)`; never by its looks). Its refs carry `template`, prompts get its fixed LAYOUT, and a changed template rewrites the ref.
- **Terrain** and **complex links** are written onto every place card without a rewrite (`terrain_of`, `_backfill_terrain`, `complex_link`). A card that changed complex after its render logs the `room-views … FORCE=1` that restyles it.
- **Staleness**:
  - Refs carry `bible_hash` and the view camera they were cast with (`bible_camera`, `cast_camera`; `_LEGACY_CAMERA` for older refs). A change rewrites them, and the rewrite drops their derived data (`--no-update` keeps them).
  - A rewrite keeps `anchor_points` while the entity is unchanged (`bible_casting._save`).
  - Orphan refs are reported and left on disk.

## `detail-rooms` (`artist.room_detail`)

Writes each room's `room_vocabulary` (each entry an `object`, a `zone` or `room-wide`) and rewrites its views' descriptions to use it, with one self-critique round per step.

- **Vocabulary rules**:
  - A hand prop with its own Object ref is no object (`HAND_PROP_RULE`, `_drop_hand_props`).
  - Zone ids drop people's names (`_impersonal_zones`).
  - A seat people sit in apart is its own object (`_split_seat_rows`), and a zone is one standing spot (`SPOT_RULE`).
  - In a cabin of many like rows, only the story's seats get entries (`SEAT_ROWS_RULE`).
  - The room is dressed as a real one of its kind and era (`furnishing_rules.DRESSED_SET`, vocabulary and critique): a vocabulary with fewer pieces than one per `M2_PER_PIECE` m² (6 to 12), or a table with no seat, gets one more critique told so (`dressing_issues`).
- Complex members get the SHARED DESIGN, and the critique flags departures from it. For a building seen from outside and within it states the outer size and each outside door (leaves, hinge side, swing) once. A place outside the complex that shows it (`seen_from`) gets the same text as `SEEN FROM HERE` (`bible_query.place_design`: casting, vocabulary, views).
- A hall whose rows (`RING_TREAD_M` each), landing and stage are longer than its room gets one more critique (`stand_issues.row_fit_issues`).
- A `template` room takes the template's vocabulary with no model call.
- **Outdoor places** (grounded, not a rooftop) get a street vocabulary (`STREET_VOCABULARY_SCHEMA`: `length_m`, entries with `side`, `frontage_m`, `width_m`, `height_m`):
  - every building along a built side as a `-facade` entry, near end to far end (`street_rules.STREET_FRONTAGE`);
  - the ground as full-length strips, `roadway` (side `middle`, classified `patch`), `<side>-sidewalk` and `<side>-curb` per built or represented side, each with `width_m` and `height_m` (`street_rules.STREET_GROUND`);
  - a `crossroad` at the far end of a street someone turns out of (`street_rules.CROSSROAD`, [places.md](places.md#street-ground));
  - `LANDMARKS` and zones.
  - **Open ground** (`street_rules.open_ground`: a wood, a graveyard, a park, a footpath, by its name, else by its card's LOCATION TYPE: `place_said`) gets `OPEN_GROUND` instead of the frontage, ground-strip and crossroad rules: one ground entry, only the buildings the story names. `frontage_issues` then checks sizes only, and `open_ground_issues` sends back a sidewalk or curb.

  Facades short of `FRONTAGE_SHARE` of the length, overrunning it or unsized (`frontage_issues`), and missing or unsized ground strips or a room-wide ground entry (`street_ground_issues`) get one more round. Views are rewritten from it with no critique round. The outdoor anchor reading takes it as named positions, facades back to back and ground strips edge to edge across the street (`room_anchors._street_positions`); `room-plan` lists ids it left out (`_unplaced`).
- **Views**:
  - Missing views are created first (`remake_room_refs`).
  - `--views` takes `all`, `truth` (VFE+VTE, outdoor View-Primary) or `used` (views the panels name).
  - `--force` redoes rooms already detailed. A new vocabulary unmarks the room's detailed views outside the run.
- Marks PNGs `needs_regenerate`. Rooms run in parallel; a room that raises exits 2, and the others are saved.

## `room-plan` (`room_plan`)

The model writes VFE `anchor_points`; a template room copies its template's (`room_anchors._generate_room_anchors`). Code checks the anchors and sends failures back once:

- overlaps, objects through walls, missing positions, zones on furniture;
- an entrance door, and a walkable path to every zone and door;
- door swings, facings more than 45° off their notes, chairs more than 0.5 m from their desk (`_out_of_reach`);
- stair and level issues (`_level_issues`, `_UP_A_LEVEL`).

Writes `*.plan.png` for humans. A room with no usable plan exits 2.

## `room-views` (`room_qa`)

The truth chain with the QA loop ([places.md](places.md#truth-chain)).

- **Order**: places run in parallel (`AI_IMAGE_CONCURRENCY`), step by step: truth views, then anchors and sketches, then every derived view in one pool (`room_qa._parallel`). A place that raises is `crashed` (exit 2).
- **Truth waves** (`_truth_waves`): complex anchors and lone places first, then members, judged against the anchor's passed image. A member whose anchor failed renders from the design text alone.
- **Failures**:
  - A failed or non-usable truth view leaves the rest of its place unrendered and exits 2, unless `--allow-unverified-vfe` / `--allow-unverified-vte`. An accepted truth view with overall >= `ROOM_QA_FULL_REGEN_BELOW` is usable by default (warned as `unverified_truth`); `--strict-truth` blocks any accepted (not passed) truth view.
  - A failed derived view is only reported.
- **Views**: `--views` takes `all`, `truth` or `used` (`view_refs.used_views`). `storyboard` and `panel-by-panel-with-qa` exit 2 when a panel's view has no PNG (`render_utils.require_rendered_views`).
- **Style drift**: a passed member records `qa.style_anchor_sha256`; one judged against another anchor is reported in `style_drift`.

## Location render variants

A location view can be reused in another season, weather, time, background density or damage state without changing its architecture, geometry or landmarks. The base view stays in `location_references`; the variant swaps only the PNG the resolver serves.

| Axis (`schemas.VARIATION_AXES`) | Tokens |
|------|--------|
| `season` | `spring`, `summer`, `autumn`, `winter` |
| `weather` | `clear`, `rain`, `snow`, `storm`, `fog` |
| `time` | `dawn`, `morning`, `day`, `evening`, `dusk`, `night` |
| `density` | `empty`, `few`, `crowd` |
| `damage` | `ruined`, `in-fire`, `flooded` |

- **Key**: one token per axis joined with `+` in that axis order (`winter+morning+crowd`); unknown or duplicate-axis tokens are rejected (`VariationError`).
- **Selection** (`panel.location_variations`): explicit per-panel requests as `[{place: "Stadium", variation: "winter+morning+crowd"}]` (`ref` may replace `place`; a `{ref: variation}` mapping is also accepted). A target naming one of the panel's views means that view, else every view of its place; one matching no location ref is rejected. A panel with a variation keeps the base ref in `location_references`. A dark panel's outdoor place whose truth view is sunlit gets `night` or `evening` from code, by its lighting or the episode's `daytime` (`enforce.dark_time`, `enforce.night_plates`), unless its variation names a time.
- **Assets**: `ref_thriller/.variations/<variation-key>/<safe-base-ref>.png` plus a `.json` sidecar holding `base_ref`, `variation`, `axes`, `base_sha256`, `image_sha256`, `qa` and `generator`. The hidden `.variations/` directory stays outside `utils.ref_jsons()`, so sidecars are never scanned as refs.
- **`render-variations`** (`lib/commands/variations.py`): part of `make production` and `draft-with-sketches`; runs after `animation_metadata.json` is finalized (and after `positions --write`).
  - Positional `scene` defaults to `all`; `--views` is `used` (default), `all`, or comma-separated base refs.
  - `--write` generates missing or stale variants, `--force` regenerates current ones. Without `--write` it only reports ready/missing.
  - Generation edits the base PNG through `retoucher.edit_image()` in the base's own aspect ratio, writes the PNG atomically under a per-variant lock, and records a failed sidecar on edit failure.
  - `qa_variant` judges the result: `passed` or `generated` are usable, `failed` is not. Any failure exits 2.
- **Resolver** (`lib/studio/refs/ref_resolver.py`, `resolve_panel_refs`): used by panel render, scene grids, QA, edit and A/B export packs; video refs take the variant through `location_variant`. It keeps the base ref name and swaps the PNG to the variant for `render`, `qa` and `edit`. A missing, stale or failed variant raises `MissingRefAsset` by default; a sidecar is stale when the base or variant hash changed or `variation`, `base_ref` or `axes` disagree. `AI_VARIANT_FALLBACK=1` explicitly falls back to the base PNG and marks `info['variation_fallback']` (the label carries a missing-variation note).
- **Scene grids** (`resolve_scene_refs`): one grid image shares one PNG per ref. A scene whose panels resolve the same ref as base and variant, as two different variants, or as base and inset is rejected (`VariationError` / `CompositeError`) instead of silently using one asset for every panel.

## Panel/place details continuity (prior shot)

Within one scene, a panel that uses the same place and view family as an earlier panel gets at most one earlier panel PNG as a details-only reference (`ref_resolver.select_prior_shot`, kind `prior_shot`).

- **Selection**: deterministic, never an LLM choice. The earlier panel must be in the same scene, same primary place/area (`ledger.panel_place` + `area_of`), same canonical view or `VIEW_ALIKE` family, same time segment (`state.time_cut` starts a new segment), and same location variation key. The current panel is never selected.
- **Eligibility**: the earlier panel's PNG must exist, have no failed `.qa.json`, and not be stale (`png_sha256` must match the current PNG). A panel with a passed `.qa.json` is preferred over an unjudged one; otherwise the nearest earlier panel wins. Missing, failed, or stale candidates are skipped with a log line. A panel with no qualifying earlier shot is unchanged.
- **Order and label**: `resolve_panel_refs` appends the `prior_shot` ref last, after canonical character/location refs and any composite inset. Its label (`render_utils._ref_label`) says to match set dressing, props, surfaces, lighting, and background details only, and not to copy people, poses, framing, or action. Canonical refs stay first so the image model weights them more heavily.
- **Render/QA/edit agreement**: panel render, panel QA (when `project` is passed to `analyze_panel`) and edit/refinement use the same resolver selection. Targeted edit ops keep the prior-shot ref even when the ops name only other refs.
- **Ordering**: `render_panels` renders scenes that can use a prior shot sequentially in `panel_index` order (one worker per scene); scenes without prior-shot candidates keep the existing parallel path. `panel-by-panel-with-qa` already renders panels in order. Scene grids share one image and therefore do not attach per-panel prior shots.
- **Unchanged**: the cross-scene terminal-frame anchor for panel 1 of later scenes stays as it was.

## `refs` (`artist.ref_render`)

Renders missing or stale ref PNGs. `--no-rooms` leaves places to `room-views`; `--types Outdoor,Vehicle` filters.
