# Digital Doppelganger S01E01 — demo run report


## Summary

In 3 h 10 min (15:07 to 18:17 local time) the pipeline turned a 1,066-word Russian chapter into 4 scenes, 27 keyframe panels and 27 video clips. The clips run 126 s at 480p. The run cost $12.94 on OpenRouter, $4.05 of it for video.

| Output | Count |
| --- | --- |
| Source text | 1 chapter, 1,066 words, cut into 1 episode (`s01e001`) |
| Story bible | 20 entities |
| Reference cards | 6 characters, 2 objects, 3 rooms × 8 views, 1 outdoor place × 4 views |
| Scenes | 4: meeting room (9 panels), suburban train (6), meeting room again (6), corridor (6) |
| Panels that passed QA | 22 of 27 (81 %) |
| Video clips | 27: 26 Wan 3.0 first takes, 1 Grok Imagine re-take (clip 1·6) |
| Music brief | 1 Suno prompt (dark electro-industrial, 110 BPM) |

The story: the General Director of Len-Film replaces human actors with AI clones and toasts the profit. Meanwhile Dima, an exhausted worker, rides the suburban train home. The episode ends on a cliffhanger in the corridor.

## Pipeline

The run followed the `production` chain, step by step. Screenplay (30 min) and the first panel pass (34 min) took the most time. All calls went through OpenRouter: `gemini-3.8-flash` for text and QA, `gemini-nano-banana-2.1:floor` for images, and `alibaba/wan-3.0` at 480p for video (`animation grok-openrouter` with `AI_VIDEO_MODEL`, from `wan.sh`).

Wall-clock minutes per stage (from `project.log`; small sketch and sheet steps left out):

| Stage | Minutes |
| --- | ---: |
| Book prep (split, logic, bible) | 5.6 |
| Casting | 7.3 |
| Detail rooms | 6.8 |
| Room plan | 1.7 |
| Room views: truth (+ refs in parallel) | 13.6 |
| **Screenplay** | **30.1** |
| Room views: used | 14.3 |
| **Panels + QA, full pass** | **33.6** |
| Panel re-runs (15) | 19.4 |
| Video (5 runs) | 22.4 |

1. **Book prep, 15:07–15:13.** `split-book` produced one episode. `logic` made the prose filmable, and `bible` extracted 20 entities. The second `logic --bible` and `bible` passes ended in under a second (cache).
2. **References, 15:13–15:43.** `casting` wrote 8 character and object cards and 28 view cards. `detail-rooms` and `room-plan` placed the furniture. `room-views --views truth` rendered the truth views, and `refs --no-rooms` rendered characters and objects at the same time.
3. **Screenplay, 15:43–16:13.** The screenwriter split the chapter into 3 screenplay episodes, with 4 scenes and 27 panels.
4. **Derived views and sketches, 16:13–16:52.** `room-views --views used` rendered only the views the panels use. `blocking-sketches --force` ran 3 times in this window and 3 more times during the panel re-runs.
5. **Panels, 16:54–17:50.** One full pass with `--threshold 7 --max-attempts 1`, then 15 targeted re-runs: panel 1·6 13 times, 1·4 once and 2·4 once. `positions --write` and the sketches were regenerated between re-runs.
6. **Video and music, 17:37–18:17.** `animation grok-openrouter` ran scenes 2, 4, 1 and 3, overlapping the last panel re-runs. Scene 1 ran again at 18:09 and re-made only clip 1·6 with `x-ai/grok-imagine-video`. `suno-prompt` wrote the music brief, and `rebuild-storyboard` closed the run.

## Cost

The whole run cost $12.94 over 275 OpenRouter calls. Source: `openrouter_activity_2026-12-07-full.csv`, 13:07–16:17 UTC. Every call in that window falls inside a stage window from `project.log`. The 27 Wan calls and the one Grok call line up with the 28 entries in `takes.jsonl`, which confirms that the log is UTC+2.

| Stage | Calls | Cost | Text (flash) | Images (nano-banana) | Video |
| --- | ---: | ---: | ---: | ---: | ---: |
| Book prep | 14 | $0.21 | $0.21 | | |
| Casting | 14 | $0.50 | $0.50 | | |
| Detail rooms | 36 | $0.68 | $0.68 | | |
| Room plan | 2 | $0.07 | $0.07 | | |
| Room views: truth + refs | 38 | $1.35 | $0.19 | $1.17 | |
| Screenplay | 29 | $1.45 | $1.45 | | |
| Sketches + used views | 26 | $0.86 | $0.23 | $0.63 | |
| **Panels + QA** | 87 | **$3.77** | $0.99 | $2.78 | |
| **Video** | 28 | **$4.05** | | | $4.05 |
| Suno prompt | 1 | $0.01 | $0.01 | | |
| **Total** | **275** | **$12.94** | **$4.32** | **$4.57** | **$4.05** |

Panels and video together took 60 % of the cost. Screenplay is the most expensive text stage ($1.45 for 29 calls).

| Model | Calls | Unit cost |
| --- | ---: | --- |
| `gemini-nano-banana-2.1` | 73 | about $0.06 per image |
| `gemini-3.8-flash` | 174 | about $0.025 per call |
| `alibaba/wan-3.0`, 480p | 27 | $0.03 per second of video, $0.14 per clip |
| `x-ai/grok-imagine-video`, 480p | 1 | $0.30 for a 6 s clip |

All in, one minute of finished 480p video cost about $6.20 ($12.94 for 126 s). The clips alone cost about $1.90 a minute. A Wan clip took 99–155 s to generate, and up to 4 ran in parallel.

