"""VIDEO_PROMPT=lean: one statement per fact; what changes, what must not, what is heard (Billionaire clips-wan)."""
import os
import unittest
from unittest import mock

from lib.animation.lean_prompt import beats, lean_video_prompt
from lib.animation.refs import RefBite
from lib.animation.voices import SILENCE, simple_speech

INFO = {"Ruslan-Vikontov": {"type": "Character", "aliases": ["Руслан"],
                            "video_visual_desc": "A powerful, handsome man of 55 with salt-and-pepper hair."},
        "Alisa": {"type": "Character", "aliases": ["Алиса"],
                  "video_visual_desc": "A tall, platinum blonde woman in her late 20s. Carries a tote bag."}}
REFS = [RefBite("<IMAGE_0>", None, "first_frame", "003_04_static", ""),
        RefBite("<IMAGE_1>", None, "location", "Gates-View-Primary", "iron gates at night"),
        RefBite("<IMAGE_2>", None, "character", "Ruslan-Vikontov", INFO["Ruslan-Vikontov"]["video_visual_desc"]),
        RefBite("<IMAGE_3>", None, "character", "Alisa", INFO["Alisa"]["video_visual_desc"] + " — 100% matches")]
PANEL = {
    "panel_index": 4,
    "visual_start": "CU 172mm low-angle cam@driveway-apron\nAlisa: frame-center FG, gaze:Ruslan-Vikontov\n"
                    "Ruslan-Vikontov: frame-left FG, shoulder\nLIGHT: upper-left, rim",
    "motion_prompt": "0s Alisa: standing, chin level.\n0s→1.5s: Alisa chin lifts 8 degrees toward Ruslan-Vikontov. "
                     "CONCURRENT: Alisa torso inclines an additional 5 cm toward [driver-partition].\n"
                     "1.5s→3s: Ruslan-Vikontov nods. OFF-FRAME: Mihail is off-frame.",
    "dialogue": "Алиса (ж): Пойдём.",
    "sound_design": "Quiet velvety feminine voice, crisp stiletto tap",
    "drama_requirements": {"movement_intent": {"type": "Static"}},
    "state": {"actors": [{"name": "Alisa", "in_frame": True}, {"name": "Ruslan-Vikontov", "in_frame": True},
                         {"name": "Mihail", "in_frame": False}]},
}


class LeanVideoPromptTests(unittest.TestCase):
    def prompt(self, panel=PANEL, **kw):
        return lean_video_prompt(panel, REFS, simple_speech(panel, INFO), 6, **kw)

    def test_each_fact_once(self):
        p = self.prompt()
        self.assertTrue(p.startswith("BACKGROUND SOUNDS: SFX ONLY, NO MUSIC\n\nSHOT: close-up, 172mm, low-angle — one take, 6 s."))
        self.assertEqual(p.count("172mm"), 1)
        self.assertEqual(p.count("Пойдём"), 1)
        for gone in ("STYLE PREFIX", "OPTICS", "SPATIAL BLOCKING", "PHYSICS", "LIGHT:", "Landmarks"):
            self.assertNotIn(gone, p)
        self.assertLess(len(p), 2000)

    def test_references_bound_to_name_look_and_side(self):
        p = self.prompt()
        self.assertIn("<IMAGE_2> = Ruslan-Vikontov: powerful, handsome man of 55 with salt-and-pepper hair; frame-left.", p)
        self.assertIn("<IMAGE_3> = Alisa: tall, platinum blonde woman in her late 20s; frame-center.", p)
        self.assertIn("<IMAGE_1> = the place (Gates-View-Primary): its materials and light, not the framing.", p)

    def test_without_references_no_tags(self):
        p = self.prompt(with_refs=False)
        self.assertNotIn("<IMAGE_", p)
        self.assertIn("Alisa: tall, platinum blonde woman", p)

    def test_beats_drop_the_start_state_magnitudes_ids_and_notes(self):
        b = beats(PANEL)
        self.assertNotIn("0s Alisa:", b)
        self.assertIn("Alisa chin lifts toward Ruslan-Vikontov.", b)
        self.assertIn("inclines further toward the driver partition", b)
        self.assertNotIn("OFF-FRAME", b)

    def test_ambient_note_is_background_not_action(self):
        """Billionaire S2P3: 'AMBIENT: … shadows of gates glide across dark rear window glass' among the beats took
        a locked-off camera out through the glass."""
        note = "AMBIENT: cabin during a sharp turn — shadows of gates glide across the rear window glass."
        p = self.prompt({**PANEL, "motion_prompt": PANEL["motion_prompt"] + "\n" + note})
        action = p.split("ACTION, in order:")[1].split("MEANWHILE")[0]
        self.assertNotIn("AMBIENT", p)
        self.assertNotIn("shadows of gates", action)
        self.assertIn("- background, only where the first frame already shows it; the camera does not go to it: "
                      "cabin during a sharp turn — shadows of gates glide across the rear window glass", p)

    def test_voiceover_is_no_sound_effect(self):
        p = self.prompt({**PANEL, "sound_design": "engine hum, interior voiceover with dry cold clarity"})
        self.assertIn("SOUND: engine hum.", p)

    def test_speech_sound_keep(self):
        p = self.prompt()
        self.assertIn('Alisa (frame-center, female voice, in her late 20s): "Пойдём."', p)
        self.assertIn("SOUND: crisp stiletto tap.", p)
        self.assertTrue(p.startswith("BACKGROUND SOUNDS: SFX ONLY, NO MUSIC\n\n"))
        self.assertNotIn("No music", p)
        self.assertIn("Mihail stays out of the shot", p)
        self.assertIn("CAMERA: None — a locked-off tripod", p)
        silent = {**PANEL, "dialogue": ""}
        self.assertIn(SILENCE, self.prompt(silent))


class LeanSwitchTests(unittest.TestCase):
    def test_env_selects_the_lean_builder(self):
        from lib.animation import grok_openrouter
        self.assertTrue(hasattr(grok_openrouter, "lean_video_prompt"))
        with mock.patch.dict(os.environ, {"VIDEO_PROMPT": "lean"}):
            self.assertEqual(os.getenv(grok_openrouter.LEAN_ENV), grok_openrouter.LEAN)


if __name__ == "__main__":
    unittest.main()
