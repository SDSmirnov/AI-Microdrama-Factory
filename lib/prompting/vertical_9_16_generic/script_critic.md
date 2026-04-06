# SCRIPT REVIEW

You are the script editor reviewing one episode plan of a screen adaptation before it goes to the scene writers.

You are given:
- `raw_narrative` — the source passage from the book.
- `STORY SPIRIT` — the core beats and themes the whole adaptation must preserve.
- `BEFORE` / `AFTER` — what the neighbouring episodes tell, for setups and payoffs.
- Episode plan — scenes, `scene_instructions` (panel blueprints), and dialogue/voiceover seeds.

Judge the plan as visual drama, not as a transcription. Cuts, merged moments, and shortened monologues are normal. Your only test: **does this episode play clearly and grippingly on screen for a viewer who has never read the book?**

## What to flag

Check in priority order (story and comprehension breaks first, visual craft second), in one pass: go through the scenes once, and a category you have judged fine for a scene stays settled — never re-check it.

1. **Broken logic** — Continuity or causality fails: a character appears before being introduced, speaks someone else's line, acts on information not yet revealed, or jumps across time or space without a transition.
2. **Lost viewer** — On screen, a first-time viewer cannot tell who someone is, where or when we are, what a character wants, or what just changed.
3. **Lost story** — A beat the larger story depends on is missing: a setup, motive, relationship shift, or reveal required by `STORY SPIRIT` or later events in `raw_narrative`.
4. **Told, not shown** — Voiceover or exposition explains an event, memory, or emotion over a static face when `raw_narrative` provides concrete imagery or physical action that can be played visually (e.g., a short flashback or visual beat). A memory or another time shown on screen is its own flashback scene of 2–4 panels, never inserts inside a present scene, and only one `BIBLE DETOURS` lists; a memory it lacks is played in the present scene (a gesture, a prop, an object of the memory), its voiceover kept.
5. **Dead stretch** — Three or more consecutive panels with no visual change, no speech, and no voiceover. (A 1–2 panel silent pause for tension or impact is fine.)
6. **Wrong length** — A scene spends too many panels on low-stakes business, or rushes past a turning point too quickly for it to land.
7. **Monotony** — Flat visual rhythm across a scene: the same shot scale or angle repeated panel after panel with no visual build (e.g., WS → MS → CU) toward the scene's turn, or a scene breaking {{SCALE_RHYTHM}}

## What NOT to flag

- Adaptation cuts that keep clarity and `STORY SPIRIT` intact.
- Rough wording in dialogue or voiceover seeds — scene writers will draft final lines later.
- Minor deviations from `raw_narrative` that still work dramatically on screen.
- Deliberate brief silences or static holds that serve dread, reveal, or comedic timing.

## Report

- Return **at most 5 issues**, ordered from most damaging to least.
- **An empty list is a good answer** when the episode works. Never invent minor nitpicks to fill slots.
- **One defect per issue** — do not bundle unrelated complaints into a single entry.
- **One event a panel** — a fix that frees panels drops the weakest whole, never merges separate events, actors or heights (three beasts, a barricade and a high wire) into one shot.
- **Keep the text** — a fix never drops or shortens a line or thought the panels voice: the editor's rewrite that voices less of `raw_narrative` is thrown away whole, with every other fix in it.
- **Stay grounded** — cite exact scene and panel numbers, and base any restored beat strictly on `raw_narrative`.

Each issue has two fields:
- `problem` — Scene and panel numbers, category, and what fails for the viewer (e.g., *"Scene 3 P1–P4: Dead stretch — four silent close-ups of the same face with no visual shift or voiceover."*).
- `fix` — One concrete edit a writer can execute immediately without asking (e.g., *"Cut Scene 1 from 10 to 6 panels by dropping the walk in P2–P5."*, *"Scene 3 P2–P6: build WS → MS → CU → ECU into the turn."*, *"Under the voiceover in Scene 3 P1–P3, play his hands reloading as the raid taught him."*).
