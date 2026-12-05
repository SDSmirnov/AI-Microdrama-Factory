import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.audio import dynamic_subtitles

ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 64
PlayResY: 64

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Hi
"""


class AssFilterTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not installed')
    def test_a_path_with_filtergraph_characters_renders(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "subs [x], it's: odd"
            folder.mkdir()
            (folder / 'a.ass').write_text(ASS)
            run = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=black:s=64x64:d=1',
                                  '-vf', dynamic_subtitles._ass_filter(str(folder / 'a.ass')), '-frames:v', '1',
                                  str(Path(tmp) / 'o.png')], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


class WhisperTempTests(unittest.TestCase):
    def test_the_temp_wav_goes_when_whisper_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            video, cache = Path(tmp) / 'v.mp4', Path(tmp) / 'words.json'
            video.write_bytes(b'')
            model = mock.Mock(transcribe=mock.Mock(side_effect=RuntimeError('whisper')))
            with mock.patch.object(dynamic_subtitles, 'load_whisper', return_value=model), \
                    mock.patch.object(dynamic_subtitles, '_extract_audio_wav',
                                      side_effect=lambda _, wav: Path(wav).write_bytes(b'RIFF')), \
                    self.assertRaises(RuntimeError):
                dynamic_subtitles._whisper_word_timestamps(str(video), str(cache))
            self.assertEqual(list(Path(tmp).glob('*.wav')), [])


if __name__ == '__main__':
    unittest.main()
