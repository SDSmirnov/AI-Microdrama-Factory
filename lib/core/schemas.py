"""
All JSON schemas used across the pipeline, consolidated in one place.
"""
from lib.core.prompts import GRAVITIES, TARGET_LANGUAGE as _LANG
from lib.core.utils import DETOUR_PANEL_COUNTS, DETOURS, TIME_JUMP

# what a location view can be re-rendered as (lib/studio/refs/variations.py); the order is that of a variation key
VARIATION_AXES: dict[str, tuple[str, ...]] = {
    "season": ("spring", "summer", "autumn", "winter"),
    "weather": ("clear", "rain", "snow", "storm", "fog"),
    "time": ("dawn", "morning", "day", "evening", "dusk", "night"),
    "density": ("empty", "few", "crowd"),
    "damage": ("ruined", "in-fire", "flooded"),
}

LOCATION_VARIATIONS_SCHEMA = {
    "type": "array",
    "description": "OPTIONAL, usually absent: a place of this panel shown in a state its reference picture does not have "
                   "and light alone cannot give: another season, snow, a flood, ruin, fire, a crowd where it is empty. An "
                   "ordinary change of light or hour is the panel's lighting, not a variation; code adds 'night' to a "
                   "daylight place in a night scene. The same words on every "
                   "panel of that place and time.",
    "items": {
        "type": "object",
        "properties": {
            "place": {"type": "string", "description": "The place's ref name without its view suffix, e.g. 'Stadium'."},
            "variation": {"type": "string", "description": "At most one word per axis, joined with '+', e.g. "
                          "'winter+morning+crowd'. " + "; ".join(f"{a}: {', '.join(t)}" for a, t in VARIATION_AXES.items())},
        },
        "required": ["place", "variation"],
    },
}

COMPOSITE_SCHEMA = {
    "type": "object",
    "description": "OPTIONAL: one inner view or display inside this panel's outer place (a screen, a window, a scope).",
    "properties": {
        "kind": {"type": "string", "enum": ["screen", "window", "optical"]},
        "mode": {"type": "string", "enum": ["screen", "inside_out", "outside_in"],
                 "description": "screen for a screen; for a window, inside_out looks from indoors or a cab out, outside_in "
                                "from the street in."},
        "inner_ref": {"type": "string", "description": "Reference name of the inner view or display content. optical with the panel's "
                      "own people in the lens: the panel's own location view."},
        "device_anchor": {"type": "string", "description": "Optional: the anchor id of the screen or window in the outer place."},
    },
    "required": ["kind", "mode", "inner_ref"],
    "additionalProperties": False,
}

# Seat ids shared with lib.studio.geometry.vehicles.seats.SEATS (asserted in tests/studio/blocking/test_vehicle_geometry*.py).
VEHICLE_POSITIONS = ["driver", "front-passenger", "rear-left", "rear-center", "rear-right",
                     "third-left", "third-center", "third-right", "cargo", "trunk", "outside", "none"]
_SCENE_STATE = {
    "type": "array",
    "description": "Every character on screen at this moment of the scene: where they are, seat if in a vehicle, wardrobe ref. Only people this scene's source passage puts there; one the story has not introduced yet is not in it.",
    "items": {
        "type": "object",
        "properties": {
            "character": {"type": "string", "description": "Base character name, as in the cast."},
            "place": {"type": "string", "description": "Named landmark id from LOCATION ANCHOR POINTS when one fits, else a short landmark phrase."},
            "vehicle_position": {"type": "string", "enum": VEHICLE_POSITIONS,
                                 "description": "The seat in a vehicle the character is in; 'none' anywhere else. "
                                                "A rider sits in a seat; 'cargo' and 'trunk' only for someone the "
                                                "text stows there. Left and right as one sits facing forward: "
                                                "with traffic on the right, the sidewalk side is rear-right."},
            "visual_ref": {"type": "string", "description": "Wardrobe ref slug in effect."},
        },
        "required": ["character", "place", "vehicle_position", "visual_ref"],
        "additionalProperties": False,
    },
}
VEHICLE_SHOT_DESCRIPTION = (
    "Vehicle interiors only, empty elsewhere. Camera mount id: windshield-front | windshield-driver | "
    "windshield-passenger | front-center-back | rear-center-forward | mirror-back | rear-window | side-<seat> | "
    "dash-driver | dash-front-passenger | lap-<seat> | pov:<seat>><seat> | ots:<seat>><seat> "
    "(seat ids as in vehicle_position, e.g. 'ots:rear-left>rear-right'). The render derives lens and "
    "every occupant's frame side from it."
)

SCREENPLAY_SCHEMA = {
    "type": "object",
    "properties": {
        "logline": {"type": "string"},
        "title": {"type": "string"},
        "characters": {"type": "array", "items": {"type": "string"}},
        "episodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "episode_id": {"type": "integer"},
                    "chapter_id": {"type": "integer", "description": "Source chapter number (1-based). Transition episodes use 0."},
                    "episode_type": {"type": "string", "description": "Structural role — use values defined by the active style. Generic/microdrama styles: standard (default), pov (single protagonist's perspective, set pov_character), transition (time/location bridge). Long-arc styles: arc_open, arc_mid, arc_close, transition."},
                    "pov_character": {"type": "string", "description": "Name of the character whose perspective this episode follows. Required for pov episode type. Empty string for standard, transition, arc_open, arc_mid, arc_close."},
                    "location": {"type": "string"},
                    "daytime": {"type": "string"},
                    "raw_narrative": {"type": "string", "description": "Full narative from the original text which was used for this episode, do not shorted used text, it will be used for the context"},
                    "rewritten_condensed_narrative": {"type": "string", "description": "The episode source text rewritten as a tight, unbroken dramatic script: every spoken line the film keeps (whole beats selected, each kept line quoted or condensed into one complete sentence, never a fragment), every physical beat in chronological sequence, no narrative ellipses or author commentary. This is the dialogue and action coverage contract — every line and beat present here MUST appear in the generated panels. Scene generation must not drop any line. LANGUAGE: must be written in the SAME language as the source text — do NOT translate. Translation causes semantic drift when panels are later generated back into the original language."},
                    "visual_continuity_rules": {"type": "string", "description": "Continuity block injected verbatim into the next episode's scene generator as a mandatory constraint. Format and required sections are defined by the active style's screenplay_episodes prompt. Never use 'same as before' — always write explicit imperatives with full state details."},
                    "active_questions": {
                        "type": "object",
                        "description": "Open dramatic questions ledger. Maintains the curiosity fuel that keeps viewers engaged. At least one question must remain open at episode end. Macro question must not be answered until the final episode.",
                        "properties": {
                            "macro": {"type": "string", "description": "The series-long dramatic question driving the whole story. Unchanged throughout all episodes. E.g. 'Will Alisa escape with the evidence before Pavel destroys it and her?'"},
                            "episode": {"type": "string", "description": "The question this episode raises or escalates. E.g. 'Will she sign tonight or find a way out?'"},
                            "scene": {"type": "string", "description": "The immediate question keeping the viewer watching this episode. E.g. 'Does he know she is stalling, or is he still blind to it?'"},
                            "planted_this_episode": {"type": "string", "description": "New question seeded this episode for future payoff within 3 episodes. Empty string if none. E.g. 'Why did she pocket her phone without looking at it?'"},
                            "answered_this_episode": {"type": "string", "description": "Question from a prior episode answered here. 'none' if not applicable."}
                        },
                        "required": ["macro", "episode", "scene", "planted_this_episode", "answered_this_episode"],
                        "additionalProperties": False
                    },
                    "screenplay_instructions": {"type": "string", "description": "DEPRECATED — kept for backward compatibility with old episode files. Use scenes[].scene_instructions instead."},
                    "scenes": {
                        "type": "array",
                        "description": "Scene breakdown for this episode. Each episode has 1–3 scenes; each scene is a single environment/action unit (one place or the places of one environment) with its own panel count decided by the screenwriter based on pacing.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "scene_local_id": {"type": "integer", "description": "1-based scene index within this episode."},
                                "location": {"type": "string"},
                                "panel_count": {
                                    "type": "integer",
                                    "description": "Number of panels for this scene. Must be one of: 4, 6, 9, 10, 12. Choose based on pacing: 4–6 = travel/smalltalk/gap bridge, 9 = standard confrontation or full dramatic arc, 10–12 = high-density dialogue peak or climactic scene. "
                                                   f"A detour scene: {', '.join(map(str, DETOUR_PANEL_COUNTS))} for a glimpse, else as any scene."
                                },
                                "scene_instructions": {
                                    "type": "string",
                                    "description": "Per-panel production blueprint for this scene, P1 through PN (N = panel_count). Structured text following the format defined in the active style's screenplay_episodes prompt — do not invent format; use exactly what the prompt specifies. Used verbatim by the scene generator to produce panel keyframes."
                                },
                                "initial_disposition": {
                                    "type": "string",
                                    "description": "Spatial baseline for this scene's opening frame. Written in natural language — no anchor IDs required. Lists every character present at scene open: position relative to room landmarks (walls, doors, windows, furniture), facing direction, spatial relation to other characters. Example: 'Jack is on the sofa against the left wall facing the TV on the right wall. Jane is seated beside him on his right (entrance side). Joe stands near the kitchen doorway, hand on the door handle, about to enter.' The disposition pass resolves this to anchor zone IDs for P1. Leave empty string for transition episodes."
                                },
                                "transition_in": {
                                    "type": "string",
                                    "enum": ["continuous", "time_skip", "new_location"],
                                    "description": "How this scene follows the previous one (across episodes too). continuous = the next moment: everyone keeps their seat, place and wardrobe from the previous exit_state. time_skip / new_location = a declared cut; positions may reset."
                                },
                                "environment": {
                                    "type": "object",
                                    "description": "The places this scene cuts between. single: one place (places = [location]). complex: rooms of one building or vessel that people walk through. area: open places in sight of each other plus at most one interior people watch from or ride in (a cockpit and the seabed outside; an observation post and the beach); nobody changes place. crosscut: two or more places at one time, each with people of its own, nobody in two. route: streets people walk, run or drive along one after another, round a corner or straight on, with the rooms they leave or enter and the vehicle they drive.",
                                    "properties": {
                                        "kind": {"type": "string", "enum": ["single", "complex", "area", "crosscut", "route"]},
                                        "places": {"type": "array", "items": {"type": "string"}, "description": "Place reference names without a view suffix (a vehicle's outside as <Vehicle>-Exterior), location included."},
                                        "turns": {
                                            "type": "array",
                                            "description": "route only: its corners, one per pair of streets that meet. The far end of `from` meets the near end of `to`.",
                                            "items": {
                                                "type": "object",
                                                "properties": {
                                                    "from": {"type": "string", "description": "The street people come along, as in places."},
                                                    "to": {"type": "string", "description": "The street they go on into, as in places."},
                                                    "turn": {"type": "string", "enum": ["left", "right", "ahead"], "description": "Their own turn at the corner, as the text says it; ahead = straight on over a crossroad."}
                                                },
                                                "required": ["from", "to", "turn"],
                                                "additionalProperties": False
                                            }
                                        },
                                    },
                                    "required": ["kind", "places"],
                                    "additionalProperties": False
                                },
                                "detour": {
                                    "type": "string",
                                    "enum": ["none", *DETOURS],
                                    "description": "none for the story's present. flashback (an earlier time), foresight (a future: premonition, prophecy, plan played out) or vision (dream, fantasy, hallucination) for a scene that leaves it, in its own place and looks. The scene after a detour continues from the last present scene."
                                },
                                "detour_id": {
                                    "type": "string",
                                    "description": "A detour scene: the id of the BIBLE DETOURS entry it shows. '' for the story's present."
                                },
                                "cast_requests": {
                                    "type": "array",
                                    "description": "Who and what this scene features that has no reference card: an EPISODICS entry it is set in or that acts in it, or one the text names that neither list has. Empty when everything it features has a card.",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "name": {"type": "string", "description": "The EPISODICS ref_name; for one not listed, a kebab-case name in Latin letters ('Okinawa-Coast')."},
                                            "type": {"type": "string", "enum": ["Character", "Room", "Outdoor", "Vehicle", "Object"]},
                                            "quote": {"type": "string", "description": "The source sentence that shows it, verbatim."},
                                            "description": {"type": "string", "description": "One line on what it is, for casting: a person's role, sex and age ('Barista at the street coffee shop, male, young'); a place's kind and use; a thing's kind."},
                                            "reason": {"type": "string", "description": "Why the scene needs it: named in the text, or implied by what the quote shows ('buying a latte implies a barista')."}
                                        },
                                        "required": ["name", "type", "quote", "description", "reason"],
                                        "additionalProperties": False
                                    }
                                },
                                "setting": {
                                    "type": "string",
                                    "description": "This scene's world when it differs from the book's setting: era or year, place, technology, dress, rules of reality (e.g. 'Scottish Highlands, 1792: swords and flintlocks, plaid, no electric light'). '' for the book's own setting."
                                },
                                "entry_state": _SCENE_STATE,
                                "exit_state": _SCENE_STATE,
                                "background_activity": {
                                    "type": "object",
                                    "description": (
                                        "Background crowd/NPC life. REQUIRED for every scene — the LLM must make an explicit decision. "
                                        "Set density='none' for private/empty locations (apartment, interrogation room, abandoned warehouse, after-hours office). "
                                        "Set density to any other value for public/semi-public locations (bank office, café, restaurant, street, waiting room). "
                                        "When density≠'none': Pass 2 renders background figures in MS/WS panels; Pass 3 adds ambient motion layer."
                                    ),
                                    "properties": {
                                        "crowd_type": {
                                            "type": "string",
                                            "description": "Who populates the background. Empty string when density='none'. E.g. 'bank clerks at teller windows and customers filling out forms', 'café patrons at nearby tables, a waitress refilling coffee'."
                                        },
                                        "density": {
                                            "type": "string",
                                            "enum": ["none", "sparse", "moderate", "busy", "crowded"],
                                            "description": "none=private/empty location (no background extras); sparse=1–2 extras visible; moderate=3–5; busy=active crowd; crowded=packed."
                                        },
                                        "movement": {
                                            "type": "string",
                                            "description": "Ambient motion for Pass 3 motion_prompts. Empty string when density='none'. E.g. 'slow drift between counters, occasional document exchange, muted conversation'."
                                        },
                                        "focal_plane": {
                                            "type": "string",
                                            "description": "Depth and focus hint for Pass 2. Empty string when density='none'. E.g. 'mid-to-far ground, soft focus'."
                                        }
                                    },
                                    "required": ["crowd_type", "density", "movement", "focal_plane"],
                                    "additionalProperties": False
                                },
                            },
                            "required": ["scene_local_id", "location", "environment", "panel_count", "scene_instructions", "background_activity", "transition_in", "detour", "setting", "entry_state", "exit_state"],
                            "additionalProperties": False
                        }
                    },
                },
                "required": ["episode_id", "chapter_id", "episode_type", "pov_character", "location", "daytime", "raw_narrative", "rewritten_condensed_narrative", "scenes", "visual_continuity_rules", "active_questions"],
                "additionalProperties": False
            }
        }
    },
    "required": ["logline", "title", "characters", "episodes"],
    "additionalProperties": False
}

PANEL_STATE_SCHEMA = {
  "description": "State-driven panel architecture where motion_action is localized to actors and props.",
  "type": "object",
  "properties": {
    "place": {
      "type": "string",
      "description": "The place this panel is in: one of the scene's environment places, verbatim; the scene's location when it has one place."
    },
    "time_cut": {
      "type": "boolean",
      "description": "True when the cut into this panel skips time within the scene (the next act of a show, a later hour in the same place): people may stand elsewhere, or be gone, without a move. False for a continuous cut."
    },
    "storey": {
      "type": ["integer", "null"],
      "description": "In a stairwell only (STOREYS): the floor whose landing is at the foot of the flights shown, as the story counts floors; null elsewhere."
    },
    "gravity": {
      "type": "string",
      "enum": list(GRAVITIES),
      "description": "What the people of this panel feel (GRAVITY): normal everywhere but in orbit, a parabolic flight, a launch or a re-entry."
    },
    "actors": {
      "type": "array",
      "description": "Full roster of actors in the panel's place. Every actor present there must be listed, regardless of in_frame status.",
      "items": {
        "type": "object",
        "properties": {
          "name": { "type": "string" },
          "position": {
            "type": "string",
            "description": "Relative to location anchors (e.g., 'by the door') and/or other actors (e.g., '3ft behind Joe')."
          },
          "pose": { "type": "string" },
          "gaze_target": { "type": ["string", "null"] },
          "chest_direction": { "type": "string" },
          "head_direction": { "type": "string" },
          "motion_action": {
            "type": "string",
            "description": "The high-level action performed by this actor during this panel (e.g., 'Walks in')."
          },
          "parallel_action": {
            "type": "string",
            "description": "What this actor does in place while the shot is about someone else ('keeps her left hand on the flight lever, eyes on the radar'); drawn only when the camera frames them. Never a move or posture change: those belong to motion_action. Never still ('motionless', 'watches' alone): one small action in place. Empty for the panel's focus."
          },
          "in_frame": {
            "type": "boolean",
            "description": "Is this actor in the frame. Where code computes the camera from room anchors it derives this from geometry and must_show / must_hide; elsewhere (cars, aerial shots, places without anchors) this value stands."
          },
          "vehicle_position": {
            "type": "string",
            "enum": VEHICLE_POSITIONS,
            "description": (
                "Seat inside a vehicle; left/right are the vehicle's own sides facing the hood "
                "(the driver sits left in LHD cars). Required for every actor when the scene is inside or "
                "immediately adjacent to a vehicle; 'none' otherwise. One person per seat. "
                "Render prompts derive frame-left/right from this seat."
            )
          },
          "visual_ref": {
            "type": "string",
            "description": (
                "Ref slug to use for this actor in this panel. "
                "Use the base character name when no variation applies. "
                "Use a variation slug (e.g. 'Alisa-Gown') when a costume/context variant exists and applies. "
                "Must match an existing ref slug exactly (letters, digits, hyphens)."
            )
          }
        },
        "required": ["name", "position", "pose", "chest_direction", "motion_action", "in_frame", "gaze_target", "visual_ref", "vehicle_position"],
        "additionalProperties": False
      }
    },
    "props": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "name": { "type": "string" },
          "position": { "type": "string" },
          "prop_change": {
            "type": "string",
            "description": "Physical or state transformation of the object (e.g., 'empty after Jack poured wine')."
          },
          "parallel_action": {
            "type": "string",
            "description": "For a screen, device or vehicle that is not the focus: what it shows or does meanwhile ('the battleship silhouette, range 200 km', 'idling, wipers on'). Drawn only when it is in frame."
          },
          "state": {
            "type": "string",
            "enum": ["resting", "moving", "held", "worn", "open", "closed", ""],
            "description": "What the prop is doing in this panel: resting (lying, placed or parked at an anchor), moving (rolling, driving or carried along), held (in a hand), worn (on the body), open | closed (a door or gate); '' when none applies."
          },
          "speed_kmh": {
            "type": "number",
            "description": "A moving vehicle's speed; 0 or left out for anything else."
          }
        },
        "required": ["name", "position", "prop_change", "state"],
        "additionalProperties": False
      }
    },
    "must_show": {
      "type": "array",
      "items": {"type": "string"},
      "description": "Actor names the shot must include besides its focus (the focus is always framed). The camera is built on the focus and these people; anyone else its view catches is drawn too."
    },
    "must_hide": {
      "type": "array",
      "items": {"type": "string"},
      "description": "Actor names that must stay unseen in this panel (a reveal not made yet). Code turns the camera away from them or reports a conflict. Empty for most panels."
    },
    "complete_disposition": {
      "type": "string",
      "description": "Prose summary of spatial relationships for Pass 2 context. Must use named anchors from ROOM ANCHOR POINTS verbatim — no compass directions, no frame sides. Example: 'Jack stands at [entrance-door], body squared toward Jane who is backed against [panoramic-window-south], the [grey-textured-rug] between them.'"
    },
    "environment": {
      "type": "string",
      "description": "Atmospheric or environmental state (e.g., 'lights dimming', 'rain hitting window')."
    }
  },
  "required": ["place", "storey", "gravity", "actors", "props", "complete_disposition", "environment"],
  "additionalProperties": False
}

DRAMA_REQUIREMENTS_SCHEMA = {
  "description": "Narrative-driven cinematic instructions for framing and intent.",
  "type": "object",
  "properties": {
    "shot_scale": {
      "type": "string",
      "enum": ["WS", "MS", "MCU", "CU", "ECU", "Macro"],
      "description": "Standard framing distance."
    },
    "camera_angle": {
      "type": "string",
      "enum": ["Eye-level", "Low-angle", "High-angle", "Dutch-angle", "Bird's-eye", "Worm's-eye"],
      "description": "The vertical or tilted perspective to convey power or tension."
    },
    "composition_style": {
      "type": "string",
      "enum": ["Centered", "Rule-of-thirds", "Over-the-shoulder", "Leading-lines", "Symmetry", "Frame-within-a-frame"],
      "description": "Specific visual layout law to follow for Pass 2."
    },
    "focus_priority": {
      "type": "object",
      "properties": {
        "primary_target": { "type": "string", "description": "Main actor or prop." },
        "secondary_target": { "type": ["string", "null"], "description": "Background or reaction target for rack focus." },
        "focus_depth": { "type": "string", "enum": ["Shallow", "Deep", "Rack-focus"], "description": "Bokeh/DOF intent." }
      },
      "required": ["primary_target", "focus_depth"]
    },
    "movement_intent": {
      "type": "object",
      "properties": {
        "type": {
          "type": "string",
          "enum": ["Static", "Pan", "Tilt", "Dolly-in", "Dolly-out", "Truck", "Pedestal", "Handheld-shake"]
        },
        "target_trajectory": { "type": "string", "description": "e.g., 'Follow Jane's hand' or 'Reveal the door'." },
        "dynamic_speed": { "type": "string", "enum": ["Slow", "Standard", "Burst", "None"] }
      },
      "required": ["type"]
    },
    "narrative_vibe": {
      "type": "string",
      "description": "The emotional goal of the shot (e.g., 'Claustrophobic', 'Triumphant', 'Voyeuristic')."
    }
  },
  "required": [
    "shot_scale",
    "camera_angle",
    "composition_style",
    "focus_priority",
    "movement_intent"
  ],
  "additionalProperties": False
}

# Declared before the panels: Pass 1 commits to the turn before writing stubs.
SCENE_ARC_PROPERTIES = {
    "scene_logline": {"type": "string", "description": "One sentence: who wants what from whom, what stands in the way, and what has changed by the last panel (win, loss, transformation or stalemate). E.g. 'Kerk pushes Dzhukich to send the fleet; the admiral stalls and keeps the decision.'"},
    "turn_panel": {"type": "integer", "description": "panel_index where the scene turns (the crack, the reveal, the reversal)."},
}


SCENE_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "scene_id": {"type": "integer"},
                    "location": {"type": "string"},
                    "pre_action_description": {"type": "string"},
                    "camera_master": {"type": "string", "description": "Master camera setup for the entire scene: dominant lens (mm), angle, primary lighting condition. All panels share this baseline — explicit deviations stated in lights_and_camera."},
                    "lighting_master": {"type": "string", "description": "Master lighting blueprint for the scene: key light direction/color/quality, fill ratio, visible practicals. All panels inherit this lighting DNA."},
                    "panels": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "panel_index": {"type": "integer"},
                                "visual_start": {"type": "string", "description": "Still-frame at the exact moment before motion begins. SPATIAL LANGUAGE: frame positions/gaze use frame-left/frame-right (viewer's perspective); body parts use possessive anatomical ('his left hand', 'her right shoulder'). Never bare 'left'/'right' for spatial positions."},
                                "visual_end": {"type": "string", "description": "Still-frame of the NEW UNSTABLE STATE at clip end. Same spatial language as visual_start: frame-left/frame-right for positions; possessive anatomical for body parts."},
                                "motion_intent": {"type": "string", "description": "WHY the character is physically moving in this clip — their goal or intention in one sentence. motion_prompt is HOW; motion_intent is WHY. Declare the intent before writing motion_prompt: without a goal the model fills time with held poses and dead gestures. E.g. 'Pavel deflects blame to escape accountability', 'Sofya catalogs his weakness as a future weapon', 'Alisa crosses the room to reclaim the document before he reads it'."},
                                "motion_action": {"type": "string", "description": "High-level motion description, motion_action is WHAT happens here, what actors do. E.g. 'Jane walks towards the coffee table, shuts the laptop and says her like', 'Jack stands up and shakes hands with Jim, who just entered'."},
                                "motion_prompt": {"type": "string", "description": "Timestamped physical motion arc (~6s). SPATIAL LANGUAGE: lateral movement uses 'toward frame-left'/'toward frame-right' for composition descriptions; body parts use possessive anatomical ('his left hand'). Never bare 'left'/'right' for spatial positions. CHARACTER MOVEMENT uses world-space destinations — 'toward [person/door/window/furniture]', 'retreating to the entrance', 'crossing to the coffee table' — NEVER 'toward camera' or 'away from camera'. Camera tracks the character; camera behavior (dolly, zoom, pan, track) belongs in lights_and_camera."},
                                "lights_and_camera": {"type": "string", "description": "Camera setup and lighting for this panel: shot scale (ECU/CU/MS/WIDE), camera angle, lens, lighting conditions, deviations from scene camera_master/lighting_master. When a character moves significantly in motion_prompt, state camera tracking here — e.g. 'camera tracks her as she crosses to the sofa, maintaining MS framing' or 'crash-zoom to ECU at moment of contact'. motion_prompt states where characters go; lights_and_camera states how the camera follows."},
                                "dialogue": {"type": "string", "description": f"Dialogue line, in {_LANG}, add names and male/female indicators. E.g. 'Alice (old female): What a lovely cityscape here'. David (male kid): I know."},
                                "voiceover": {"type": "string", "description": f"Off-screen narration / inner monologue text only, in {_LANG}. No voice/gender prefix — those go in voiceover_settings. Reveals subtext the viewer CANNOT see (fear, memory, desire). Never describes what is visually obvious. Must not overlap dialogue — use timestamps if needed, e.g. 'at 2.0s, after Alice finishes: Damn it!'"},
                                "voiceover_settings": {"type": "object", "description": "TTS voice parameters for this panel's voiceover. Required whenever voiceover is non-empty; use empty object {} when voiceover is empty.", "properties": {"gender": {"type": "string", "description": "Voice gender: 'male' or 'female'"}, "actor": {"type": "string", "description": "Character name whose inner voice this is, e.g. 'Pavel'"}, "age": {"type": "string", "description": "Approximate age as a string, e.g. '23', '45'"}, "tone": {"type": "string", "description": "Comma-separated emotional/delivery descriptors, e.g. 'scared, confused', 'cold, commanding', 'breathless, urgent', 'bitter, exhausted'"}}, "required": ["gender", "actor", "age", "tone"]},
                                "voiceover_timing": {
                                    "type": "string",
                                    "description": (
                                        "When to play the voiceover relative to dialogue. "
                                        "Required when both voiceover and dialogue are non-empty. "
                                        "Values: 'before_dialogue' | 'after_dialogue' | 'under_dialogue' (low VO mix) | 'during_silence'."
                                    )
                                },
                                "emotional_beat": {"type": "string", "description": "Dominant emotion of this panel (single word): tension, revelation, grief, desire, defiance, dread, relief, rage, longing, shock, shame, triumph"},
                                "hook_type": {"type": "string", "description": "Panel role, one value from the HOOK TYPES of the prompt (subtypes after a slash, e.g. cold_open/revelation); none when the panel has no role."},
                                "text_safe_composition": {"type": "boolean", "description": "True when key subjects (faces, hands, action) are composed in the middle 65% of frame height, leaving top 15% and bottom 20% clear for subtitle overlays."},
                                "panel_type": {"type": "string", "description": "Always 'narrative'. Every panel shows characters in action — no faceless atmosphere-only shots."},
                                "transition_to_next": {"type": "string", "description": "Edit cut technique to the next panel: match_cut (cut on matching shape/motion — visual_end of this panel mirrors visual_start of next), jump_cut (jarring deliberate cut for pace — allows duration 2–3s), smash_cut (sudden silence-to-action or reverse), j_cut (next panel audio begins audibly in the final 1–2s of this panel — note in sound_design), hard_cut (standard clean cut, default)."},
                                "sound_design": {"type": "string", "description": "Sonic atmosphere cue for this panel, independent of dialogue/voiceover. Required for every panel. E.g.: 'silence', 'ambient hum', 'pin-drop silence building to heartbeat at 5s', 'bass drop on cut', 'amplified footstep at 2s', 'J-cut: rain ambient from next scene starts at 5s', 'glass crack at 4s then silence'."},
                                "caption": {"type": "string"},
                                "duration": {"type": "integer"},
                                "references": {"type": "array", "items": {"type": "string"}},
                                "location_references": {"type": "array", "items": {"type": "string"}, "description": "Location/environment reference names visible in this panel. Use the specific view ref that matches the camera angle: for rooms use '{Room-Name}-View-From-Entrance' (camera at door looking in) or '{Room-Name}-View-To-Entrance' (camera at far end looking toward door); for vehicles use '{Vehicle-Name}-Exterior', '{Vehicle-Name}-Interior-From-Entrance', or '{Vehicle-Name}-Interior-To-Entrance'. Names must exactly match existing refs or rendering will skip them."},
                                "location_variations": LOCATION_VARIATIONS_SCHEMA,
                                "composite": COMPOSITE_SCHEMA,
                                "visual_disposition": {"type": "string", "description": "Spatial anchor binding: each character pinned to a named zone/object by landmark references. Computed by code for placed panels (room_blocking.world_disposition); else from Pass 1B. Injected into the image prompt when the panel has no blocking block."},
                                "state": PANEL_STATE_SCHEMA,
                                "drama_requirements": DRAMA_REQUIREMENTS_SCHEMA,
                                "camera_position": {"type": "string", "description": "Spatial anchor binding for camera position, based on state and drama_requirements"},
                                "camera_side": {"type": "string", "enum": ["front", "profile", "rear", "any"], "description": "Pass 1B's: what the camera sees of the focus person; blocking reads it before camera_position wording."},
                                "camera_anchor": {"type": "string", "description": "Pass 1B's: the ROOM ANCHOR id the camera stands at, or empty."},
                                "vehicle_shot": {"type": "string", "description": VEHICLE_SHOT_DESCRIPTION},
                            },
                            "required": ["panel_index", "motion_intent", "visual_start", "visual_end", "motion_prompt", "lights_and_camera", "dialogue", "voiceover", "voiceover_settings", "emotional_beat", "hook_type", "text_safe_composition", "panel_type", "transition_to_next", "sound_design", "caption", "duration", "references", "location_references", "motion_action"]
                        }
                    },
                    **SCENE_ARC_PROPERTIES,
                },
                "required": ["scene_id", "location", "panels", "scene_logline", "turn_panel"]
            }
        }
    },
    "required": ["scenes"]
}

# ---------------------------------------------------------------------------
# 4-Pass schemas
# ---------------------------------------------------------------------------

_VOICEOVER_SETTINGS_SCHEMA = SCENE_SCHEMA["properties"]["scenes"]["items"]["properties"]["panels"]["items"]["properties"]["voiceover_settings"]

PASS1_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "description": "Exactly one item: the TARGET SCENE. Close the array after it.",
            "minItems": 1,
            "maxItems": 1,
            "items": {
                "type": "object",
                "properties": {
                    "scene_id": {"type": "integer"},
                    **SCENE_ARC_PROPERTIES,
                    "panels": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "panel_index": {"type": "integer"},
                                "hook_type": {"type": "string", "description": "Panel role, one value from the HOOK TYPES of the prompt (subtypes after a slash, e.g. cold_open/revelation); none when the panel has no role."},
                                "duration": {"type": "integer", "description": "Seconds, 2 to 15: as long as the panel's beats take, about one change every 2–3 s; cold_open, verbal_hook and pivot ≤4."},
                                "scale": {"type": "string", "enum": ["WS", "MS", "MCU", "CU", "ECU", "Macro"], "description": "Shot scale that best serves this panel's dramatic intent."},
                                "motion_intent": {"type": "string", "description": "WHY the primary character is acting — their goal, not the action. E.g. 'Pavel deflects blame to avoid accountability'."},
                                "dialogue_seed": {"type": "string", "description": "Raw starter for dialogue or voiceover, within the style's words per line, expanded in Pass 3. Empty string for silent panels."},
                                "drama_requirements": DRAMA_REQUIREMENTS_SCHEMA,
                            },
                            "required": ["panel_index", "hook_type", "duration", "scale", "motion_intent", "dialogue_seed", "drama_requirements"],
                            "additionalProperties": False
                        }
                    }
                },
                "required": ["scene_id", "scene_logline", "turn_panel", "panels"],
                "additionalProperties": False
            }
        }
    },
    "required": ["scenes"]
}

PASS1A_SCHEMA = {
    "type": "object",
    "properties": {
        "panels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "panel_index": {"type": "integer"},
                    "state": PANEL_STATE_SCHEMA,
                    "motion_action": {"type": "string", "description": "Scene-level summary of all actor actions in this panel. E.g. 'Jane walks to the sofa; Jack stands and crosses his arms'."},
                },
                "required": ["panel_index", "state", "motion_action"],
                "additionalProperties": False
            }
        }
    },
    "required": ["panels"]
}

PASS1B_SCHEMA = {
    "type": "object",
    "properties": {
        "panels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "panel_index": {"type": "integer"},
                    "camera_position": {"type": "string", "description": "The requested view in words: the ROOM ANCHOR id the camera stands at and what the frame shows from that side ('near entrance-door, Kerk from behind with the screen beyond him'). Code computes the view, camera position, height and lens; never coordinates or a lens."},
                    "camera_side": {"type": "string", "enum": ["front", "profile", "rear", "any"], "description": "What the camera sees of the focus person: front (face/chest), profile (side), rear (back, from behind), any when no side is requested. Code reads this before camera_position wording."},
                    "camera_anchor": {"type": "string", "description": "The ROOM ANCHOR id the camera stands at (same anchor camera_position names), or empty string when none. Never the subject's own anchor or the landmark the lens looks toward."},
                    "placements": {
                        "type": "array",
                        "description": "One per actor in state.actors; code resolves these to coordinates.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "character": {"type": "string"},
                                "anchor": {"type": "string", "description": "Object or zone id verbatim from ROOM ANCHOR POINTS; empty when target is set."},
                                "relation": {"type": "string", "enum": ["at", "on", "in-front-of", "behind", "left-of", "right-of", "beside"]},
                                "target": {"type": "string", "description": "Another actor's name when placed relative to a person, else empty."},
                                "distance_m": {"type": "number", "description": "Metres from the anchor/target edge; 'on' stairs, a ramp or a ladder: metres climbed from its foot; 0 = default spacing."},
                                "height_m": {"type": "number", "description": "Metres of the feet (a swimmer's body) above the ground with nothing under them: airborne, swimming, on a rope, in a tree. Weightless: how high they float over the floor. 0 on any floor, furniture, stairs, ladder, rock or deck, strapped in a seat, and at a window up a facade: code knows those heights."},
                                "posture": {"type": "string", "enum": ["standing", "seated", "lying", "kneeling", "crouching", "crawling"], "description": "As the panel starts: whoever falls during it is not lying yet."},
                            },
                            "required": ["character", "anchor", "relation", "target", "distance_m", "height_m", "posture"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["panel_index", "camera_position", "camera_side", "camera_anchor", "placements"],
                "additionalProperties": False
            }
        }
    },
    "required": ["panels"]
}

PASS2_SCHEMA = {
    "type": "object",
    "properties": {
        "camera_master": {"type": "string", "description": "Dominant lens (mm), angle bias, primary lighting condition shared by ALL panels as baseline. One sentence. Example: '85mm CU bias, eye-level, harsh midday daylight from panoramic windows, deep shadows on the image-right wall.'"},
        "lighting_master": {"type": "string", "description": "Key light direction/color/quality, fill ratio, visible practicals. All panels inherit this. Inventing a new time-of-day or light source not in visual_continuity_rules is a HARD FAILURE. One sentence."},
        "panels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "panel_index": {"type": "integer"},
                    "visual_start": {"type": "string", "description": "Freeze-frame JUST BEFORE motion begins — the action has NOT started yet. State projected through camera — 70+ words. Frame positions use frame-left/frame-right; body parts use possessive anatomical ('his left hand')."},
                    "visual_end": {"type": "string", "description": "New unstable state after action — 70+ words. Same spatial language as visual_start."},
                    "lights_and_camera": {"type": "string", "description": "Shot scale, angle, lens, lighting. State camera tracking when character moves significantly."},
                    "references": {"type": "array", "items": {"type": "string"}, "description": "Character/prop reference slugs physically visible in this panel only."},
                    "location_references": {"type": "array", "items": {"type": "string"}, "description": "Location view ref slug(s) matching camera angle. Rooms have 10 views — select by camera_x/camera_y: y≤0.20→View-From-Entrance, y≥0.80→View-To-Entrance, x≤0.20→View-From-Left-Wall, x≥0.80→View-From-Right-Wall, center→View-Center-To-Far, View-Center-To-Entrance, View-Center-To-Left or View-Center-To-Right (the wall behind the subjects); special: View-By-Far-Wall (1m from far wall, silhouette shots), View-By-Entrance (1m from entrance, door fills frame). Use only slugs that appear in ROOM ANCHOR POINTS."},
                    "location_variations": LOCATION_VARIATIONS_SCHEMA,
                    "composite": COMPOSITE_SCHEMA,
                    "camera_position": {"type": "string", "description": "Where camera is placed relative to room anchors (textual landmark name)."},
                    "vehicle_shot": {"type": "string", "description": VEHICLE_SHOT_DESCRIPTION},
                    "camera_x": {"type": "number", "description": "Camera X in room anchor space [0,1]: 0=image-left wall, 1=image-right wall."},
                    "camera_y": {"type": "number", "description": "Camera Y in room anchor space [0,1]: 0=entrance wall, 1=far wall."},
                    "camera_z": {"type": "number", "description": "Camera height Z [0,1]: 0=floor, 1=ceiling. Typical: 0.18=ground, 0.30=waist, 0.55=eye-level standing, 0.80=overhead crane."},
                    "text_safe_composition": {"type": "boolean", "description": "True when key subjects are in middle 65% of frame height."},
                    "shots": {
                        "type": "array",
                        "description": (
                            "OPTIONAL. Only when this panel contains MORE THAN ONE "
                            "shot. Today's video models can hold several shots in "
                            "one generation (Seedance 2.0 multi-shot; Grok reference "
                            "mode up to 10 s), so a panel may describe a short "
                            "sequence instead of one shot. Each entry: {scale, "
                            "duration, description, camera}. The listed durations "
                            "must sum to the panel duration. Leave EMPTY for a "
                            "normal single-shot panel - that is the default and "
                            "the safe choice."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "scale": {"type": "string", "description": "ECU | CU | MS | MCU | WS"},
                                "duration": {"type": "number", "description": "Seconds for this shot."},
                                "description": {"type": "string", "description": "What happens in this shot, in one or two sentences. Must be independently filmable - the model will cut between shots."},
                                "camera": {"type": "string", "description": "Camera behaviour for this shot only. Empty string for a locked-off shot."},
                            },
                            "required": ["scale", "duration", "description"],
                        },
                    },
                    "panel_type": {"type": "string", "description": "Always 'narrative'."},
                },
                "required": ["panel_index", "visual_start", "visual_end", "lights_and_camera", "references", "location_references", "text_safe_composition", "panel_type"],
            }
        }
    },
    "required": ["panels", "camera_master", "lighting_master"]
}

PASS3_SCHEMA = {
    "type": "object",
    "properties": {
        "panels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "panel_index": {"type": "integer"},
                    "motion_prompt": {"type": "string", "description": "Timestamped physical motion arc, 100+ words. World-space destinations only — never 'toward camera'."},
                    "dialogue": {"type": "string", "description": f"Spoken line in {_LANG}, within the style's words per line. Include speaker name/gender prefix, marked off-screen when the shot does not show the speaker: 'Voice (male, off-screen, from the roof): …'."},
                    "voiceover": {"type": "string", "description": f"Inner monologue in {_LANG}. 4–5 words for pivot panels. No voice prefix."},
                    "voiceover_settings": _VOICEOVER_SETTINGS_SCHEMA,
                    "voiceover_timing": {"type": "string", "description": "before_dialogue | after_dialogue | under_dialogue | during_silence. Required when both voiceover and dialogue are non-empty."},
                    "emotional_beat": {"type": "string", "description": "Dominant visible emotion at visual_end: triumph|rage|shame|defiance|dread|shock|confrontation|revelation|tension|grief|desire"},
                    "hook_type": {"type": "string", "description": "May refine Pass 1 hook_type based on final motion/audio shape."},
                    "transition_to_next": {"type": "string", "description": "match_cut | jump_cut | smash_cut | j_cut | hard_cut"},
                    "sound_design": {"type": "string"},
                    "caption": {"type": "string", "description": "≤40 chars. Hook, not summary — subtext or open question."},
                    "duration": {"type": "integer"},
                },
                "required": ["panel_index", "motion_prompt", "dialogue", "voiceover", "voiceover_settings", "emotional_beat", "hook_type", "transition_to_next", "sound_design", "caption", "duration"],
            }
        }
    },
    "required": ["panels"]
}

TERRAIN_SCHEMA = {
    "type": "object",
    "properties": {"places": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"}, "ground": {"type": "boolean"},
                       "medium": {"type": "string", "enum": ["air", "water", "vacuum"]}},
        "required": ["name", "ground", "medium"]}}},
    "required": ["places"],
}

CHARACTER_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Name of the reference. Avoid punctuation, quotes and parenthesis, use only letters, digits and hyphens."},
            "logline_subject_info": {"type": "string", "description": "One-sentence semantic description of who/what this is in the story (role, relationship, function). Used to deduplicate refs across runs — must be unique enough to distinguish from similarly-named entities."},
            "visual_desc": {"type": "string", "description": "verbose detailed description for the reference image generation"},
            "type": {"type": "string", "description": "Character, location, object, interface, room, vehicle, outdoor"},
            "video_visual_desc": {"type": "string", "description": "Concise visual description for scene context injection. Must preserve: physical build, clothing, face, and — for characters — every carried or worn item visual_desc has, with its placement (scenes reach for it there). Adds nothing visual_desc lacks."},
            "voice": {"type": "string", "description": "Characters only: one line, the same in every clip — gender, age, timbre, pitch, pace, accent. E.g. 'male, ~50, low gravelly baritone, slow clipped delivery'. Empty for other refs."},
            "behavioral_signature": {"type": "string", "description": "How this character behaves under pressure: their default power move, deflection strategy, and involuntary tells WITH their triggers (a tic is usable acting data only when the trigger is named). End with the mask/crack clause: 'However, when <X> — the visible change' — the crack that shows through the held mask. Observable body behavior only (no inner monologue). Together with physical_vocabulary keep it within 60 words. Used by the scene generator for motion_intent and dialogue subtext, and by the video prompt's ACTING block. Leave empty for location/room/vehicle/object refs. E.g. 'Under pressure: retreats to bureaucratic procedure — cites rules, demands paperwork. Power move: silence and stillness while the other person fills the void. Tell: touches left cuff link whenever numbers are questioned. However, when cornered by rank — the bureaucratic patience cracks into a clipped, faster cadence and he grips the desk edge.'"},
            "physical_vocabulary": {"type": "string", "description": "How this character habitually occupies space and moves — their physical signature used by the scene generator for blocking and by the video prompt's ACTING block. Include a NAMED GAIT (one recognizable walk with its rhythm/speed — e.g. 'priest-quick shuffle', 'officer's unhurried parade step') and the SOFTENING TARGET (what the sharpness of movement gives way to when they relax — e.g. 'the parade step melts into a flat heel-first walk at home'). Observable body behavior only. Together with behavioral_signature keep it within 60 words. Leave empty for location/room/vehicle/object refs. E.g. 'Never sits during confrontation — paces or leans against a surface, closing distance deliberately by 20cm. Named gait: unhurried parade step, heel strikes audible. Softening target: at home the parade step melts into a flat heel-first walk. Hands always visible and deliberately still.'"},
            "headcount": {"type": "integer", "description": "Characters only: how many people this ref is. 1 for a person; a group (a gang, the police, three children): how many it draws."},
            "style_reference": {"type": "string", "description": "Name of the existing or new reference, for details consistency. E.g. for view to entrance, use view from entrance."},
            "variations": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Variation ref names for this character — different outfits or context-specific appearances. "
                    "E.g. ['Alisa-Jeans', 'Alisa-Gown', 'Alisa-Bathrobe']. "
                    "Populate for the PRIMARY character ref only. Leave empty for variation refs, locations, and objects."
                )
            },
            "character_ref": {
                "type": "string",
                "description": (
                    "Parent character ref name this entry is a variation of. "
                    "E.g. 'Alisa' for 'Alisa-Gown'. Empty for primary refs, locations, and objects."
                )
            },
            "ground": {"type": "boolean", "description": "Outdoor places only: false when nobody can stand there — open sky, open space, open water with no bottom in reach. True otherwise."},
            "medium": {"type": "string", "enum": ["air", "water", "vacuum"], "description": "Outdoor places only: what fills the place — air; water (under water); vacuum (space, an airless moon or asteroid)."},
            "context": {
                "type": "string",
                "description": (
                    "When this variation applies — scene context trigger. "
                    "E.g. 'Evening formal event, theater, dress code required'. "
                    "Used by Pass 1A to select visual_ref per panel. Empty for primary refs."
                )
            },
        },
        "required": ["name", "logline_subject_info", "visual_desc", "type", "style_reference", "video_visual_desc"]
    }
}

ROOM_VOCABULARY_SCHEMA = {
    "type": "object",
    "properties": {
        "named_positions": {
            "type": "array",
            "description": (
                "Every named character position and shared landmark in the room. "
                "Each entry becomes a stable anchor label used verbatim across all views."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "kebab-case anchor label, e.g. 'amanda-desk'"},
                    "kind": {
                        "type": "string",
                        "enum": ["object", "zone", "room-wide"],
                        "description": (
                            "object: furniture, fixture, opening or prop with a footprint; zone: a standing spot "
                            "or open floor; room-wide: the room as a whole, its size, light or atmosphere — "
                            "nothing to place."
                        ),
                    },
                    "description": {
                        "type": "string",
                        "description": (
                            "Full placement spec: furniture type, exact location in room, orientation, "
                            "and items on/near it. View-neutral — no image-left/right references."
                        ),
                    },
                },
                "required": ["id", "kind", "description"],
            },
        },
    },
    "required": ["named_positions"],
}

ROOM_DETAIL_SCHEMA = {
    "type": "object",
    "properties": {
        "enriched_visual_desc": {
            "type": "string",
            "description": (
                "Rewritten visual_desc for this single camera view. Incorporates all named positions "
                "and equipment from the shared vocabulary. Preserves the camera angle of this view."
            ),
        },
    },
    "required": ["enriched_visual_desc"],
}

_CRITIQUE_ISSUES = {
    "type": "array",
    "items": {"type": "string"},
    "description": (
        "Every defect found, one per entry, naming the element and the fix. "
        "Empty when nothing is wrong."
    ),
}

STREET_VOCABULARY_SCHEMA = {
    "type": "object",
    "properties": {
        "length_m": {"type": "number", "description": "Metres the place runs from its near end, behind the "
                                                       "View-Primary camera, to its far end."},
        "named_positions": {
            "type": "array",
            "description": "Every building, landmark and standing spot of the outdoor place; ids are used verbatim "
                           "by its anchors and every view.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "kebab-case; a building's ends in -facade"},
                    "kind": {"type": "string", "enum": ["object", "zone", "room-wide"]},
                    "side": {"type": "string", "enum": ["left", "right", "far", "near", "middle", "none"],
                             "description": "Where it stands as the View-Primary camera sees the place: the left or "
                                            "right side, the far end, the near end behind the camera, the middle "
                                            "(the roadway, the open ground), none for a room-wide entry."},
                    "frontage_m": {"type": "number", "description": "A building, or the crossroad: its metres along the street."},
                    "width_m": {"type": "number", "description": "A street ground strip (roadway, sidewalk or curb): "
                                                                    "its metres across the street."},
                    "height_m": {"type": "number", "description": "Metres from the ground to its top."},
                    "description": {"type": "string", "description": "What it is, how far from the near end, its "
                                                                     "look; no image-left/right."},
                },
                "required": ["id", "kind", "side", "description"],
            },
        },
    },
    "required": ["length_m", "named_positions"],
}

ROOM_VOCABULARY_CRITIQUE_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": _CRITIQUE_ISSUES,
        "named_positions": {
            **ROOM_VOCABULARY_SCHEMA["properties"]["named_positions"],
            "description": "The corrected vocabulary (unchanged entries copied verbatim).",
        },
    },
    "required": ["issues", "named_positions"],
}

ROOM_DETAIL_CRITIQUE_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": _CRITIQUE_ISSUES,
        "revised_visual_desc": {
            "type": "string",
            "description": "The corrected view description; the draft verbatim when issues is empty.",
        },
    },
    "required": ["issues", "revised_visual_desc"],
}

BIBLE_FACT_KINDS = ["appearance", "wardrobe", "carried", "fixture", "furniture", "prop",
                    "layout", "condition", "light"]
BIBLE_ENTITY_TYPES = ["Character", "Room", "Vehicle", "Outdoor", "Object"]

_BIBLE_ENTITIES = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "ref_name": {"type": "string", "description": "Title-Case-Kebab name; proper names in the text's own script, nominative, the rest English, e.g. 'Detective-Office', 'Иван-Петров', 'Петров-House-Kitchen'."},
            "names": {"type": "array", "items": {"type": "string"}, "description": "Every name the fragment uses for it, verbatim."},
            "type": {"type": "string", "enum": BIBLE_ENTITY_TYPES},
            "role": {"type": "string", "description": "One sentence: who/what it is in the story."},
            "facts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": BIBLE_FACT_KINDS},
                        "fact": {"type": "string", "description": "The visual fact in English, with where it is."},
                        "quote": {"type": "string", "description": "Shortest verbatim span of the fragment the fact rests on."},
                        "explicit": {"type": "boolean", "description": "true when the quote states it; false when deduced."},
                    },
                    "required": ["kind", "fact", "quote", "explicit"],
                },
            },
        },
        "required": ["ref_name", "names", "type", "role", "facts"],
    },
}

BIBLE_CHUNK_SCHEMA = {
    "type": "object",
    "properties": {
        "time": {
            "type": "object",
            "properties": {
                "cues": {"type": "array", "items": {"type": "string"}, "description": "Verbatim time phrases."},
                "label": {"type": "string", "description": "When this is relative to the story so far."},
                **{k: {"type": "string"} for k in ("season", "month", "time_of_day", "weather")},
                "detour": {"type": "string", "enum": ["none", *DETOURS]},
                "setting": {"type": "string", "description": "Its world when it differs from the book's setting: era or year, place, technology, dress, rules of reality ('Los Angeles, 2029: machine war, ruins, plasma rifles'); '' for the book's own."},
            },
            "required": ["cues", "label", "season", "month", "time_of_day", "weather", "detour", "setting"],
        },
        "detours": {
            "type": "array",
            "description": "Passages inside the fragment shown as events outside the story's present: an earlier time, a future, a dream or vision; and each jump forward of a day or more. [] when none.",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": [*DETOURS, TIME_JUMP]},
                    "starts_at": {"type": "string", "description": "Verbatim first words of the passage (5-10 words)."},
                    "ends_at": {"type": "string", "description": "Verbatim last words of the passage (5-10 words); '' for a time jump."},
                    "cues": {"type": "array", "items": {"type": "string"}, "description": "Verbatim time phrases."},
                    "label": {"type": "string", "description": "When it happens, e.g. 'flashback: childhood', 'foresight: 2029', 'some months later'."},
                    **{k: {"type": "string"} for k in ("season", "month", "time_of_day", "weather")},
                    "setting": {"type": "string", "description": "Its world when it differs from the book's setting: era or year, place, technology, dress, rules of reality ('Los Angeles, 2029: machine war, ruins, plasma rifles'); '' for the book's own."},
                },
                "required": ["kind", "starts_at", "ends_at", "cues", "label", "season", "month", "time_of_day", "weather",
                             "setting"],
            },
        },
        "entities": _BIBLE_ENTITIES,
    },
    "required": ["time", "detours", "entities"],
}

BIBLE_GLEAN_SCHEMA = {
    "type": "object",
    "properties": {"entities": _BIBLE_ENTITIES},
    "required": ["entities"],
}

BIBLE_TIMELINE_SCHEMA = {
    "type": "object",
    "properties": {
        "periods": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "T01, T02, ..."},
                    "order": {"type": "number", "description": "Story-time position; fractional inserts between known ones."},
                    "label": {"type": "string", "description": "e.g. 'Day 3, evening', 'Week 2, Tuesday', 'Flashback: summer 1975'."},
                    **{k: {"type": "string"} for k in ("season", "month", "weather")},
                    "detour": {"type": "string", "enum": ["none", *DETOURS]},
                    "setting": {"type": "string", "description": "Its world when it differs from the book's setting: era or year, place, technology, dress, rules of reality ('Los Angeles, 2029: machine war, ruins, plasma rifles'); '' for the book's own."},
                },
                "required": ["id", "order", "label", "season", "month", "weather", "detour", "setting"],
            },
        },
        "chunks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"chunk": {"type": "string"}, "period": {"type": "string"}},
                "required": ["chunk", "period"],
            },
        },
    },
    "required": ["periods", "chunks"],
}

BIBLE_RESOLVE_SCHEMA = {
    "type": "object",
    "properties": {
        "merges": {
            "type": "array",
            "description": "Only groups of two or more keys that denote the same entity.",
            "items": {
                "type": "object",
                "properties": {
                    "ref_name": {"type": "string", "description": "Canonical Title-Case-Kebab name; proper names in the text's own script, nominative, the rest English."},
                    "keys": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["ref_name", "keys"],
            },
        },
        "names": {
            "type": "array",
            "description": "Keys whose name is not a production name yet, with the production name.",
            "items": {
                "type": "object",
                "properties": {"key": {"type": "string"},
                               "ref_name": {"type": "string", "description": "Title-Case-Kebab; common words in English, proper names as the text writes them."}},
                "required": ["key", "ref_name"],
            },
        },
    },
    "required": ["merges", "names"],
}

_REFS = {"type": "array", "items": {"type": "string"}, "description": "Reference ids (s01e002#003/7) this rests on."}

BIBLE_ENRICH_SCHEMA = {
    "type": "object",
    "properties": {
        "visual_desc": {"type": "string", "description": "Full English base description at first appearance with every permanent feature."},
        "features": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "kebab-case, e.g. 'wall-safe'."},
                    "description": {"type": "string", "description": "What it is, material/colour, and where (wall, side, next to what)."},
                    "applies_from": {"type": "string", "description": "Period id from which it must be drawn."},
                    "until": {"type": "string", "description": "Period id from which it is gone; empty when never."},
                    "source": {"type": "string", "enum": ["stated", "inferred"]},
                    "reason": {"type": "string", "description": "For inferred: the references it rests on. Else empty."},
                    "refs": _REFS,
                },
                "required": ["id", "description", "applies_from", "until", "source", "reason", "refs"],
            },
        },
        "variants": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "kebab-case, e.g. 'brown-coat', 'after-fire'."},
                    "variance": {"type": "string", "description": "What differs from the base description."},
                    "time_context": {
                        "type": "object",
                        "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
                        "required": ["from", "to"],
                    },
                    "context": {"type": "string", "description": "When/where it applies (outdoors, at the ball, after the fight)."},
                    "description": {"type": "string", "description": "Full standalone English description for an image model."},
                    "refs": _REFS,
                },
                "required": ["label", "variance", "time_context", "context", "description", "refs"],
            },
        },
        "conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"description": {"type": "string"}, "refs": _REFS},
                "required": ["description", "refs"],
            },
        },
    },
    "required": ["visual_desc", "features", "variants", "conflicts"],
}

COMPLEX_KINDS = ("building", "apartment", "house", "office", "ship", "spaceship", "station", "estate", "other")

BIBLE_GANG_SCHEMA = {
    "type": "object",
    "properties": {
        "gangs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "keys": {"type": "array", "items": {"type": "string"}, "description": "Rows that are the group, its main row first."},
                    "size": {"type": "integer", "description": "How many people it has."},
                    "members": {
                        "type": "array",
                        "description": "The leader first.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "key": {"type": "string", "description": "The member's own row; '' for one without."},
                                "nickname": {"type": "string", "description": "One word, no common noun or adjective; '' for one with a row."},
                                "role": {"type": "string"},
                                "look": {"type": "string", "description": "Age, build, hair, clothes, one mark."},
                            },
                            "required": ["key", "nickname", "role", "look"],
                        },
                    },
                },
                "required": ["keys", "size", "members"],
            },
        },
    },
    "required": ["gangs"],
}

BIBLE_COMPLEX_SCHEMA = {
    "type": "object",
    "properties": {
        "complexes": {
            "type": "array",
            "description": "Groups of places that are parts of ONE physical structure or vessel.",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Title-Case-Kebab name of the structure (Nerazrushimyy, Petrov-Apartment)."},
                    "kind": {"type": "string", "enum": list(COMPLEX_KINDS)},
                    "members": {"type": "array", "items": {"type": "string"}, "description": "Place keys, as listed."},
                    "design": {"type": "string", "description": "The shared look: era, architecture, materials, palette, lighting fixtures, signage, wear; a building's outer size and outside doors, once; cites member keys in brackets."},
                    "seen_from": {"type": "array", "items": {"type": "string"}, "description": "Keys of places outside the group that show this structure."},
                },
                "required": ["name", "kind", "members", "design"],
            },
        },
        "duplicates": {
            "type": "array",
            "description": "Two or more keys that are one and the same place.",
            "items": {
                "type": "object",
                "properties": {"keys": {"type": "array", "items": {"type": "string"}}, "reason": {"type": "string"}},
                "required": ["keys", "reason"],
            },
        },
    },
    "required": ["complexes", "duplicates"],
}

BIBLE_SETUP_BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string", "description": "The note's FRAGMENT id."},
                               "entities": BIBLE_CHUNK_SCHEMA["properties"]["entities"]},
                "required": ["id", "entities"],
            },
        },
    },
    "required": ["notes"],
}

BIBLE_ENRICH_BATCH_SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"key": {"type": "string", "description": "The entity's key from its ENTITY line."},
                               **BIBLE_ENRICH_SCHEMA["properties"]},
                "required": ["key", *BIBLE_ENRICH_SCHEMA["required"]],
            },
        },
    },
    "required": ["entities"],
}

ENRICHMENT_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Exact name matching an existing reference (letters, digits, hyphens only)."},
            "visual_desc_additions": {"type": "string", "description": "Specific visual details found in the text that are NOT yet in the existing description. Props, materials, colors, spatial arrangement, textures, inscriptions, etc. Empty string if nothing new found."},
            "behavioral_signature_additions": {"type": "string", "description": "New behavioral evidence found in the scenes — power moves, deflection strategies, tells WITH their triggers, and any new mask/crack clause ('However, when X — the visible change') — that refines or extends the existing behavioral_signature. Observable body behavior only; keep behavioral_signature + physical_vocabulary within 60 words combined. Characters only; empty string for locations/rooms/vehicles/objects. Empty string if nothing new found."},
            "physical_vocabulary_additions": {"type": "string", "description": "New evidence of how the character habitually occupies space — posture, movement patterns, signature gestures, a named gait, and the softening target the gait relaxes into — not yet captured in physical_vocabulary. Observable body behavior only; keep behavioral_signature + physical_vocabulary within 60 words combined. Characters only; empty string for locations/rooms/vehicles/objects. Empty string if nothing new found."},
        },
        "required": ["name", "visual_desc_additions", "behavioral_signature_additions", "physical_vocabulary_additions"]
    }
}

# A panel judge's edit strokes, as an art supervisor names them (qa_gate.QA_FIX_RULE; editor._op_line words each).
EDIT_OPS = ("flip", "turn", "move", "resize", "dress", "open", "close", "replace", "remove", "add", "recolor", "fix")

PANEL_QA_SCHEMA = {
    "type": "object",
    "properties": {
        "fidelity": {
            "type": "integer",
            "description": (
                "Overall visual fidelity score 0-10. "
                "10 = perfect match to references and description. "
                "0 = completely wrong."
            ),
        },
        "character_consistency": {
            "type": "integer",
            "description": (
                "How well characters match their reference images 0-10. "
                "Evaluate face, hair, build, clothing, helmet design. "
                "10 = identical to reference, or no characters expected: nothing to match."
            ),
        },
        "composition_match": {
            "type": "integer",
            "description": (
                "How well the panel matches the requested shot type, "
                "camera angle, and framing 0-10."
            ),
        },
        "dramatic_intensity": {
            "type": "integer",
            "description": (
                "How dramatically engaging is this panel 0-10. "
                "10 = maximum tension, conflict, or emotional shock — viewer cannot look away. "
                "0 = static, generic, no visible conflict or hook. "
                "A technically perfect but inert panel (no conflict, generic pose, no tension) scores 0. "
                "Score as if this frame had to stop a scrolling thumb in 0.3 seconds."
            ),
        },
        # Vehicle panels: what the judge sees, before it compares; code holds it to the blocking (qa_gate.apply_seat_gate).
        "seats_seen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "A person the VEHICLE BLOCKING lists."},
                    "row": {"type": "string", "enum": ["front", "rear", "third", "not visible"],
                            "description": "The seat row the panel shows them in."},
                    "window": {"type": "string", "enum": ["frame-left", "frame-right", "not visible"],
                               "description": "The frame side of the side door window beside their seat."},
                    "seat_faces": {"type": "string", "enum": ["camera", "away", "not visible"],
                                   "description": "Which way the seat they sit in faces: away when the lens sees its "
                                                  "rear shell (pocket, vent, screen) or its backrest stands between "
                                                  "them and the lens; camera when the lens sees its cushion top and "
                                                  "padded backrest face, behind them."},
                    "head": {"type": "string", "enum": ["face", "profile", "back", "not visible"],
                             "description": "What of their head the lens sees: both eyes (face), one eye and the "
                                            "nose in silhouette (profile), no eye (back)."},
                },
                "required": ["name", "row", "window", "seat_faces", "head"],
            },
            "description": "Vehicle panels only (empty elsewhere): one entry per person the VEHICLE BLOCKING lists.",
        },
        "artifacts": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "List of specific visual artifacts or errors found: "
                "extra fingers, melted faces, wrong number of people, "
                "text/watermarks, broken geometry, etc."
            ),
        },
        "needs_refinement": {
            "type": "boolean",
            "description": (
                "True if the panel should be regenerated or refined. "
                "Triggers when: fidelity is below threshold, character_consistency is below threshold, "
                "dramatic_intensity is below threshold (panel is technically correct but dramatically inert), "
                "or critical visual artifacts exist."
            ),
        },
        "suggest_mirror": {
            "type": "boolean",
            "description": (
                "True if the ONLY spatial fix needed is horizontally flipping this panel. "
                "Set when character/object positions are mirrored vs previous panels "
                "but faces, lighting, and composition are otherwise acceptable. "
                "Must also set needs_refinement=true when this is true."
            ),
        },
        "mirror_reason": {
            "type": "string",
            "description": (
                "If suggest_mirror is true: describe which character or element is spatially "
                "flipped and relative to which panel. Empty string otherwise."
            ),
        },
        "shot_impossible": {
            "type": "boolean",
            "description": (
                "True if the panel description contains a physically impossible shot combination "
                "that no amount of image refinement can fix — e.g. ECU face + distant body part "
                "visible in the same frame, two incompatible shot scales in one visual_start/visual_end. "
                "When true: set needs_refinement=false, leave must and not_in_frame empty, "
                "describe the conflict in shot_impossible_reason. "
                "This panel requires a SCREENPLAY REWRITE, not image regeneration."
            ),
        },
        "shot_impossible_reason": {
            "type": "string",
            "description": (
                "If shot_impossible is true: describe the specific scale conflict — "
                "which two elements are mutually exclusive in one frame and why. "
                "Empty string otherwise."
            ),
        },
        "reasoning": {
            "type": "string",
            "description": "Brief explanation of the scores.",
        },
        # The fix, written after the report in the same call, with the refs and the description in view.
        "fix_action": {
            "type": "string",
            "enum": ["none", "edit", "regen"],
            "description": (
                "none when the panel passes. edit when every listed artifact can be fixed in this image while the "
                "camera stays and every person stays on their spot (turning a head or body in place is an edit). "
                "regen otherwise: shot scale, framing, camera angle, BLOCKING, who stands where, a posture change."
            ),
        },
        "edit_instructions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "issues": {"type": "array", "items": {"type": "integer"},
                               "description": "The 1-based numbers of the artifacts this op fixes."},
                    "op": {"type": "string", "enum": list(EDIT_OPS)},
                    "target": {"type": "string", "description": "The one element to change, by ref name when it has one."},
                    "region": {"type": "string", "description": "Where it is in the frame now (e.g. 'lower-left third')."},
                    "to": {"type": "string", "description": (
                        "The required end state, concrete from the description (never 'as described'); "
                        "empty for remove.")},
                    "ref": {"type": "string", "description": (
                        "The reference whose look the edit copies (wardrobe, prop, screen, vehicle), by its ref name; "
                        "'' when none.")},
                },
                "required": ["issues", "op", "target", "region", "to", "ref"],
            },
            "description": (
                "fix_action edit: one op per stroke (it may fix several artifacts), with what the changes imply resolved (a prop moved into a "
                "hand that holds something else says where that thing goes). Empty otherwise."
            ),
        },
        "must": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "fix_action regen: the frame the re-render must draw, one end state each, true of the new frame on "
                "its own (who, where, facing which way, which hand, which scale); never a change to this panel "
                "(re-render, remove, move, instead of). Empty otherwise."
            ),
        },
        "not_in_frame": {
            "type": "array",
            "items": {"type": "string"},
            "description": ("fix_action regen: each person or thing drawn here that the frame must not show at all; one in "
                            "the wrong place goes in must, at its right place. Empty otherwise."),
        },
    },
    "required": [
        "fidelity",
        "character_consistency",
        "composition_match",
        "artifacts",
        "needs_refinement",
        "fix_action",
        "edit_instructions",
        "must",
        "not_in_frame",
        "suggest_mirror",
        "mirror_reason",
        "shot_impossible",
        "shot_impossible_reason",
        "dramatic_intensity",
        "reasoning",
    ],
}

GRID_QA_SCHEMA = {
    "type": "object",
    "properties": {
        "passed": {
            "type": "boolean",
            "description": (
                "True if the grid is worth keeping for downstream QA refinement. "
                "False ONLY if the grid is fundamentally unusable: completely blank or corrupted image, "
                "wrong number of panels in the grid, "
                "entirely wrong scene/setting with no resemblance to references, "
                "or so many simultaneous catastrophic failures that refinement cannot recover it. "
                "Character drift, minor identity mismatch, wrong lighting, missing props — "
                "these are NOT grounds for failure; QA refinement handles them. "
                "When in doubt, pass=true."
            ),
        },
        "reason": {
            "type": "string",
            "description": "If passed=false: specific description of what is fundamentally broken. If passed=true: empty string.",
        },
    },
    "required": ["passed", "reason"],
}

ANCHOR_SCHEMA = {
    "type": "object",
    "properties": {
        "axes": {
            "type": "string",
            "description": (
                "Coordinate system definition. All positions are normalized [0,1] fractions. "
                "X = fraction of room width: 0 = image-left wall as seen in View-From-Entrance, "
                "1 = image-right wall. Y = fraction of room depth: 0 = entrance wall, 1 = far wall. "
                "Z = fraction of room height: 0 = floor, 1 = ceiling. "
                "8-point view projections: "
                "View-From-Entrance (y≈0): lateral=X, depth=Y. "
                "View-To-Entrance (y≈1): x_mirrored=1-x, depth reversed. "
                "View-From-Left-Wall (x≈0, looking toward x=1 wall): lateral=1-Y (entrance side appears image-right), depth=X. "
                "View-From-Right-Wall (x≈1, looking toward x=0 wall): lateral=Y (entrance side appears image-left), depth=1-X. "
                "View-Center-To-Far (center, looking toward y=1): same as From-Entrance. "
                "View-Center-To-Entrance (center, looking toward y=0): same as To-Entrance. "
                "View-Center-To-Right (center, looking toward x=1): same as From-Left-Wall. "
                "View-Center-To-Left (center, looking toward x=0): same as From-Right-Wall. "
                "View-By-Far-Wall (y≈0.85, looking toward y=1): same as From-Entrance; far wall fills frame. "
                "View-By-Entrance (y≈0.15, looking toward y=0): same as To-Entrance; entrance door fills frame."
            ),
        },
        "room_m": {
            "type": "array",
            "items": {"type": "number"},
            "description": "[width_m, depth_m] in meters — used for physical distance calculations only, not for coordinates",
        },
        "station": {
            "type": "array",
            "items": {"type": "number"},
            "description": "Outdoor only: [x, y] of the camera station all four outdoor views turn around (normalized).",
        },
        "station_level_m": {
            "type": "number",
            "description": "Outdoor only, a raised station (rooftop, balcony, bridge deck, cliff edge, a ledge up a wall): metres from the ground around the place up to the station's floor (about 3 m a storey). Omit at ground level.",
        },
        "room_height_m": {
            "type": "number",
            "description": "Floor-to-ceiling height in meters. Optional; sketch rendering falls back to a height phrase in the visual description, then 3.0 m.",
        },
        "objects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "kebab-case identifier, e.g. 'marble-table-south'"},
                    "label": {"type": "string"},
                    "x": {"type": "number", "description": "normalized [0,1] center: 0 = image-left wall, 1 = image-right wall"},
                    "y": {"type": "number", "description": "normalized [0,1] center: 0 = entrance wall, 1 = far wall"},
                    "z": {"type": "number", "description": "normalized [0,1] center: 0 = floor, 1 = ceiling"},
                    "height_m": {"type": "number", "description": "Physical object height in meters. Optional; used by the bare 3D sketch renderer. Omit for flat wall features whose height is already implied by width_x/depth_y."},
                    "width_x": {"type": "number", "description": "Footprint width along X axis as fraction of room width. E.g. table spanning x=0.3–0.7 → width_x=0.4. Use 0 for point features (lamps, photos, door handles)."},
                    "depth_y": {"type": "number", "description": "Footprint depth along Y axis as fraction of room depth. Use 0 for point features."},
                    "facing_degrees_y": {"type": "number", "description": "Horizontal facing yaw 0–360°. 0=toward entrance (y=0), 90=toward image-right (x=1), 180=toward far wall (y=1), 270=toward image-left (x=0). For objects with a natural front face (chairs, sofas, screens, desks). Use -1 for omnidirectional objects (lamps, pillars, rugs)."},
                    "notes": {"type": "string", "description": "Position description using image-left/image-right/entrance-side/far-side terms. No compass directions."},
                    "hinge_side": {"type": "string", "enum": ["x0", "x1", "y0", "y1", ""], "description": "Doors, hatches, gates only: the end of the door along its wall where the hinges are — for sliding and pocket doors the end the leaf moves to (x0 = toward image-left wall, x1 = toward image-right wall, y0 = toward entrance wall, y1 = toward far wall). Empty for everything else."},
                    "opens": {"type": "string", "enum": ["inward", "outward", "double-inward", "double-outward", "bifold", "sliding", "pocket", "roll-up", "up-and-over", "revolving", "none", ""], "description": "Doors only, the mechanism: a hinged leaf swinging into the room (inward) or away from it (outward), double leaves, bi-fold, sliding along the wall, sliding into a wall pocket, roll-up or up-and-over (garage), revolving, or none (open doorway, arch, curtain). Empty for everything else."},
                    "leaf_state": {"type": "string", "enum": ["closed", "ajar", "open", "folded", ""], "description": "Doors only: how the leaf stands in the room's establishing look — closed, ajar, open (hinged: at 90°), or folded back flat against the wall. Empty for no leaf and for everything else."},
                    "level": {"type": "string", "enum": ["station", "ground", ""], "description": "Raised station only: 'station' for what stands on the station's floor, 'ground' for what stands on the ground below (its z from the ground)."},
                    "tiers": {"type": "integer", "description": "Seating blocks in rows only (a lecture theatre, cinema, church, stand): how many rows, front to back. 0 for everything else."},
                    "inner_x": {"type": "number", "description": "Stands all around an arena, ring or pitch only (tiers, facing_degrees_y -1): the open arena floor's width as a fraction of the block's width_x."},
                    "inner_y": {"type": "number", "description": "Stands all around an arena only: the arena floor's depth as a fraction of the block's depth_y."},
                    "ring_shape": {"type": "string", "enum": ["rect", "oval", ""], "description": "Stands all around an arena only: rect (four straight sides) or oval (a round circus, an amphitheatre)."},
                    "aisles_deg": {"type": "array", "items": {"type": "number"}, "description": "Stands all around an arena only: the directions of the gangways cut through the rows, in facing_degrees_y terms (0 = the entrance side)."},
                    "tier_rise_m": {"type": "number", "description": "Seating blocks in rows only: how much higher each row stands than the one in front (lecture theatre 0.5–0.7, theatre 0.3–0.45, cinema 0.15–0.25, flat pews or classroom 0); room_height_m is the top row's floor plus about 3 m."},
                },
                "required": ["id", "label", "x", "y", "z", "width_x", "depth_y", "facing_degrees_y"],
            },
        },
        "zones": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "kebab-case zone id, e.g. 'bar-area'"},
                    "label": {"type": "string"},
                    "x": {"type": "number", "description": "normalized [0,1] zone center: 0 = image-left wall, 1 = image-right wall"},
                    "y": {"type": "number", "description": "normalized [0,1] zone center: 0 = entrance wall, 1 = far wall"},
                    "level": {"type": "string", "enum": ["station", "ground", ""], "description": "Raised station only: on the station's floor or on the ground below."},
                    "visual_disposition_hint": {
                        "type": "string",
                        "description": (
                            "Natural-language anchor phrase for View-From-Entrance (camera at entrance looking in). "
                            "Use ONLY physical landmark names and image-left/image-right wall terms derived from X: "
                            "x < 0.35 = image-left side; x > 0.65 = image-right side; else center. "
                            "NO screen-direction words (frame-left, frame-right, screen-left). "
                            "Include a DEPTH chain using named anchors. "
                            "Example: 'host at far side of desk (image-right, x≈0.7); desk surface between camera and host; "
                            "host visible from mid-chest up above desk edge; city-window wall behind. "
                            "DEPTH: entrance doorway → desk → host mid-ground → city-window wall'."
                        ),
                    },
                    "visual_disposition_hint_to_entrance": {
                        "type": "string",
                        "description": (
                            "Natural-language anchor phrase for View-To-Entrance / View-Opposite / View-Center-To-Entrance "
                            "(camera at far wall looking toward entrance). "
                            "TWO rules apply simultaneously: "
                            "(1) Depth stack is REVERSED — far-wall objects are now nearest to camera, entrance is background. "
                            "(2) IMAGE-LEFT/RIGHT are SWAPPED — x_mirrored = 1 - x. "
                            "Use ONLY physical landmark names and mirrored image-left/image-right terms. "
                            "NO screen-direction words (frame-left, frame-right). "
                            "Example: sofa at x=0.05 → x_mirrored=0.95 → image-right in this view. "
                            "Write: 'sofa in mid-ground image-right (x_mirrored≈0.95); far window-wall nearest camera; "
                            "entrance doorway in far background. "
                            "DEPTH: window-wall → sofa mid-ground → entrance doorway'."
                        ),
                    },
                    "visual_disposition_hint_lateral": {
                        "type": "string",
                        "description": (
                            "Natural-language anchor phrase for View-From-Left-Wall / View-From-Right-Wall "
                            "(camera on a side wall, looking across the room). "
                            "Axis re-mapping: depth runs along X (not Y); "
                            "the Y axis determines which objects appear entrance-side vs far-side in frame. "
                            "For View-From-Left-Wall (camera x≈0, looking toward image-right wall x=1): "
                            "  depth = x (higher x = farther); entrance-side objects (low Y) appear to one side, "
                            "  far-wall objects (high Y) to the other. "
                            "Use ONLY physical landmark names. NO screen-direction words. "
                            "State which wall is the far background and the entrance-side edge. "
                            "Include DEPTH chain along X axis. "
                            "Example: 'sofa (x≈0.55, y≈0.6) mid-depth in room, entrance-side edge visible; "
                            "image-right wall is far background; image-left wall is behind camera. "
                            "DEPTH: image-left-wall edge → sofa → image-right wall background'."
                        ),
                    },
                },
                "required": ["id", "label", "x", "y", "visual_disposition_hint"],
            },
        },
    },
    "required": ["axes", "room_m", "objects", "zones"],
}

ANCHOR_SHAPE_OP_TYPES = ["box", "cyl", "cone", "sphere", "prism", "frame", "arch"]
ANCHOR_SHAPE_TONES = ["base", "dark", "light", "accent", "glass"]

ANCHOR_SHAPE_SCHEMA = {
    "type": "object",
    "properties": {
        "objects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Exact object id from the input list."},
                    "category": {
                        "type": "string",
                        "description": "Best-fitting physical role category from the allowed list ('skip' for small loose props <30 cm).",
                    },
                    "placement": {
                        "type": "string",
                        "enum": ["floor", "wall", "ceiling", ""],
                        "description": "Where the object rests or mounts: floor (stands on floor/landing), wall (mounted on/recessed in wall), ceiling (hung from ceiling).",
                    },
                    "shape": {
                        "type": "string",
                        "description": "Empty string '' when the standard built-in 3D model of `category` fits well; short descriptive name (e.g. 'antique 3-column portal', 'Russian brick stove with chimney') when custom `operations` are needed.",
                    },
                    "operations": {
                        "type": "array",
                        "description": "Empty [] when using the standard built-in model; 2–8 3D primitives in local metres [W, D, H] (x in [-W/2..W/2], y in [-D/2 front .. +D/2 back], z in [0 bottom .. H top]) when building a custom silhouette.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": ANCHOR_SHAPE_OP_TYPES},
                                "x": {"type": "number", "description": "Horizontal centre X in metres within [-W/2, +W/2]."},
                                "y": {"type": "number", "description": "Horizontal centre Y in metres within [-D/2, +D/2]; -D/2 is the front face, +D/2 is the back."},
                                "z": {"type": "number", "description": "Bottom/base elevation Z in metres above the object's bottom [0, H]."},
                                "h": {"type": "number", "description": "Vertical height (or cylinder/cone axial length when axis is X/Y) in metres."},
                                "w": {"type": "number", "description": "Width along local X in metres (box, prism, frame, arch)."},
                                "d": {"type": "number", "description": "Depth along local Y in metres (box, prism, frame, arch)."},
                                "r": {"type": "number", "description": "Base/outer radius in metres (cyl, cone, sphere)."},
                                "r_top": {"type": "number", "description": "Top/end radius in metres (cone)."},
                                "w_top": {"type": "number", "description": "Top width in metres (prism)."},
                                "d_top": {"type": "number", "description": "Top depth in metres (prism)."},
                                "shift_y": {"type": "number", "description": "Top Y offset in metres (prism)."},
                                "border": {"type": "number", "description": "Frame bar or arch pier thickness in metres (frame, arch)."},
                                "axis": {"type": "string", "enum": ["Z", "X", "Y"]},
                                "pitch": {"type": "number", "description": "Pitch around X in degrees (box, prism)."},
                                "roll": {"type": "number", "description": "Roll around Y in degrees (box, prism)."},
                                "tone": {"type": "string", "enum": ANCHOR_SHAPE_TONES},
                                "count": {"type": "integer", "description": "Optional linear array repeat count (1..12)."},
                                "dx": {"type": "number", "description": "Step in X metres between repeated copies."},
                                "dy": {"type": "number", "description": "Step in Y metres between repeated copies."},
                                "dz": {"type": "number", "description": "Step in Z metres between repeated copies."},
                            },
                            "required": ["type", "x", "y", "z", "h"],
                        },
                    },
                },
                "required": ["id", "category", "placement", "shape", "operations"],
            },
        },
    },
    "required": ["objects"],
}

ROOM_VIEW_QA_SCHEMA = {
    "type": "object",
    "properties": {
        "style_score": {
            "type": "integer",
            "description": (
                "0–10: style consistency — wall/floor/ceiling materials, colors, textures, "
                "lighting fixtures, color temperature, wear and finish. 10 = identical style. "
                "0 = different room style."
            ),
        },
        "architecture_score": {
            "type": "integer",
            "description": (
                "0–10: architectural consistency — same walls, doors, windows, structural "
                "features, furniture identity, count and placement after the required spatial "
                "re-mapping. 10 = identical architecture. 0 = wrong room or missing/extra "
                "major structures."
            ),
        },
        "geometry_score": {
            "type": "integer",
            "description": (
                "0–10: camera geometry — correct background wall, left/right orientation, "
                "depth, foreshortening and occlusion for this declared camera position. "
                "0 = wrong wall shown or impossible perspective."
            ),
        },
        "overall_score": {
            "type": "number",
            "description": (
                "0–10: the minimum of style_score, architecture_score and geometry_score. "
                "The pipeline uses this single score to choose the correction action."
            ),
        },
        "action": {
            "type": "string",
            "enum": ["accept", "targeted_edit", "regenerate_with_instructions", "regenerate"],
            "description": (
                "Correction action. accept when overall_score >= 9; targeted_edit when "
                "overall_score is 8; regenerate_with_instructions when 5–7; regenerate "
                "when below 5. The pipeline recomputes this deterministically."
            ),
        },
        "consistency_score": {
            "type": "integer",
            "description": "Deprecated alias: min(style_score, architecture_score).",
        },
        "needs_regeneration": {
            "type": "boolean",
            "description": "True when action is not 'accept'.",
        },
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": ["style", "architecture", "geometry"],
                    },
                    "severity": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                    },
                    "object": {"type": "string"},
                    "expected": {"type": "string"},
                    "observed": {"type": "string"},
                },
                "required": ["category", "severity", "object", "expected", "observed"],
            },
            "description": "One entry per distinct discrepancy, categorized for the correction action.",
        },
        "regeneration_prompt": {
            "type": "string",
            "description": (
                "Concrete text corrections to append to the room description when the action "
                "is regenerate or regenerate_with_instructions. Name exact elements and "
                "required positions. Empty for accept/targeted_edit."
            ),
        },
        "edit_instructions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "op": {
                        "type": "string",
                        "enum": ["remove", "add", "move", "rotate", "replace", "recolor", "resize"],
                    },
                    "target": {"type": "string"},
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "details": {"type": "string"},
                },
                "required": ["op", "target", "from", "to", "details"],
            },
            "description": (
                "Targeted image-edit operations for object-level defects (score >= 5): "
                "remove/add/move/rotate/replace/recolor/resize. Empty for global defects "
                "and for accept. Use empty strings for unused from/to/details."
            ),
        },
        "edit_prompt": {
            "type": "string",
            "description": (
                "One self-contained instruction for the image editor, built from "
                "edit_instructions. Empty when edit_instructions is empty."
            ),
        },
    },
    "required": [
        "style_score", "architecture_score", "geometry_score", "overall_score",
        "action", "issues", "regeneration_prompt", "edit_instructions", "edit_prompt",
    ],
}


SCRIPT_CRITIQUE_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "maxItems": 5,
            "description": "What fails on screen, the most damaging first; empty when the episode works.",
            "items": {
                "type": "object",
                "properties": {
                    "problem": {"type": "string", "description": "Scene and panel numbers, and what fails for the viewer."},
                    "fix": {"type": "string", "description": "The concrete change a writer can make without asking."},
                },
                "required": ["problem", "fix"],
            },
        },
    },
    "required": ["issues"],
}


DUBBING_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "description": "One entry per input segment.",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "The input segment's id."},
                    "splits": {
                        "type": "array",
                        "description": "One per speaker, in word order; a single speaker's covers every word.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "word_start_idx": {"type": "integer"},
                                "word_end_idx": {"type": "integer", "description": "Inclusive."},
                                "dub_text": {"type": "string"},
                                "tone": {"type": "string"},
                                "voice_type": {"type": "string"},
                                "speaker_id": {"type": "string"},
                            },
                            "required": ["word_start_idx", "word_end_idx", "dub_text", "tone", "voice_type", "speaker_id"],
                        },
                    },
                },
                "required": ["id", "splits"],
            },
        },
    },
    "required": ["segments"],
}

PORTRAIT_TRAITS = ('age', 'face shape', 'nose', 'eyes', 'brows', 'mouth', 'skin', 'hair', 'build', 'mark')
PORTRAIT_QA_SCHEMA = {
    "type": "object",
    "properties": {
        "missing": {
            "type": "array",
            "description": "One entry per trait of the card the portrait plainly lacks or contradicts. Empty when it has them all.",
            "items": {
                "type": "object",
                "properties": {
                    "trait": {"type": "string", "enum": list(PORTRAIT_TRAITS)},
                    "card": {"type": "string", "description": "The trait in the card's words."},
                    "portrait": {"type": "string", "description": "What the portrait shows instead."},
                },
                "required": ["trait", "card", "portrait"],
            },
        },
    },
    "required": ["missing"],
}
