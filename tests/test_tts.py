"""TTS speaks words only: written laughter and stage marks become the tone (Amontillado's 'Ha! ha! ha!')."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.audio.tts import generate_speech


class GenerateSpeechTests(unittest.TestCase):
    def _speak(self, text, tone="neutral"):
        llm = mock.Mock()
        llm.make_speech.return_value = True
        return generate_speech(text, "male", tone, Path("out.wav"), llm=llm), llm.make_speech

    def test_laughter_leaves_the_text_and_joins_the_tone(self):
        ok, speak = self._speak("Ха-ха-ха! Ну ты даёшь.", tone="smug")
        self.assertTrue(ok)
        speak.assert_called_once_with("Ну ты даёшь.", "Rasalgethi", Path("out.wav"), tone="smug, laughing")

    def test_stage_mark_replaces_a_neutral_tone(self):
        _, speak = self._speak("[sighs] Fine.")
        speak.assert_called_once_with("Fine.", "Rasalgethi", Path("out.wav"), tone="sighs")

    def test_laughter_only_line_is_not_spoken(self):
        ok, speak = self._speak("Ha! ha! ha! — he! he! he!")
        self.assertFalse(ok)
        speak.assert_not_called()

    def test_plain_line_untouched(self):
        _, speak = self._speak("Give me your hand.")
        speak.assert_called_once_with("Give me your hand.", "Rasalgethi", Path("out.wav"), tone="neutral")


if __name__ == "__main__":
    unittest.main()
