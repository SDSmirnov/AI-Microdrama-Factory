"""TTS speaks words only: written laughter and stage marks become the tone (Amontillado's 'Ha! ha! ha!')."""
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock


from lib.audio.tts import OPENROUTER_VOICE_MAP, VOICE_MAP, generate_speech, voice_map_for
from lib.llm.openrouter import TTS_MODEL, OpenRouterLLM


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


class OpenRouterSpeechTests(unittest.TestCase):
    """OpenRouter speaks through its Speech API with Gemini TTS; openai/gpt-audio* keeps the chat path."""

    def _llm(self, tts_model=""):
        with mock.patch.dict("os.environ", {"AI_TTS_MODEL": ""}):
            return OpenRouterLLM(api_key="k", text_model="t", image_model="i", tts_model=tts_model)

    def _speak(self, body, out, tone="sad", headers=None):
        llm = self._llm()
        resp = mock.Mock(status_code=200, content=body, headers=headers or {})
        with mock.patch("lib.llm.openrouter.requests.post", return_value=resp) as post:
            ok = llm.make_speech("Привет.", "Kore", out, tone=tone)
        return ok, post

    def test_default_model_and_gemini_voices(self):
        llm = self._llm()
        self.assertEqual(llm.tts_model, TTS_MODEL)
        self.assertIs(voice_map_for(llm), VOICE_MAP)
        self.assertIs(voice_map_for(self._llm("openai/gpt-audio")), OPENROUTER_VOICE_MAP)
        self.assertIs(voice_map_for(mock.Mock()), VOICE_MAP)

    def test_env_picks_the_model(self):
        with mock.patch.dict("os.environ", {"AI_TTS_MODEL": "openai/gpt-audio"}):
            self.assertEqual(OpenRouterLLM(api_key="k", text_model="t", image_model="i").tts_model,
                             "openai/gpt-audio")

    def test_tone_rides_as_a_tag_and_wav_is_saved_as_is(self):
        wav = b"RIFF" + b"\0" * 40
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "a.wav"
            ok, post = self._speak(wav, out)
            self.assertTrue(ok)
            self.assertEqual(out.read_bytes(), wav)
        url, = post.call_args.args
        self.assertTrue(url.endswith("/audio/speech"))
        self.assertEqual(post.call_args.kwargs["json"], {"model": TTS_MODEL, "input": "[sad] Привет.",
                                                         "voice": "Kore", "response_format": "wav"})

    def test_neutral_tone_adds_no_tag(self):
        with tempfile.TemporaryDirectory() as d:
            _, post = self._speak(b"RIFF....", Path(d) / "a.wav", tone="neutral")
        self.assertEqual(post.call_args.kwargs["json"]["input"], "Привет.")

    def test_bare_pcm_is_wrapped(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "a.wav"
            self.assertTrue(self._speak(b"\1\0" * 2400, out)[0])
            with wave.open(str(out)) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()),
                                 (1, 2, 24000, 2400))

    def test_empty_audio_fails(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("lib.llm.base.time.sleep"):
            ok, _ = self._speak(b"", Path(d) / "a.wav")
        self.assertFalse(ok)


class ChatSpeechTests(unittest.TestCase):
    """openai/gpt-audio streams its line: a line spoken halfway is an error, never a saved file."""

    AUDIO = b'data: {"choices": [{"delta": {"audio": {"data": "AQABAAEA"}}}]}'
    DONE = b"data: [DONE]"

    def _speak(self, *bodies):
        with mock.patch.dict("os.environ", {"AI_TTS_MODEL": ""}):
            llm = OpenRouterLLM(api_key="k", text_model="t", image_model="i", tts_model="openai/gpt-audio")
        self.resps = [mock.Mock(status_code=200, **{"iter_lines.return_value": list(b)}) for b in bodies]
        with tempfile.TemporaryDirectory() as d, mock.patch("lib.llm.base.time.sleep"), \
                mock.patch("lib.llm.openrouter.requests.post", side_effect=self.resps) as post:
            out = Path(d) / "a.wav"
            ok = llm.make_speech("Привет.", "alloy", out)
            frames = wave.open(str(out)).getnframes() if out.exists() else 0
        return ok, frames, post.call_count

    def test_a_whole_stream_is_saved_and_closed(self):
        self.assertEqual(self._speak([b": OPENROUTER PROCESSING", b"", self.AUDIO, self.AUDIO, self.DONE]), (True, 6, 1))
        self.resps[0].close.assert_called_once()

    def test_an_error_midway_is_retried_not_saved(self):
        error = b'data: {"error": {"code": 502, "message": "provider down"}, "choices": []}'
        self.assertEqual(self._speak([self.AUDIO, error], [self.AUDIO, self.DONE]), (True, 3, 2))

    def test_a_cut_stream_is_retried_then_fails(self):
        self.assertEqual(self._speak(*[[self.AUDIO]] * 3), (False, 0, 3))


