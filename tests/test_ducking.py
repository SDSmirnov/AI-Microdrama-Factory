"""Ducking lowers only the padded speech regions, mutes sound_design silence, and reports failures as exceptions."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydub import AudioSegment
from pydub.generators import Sine

from lib.audio import ducking


def _tone(ms):
    return Sine(440).to_audio_segment(duration=ms).set_channels(1)


class ApplyDuckingTests(unittest.TestCase):
    def test_only_padded_regions_are_lowered(self):
        orig = _tone(3000)
        out = ducking.apply_ducking(orig, [(1000, 1500)], duck_db=-20, fade_ms=0, padding_ms=100)
        self.assertEqual(len(out), len(orig))
        self.assertAlmostEqual(out[:850].dBFS, orig[:850].dBFS, places=1)
        self.assertAlmostEqual(out[950:1550].dBFS, orig[950:1550].dBFS - 20, delta=0.5)
        self.assertAlmostEqual(out[1700:].dBFS, orig[1700:].dBFS, places=1)

    def test_fade_ramps_from_full_level_not_from_silence(self):
        out = ducking.apply_ducking(_tone(3000), [(1000, 1500)], duck_db=-20, fade_ms=50, padding_ms=0)
        self.assertGreater(out[1000:1005].dBFS, out[1100:1400].dBFS)


class SilenceCueTests(unittest.TestCase):
    def test_silence_cues_match(self):
        for cue in ('silence', 'Dead silence.', 'pin-drop silence building to heartbeat at 5s',
                    'smash cut to silence', 'silent', 'NO MUSIC, only dripping water', 'without music',
                    'dead air', 'music cuts on the slap', 'Полная тишина', 'в тишине капает вода',
                    'беззвучно', 'без музыки'):
            self.assertTrue(ducking.asks_silence(cue), cue)

    def test_other_cues_do_not(self):
        for cue in ('', None, 'ambient hum', 'bass drop on cut', 'she walks silently',
                    'silenced pistol cough', 'music swells', 'гул ветра'):
            self.assertFalse(ducking.asks_silence(cue), cue)


def _shot(seconds, sound='ambient hum', s=1, p=1):
    return ducking.Shot(s, p, seconds, sound)


class TimelineTests(unittest.TestCase):
    def test_windows_lay_shots_end_to_end(self):
        self.assertEqual(ducking.panel_windows([_shot(2.5), _shot(1.25), _shot(4)]),
                         [(0, 2500), (2500, 3750), (3750, 7750)])

    def test_back_to_back_silent_shots_merge(self):
        shots = [_shot(2), _shot(1, 'silence'), _shot(3, 'dead silence'), _shot(2), _shot(1, 'тишина')]
        self.assertEqual(ducking.silence_windows(shots), [(2000, 6000), (8000, 9000)])

    def _write(self, d, scenes):
        meta = Path(d) / 'meta.json'
        meta.write_text(json.dumps({'scenes': scenes}), encoding='utf-8')
        return meta

    def test_cut_clips_give_real_durations_in_story_order(self):
        scenes = [{'scene_id': 2, 'panels': [{'panel_index': 1, 'duration': 6, 'sound_design': 'silence'}]},
                  {'scene_id': 1, 'panels': [{'panel_index': 2, 'duration': 6, 'sound_design': 'hum'},
                                             {'panel_index': 1, 'duration': 6, 'sound_design': 'rain'},
                                             {'panel_index': 3, 'duration': 6, 'sound_design': 'gone'}]}]
        with tempfile.TemporaryDirectory() as d:
            cut, clips = Path(d) / 'cut', Path(d) / 'clips'
            cut.mkdir()
            for name in ('clip_1_001_cut.mp4', 'clip_1_002_cut.mp4', 'clip_2_001_cut.mp4'):
                (cut / name).touch()
            real = {'clip_1_001_cut.mp4': 3.2, 'clip_1_002_cut.mp4': None, 'clip_2_001_cut.mp4': 2.0}
            shots = ducking.film_timeline(self._write(d, scenes), cut, clips, probe=lambda p: real[p.name])
        self.assertEqual(shots, [(1, 1, 3.2, 'rain'), (1, 2, 6.0, 'hum'), (2, 1, 2.0, 'silence')])

    def test_raw_clips_when_nothing_is_cut(self):
        scenes = [{'scene_id': 3, 'panels': [{'panel_index': 1, 'sound_design': 'silence'}]}]
        with tempfile.TemporaryDirectory() as d:
            clips = Path(d) / 'clips'
            clips.mkdir()
            (clips / 'clip_03_001.mp4').touch()
            shots = ducking.film_timeline(self._write(d, scenes), Path(d) / 'cut', clips, probe=lambda p: 4.0)
        self.assertEqual(shots, [(3, 1, 4.0, 'silence')])

    def test_no_metadata_or_no_clips_is_no_timeline(self):
        with tempfile.TemporaryDirectory() as d, self.assertLogs(ducking.logger, 'WARNING'):
            self.assertIsNone(ducking.film_timeline(Path(d) / 'missing.json', Path(d), Path(d)))
            self.assertIsNone(ducking.film_timeline(self._write(d, []), Path(d) / 'cut', Path(d) / 'clips'))


class GainEnvelopeTests(unittest.TestCase):
    def test_window_reaches_floor_after_fade_inside_it(self):
        gains = ducking.window_gain(3000, [(1000, 2000)], 0.0, 400)
        self.assertEqual(gains[999], 1.0)
        self.assertEqual(gains[1399:1601], [0.0] * 202)
        self.assertTrue(0 < gains[1200] < 1)
        self.assertEqual(gains[2000], 1.0)

    def test_short_window_still_reaches_floor(self):
        gains = ducking.window_gain(1000, [(100, 300)], 0.0, 400)
        self.assertEqual(gains[199], 0.0)

    def test_combine_takes_the_quieter_gain(self):
        speech = ducking.speech_gain(3000, [(500, 1500)], duck_db=-20, fade_ms=0, padding_ms=0)
        quiet = ducking.window_gain(3000, [(1000, 2500)], 0.0, 0)
        combined = ducking.combine_gains(speech, quiet)
        self.assertEqual(combined[200], 1.0)
        self.assertAlmostEqual(combined[700], 0.1)
        self.assertEqual(combined[1200], 0.0)
        self.assertEqual(combined[2000], 0.0)
        self.assertEqual(combined[2700], 1.0)

    def test_apply_gain_mutes_and_keeps_length(self):
        orig = _tone(2000)
        out = ducking.apply_gain(orig, ducking.window_gain(len(orig), [(500, 1500)], 0.0, 0))
        self.assertEqual(len(out), len(orig))
        self.assertEqual(out[600:1400].rms, 0)
        self.assertAlmostEqual(out[:450].dBFS, orig[:450].dBFS, places=1)


class RunDuckingErrorTests(unittest.TestCase):
    def test_unreadable_input_raises_instead_of_exiting(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                ducking.run_ducking(str(Path(d) / 'missing.mp4'), str(Path(d) / 'missing.mp3'), str(Path(d) / 'o.mp3'))


    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not installed')
    def test_an_mkv_video_and_a_wav_dub_are_read(self):
        with tempfile.TemporaryDirectory() as d:
            video, dub, out = (str(Path(d) / n) for n in ('video.mkv', 'dub.wav', 'o.mp3'))
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=duration=1.5', '-f', 'lavfi',
                            '-i', 'color=black:s=64x64:d=1.5', '-shortest', video], check=True)
            _tone(1500).export(dub, format='wav')
            ducking.run_ducking(video, dub, out)
            self.assertTrue(Path(out).stat().st_size)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not installed')
    def test_a_silent_panel_mutes_its_window_and_the_flag_turns_it_off(self):
        scenes = [{'scene_id': 1, 'panels': [{'panel_index': 1, 'duration': 2, 'sound_design': 'wind'},
                                             {'panel_index': 2, 'duration': 2, 'sound_design': 'dead silence'}]}]
        with tempfile.TemporaryDirectory() as d:
            video, dub, meta, cut = (Path(d) / n for n in ('video.wav', 'dub.wav', 'meta.json', 'cut'))
            _tone(4000).export(video, format='wav')
            (_tone(300) + AudioSegment.silent(3700)).export(dub, format='wav')
            meta.write_text(json.dumps({'scenes': scenes}), encoding='utf-8')
            cut.mkdir()
            for p in (1, 2):
                (cut / f'clip_1_{p:03d}_cut.mp4').touch()  # unreadable: nominal durations
            for silence, expect_muted in ((True, True), (False, False)):
                out = Path(d) / f'o{silence}.mp3'
                ducking.run_ducking(str(video), str(dub), str(out), metadata_path=str(meta),
                                    cut_dir=str(cut), clips_dir=str(Path(d) / 'clips'), silence=silence)
                mid = AudioSegment.from_file(out)[2700:3300]
                self.assertEqual(mid.rms < 50, expect_muted)

if __name__ == '__main__':
    unittest.main()
