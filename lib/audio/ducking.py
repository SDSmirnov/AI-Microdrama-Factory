"""
lib/audio/ducking.py — Auto-duck original video audio during dubbed speech.

Detects speech segments in a dubbed MP3, then lowers the original MP4
audio wherever the dub plays. Panels whose `sound_design` asks for silence
bring it to zero over their window in the cut; the two gains combine by min.
"""

import audioop
import json
import logging
import re
import subprocess
from itertools import groupby
from pathlib import Path
from typing import Callable, NamedTuple

from pydub import AudioSegment
from pydub.effects import normalize

logger = logging.getLogger(__name__)

# A sound_design cue that wants the music gone: "silence", "dead silence", "silent", "no music",
# "without music", "dead air", "music cuts", Russian "тишина"/"беззвучно"/"без музыки".
# Word-bounded so "silently" (an action) and "silenced pistol" (a prop) do not match.
SILENCE_RE = re.compile(
    r"\b(?:silence|silent|no\s+music|without\s+music|dead\s+air|music\s+cuts?)\b|тишин|беззвуч|без\s+музык",
    re.IGNORECASE)

# Fade into and out of a silence window, inside it: a 50 ms speech-duck fade on a music bed
# reads as a bad edit, while 0.4 s still lands well inside a 3-4 s pivot panel (clamped to
# half a shorter window, so it always reaches zero).
SILENCE_FADE_MS = 400


class Shot(NamedTuple):
    """One panel as it plays in the cut."""
    scene_id: int
    panel_index: int
    seconds: float
    sound_design: str


def asks_silence(sound_design: str | None) -> bool:
    return bool(SILENCE_RE.search(sound_design or ''))


def media_seconds(path: Path) -> float | None:
    """A media file's duration by ffprobe; None when it cannot be read."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        return float(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


# Where the finished cut's clips live, in order of preference: autocut's trims, else the raw takes.
_CUT_NAME = "clip_{s}_{p:03d}_cut.mp4"
_CLIP_NAME = "clip_{s:02d}_{p:03d}.mp4"


def film_timeline(
    metadata_path: Path,
    cut_dir: Path,
    clips_dir: Path,
    probe: Callable[[Path], float | None] = media_seconds,
) -> list[Shot] | None:
    """Panels in story order with the seconds each plays in the finished cut.

    The cut is autocut's `cut/clip_<S>_<PPP>_cut.mp4` files laid end to end, else the raw
    `clips/clip_<SS>_<PPP>.mp4`; a panel with no file in that source is not in the film.
    A file ffprobe cannot read falls back to the panel's nominal `duration`.
    None (no metadata, or neither directory holds a clip) means there is no timeline.
    """
    try:
        scenes = json.loads(Path(metadata_path).read_text(encoding="utf-8")).get("scenes", [])
    except (OSError, ValueError) as e:
        logger.warning(f"No panel metadata ({e}): ducking under speech only")
        return None
    sources = ((Path(cut_dir), _CUT_NAME, "clip_*_cut.mp4"), (Path(clips_dir), _CLIP_NAME, "clip_*.mp4"))
    source = next(((folder, name) for folder, name, glob in sources if any(folder.glob(glob))), None)
    if source is None:
        logger.warning(f"No clips in {cut_dir} or {clips_dir}: ducking under speech only")
        return None
    folder, name = source
    shots = []
    for scene in sorted(scenes, key=lambda s: s["scene_id"]):
        for panel in sorted(scene.get("panels", []), key=lambda p: p["panel_index"]):
            path = folder / name.format(s=scene["scene_id"], p=panel["panel_index"])
            if not path.exists():
                logger.info(f"{path.name} not in the cut")
                continue
            seconds = probe(path)
            if seconds is None:
                seconds = float(panel.get("duration") or 0)
                logger.warning(f"Cannot read {path.name}: using its nominal {seconds:g}s")
            shots.append(Shot(scene["scene_id"], panel["panel_index"], seconds, panel.get("sound_design", "")))
    return shots


def panel_windows(shots: list[Shot]) -> list[tuple[int, int]]:
    """Each shot's (start_ms, end_ms) with the shots laid end to end from 0."""
    windows, t = [], 0.0
    for shot in shots:
        windows.append((round(t * 1000), round((t + shot.seconds) * 1000)))
        t += shot.seconds
    return windows


def silence_windows(shots: list[Shot]) -> list[tuple[int, int]]:
    """Windows of the shots asking for silence, back-to-back ones merged (no fade between them)."""
    merged: list[tuple[int, int]] = []
    for shot, (start, end) in zip(shots, panel_windows(shots)):
        if not asks_silence(shot.sound_design):
            continue
        if merged and merged[-1][1] == start:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def window_gain(length_ms: int, windows: list[tuple[int, int]], floor: float, fade_ms: int) -> list[float]:
    """Per-millisecond linear gain: `floor` inside each window, ramped over `fade_ms` inside its edges."""
    gains = [1.0] * length_ms
    for start, end in windows:
        start, end = max(0, start), min(length_ms, end)
        fade = min(fade_ms, (end - start) // 2)
        for t in range(start, end):
            ramp = min(1.0, (min(t - start, end - 1 - t) + 1) / fade) if fade > 0 else 1.0
            gains[t] = min(gains[t], 1 - (1 - floor) * ramp)
    return gains


def combine_gains(*envelopes: list[float]) -> list[float]:
    """The quietest envelope at each millisecond."""
    return [min(g) for g in zip(*envelopes)]


def speech_gain(length_ms: int, speech_segments: list[tuple[int, int]],
                duck_db: float = -15, fade_ms: int = 50, padding_ms: int = 100) -> list[float]:
    """`duck_db` over each speech segment widened by `padding_ms`, faded in and out over `fade_ms`."""
    padded = [(s - padding_ms, e + padding_ms) for s, e in speech_segments]
    return window_gain(length_ms, padded, 10 ** (duck_db / 20), fade_ms)


def apply_gain(audio: AudioSegment, gains: list[float]) -> AudioSegment:
    """Scale `audio` by a per-millisecond gain envelope (each run of one gain in one call)."""
    raw, width = audio.raw_data, audio.frame_width
    per_ms = audio.frame_rate / 1000
    out, t = [], 0
    for gain, run in groupby(gains):
        a = round(t * per_ms) * width
        t += sum(1 for _ in run)
        chunk = raw[a:round(t * per_ms) * width if t < len(gains) else len(raw)]
        out.append(chunk if gain == 1 else audioop.mul(chunk, audio.sample_width, gain))
    return audio._spawn(b"".join(out))


def detect_speech_segments(
    audio: AudioSegment,
    threshold_db: float = -40,
    min_silence_ms: int = 300,
) -> list[tuple[int, int]]:
    """Return list of (start_ms, end_ms) speech segments from audio."""
    chunks = [audio[i:i + 10] for i in range(0, len(audio), 10)]
    volume_levels = [chunk.dBFS for chunk in chunks]

    raw_segments: list[tuple[int, int]] = []
    in_speech = False
    speech_start = 0

    for i, level in enumerate(volume_levels):
        time_ms = i * 10
        if level > threshold_db and not in_speech:
            in_speech = True
            speech_start = time_ms
        elif level <= threshold_db and in_speech:
            raw_segments.append((speech_start, time_ms))
            in_speech = False

    if in_speech:
        raw_segments.append((speech_start, len(audio)))

    if not raw_segments:
        return []

    merged: list[tuple[int, int]] = []
    curr_start, curr_end = raw_segments[0]
    for next_start, next_end in raw_segments[1:]:
        if next_start - curr_end < min_silence_ms:
            curr_end = next_end
        else:
            merged.append((curr_start, curr_end))
            curr_start, curr_end = next_start, next_end
    merged.append((curr_start, curr_end))

    return merged


def apply_ducking(
    original: AudioSegment,
    speech_segments: list[tuple[int, int]],
    duck_db: float = -15,
    fade_ms: int = 50,
    padding_ms: int = 100,
) -> AudioSegment:
    """Apply volume ducking to `original` at each (start_ms, end_ms) region."""
    return apply_gain(original, speech_gain(len(original), speech_segments, duck_db, fade_ms, padding_ms))


def run_ducking(
    video_path: str,
    dubbed_path: str,
    output_path: str,
    duck_db: float = -15,
    threshold_db: float = -40,
    min_silence_ms: int = 300,
    fade_ms: int = 50,
    padding_ms: int = 100,
    do_normalize: bool = False,
    metadata_path: str = "cinematic_render/animation_metadata.json",
    cut_dir: str = "cinematic_render/cut",
    clips_dir: str = "cinematic_render/clips",
    silence: bool = True,
) -> None:
    """
    Full ducking pipeline:
      1. Extract original audio from the video
      2. Load dubbed audio
      3. Detect speech in dub
      4. Duck original audio under speech, and mute it over panels whose sound_design asks for silence
      5. Export result
    """
    logger.info(f"Extracting audio from video: {video_path}")
    try:
        original = AudioSegment.from_file(video_path)
    except Exception as e:
        raise RuntimeError(f"Cannot read video {video_path}: {e}") from e

    logger.info(f"Loading dubbed audio: {dubbed_path}")
    try:
        dubbed = AudioSegment.from_file(dubbed_path)
    except Exception as e:
        raise RuntimeError(f"Cannot read dubbed audio {dubbed_path}: {e}") from e

    diff_ms = abs(len(original) - len(dubbed))
    if diff_ms > 1000:
        logger.warning(f"{diff_ms / 1000:.2f}s duration mismatch — files may be out of sync")

    speech = detect_speech_segments(dubbed, threshold_db=threshold_db, min_silence_ms=min_silence_ms)
    if not speech:
        raise RuntimeError("No speech detected. Try a lower --threshold value.")

    logger.info(f"Found {len(speech)} speech segments")
    gains = speech_gain(len(original), speech, duck_db=duck_db, fade_ms=fade_ms, padding_ms=padding_ms)
    shots = film_timeline(Path(metadata_path), Path(cut_dir), Path(clips_dir)) if silence else None
    if shots:
        cut_ms = panel_windows(shots)[-1][1]
        if abs(cut_ms - len(original)) > 1000:
            logger.warning(f"Cut is {cut_ms / 1000:.2f}s, audio {len(original) / 1000:.2f}s — silence windows may be off")
        quiet = silence_windows(shots)
        logger.info(f"Muting {len(quiet)} window(s) whose sound_design asks for silence")
        gains = combine_gains(gains, window_gain(len(original), quiet, 0.0, SILENCE_FADE_MS))
    elif shots is not None:
        logger.warning("No panel of the metadata is in the cut: ducking under speech only")
    ducked = apply_gain(original, gains)

    if do_normalize:
        ducked = normalize(ducked)

    ducked.export(output_path, format="mp3", bitrate="192k")
    logger.info(f"Done: {output_path}  ({len(ducked) / 1000:.2f}s)")
