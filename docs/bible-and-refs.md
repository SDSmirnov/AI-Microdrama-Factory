# Book preparation, story bible, references

## Book preparation

- **`spirit`** reads the whole novel (`SPIRIT_TEXT`: `BOOK_RAW/*.txt`, else `BOOK`; long books go through per-part notes) and overwrites two guides:
  - `custom_prompts/screenwriter_guide.md` goes into the screenwriter's system prompt as STORY SPIRIT (`prompts.spirit_block`).
  - `custom_prompts/archivist_guide.md` goes into the bible's extraction and look prompts and their cache keys (`archivist._guide_block`).
- **`split-book`** (`bookbinder`) cuts the novel into episodes of ~6000 words of whole chapters, using verbatim split anchors. Back matter is dropped. No cache.
- **`logic`** (`fixer`) makes prose filmable: physical, spatial, temporal and causal fixes, and action scaled to what actors can do. It writes a setup appendix (`book-split/appendix/<ep>.md`) and claims (`<ep>.claims.md`). Appendices run after all fixes, in episode order, each given the earlier ones' room registry (`fixer.registry_lines`); they are cached apart from the fix, so an appendix prompt change never rewrites the prose. `--bible` rewrites only the sentences the bible flagged, once per conflict set.
- `logic` and `bible` cache every call by content hash (`book-split/.logic/`, `story_bible/.cache/`).

## Story bible (`archivist`)

`story_bible/story_bible.json` holds every entity of the book: facts, visual features, and look variants tied to story periods, plus cross-chapter conflicts. Passes: extract per chunk, re-read for missed entities, build the timeline, merge names, write each look per period, group complexes.

- **Everyday carry** (`prompts.EVERYDAY_CARRY`, enrichment rule 7): what a person surely carries for their era, sex, job and occasion (a woman's handbag with wallet, keys, mirror, lipstick; a man's wallet and keys in named pockets) is a feature with `source: inferred`; casting may draw it, as a bible fact (`unsourced_items` reads the features). A person with nothing carried is logged (`archivist.carry_gaps`).
- **Open front** (`prompts.OPEN_FRONT`, the names merge and casting): a business open onto a street (a sidewalk cafe, a stall, a kiosk) merges into that street's Outdoor place; its indoor hall is its own Room.
- **Types**: a person, animal, creature, or robot or machine moving by its own will or program is a `Character`; a thing handled or used is an `Object` (`prompts.AGENTS`, rule 10).
- **Periods** have a `detour` (`none` | `flashback` | `foresight` | `vision`) and a `setting` ('' = the book's). A detour passage inside a chunk, located by its first and last words, gets its own period.
- **Base look** is the entity's look in its base period: the first present one; for a character whose adult age the facts state, the first present one where no fact states it a child (`archivist._base_period`: a memoir's childhood may be present). Another age is a variant. Variants are:
  - earlier, later or other-world looks;
  - looks worn for a job, activity or place;
  - an item off or on, or a binding;
  - each stage of a thing built or destroyed.

  Image models cannot derive these from the base. In an entity enriched in parts, only the part holding the base period holds the base (`archivist._OTHER_PART`).
- **Guards**:
  - `visual_desc` is cut at a dump of the answer's own fields (`_undumped`).
  - A clause another person's facts state is dropped from a person's look (`_drop_bleed`).
  - A fact copied from another person of the chunk is dropped (`_copied`).
- **Detours** (`bible['detours']`, `archivist.detour_envs`): each detour fragment or passage as `{id, period, chapter, starts_at, ends_at, what, where, who}`; `where` (places) and `who` (everything else) are the entities with a story reference inside its span, worked out in code. A detour with no place is logged and marked in `story_bible.md`.
- **Time of day** (`archivist._times_of_day`): a period's `time_of_day` is the one its fragments agree on, else ''; it is derived in code and never starts a period.
- **Climate** (`bible_casting.climate`): every casting slot gets its period's season, month, time of day and weather as a `CLIMATE:` line (base look and views: the entity's first period; a variant: its first); casting rule 12 dresses and lights the entry for it.
- **Requested cards** (`bible_casting.requested_keys`): casting casts every card in `ref_thriller/.requested/`, whatever `needs_ref` says (but `part_of_another`), and deletes it once its entity has every planned ref. A name the bible lacks enters it as an entity with `origin: "screenplay"` and the card's `source_quote` as its one ref, in the card's chapter and period (else the chapter's first); a known entity joins the card's chapter, so the chapter's next plan sees its ref; a card with no valid `type` stays for the user. `make cast-requested` is casting → `detail-rooms VIEWS=truth` → `room-plan` → `room-views VIEWS=truth`.
- **Setting**: each entity's `setting` comes from its base period, each variant's from its first. Casting writes it into the ref, `refs` prepends it to the render, and REFS shows it.
- **Chapters**:
  - A chapter covers the set of its periods (`chapter_window`), not the range between them.
  - An entity with no facts gets the chapters whose text names it (`mentioned_chapters`).
  - Chapter text is read at its bible path, else by name in the working dir (`chapter_texts`).
- **Names** stay in the text's script and nominative case; code romanizes them (`archivist.latin_name`, same table as `ref_key`).
- **Complexes pass** (`_complexes`) runs one call per 150 places, cached. It keeps existing members, one complex per key, 2+ members, and logs suspected duplicate places without merging them. See [places.md](places.md#complex).

## Casting (`bible_casting`, `artist.catalog`)

Bible casting runs when the bible has a chapter whose id is the novel's file stem, or with `--all`. Otherwise casting logs a warning and falls back to text casting, which names refs differently.

- **Which refs exist** (`archivist.needs_ref`): 3+ facts, 2+ chapters, or a character named 2+ times or an object 5+ times (`MENTIONS`). Never an Object that is worn (its wearer's look) or a place's furniture (`archivist.part_of_another`), requested or not (`prompts.AGENTS`). Each gets its base look plus one variation per variant in the chapter's story time, and every place gets every view.
- **Casting a look**: a character's entry gets the `spirit` guide's Essential looks for what the bible leaves open (`bible_casting.guide_looks`). A variation keeps the base's face and hair, aged when its age differs; its clothing and colours are its own (casting rule 3, `ref_render`'s SAME PERSON line).
- **Vehicles**:
  - A vehicle with Room entities of its own (`<vehicle>-…`, or a saloon its text names: `bible_casting.vehicle_of`) gets only an `Exterior`; the rooms are its inside. The bible names compartments as Rooms under the vehicle (`archivist._RULES` 5), sized as the 4–8 m section where action happens (`vehicle_interior`).
  - A walk-in vehicle without compartments (bus, trolleybus, minibus, train carriage, tram, airliner: `vehicle_geometry.vehicle_kind`, `bible_casting.walk_in`) gets an `Exterior` plus a Room's ten views under its own name.
  - A passenger space of a known kind gets a **vehicle template** (`lib/studio/vehicle_templates/`, picked by `bible_casting.template_for`); a Room outside any vehicle whose own names or aliases say stairwell, back or fire stairs, лестничная клетка or подъезд (a bare staircase may be any shape) gets the `building` template `stairwell` (`vehicle_templates.match(text, kind)`; never by its looks). Its refs carry `template`, prompts get its fixed LAYOUT, and a changed template rewrites the ref.
- **Staleness**:
  - Refs carry `bible_hash` and the view camera they were cast with (`bible_camera`, `cast_camera`; `_LEGACY_CAMERA` for older refs). A change rewrites them, and the rewrite drops their derived data (`--no-update` keeps them).
  - A rewrite keeps `anchor_points` while the entity is unchanged (`bible_casting._save`).
  - Orphan refs are reported and left on disk.
- **Faces** (`FACE_AXES`, `face_traits`):
  - Code deals each character a LOOK (face shape, nose, eyes, brows, hair, build, a mark, clothing colour), seeded by `AI_FACE_SEED` and the key and avoiding co-cast values. The bible and source override any trait they state.
  - Blood kin (`bible_casting.kin`) share heritable traits (`HERITABLE`).
  - A ref stores its look (`bible_face`, `bible_face_seed`) and keeps it on later runs. Older refs are stamped when an old rule reproduces their hash (`_kept`).
  - A dark-haired region (`region_text`, `_DARK_REGION`) deals no light hair or eyes unless the character's text names another origin.
- **Items**: draw only what the bible or source names (`unsourced_items` warns). Character refs have empty hands (`empty_hands` drops such sentences).
- **Terrain** and **complex links** are written onto every place card without a rewrite (`terrain_of`, `_backfill_terrain`, `complex_link`). A card that changed complex after its render logs the `room-views … FORCE=1` that restyles it.

## `detail-rooms` (`artist.room_detail`)

Writes each room's `room_vocabulary` (each entry an `object`, a `zone` or `room-wide`) and rewrites its views' descriptions to use it, with one self-critique round per step.

- **Vocabulary rules**:
  - A hand prop with its own Object ref is no object (`HAND_PROP_RULE`, `_drop_hand_props`).
  - Zone ids drop people's names (`_impersonal_zones`).
  - A seat people sit in apart is its own object (`_split_seat_rows`), and a zone is one standing spot (`SPOT_RULE`).
  - In a cabin of many like rows, only the story's seats get entries (`SEAT_ROWS_RULE`).
  - The room is dressed as a real one of its kind and era (`room_geometry.DRESSED_SET`, vocabulary and critique): a vocabulary with fewer pieces than one per `M2_PER_PIECE` m² (6 to 12), or a table with no seat, gets one more critique told so (`dressing_issues`).
- Complex members get the SHARED DESIGN, and the critique flags departures from it.
- **Outdoor places** (grounded, not a rooftop) get a street vocabulary (`STREET_VOCABULARY_SCHEMA`: `length_m`, entries with `side`, `frontage_m`, `height_m`): every building along a built side as a `-facade` entry, near end to far end (`room_geometry.STREET_FRONTAGE`), plus `LANDMARKS` and zones. Facades short of `FRONTAGE_SHARE` of the length, overrunning it or unsized get one more round (`frontage_issues`). Views are rewritten from it with no critique round. The outdoor anchor reading takes it as named positions, facades back to back (`room_anchors._street_positions`); `room-plan` lists ids it left out (`_unplaced`).
- A `template` room takes the template's vocabulary with no model call.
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
- **Views**: `--views` takes `all`, `truth` or `used` (`room_qa.used_views`). `storyboard` and `panel-by-panel-with-qa` exit 2 when a panel's view has no PNG (`render_utils.require_rendered_views`).
- **Style drift**: a passed member records `qa.style_anchor_sha256`; one judged against another anchor is reported in `style_drift`.

## `refs` (`artist.ref_render`)

Renders missing or stale ref PNGs. `--no-rooms` leaves places to `room-views`; `--types Outdoor,Vehicle` filters.
