# Jessie's Moment
# Copyright (C) 2026 Kurt Logan
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Auto-align LRC lyrics to the audio file using the vocals stem.

LRCLIB's timestamps are anchored to the studio release of a song. When the
audio file the user feeds in is a different cut (a YouTube live performance,
a remix, a clip with an intro skipped, etc.) the time origins don't match,
producing a constant offset between sung lyric and displayed lyric.

This module does two jobs against the vocals stem Demucs produces:

1. **Coarse alignment** (``compute_auto_offset``) — locate the first sustained
   singing in the audio and shift the LRC so its first lyric line matches.
2. **Fine alignment** (``detect_vocal_onsets``) — find every syllable-level
   onset in the vocals stem so the player can map words to actual sung
   timing instead of guessing with even spacing.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import wave

import numpy as np

from src import config

# Anything quieter than this in the vocals stem is treated as silence. The
# vocals stem from Demucs is fairly clean, so a relaxed threshold (–30 dB)
# catches sustained singing without latching onto stray bleed.
_VOCAL_THRESHOLD_DB = -30
_MIN_SILENCE_SECONDS = 0.4

_SILENCE_END_RE = re.compile(r"silence_end:\s*([\d.]+)")
_SILENCE_START_RE = re.compile(r"silence_start:\s*([\d.]+)")


def _ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def _read_wav_mono(path: str) -> tuple[np.ndarray, int]:
    """Load a WAV as a mono float32 array in [-1, 1]."""
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        sw = w.getsampwidth()
        ch = w.getnchannels()
        raw = w.readframes(w.getnframes())
    dtype = {1: np.int8, 2: np.int16, 4: np.int32}[sw]
    audio = np.frombuffer(raw, dtype=dtype)
    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    audio = audio.astype(np.float32)
    peak = np.max(np.abs(audio))
    if peak > 0:
        audio /= peak
    return audio, sr


def detect_vocal_onsets(
    vocals_path: str,
    *,
    n_fft: int = config.ONSET_FFT_SIZE,
    hop: int = config.ONSET_HOP_SIZE,
    threshold_factor: float = config.ONSET_THRESHOLD_FACTOR,
    min_gap_seconds: float = config.ONSET_MIN_GAP_SECONDS,
) -> list[float]:
    """Return sorted vocal onset times (seconds) using spectral-flux detection.

    Spectral flux measures positive frame-to-frame change in magnitude
    spectrum. Local maxima above a rolling-mean threshold are taken as
    onsets — this catches syllable-level transitions even when the singer
    holds a continuous tone, where silence-based detection finds nothing.

    Returns an empty list on read failure. Runs in roughly real-time/20 on a
    modern machine (≈0.2 s for a 3-minute song).
    """
    try:
        audio, sr = _read_wav_mono(vocals_path)
    except (OSError, wave.Error, ValueError):
        return []
    if len(audio) < n_fft * 2:
        return []

    window = np.hanning(n_fft).astype(np.float32)
    n_frames = 1 + (len(audio) - n_fft) // hop
    if n_frames < 4:
        return []

    # Vectorised STFT magnitude via stride tricks.
    shape = (n_frames, n_fft)
    strides = (audio.strides[0] * hop, audio.strides[0])
    frames = np.lib.stride_tricks.as_strided(audio, shape=shape, strides=strides)
    spec = np.abs(np.fft.rfft(frames * window, axis=1))

    # Spectral flux: sum of positive bin-wise frame-to-frame changes.
    diff = np.diff(spec, axis=0)
    np.maximum(diff, 0, out=diff)
    flux = diff.sum(axis=1)

    # Light smoothing knocks out single-frame spikes from noise.
    smooth_kernel = np.ones(3, dtype=np.float32) / 3
    flux = np.convolve(flux, smooth_kernel, mode="same")

    # Locally adaptive threshold so quiet sections don't lose all their
    # onsets to a global threshold pulled up by loud choruses.
    fps = sr / hop
    local_window = max(int(2.0 * fps), 7)
    mean_kernel = np.ones(local_window, dtype=np.float32) / local_window
    local_mean = np.convolve(flux, mean_kernel, mode="same")
    threshold = local_mean * threshold_factor

    # Local maxima above threshold.
    peak_mask = (
        (flux[1:-1] > flux[:-2])
        & (flux[1:-1] > flux[2:])
        & (flux[1:-1] > threshold[1:-1])
    )
    candidate_idx = np.flatnonzero(peak_mask) + 1

    # Enforce minimum gap so we don't double-count rapid transients.
    min_distance = max(int(min_gap_seconds * fps), 1)
    if len(candidate_idx) == 0:
        return []
    kept: list[int] = [int(candidate_idx[0])]
    for i in candidate_idx[1:]:
        if int(i) - kept[-1] >= min_distance:
            kept.append(int(i))

    return [k * hop / sr for k in kept]


def detect_first_vocal_time(vocals_path: str) -> float | None:
    """Return seconds-from-start where the vocals stem first becomes audible.

    Returns 0.0 if the file starts with sound, None if ffmpeg is unavailable
    or the analysis fails.
    """
    if not _ffmpeg_available():
        return None

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        vocals_path,
        "-af",
        f"silencedetect=noise={_VOCAL_THRESHOLD_DB}dB:d={_MIN_SILENCE_SECONDS}",
        "-f",
        "null",
        "-",
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=120
        )
    except (subprocess.TimeoutExpired, OSError):
        return None

    output = (result.stderr or "") + (result.stdout or "")
    if not output:
        return None

    # silencedetect emits "silence_start: 0" then "silence_end: X" if the file
    # opens with silence. If we don't see a leading silence_start at 0, the
    # file is loud from the very start.
    leading_silence = re.search(r"silence_start:\s*0(?:\.0+)?\b", output)
    if leading_silence is None:
        return 0.0

    end_match = _SILENCE_END_RE.search(output, leading_silence.end())
    if end_match is None:
        return None
    return float(end_match.group(1))


def compute_auto_offset(
    lyrics: list[dict],
    vocals_path: str,
    *,
    min_meaningful: float = 0.5,
    max_reasonable: float = 60.0,
) -> float:
    """Return a lyric_offset that lines up the LRC with the audio.

    Positive offset = look up later lyrics earlier in playback (i.e. shift
    lyric display *earlier* in real time). The Player adds this offset to its
    lookup position, so passing the result of this function as the initial
    lyric_offset will pre-align the karaoke display.

    Returns 0.0 when:
      * the vocals stem can't be analysed (no ffmpeg, file missing),
      * the LRC has no non-empty entries,
      * the computed shift is below ``min_meaningful`` (already aligned),
      * the computed shift exceeds ``max_reasonable`` (probably a detection
        error rather than a real offset).
    """
    if not lyrics:
        return 0.0

    first_lyric_time = next(
        (entry["time"] for entry in lyrics if entry.get("text", "").strip()),
        None,
    )
    if first_lyric_time is None:
        return 0.0

    audio_vocal_time = detect_first_vocal_time(vocals_path)
    if audio_vocal_time is None:
        return 0.0

    offset = first_lyric_time - audio_vocal_time

    if abs(offset) < min_meaningful:
        return 0.0
    if abs(offset) > max_reasonable:
        return 0.0
    return offset
