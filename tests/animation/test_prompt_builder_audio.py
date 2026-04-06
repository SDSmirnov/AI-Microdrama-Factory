"""Video prompt builder: dialogue, silence, voiceover and speaker locks."""
import os
import unittest
from unittest import mock
from lib.animation.refs import RefBite
from lib.animation.prompt_builder import (
    SFX_ONLY, VoiceBite, build_video_prompt,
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
