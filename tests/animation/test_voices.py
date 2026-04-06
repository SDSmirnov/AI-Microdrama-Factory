"""Item 5b (OpenRouter route): per-speaker voice resolution.

OpenRouter refs-only has no <AUDIO_N> passthrough (probe 4: field not in the
API surface, allowed_passthrough_parameters=[] on all grok video models), so
resolve_voice() emits PROSE descriptors bound to character image tags
instead of voice slots. VoiceBite.tag stays empty on this route.
"""
import logging
import unittest


from lib.animation.prompt_builder import build_video_prompt
from lib.animation.refs import RefBite
from lib.animation.voices import resolve_voice
from lib.core.utils import delivery


def _panel(dialogue="Ху (мужской): Опять учения.", settings=None):
    panel = {
        "panel_index": 1,
        "motion_prompt": "He speaks.",
        "dialogue": dialogue,
        "voiceover": "",
        "sound_design": "radio static",
        "visual_start": "MS 35mm eye-level cam@[wall]\nLight: dim",
    }
    if settings is not None:
        panel["voiceover_settings"] = settings
    return panel


def _bites():
    return [
        RefBite("<IMAGE_0>", None, "first_frame", "001_01_static", ""),
        RefBite("<IMAGE_1>", None, "location", "Observation-Post", "a post over a beach"),
        RefBite("<IMAGE_2>", None, "character", "Lin-Wei-ming", "34yo Taiwanese man"),
        RefBite("<IMAGE_3>", None, "character", "Private-Hu", "early-20s conscript"),
    ]


REAL_SETTINGS = {"gender": "male", "actor": "Lin-Wei-ming", "age": "35",
                 "tone": "tired, analytical"}


class ResolveVoiceTests(unittest.TestCase):
    def test_ref_voice_replaces_gender_and_age_and_keeps_panel_tone(self):
        info = {"Lin-Wei-ming": {"voice": "male, ~35, dry low baritone"}}
        p = _panel(dialogue="Линь (мужской): Три-двенадцать.", settings=REAL_SETTINGS)
        v = resolve_voice(p, _bites(), info)[0].descriptor
        self.assertTrue(v.startswith("male, ~35, dry low baritone, tired, analytical delivery"), v)
        self.assertNotIn("35 years", v)

    def test_variation_speaks_with_its_base_voice(self):
        bites = _bites()[:2] + [RefBite("<IMAGE_2>", None, "character", "Lin-Wei-ming-Wounded", "")]
        info = {"Lin-Wei-ming-Wounded": {"character_ref": "Lin-Wei-ming"},
                "Lin-Wei-ming": {"voice": "dry low baritone"}}
        v = resolve_voice(_panel(dialogue="Линь (м): Тихо."), bites, info)[0].descriptor
        self.assertIn("dry low baritone", v)

    def test_nick_matches_actor_keeps_full_profile(self):
        # 'Линь' -> 'lin' matches Lin-Wei-ming, same character the panel's
        # voiceover_settings.actor names — full profile applies.
        p = _panel(dialogue="Линь (мужской): Три-двенадцать.", settings=REAL_SETTINGS)
        voices = resolve_voice(p, _bites())
        self.assertEqual(len(voices), 1)
        v = voices[0]
        self.assertEqual(v.tag, "")  # no AUDIO slots on the OpenRouter route
        self.assertIn("Линь", v.speaker)
        self.assertIn("male", v.descriptor)
        self.assertIn("35", v.descriptor)
        self.assertIn("tired, analytical", v.descriptor)
        self.assertIn("<IMAGE_2> (Lin-Wei-ming)", v.descriptor)

    def test_mismatched_actor_binds_nick_without_profile(self):
        # Data reality (CRAB metadata): 9/13 dialogue panels carry a
        # voiceover_settings.actor that names a DIFFERENT character than the
        # dialogue speaker. The speaker is who the dialogue prefix names, so
        # nick binding wins and the foreign profile (age/tone) must NOT leak
        # onto the other character's voice.
        voices = resolve_voice(_panel(settings=REAL_SETTINGS), _bites())
        v = voices[0]
        self.assertIn("<IMAGE_3> (Private-Hu)", v.descriptor)  # nick 'Ху'->Hu
        self.assertNotIn("Lin-Wei-ming", v.descriptor)
        self.assertNotIn("35", v.descriptor)
        self.assertNotIn("tired", v.descriptor)
        self.assertIn("male", v.descriptor)  # gender from the line annotation

    def test_missing_settings_falls_back_to_transliteration(self):
        # 'Линь' transliterates to 'lin' -> matches Lin-Wei-ming.
        p = _panel(dialogue="Линь (мужской): Три-двенадцать.", settings=None)
        voices = resolve_voice(p, _bites())
        self.assertEqual(len(voices), 1)
        self.assertIn("<IMAGE_2> (Lin-Wei-ming)", voices[0].descriptor)

    def test_three_speakers_all_get_descriptors(self):
        dialogue = "Ху (мужской): Раз.\nГуо (male): Два.\nЛинь (мужской): Три."
        voices = resolve_voice(_panel(dialogue=dialogue, settings=REAL_SETTINGS), _bites())
        self.assertEqual(len(voices), 3)

    def test_actor_absent_from_bites_drops_profile(self):
        # voiceover_settings.actor names a character that is NOT a bite of
        # this panel (CRAB p05 shape): the profile cannot be verified for the
        # speaking nick, so only the annotation gender is used.
        settings = {"gender": "male", "actor": "Chen-Dajie", "age": "55",
                    "tone": "gruff"}
        p = _panel(dialogue="Линь (мужской): Три-двенадцать.", settings=settings)
        voices = resolve_voice(p, _bites())
        v = voices[0]
        self.assertIn("<IMAGE_2> (Lin-Wei-ming)", v.descriptor)
        self.assertNotIn("55", v.descriptor)
        self.assertNotIn("gruff", v.descriptor)

    def test_more_than_three_speakers_capped_and_logged(self):
        dialogue = "Ху (мужской): Раз.\nГуо (male): Два.\nЛинь (мужской): Три.\nЮань (мужской): Четыре."
        with self.assertLogs(level=logging.WARNING):
            voices = resolve_voice(_panel(dialogue=dialogue, settings=REAL_SETTINGS), _bites())
        self.assertEqual(len(voices), 3)

    def test_one_letter_gender_tags_name_the_gender(self):
        """steady_voices shrinks '(муж.)' to '(м)'; the descriptor read it as 'м voice' (WWIMF gemini-2 S1P3)."""
        for tag, word in (("м", "male"), ("ж", "female"), ("m", "male"), ("f", "female"), ("муж.", "male")):
            [v] = resolve_voice(_panel(dialogue=f"Ху ({tag}): Опять учения.", settings={"gender": ""}), [])
            self.assertEqual(v.descriptor, f"{word} voice.", tag)

    def test_no_dialogue_no_voices(self):
        self.assertEqual(resolve_voice(_panel(dialogue=""), _bites()), [])

    def test_voiceover_without_dialogue_gets_the_narrator_voice(self):
        p = {**_panel(dialogue="", settings={"gender": "female", "actor": "Private-Hu", "age": "26",
                                              "tone": "cold"}), "voiceover": "Отступать некуда."}
        [v] = resolve_voice(p, _bites())
        self.assertEqual((v.kind, v.speaker), ("voiceover", "Private-Hu"))
        self.assertIn("female voice, ~26 years old, cold delivery", v.descriptor)
        self.assertIn("<IMAGE_3>", v.descriptor)
        audio = build_video_prompt(p, _bites(), [v], 4).split("AUDIO:")[1]
        self.assertIn("Voice: Private-Hu: female voice", audio)
        self.assertIn("Private-Hu speaks it, lips do not move", audio)

    def test_voiceover_beside_dialogue_keeps_dialogue_voices_only(self):
        p = {**_panel(settings=REAL_SETTINGS), "voiceover": "Тихо."}
        self.assertEqual({v.kind for v in resolve_voice(p, _bites())}, {"dialogue"})


class VoiceRenderTests(unittest.TestCase):
    def test_descriptors_rendered_in_audio_block(self):
        # Speaker nick and settings.actor disagree (real CRAB data shape):
        # render the nick-bound descriptor, not the foreign profile.
        p = _panel(dialogue="Линь (мужской): Три-двенадцать.", settings=REAL_SETTINGS)
        voices = resolve_voice(p, _bites())
        prompt = build_video_prompt(p, _bites(), voices, 4)
        audio = prompt.split("AUDIO:")[1]
        self.assertIn("Линь", audio)
        self.assertIn("tired, analytical", audio)
        self.assertIn("<IMAGE_2>", audio)

    def test_a_continued_line_is_no_second_speaker(self):
        """WWIMF S2P5: a quote broken over two lines locked 'Exactly 2 persons speak (Мужчина, )'."""
        p = _panel(dialogue="Ху (м): «Здесь решения принимаю я.»\n«А твоя задача — подчиняться.»")
        prompt = build_video_prompt(p, _bites(), resolve_voice(p, _bites()), 4)
        self.assertIn("Exactly 1 person speaks in this clip (Ху)", prompt)

    def test_no_voices_audio_block_unchanged(self):
        p = _panel(settings=REAL_SETTINGS)
        a = build_video_prompt(p, _bites(), resolve_voice(p, _bites()), 4).split("AUDIO:")[1]
        b = build_video_prompt(p, _bites(), [], 4).split("AUDIO:")[1]
        # descriptor line present in (a), absent in (b); dialogue unaffected
        self.assertIn("Voice:", a)
        self.assertNotIn("Voice:", b)
        self.assertIn("Ху (мужской): Опять учения.", a)
        self.assertIn("Ху (мужской): Опять учения.", b)




BILLIONAIRE = {
    "Ruslan-Vikontov": {"type": "Character", "aliases": ["Руслан"],
                        "video_visual_desc": "A powerful, handsome man of 55 with salt-and-pepper hair."},
    "Alisa": {"type": "Character", "aliases": ["Алиса"],
              "video_visual_desc": "A tall, slender, platinum blonde woman in her late 20s."},
}
ALISA_SETTINGS = {"gender": "female", "actor": "Alisa", "age": "24", "tone": "pensive"}
TWO_LINES = "Руслан (м): Суета убивает всё живое.\nАлиса (ж): Люблю, когда тихо."


class BillionaireVoiceTests(unittest.TestCase):
    """Billionaire S1P4: voiceover_settings (Alisa's) gave Ruslan a female voice; his ~32 contradicted 'man of 55'."""

    def bites(self):
        return [RefBite("<IMAGE_2>", None, "character", "Alisa", ""),
                RefBite("<IMAGE_3>", None, "character", "Ruslan-Vikontov", "")]

    def test_line_tag_beats_the_narrators_settings(self):
        voices = resolve_voice(_panel(TWO_LINES, ALISA_SETTINGS), self.bites(), BILLIONAIRE)
        ruslan, alisa = voices
        self.assertIn("male voice", ruslan.descriptor)
        self.assertNotIn("female", ruslan.descriptor)
        self.assertNotIn("pensive", ruslan.descriptor)
        self.assertIn("female voice", alisa.descriptor)
        self.assertIn("pensive delivery", alisa.descriptor)

    def test_age_comes_from_the_refs_look(self):
        settings = {"gender": "male", "actor": "Ruslan-Vikontov", "age": "32", "tone": "smug"}
        ruslan, = resolve_voice(_panel("Руслан (м): Девушка глубокая.", settings), self.bites(), BILLIONAIRE)
        self.assertIn("~55 years old", ruslan.descriptor)
        self.assertNotIn("32", ruslan.descriptor)
        alisa, = resolve_voice(_panel("Алиса (ж): Пойдём.", {}), self.bites(), BILLIONAIRE)
        self.assertIn("in her late 20s", alisa.descriptor)

    def test_untagged_speaker_takes_gender_from_the_refs_look(self):
        ruslan, = resolve_voice(_panel("Руслан: Михаил, давай ко мне!", ALISA_SETTINGS), self.bites(), BILLIONAIRE)
        self.assertIn("male voice", ruslan.descriptor)
        self.assertNotIn("female", ruslan.descriptor)


class SimpleSpeechTests(unittest.TestCase):
    """The simple (x.ai) prompt: speakers named as START names them, with frame side and voice."""

    def test_two_speakers_are_bound_to_their_frame_sides(self):
        from lib.animation.voices import simple_speech
        panel = {**_panel(TWO_LINES, ALISA_SETTINGS),
                 "visual_start": "MS 19mm\nRuslan-Vikontov: frame-left MG, seated\nAlisa: frame-right BG, seated"}
        speech = simple_speech(panel, BILLIONAIRE)
        self.assertIn('Ruslan-Vikontov (frame-left, male voice, ~55 years old): "Суета убивает всё живое."', speech)
        self.assertIn('Alisa (frame-right, female voice, in her late 20s, pensive): "Люблю, когда тихо."', speech)
        self.assertIn("one after another, in this order. Only the speaking person's lips move.", speech)

    def test_speaker_not_drawn_speaks_off_screen(self):
        from lib.animation.voices import simple_speech
        panel = {**_panel("Руслан (м): Как тебе ночная Москва?", {}), "visual_start": "CU\nAlisa: frame-center FG"}
        self.assertIn("Ruslan-Vikontov (off-screen, no lips in frame move, male voice", simple_speech(panel, BILLIONAIRE))
        self.assertNotIn("Only the speaking person's lips move", simple_speech(panel, BILLIONAIRE))

    def test_a_voiceover_beside_dialogue_is_heard_too(self):
        """Sevens.07 S1P2, S2P3, S6P6: the simple prompt dropped the thought of a panel where someone speaks."""
        from lib.animation.voices import simple_speech
        panel = {**_panel("Руслан (м): Ну что?", ALISA_SETTINGS), "voiceover": "Он знает.", "visual_start": "MS\nRuslan-Vikontov: frame-left"}
        speech = simple_speech(panel, BILLIONAIRE)
        self.assertIn('"Ну что?"', speech)
        self.assertIn('OFF-SCREEN NARRATOR FEMALE VOICE OVER (in her late 20s, pensive); no one in frame moves their lips to it, '
                      'and it overlaps no line: "Он знает."', speech)

    def test_laughter_leaves_the_line_as_a_delivery_cue(self):
        from lib.animation.voices import simple_speech
        panel = {**_panel("Руслан (м): Ха-ха-ха! Девушка глубокая.", {}), "visual_start": "MS\nRuslan-Vikontov: frame-left"}
        speech = simple_speech(panel, BILLIONAIRE)
        self.assertIn('Ruslan-Vikontov (frame-left, male voice, ~55 years old, laughing): "Девушка глубокая."', speech)
        self.assertNotIn("Ха", speech)

    def test_laughter_only_line_is_a_wordless_sound_not_silence(self):
        from lib.animation.voices import SILENCE, WORDLESS, simple_speech
        panel = {**_panel("Руслан (м): Ха! ха! ха! — хе! хе! хе!", {}), "visual_start": "MS\nRuslan-Vikontov: frame-left"}
        speech = simple_speech(panel, BILLIONAIRE)
        self.assertTrue(speech.startswith(WORDLESS), speech)
        self.assertIn("non-verbal only, no words: laughs, chuckles", speech)
        self.assertNotIn('"', speech)
        self.assertNotIn(SILENCE, speech)
        self.assertNotIn("lips move", speech)

    def test_geometry_free_start_still_puts_the_speaker_on_screen(self):
        """Billionaire S3P3: START lines with no frame side (the blocking holds them) read as off-screen."""
        from lib.animation.voices import simple_speech
        panel = {**_panel("Руслан (м): Ну что?", {}), "visual_start": "MS\nRuslan-Vikontov: standing, gaze:Alisa"}
        self.assertIn('Ruslan-Vikontov (on screen, male voice', simple_speech(panel, BILLIONAIRE))
        panel = {**_panel("Руслан (м): Ну что?", {}), "visual_start": "MS",
                 "state": {"actors": [{"name": "Ruslan-Vikontov", "in_frame": True}]}}
        self.assertIn('Ruslan-Vikontov (on screen, male voice', simple_speech(panel, BILLIONAIRE))

    def test_voiceover_keeps_the_narrators_gender_and_silence_has_its_line(self):
        from lib.animation.voices import SILENCE, simple_speech
        panel = {**_panel("", ALISA_SETTINGS), "voiceover": "Мне нужен ты весь."}
        self.assertIn('OFF-SCREEN NARRATOR FEMALE VOICE OVER (in her late 20s, pensive)', simple_speech(panel, BILLIONAIRE))
        self.assertEqual(simple_speech(_panel("", {})), SILENCE)


class DeliveryTests(unittest.TestCase):
    """utils.delivery: written laughter and stage marks out of the spoken text (Amontillado's 'Ha! ha! ha!')."""

    def test_amontillado_laughter_only(self):
        self.assertEqual(delivery("Ha! ha! ha! — he! he! he!"), ("", ["laughs", "chuckles"]))

    def test_mixed_line_keeps_the_words(self):
        self.assertEqual(delivery("Ha! ha! ha! — he! he! he! — a very good joke indeed — an excellent jest."),
                         ("a very good joke indeed — an excellent jest.", ["laughs", "chuckles"]))
        self.assertEqual(delivery("hahaha, fine"), ("fine", ["laughs"]))

    def test_russian(self):
        self.assertEqual(delivery("Ха-ха-ха! Ну ты даёшь."), ("Ну ты даёшь.", ["laughs"]))
        self.assertEqual(delivery("Да, хе-хе, конечно"), ("Да, конечно", ["chuckles"]))
        self.assertEqual(delivery("Хи-хи."), ("", ["giggles"]))

    def test_stage_marks(self):
        self.assertEqual(delivery("(смеётся) Хватит."), ("Хватит.", ["смеётся"]))
        self.assertEqual(delivery("*laughs* Fine. [sighs]"), ("Fine.", ["laughs", "sighs"]))

    def test_words_holding_ha_stay(self):
        for line in ("Give me your hand.", "Хата сгорела, хохол.", "He said hi.", "Ha! You came."):
            self.assertEqual(delivery(line), (line, []))
