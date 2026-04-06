"""Audio models follow the environment: Whisper size/device/precision and the dubbing text model."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock


from lib.audio import whisper
from lib.commands import audio
from lib.llm.openrouter import OpenRouterLLM


class WhisperConfigTests(unittest.TestCase):
    def _loaded(self, **env):
        with mock.patch.dict(os.environ), mock.patch.object(whisper, 'WhisperModel') as model:
            for key in ('AI_WHISPER_MODEL', 'AI_WHISPER_DEVICE', 'AI_WHISPER_COMPUTE'):
                os.environ.pop(key, None)
            os.environ.update(env)
            whisper.load_whisper()
        return model.call_args

    def test_defaults_are_medium_on_cpu_in_int8(self):
        self.assertEqual(self._loaded(), mock.call('medium', device='cpu', compute_type='int8'))

    def test_env_selects_model_device_and_precision(self):
        self.assertEqual(self._loaded(AI_WHISPER_MODEL='large-v3', AI_WHISPER_DEVICE='cuda',
                                      AI_WHISPER_COMPUTE='float16'),
                         mock.call('large-v3', device='cuda', compute_type='float16'))

    def test_missing_package_says_how_to_install(self):
        with mock.patch.object(whisper, 'WhisperModel', None), self.assertRaisesRegex(RuntimeError, 'pip install'):
            whisper.load_whisper()


class DubbingModelTests(unittest.TestCase):
    def test_dub_runs_on_the_llm_backend_with_the_configured_text_model(self):
        args = SimpleNamespace(llm='openrouter', video='v.mp4', output='o.mp3', context='', plan_cache='p',
                               transcription_cache='t')
        env = {'AI_TEXT_MODEL': 'deepseek/x', 'AI_TEXT_LLM': '', 'OPENROUTER_API_KEY': 'k'}
        with mock.patch.dict(os.environ, env), mock.patch.object(audio, 'run_dubbing') as run:
            audio.cmd_dub(args)
        llm = run.call_args.kwargs['llm']
        self.assertIsInstance(llm, OpenRouterLLM)
        self.assertEqual(llm.text_model, 'deepseek/x')


