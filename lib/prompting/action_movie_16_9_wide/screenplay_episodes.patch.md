<!-- replace: ## EPISODE STRUCTURE -->
## EPISODE STRUCTURE

{{FILM_SHAPE}}

Each episode has an `episode_type` naming its dominant SEQUENCE TYPE:

| episode_type | What it covers | Panel duration | Dominant scales | Rhythm |
|---|---|---|---|---|
| `action` | gunfight, hand-to-hand combat, ambush, breach, physical confrontation | 4–8s | WS, MS, ECU inserts | hold the wide; re-establish positions after every exchange |
| `chase` | foot or vehicle pursuit, escape | 4–8s | WS, MS | pursuer/pursued alternation; geography every 3 panels |
| `dialogue` | interrogation, negotiation, argument, confession | 6–{{VIDEO_MAX_SECONDS}}s | two-shot MS, over-the-shoulder CU, ECU for the tell | slow; the pause before the answer matters |
| `reveal` | discovery or twist that reframes the story | 5–{{VIDEO_MAX_SECONDS}}s | MS, CU, WS or ECU at the reveal | builds to one decisive panel, then the reaction |
| `transition` | location change or time skip | 3–5s | WS (environment only) | match cuts between panels |

A mixed episode uses the type that covers most of its panels. Never use "standard" or "pov" as `episode_type` in this style.

A sequence that changes location becomes one scene per location, in order. Each scene carries its own `location` and `initial_disposition`.

Panel count per scene (allowed: __PANEL_COUNT_OPTIONS__): as many panels as the shots the scene needs — a single exchange may take 1 or 2, a long conversation more. Never pad a scene to a round count. {{PANEL_IS_SHOT}} {{SCENE_GROWS}}

**Silence is a valid choice.** Where the source has no speech and no stated thought, write "— silence —" in DIALOGUE SEED and assign NO voiceover. A VO is a character's thought, never the narrator: narration ("The evening passed pleasantly", "Most of these were fought to the death") is shown in the ACTION, never voiced, and no VO repeats one an earlier panel gave. This overrides the instruction further below to give silent panels a mood voiceover.

Your full response must cover the entire source text from beginning to end.

__TRANSITIONS_INSTRUCTION__
