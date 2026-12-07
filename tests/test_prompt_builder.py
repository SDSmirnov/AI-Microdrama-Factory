"""Unit tests for the structured video prompt builder (Item 3, GROK-VIDEO-PLAN).

build_video_prompt(panel, refs, voices, duration) -> str:
nine fixed blocks in fixed order; references bound to RefBite tags; positive
locks plus the hard prohibition text (restored 2026-11-11 on real-clip
evidence); no hardcoded genre/lens; legacy prose visual_start builds too
(no OPTICS).
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation.refs import RefBite
from lib.animation.prompt_builder import (
    POSITIVE_PHOTO_LOCKS, SFX_ONLY, VoiceBite, build_video_prompt, detect_pov_character,
)


def _bites():
    return [
        RefBite("<IMAGE_0>", None, "first_frame", "001_01_static", ""),
        RefBite("<IMAGE_1>", None, "location", "Mansion-Hall-View-From-Entrance",
                "Mansion hall seen from the doors."),
        RefBite("<IMAGE_2>", None, "character", "Groom",
                "Groom in black tuxedo. — pose: standing, position: top step, gaze: Reporter"),
    ]


def _panel(vs=None, dialogue="", voiceover="", sound_design="crowd murmur and shutter clicks",
           anchor_refs=None):
    vs = vs or (
        "[SCALE] MS 35mm eye-level cam@[courtyard-center]\n"
        "REP: frame-CENTER FG, FRONTAL->gaze:[main-doors], chest->[mansion], standing, mic raised 10 cm\n"
        "BG: [main-doors], columns sharp, stretcher soft\n"
        "BGD: sparse guests, MG, heavy-bokeh\n"
        "LIGHT: key from left, hard, warm(3200 K), fill 1:4\n"
        'PROP: [wedding-bouquet] in her left hand, held\n'
        "CONTEXT: cold wind off the lawn"
    )
    return {
        "panel_index": 1,
        "motion_intent": "The Reporter establishes the significance of the wedding.",
        "motion_prompt": "She lowers the mic 5 cm and steps half-left.",
        "visual_start": vs,
        "visual_disposition": "Reporter at courtyard-center facing the mansion.",
        "anchor_refs": anchor_refs if anchor_refs is not None else [],
        "dialogue": dialogue,
        "voiceover": voiceover,
        "voiceover_settings": {"gender": "female", "actor": "", "age": "", "tone": ""},
        "sound_design": sound_design,
        "duration": 6,
    }


class BlockOrderTests(unittest.TestCase):
    def test_ten_blocks_in_fixed_order(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        order = ["SCENE CONTEXT", "ACTIVE REFERENCES", "SPATIAL BLOCKING", "OPTICS",
                 "CAMERA", "ACTION TIMING", "LIGHTING", "AUDIO", "POSITIVE LOCKS",
                 "HARD PROHIBITIONS"]
        pos = [prompt.find(f"{b}:") for b in order]
        self.assertTrue(all(p >= 0 for p in pos), f"missing blocks: {pos}")
        self.assertEqual(pos, sorted(pos))

    def test_scene_context_uses_motion_intent(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertIn("The Reporter establishes the significance of the wedding.", prompt)


class ReferenceBindingTests(unittest.TestCase):
    def test_active_references_lists_every_bite(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertIn("<IMAGE_0>", prompt)
        # 85610bf: <IMAGE_0> is the clip's first frame, held exactly (was 'approximate': Probe 3b, 2026-11-10)
        self.assertNotIn("ground truth", prompt)
        self.assertIn("first frame of the clip, match its framing, composition and content exactly", prompt)
        self.assertIn("<IMAGE_1> (Mansion-Hall-View-From-Entrance", prompt)
        self.assertIn("<IMAGE_2> (Groom", prompt)
        self.assertIn("Groom in black tuxedo", prompt)
        self.assertIn("matches the reference", prompt)

    def test_disposition_and_anchors_in_spatial_blocking(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6,
                                   anchor_refs=["stairs", "main-doors"])
        self.assertIn("Reporter at courtyard-center facing the mansion.", prompt)
        self.assertIn("stairs", prompt.split("SPATIAL BLOCKING:")[1].split("OPTICS:")[0])

    def test_state_anchor_refs_lock_the_anchors(self):
        panel = {**_panel(), "anchor_refs": [], "state": {"anchor_refs": ["central-carpet"]}}
        spatial = build_video_prompt(panel, _bites(), [], 6).split("SPATIAL BLOCKING:")[1].split("OPTICS:")[0]
        self.assertIn("Locked in place for the entire shot, do not shift: central-carpet.", spatial)

    def test_light_and_bgd_lines_live_in_lighting_not_spatial(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        spatial = prompt.split("SPATIAL BLOCKING:")[1].split("OPTICS:")[0]
        lighting = prompt.split("LIGHTING:")[1].split("AUDIO:")[0]
        self.assertIn("LIGHT: key from left", lighting)
        self.assertIn("BGD: sparse guests", lighting)
        self.assertNotIn("LIGHT: key from left", spatial)
        self.assertNotIn("BGD: sparse guests", spatial)


class OpticsTests(unittest.TestCase):
    def test_lens_translated_to_fov_with_outcome(self):
        for lens, fov in (("35", "63"), ("50", "47"), ("24", "84"), ("85", "29")):
            prompt = build_video_prompt(_panel(vs=_panel()["visual_start"].replace("35mm", f"{lens}mm")),
                                        _bites(), [], 6)
            self.assertIn(f"{fov}°", prompt)
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertIn("One lens for the entire shot", prompt)

    def test_header_without_scale_bracket_literal(self):
        # Generated metadata writes 'CU 50mm high-angle cam@anchor' (no [SCALE] token).
        legacy = ("CU 50mm high-angle cam@[fold-out-metal-desk]\n"
                  "Chen-Dajie: frame-center FG, seated.")
        prompt = build_video_prompt(_panel(vs=legacy), _bites(), [], 6)
        optics = prompt.split("OPTICS:")[1].split("CAMERA:")[0]
        self.assertIn("47°", optics)
        self.assertIn("close-up", optics)
        self.assertIn("high-angle", optics)

    def test_header_with_bracketed_scale(self):
        prompt = build_video_prompt(_panel(vs="[CU] 50mm low-angle cam@[fold-out-metal-desk]\nChen-Dajie: seated."),
                                    _bites(), [], 6)
        optics = prompt.split("OPTICS:")[1].split("CAMERA:")[0]
        self.assertIn("close-up", optics)
        self.assertNotIn("[CU]", optics)

    def test_legacy_prose_falls_back_without_lens_numbers(self):
        legacy = ("Medium shot. The Reporter stands center-frame holding a mic. "
                  "Behind her the couple on the stairs.")
        prompt = build_video_prompt(_panel(vs=legacy), _bites(), [], 6)
        optics = prompt.split("OPTICS:")[1].split("CAMERA:")[0]
        self.assertIn("no lens data", optics)
        self.assertNotIn("mm", optics)  # nothing invented for legacy prose

    def test_legacy_prose_builds_all_other_blocks(self):
        legacy = "Medium shot. The Reporter stands center-frame holding a mic."
        prompt = build_video_prompt(_panel(vs=legacy), _bites(), [], 6)
        self.assertIn("SPATIAL BLOCKING:", prompt)
        self.assertIn("CAMERA:", prompt)


class AudioTests(unittest.TestCase):
    def test_dialogue_lines_and_silence_rules(self):
        prompt = build_video_prompt(_panel(dialogue="Reporter: This is the wedding of the year!"),
                                    _bites(), [], 6)
        audio = prompt.split("AUDIO:")[1].split("POSITIVE LOCKS:")[0]
        self.assertIn("Reporter: This is the wedding of the year!", audio)
        self.assertTrue(prompt.startswith(SFX_ONLY))
        self.assertNotIn("No music", audio)  # said once, at the top
        self.assertIn("1 second of silence", prompt)
        self.assertIn("no ad-libs in any language", prompt)

    def test_voiceover_says_lips_do_not_move(self):
        prompt = build_video_prompt(_panel(voiceover="Just play your part."),
                                    _bites(), [], 6)
        self.assertIn("lips do not move", prompt)
        self.assertIn("Just play your part.", prompt)

    def test_no_voiceover_env_drops_voiceover_keeps_dialogue(self):
        voices = [VoiceBite("<AUDIO_0>", "", "Just play your part.", "voiceover", descriptor="low female voice")]
        panel = _panel(dialogue="Groom: You came.", voiceover="Just play your part.")
        with mock.patch.dict(os.environ, {"NO_VOICEOVER": "1"}):
            prompt = build_video_prompt(panel, _bites(), voices, 6)
        self.assertNotIn("Just play your part.", prompt)
        self.assertNotIn("low female voice", prompt)
        self.assertNotIn("VOICE OVER", prompt)
        self.assertIn("Groom: You came.", prompt)
        self.assertEqual(panel["voiceover"], "Just play your part.")  # caller's panel untouched

    def test_no_voiceover_env_simple_prompt(self):
        from lib.animation.prompt_builder import _without_voiceover, simple_video_prompt
        from lib.animation.voices import SILENCE, simple_speech
        with mock.patch.dict(os.environ, {"NO_VOICEOVER": "1"}):
            panel, _ = _without_voiceover({"voiceover": "Too late."})
            prompt = simple_video_prompt(panel, simple_speech(panel))
        self.assertNotIn("Too late.", prompt)
        self.assertIn(SILENCE, prompt)

    def test_speaker_count_lock(self):
        prompt = build_video_prompt(_panel(dialogue="Reporter: Hello.\nGroom: Hi."),
                                    _bites(), [], 6)
        self.assertIn("Exactly 2", prompt)

    def test_voice_tags_bound_to_speakers(self):
        voices = [VoiceBite("<AUDIO_0>", "Groom", "You came.", "dialogue")]
        prompt = build_video_prompt(_panel(dialogue="Groom: You came."), _bites(), voices, 6)
        self.assertIn("<AUDIO_0>", prompt)
        self.assertIn("Groom", prompt.split("AUDIO:")[1])

    def test_no_dialogue_no_speaker_lock(self):
        prompt = build_video_prompt(_panel(dialogue="", voiceover=""), _bites(), [], 6)
        self.assertNotIn("Exactly", prompt)

    def test_laughter_becomes_a_delivery_cue(self):
        """Amontillado: 'Ha! ha! ha! — he! he! he!' was spoken as the words 'he, he'."""
        prompt = build_video_prompt(_panel(dialogue="Groom (m): Ha! ha! ha! — he! he! he! — a capital joke."),
                                    _bites(), [], 6)
        audio = prompt.split("AUDIO:")[1].split("POSITIVE LOCKS:")[0]
        self.assertIn("Groom (m), laughing, chuckling: a capital joke.", audio)
        self.assertNotIn("he!", audio)
        self.assertIn("Exactly 1 person speaks in this clip (Groom)", prompt)

    def test_laughter_only_line_is_no_speech_for_the_locks(self):
        prompt = build_video_prompt(_panel(dialogue="Groom (m): Ha! ha! ha!"), _bites(), [], 6)
        audio = prompt.split("AUDIO:")[1].split("POSITIVE LOCKS:")[0]
        locks = prompt.split("POSITIVE LOCKS:")[1]
        self.assertIn("Groom (m), non-verbal only, no words: laughs", audio)
        self.assertNotIn("1 second of silence", audio)
        self.assertNotIn("Speaker-count lock", locks)
        self.assertIn("Silence lock: nobody speaks", locks)
        self.assertIn("Only exception: Groom makes the non-verbal sounds in AUDIO, without words.", locks)

    def test_laughter_only_beside_a_speaker_is_excepted_from_the_speaker_lock(self):
        prompt = build_video_prompt(_panel(dialogue="Reporter (f): (смеётся) Хватит.\nGroom (m): Ха-ха-ха!"),
                                    _bites(), [], 6)
        self.assertIn("Reporter (f), смеётся: Хватит.", prompt)
        self.assertIn("Exactly 1 person speaks in this clip (Reporter)", prompt)
        self.assertIn("Only exception: Groom makes", prompt)

    def test_off_screen_laughter_only_takes_no_lip_lock(self):
        voices = [VoiceBite("", "Groom", "", "off_screen", descriptor="male voice, off-screen")]
        prompt = build_video_prompt(_panel(dialogue="Groom (m): Ha! ha!"), _bites(), voices, 6)
        self.assertIn("OFF-SCREEN, lips in frame do not move: Groom, non-verbal only, no words: laughs", prompt)
        self.assertNotIn("Lip lock", prompt)
        self.assertIn("Silence lock", prompt)


class PositiveLocksTests(unittest.TestCase):
    def test_location_bite_gets_framing_ban(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertIn("Mansion-Hall-View-From-Entrance", prompt.split("POSITIVE LOCKS:")[1])
        self.assertIn("geometry", prompt.split("POSITIVE LOCKS:")[1])
        self.assertIn("not framing", prompt.split("POSITIVE LOCKS:")[1])

    def test_photo_locks_always_present_and_positive_constant_reused(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertIn(POSITIVE_PHOTO_LOCKS, prompt)

    def test_removed_legacy_text_stays_out(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertNotIn("Filming Action Movie", prompt)
        self.assertNotIn("Arri Alexa", prompt)
        self.assertNotIn("ANIMATION_PROHIBITIONS", prompt)


class PovCharacterTests(unittest.TestCase):
    def test_named_sources(self):
        for text, name in (("Groom's POV down the stairs", "Groom"),
                           ("POV from Reporter", "Reporter"),
                           ("over-the-shoulder of Bride", "Bride"),
                           ("OTS Groom, 50mm", "Groom"),
                           ("camera behind Bride", "Bride")):
            self.assertEqual(detect_pov_character(text, ""), name, text)

    def test_visual_start_is_searched(self):
        self.assertEqual(detect_pov_character("MS, 50mm", "POV from Groom"), "Groom")

    def test_unnamed_or_none(self):
        self.assertIsNone(detect_pov_character("subjective camera, point-of-view", ""))
        self.assertIsNone(detect_pov_character("", ""))


class HardProhibitionsTests(unittest.TestCase):
    """User evidence (2026-11-11, real clips): positive-phrasing locks alone
    do not stop Grok's exaggeration drift — tears, breath vapor, theatrical
    facial extremes still appear. The hard prohibition text (ANIMATION_
    PROHIBITIONS content) is therefore restored as its own block."""

    def test_prohibition_content_present_in_prompt(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        for phrase in ("CRITICALLY FORBIDDEN", "NO tears", "NO breath vapor",
                       "no bared teeth", "NO sweat"):
            self.assertIn(phrase, prompt)

    def test_prohibition_block_is_last(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        blocks = prompt.split("\n\n")
        self.assertTrue(blocks[-1].startswith("HARD PROHIBITIONS:"))
        self.assertIn("CRITICALLY FORBIDDEN", blocks[-1])

    def test_prohibitions_single_source_of_truth_with_base(self):
        from lib.animation.base import ANIMATION_PROHIBITIONS
        from lib.animation.prompt_builder import _hard_prohibitions
        self.assertEqual(_hard_prohibitions(), ANIMATION_PROHIBITIONS)


class ActionTimingTests(unittest.TestCase):
    def test_motion_prompt_verbatim_and_duration_framed(self):
        prompt = build_video_prompt(_panel(), _bites(), [], 6)
        self.assertIn("She lowers the mic 5 cm and steps half-left.", prompt)
        self.assertIn("6", prompt.split("ACTION TIMING:")[1].split("LIGHTING:")[0])


class SpeakerNameTests(unittest.TestCase):
    def test_yo_and_ye_spellings_match(self):
        from lib.animation.prompt_builder import _norm_name
        self.assertEqual(_norm_name("Пётр"), _norm_name("Петр"))
        self.assertEqual(_norm_name("Anna-Maria"), "annamaria")



class OffScreenLockTests(unittest.TestCase):
    """POSITIVE LOCKS keeps actors out of the clip only when they cannot legitimately appear."""

    def _locks(self, **panel):
        from lib.animation.prompt_builder import build_video_prompt
        actors = [{"name": "Ann", "in_frame": True}, {"name": "Oli", "in_frame": False}]
        base = {"panel_index": 1, "visual_start": "[SCALE] MS", "state": {"actors": actors}, **panel}
        return build_video_prompt(base, _bites(), [], 6).split("POSITIVE LOCKS: ", 1)[1]

    def test_off_frame_actor_is_locked_out(self):
        self.assertIn("Off-screen lock: Oli is NOT in this shot", self._locks())
        self.assertNotIn("Ann", self._locks().split("Off-screen lock:", 1)[1])

    def test_pov_source_is_not_locked(self):
        """Their hands or shoulder are in a POV/OTS frame."""
        for camera in ("POV from Oli's eyes", "Oli's POV, handheld", "OTS Oli, 50mm"):
            self.assertNotIn("Off-screen lock", self._locks(lights_and_camera=camera), camera)

    def test_actor_who_enters_is_not_locked(self):
        self.assertNotIn("Off-screen lock", self._locks(motion_prompt="At 3 s Oli walks in from the left."))

    def test_multi_shot_clip_is_not_locked(self):
        self.assertNotIn("Off-screen lock", self._locks(shots=[{}, {}]))


class EmotionRangeTests(unittest.TestCase):
    def test_known_beat_gets_both_edges(self):
        from lib.animation.prompt_builder import emotion_range
        self.assertEqual(emotion_range("Rage"),
                         "Rage — more than a clenched jaw, flared nostrils and narrowed eyes; "
                         "less than shouting or bared teeth")

    def test_unknown_beat_is_kept_as_written(self):
        from lib.animation.prompt_builder import emotion_range
        self.assertEqual(emotion_range("bittersweet"), "bittersweet")
        self.assertEqual(emotion_range(None), "")

    def test_scene_context_carries_the_range(self):
        from lib.animation.prompt_builder import build_video_prompt
        prompt = build_video_prompt({**_panel(), "emotional_beat": "dread"}, _bites(), [], 6)
        self.assertIn("(dread — more than shallow breathing", prompt)

if __name__ == "__main__":
    unittest.main()
