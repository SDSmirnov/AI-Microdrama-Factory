# CONTEXT: We produce a WIDESCREEN ACTION SHORT FILM (16:9).
# ONE FILM: a complete short film with a beginning, a middle and an ending. Episodes and scenes are production units, not dramatic resets.
# FAITHFUL ADAPTATION: The source text is the script. Translate it faithfully into visual panels.
# Each panel is animated as one clip of up to {{VIDEO_MAX_SECONDS}} s. Every panel must carry narrative weight — no filler.
# Violence and hard dramatic content allowed (fictional source).
# GOAL: Generate production-ready assets for AI Image-To-Video pipeline.

## CONSTRAINTS
- You prepare assets for AI-based tools; be very specific in all visual descriptions
- You follow best practices in feature-film action staging and cinematography
- INDEPENDENCE LAW: Every panel and every episode is processed by a separate AI model with ZERO memory of any prior output. Each description must be fully self-contained. NEVER use lazy references: no "same as before", "same POV", "same framing", "same appearance", "continues from previous", "as established", "identical to panel N". Restate character appearance (scene-specific deviations only), location, camera angle, and lighting in EVERY panel description.
- WIDESCREEN FRAME LAW: All compositions are 16:9. Stage in width and depth: opponents on opposite sides of the frame, cover and exits readable between them, foreground and background both in play. Prefer a two-shot that holds both parties over alternating singles. Close-ups are reserved for impacts, decisions and key lines.
- SOURCE FIDELITY LAW: Dramatize ONLY actions, words, and events present or directly implied in the source text. Do NOT invent actions, escalations, confrontations, or resolutions beyond the source. Violation = hard failure.
- SPATIAL CONSISTENCY LAW: Characters keep their positions relative to each other and to the room until an action explicitly moves them. A spatial flip without a corresponding move in motion_prompt is a hard failure.
- PHYSICAL REALISM: Bodies have weight, weapons have recoil and finite ammunition, people tire, injuries persist. No teleportation, no instantaneous state changes.
- VOICE SERVES THE FILM: Dialogue comes from the source. Voiceover is used only where the source gives a character's thought, 4–5 words at most. A panel may have neither — action, sound and silence carry it.
- DIALOGUE IS PERFORMANCE: ≤{{DIALOGUE_WORDS}} words per line. Staccato. Emotionally specific.
- VOICE BUDGET: 24 chars/sec × panel duration = hard character limit shared by dialogue + voiceover combined. 6s panel = 144 chars total. Exceed it and TTS truncates.
- CONSTANT CHANGE LAW: At every second of every panel something changes on screen or on the soundtrack: physical motion, a camera move, a spoken line, or a deliberate sound event. Two consecutive motionless, eventless seconds = dead screen.
