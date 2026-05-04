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

"""Tunable settings for Jessie's Moment.

Edit values here to customise behaviour. All settings are documented in
``README.md`` under "Configuration". Most changes take effect on the next
app launch; a few (e.g. window size) require a full restart.

Values that affect cached data (Whisper model, onset FFT params) trigger
re-processing for new songs only; existing library entries keep their
previously-computed timings until you re-add the song.
"""
from __future__ import annotations

from pathlib import Path

# ════════════════════════ Window ════════════════════════
WINDOW_TITLE = "Jessie's Moment"
WINDOW_WIDTH = 1024
WINDOW_HEIGHT = 720
WINDOW_MIN_WIDTH = 960
WINDOW_MIN_HEIGHT = 660
# Open the window in full-screen mode and bring it to the front. Press
# Escape to leave full-screen at any time.
START_FULLSCREEN = True

# ════════════════════════ Player: scrolling lyrics ════════════════════════
# Pixels per second of song time. Higher = faster scroll, more density on
# screen for the same tempo.
LYRIC_PIXELS_PER_SECOND = 80

# Vertical position of the line currently being sung (0.0 = top, 1.0 =
# bottom). 0.5 is dead-centre; 0.55–0.65 places it below centre so more
# past lines fit above it.
LYRIC_ACTIVE_LINE_Y_FRACTION = 0.65

# How many seconds *ahead* of the current playback position to keep upcoming
# lines visible. Lines further in the future are hidden until they enter
# this window, so the screen isn't pre-loaded with all the song's lyrics
# at start.
#   0     → lines appear exactly at line-start (no preview)
#   1.5   → ~120 px of pre-roll at default scroll speed (default)
#   None  → no cap; show everything that fits in the viewport
LYRIC_LOOKAHEAD_SECONDS: float | None = None

# Tick interval for the lyric/scroll redraw loop. 16 ≈ 60 Hz; drop to 8
# (≈120 Hz) for ProMotion displays, raise to 33 for 30 Hz.
LYRIC_TICK_INTERVAL_MS = 8

# Pixels of margin outside the visible canvas where lines are still
# rendered, so they enter and leave the viewport smoothly.
LYRIC_OFFSCREEN_MARGIN = 100

# Length of the pre-roll countdown before playback starts (seconds).
COUNTDOWN_SECONDS = 3

# ════════════════════════ Player: text styling ════════════════════════
LYRIC_FONT_FAMILY = "Helvetica"
LYRIC_FONT_SIZE = 40
LYRIC_PREVIEW_FONT_SIZE = 20
LYRIC_COUNTDOWN_FONT_SIZE = 120
# Title + artist shown beneath the countdown digit.
COUNTDOWN_TITLE_FONT_SIZE = 56
COUNTDOWN_ARTIST_FONT_SIZE = 32
# Black-outline radius around lyric letters, in pixels.
LYRIC_STROKE_RADIUS = 2

# ════════════════════════ Player: word sync ════════════════════════
# Pull each word's perceived start back by this many seconds; compensates
# for the small latency between sound onset and detector reporting.
ONSET_LATENCY_COMPENSATION = 0.06

# Onsets within this many seconds *before* an LRC line's start time still
# count as part of that line — useful when the auto-aligned offset leaves
# a few frames of slack at the boundary.
ONSET_LOOKBACK_SECONDS = 0.25

# ════════════════════════ Player: artwork backdrop ════════════════════════
ARTWORK_BLUR_RADIUS = 6           # Gaussian blur radius (px)
ARTWORK_BRIGHTNESS = 0.55          # 0=black, 1=original colours

# ════════════════════════ Forced alignment (Whisper) ════════════════════════
# Tradeoff:
#   tiny.en   (~75 MB)  very fast, less accurate
#   base.en   (~150 MB) decent
#   small.en  (~470 MB) recommended balance
#   medium.en (~1.5 GB) slower, more accurate
#   large     (~3 GB)   highest accuracy, slowest
WHISPER_MODEL = "large"
WHISPER_LANGUAGE = "en"            # Force-skip language detection

# Device for Whisper inference. Options:
#   "auto"  → pick the best available: cuda → mps → cpu
#   "cuda"  → NVIDIA GPU (fastest where available)
#   "mps"   → Apple Silicon GPU (set PYTORCH_ENABLE_MPS_FALLBACK is auto-enabled)
#   "cpu"   → always works, slowest for the larger models
WHISPER_DEVICE = "auto"

# ════════════════════════ Spectral-flux onset detection ════════════════════════
ONSET_FFT_SIZE = 1024
ONSET_HOP_SIZE = 256
ONSET_THRESHOLD_FACTOR = 1.2       # Local-mean × this is the peak threshold
ONSET_MIN_GAP_SECONDS = 0.05       # Minimum spacing between accepted onsets

# ════════════════════════ Caching ════════════════════════
CACHE_DIR = Path("cache")
LIBRARY_FILE = CACHE_DIR / "library.json"
SETTINGS_FILE = CACHE_DIR / "settings.json"
DEMUCS_WORK_DIR = CACHE_DIR / "_demucs_work"
ARTWORK_CACHE_DIR = CACHE_DIR / "artwork"
YOUTUBE_CACHE_DIR = CACHE_DIR / "youtube"

# ════════════════════════ YouTube downloader ════════════════════════
YT_AUDIO_FORMAT = "bestaudio/best"
YT_RETRIES = 2

# ════════════════════════ Album art lookup ════════════════════════
ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
# Replace iTunes' default 100×100 thumbnail URLs with this larger size.
ITUNES_ARTWORK_SIZE = "600x600"

# ════════════════════════ Mic monitor ════════════════════════
MIC_DEFAULT_GAIN = 1.0
MIC_GAIN_MAX = 4.0                 # Internal clamp (UI slider goes 0–2)
MIC_BLOCK_SIZE = 256               # PortAudio buffer; smaller = lower latency
MIC_GAIN_SLIDER_MAX = 2.0          # UI slider upper bound
# Sample rates tried (in order) when opening the duplex mic stream. PortAudio
# requires the input and output device to agree on a rate; the first one
# both ends accept is used. Most modern devices support 48000.
MIC_SAMPLE_RATES = (48000, 44100, 32000, 22050, 16000)

# ════════════════════════ Mixer ════════════════════════
MIXER_SAMPLE_RATE = 44100
MIXER_BUFFER_SAMPLES = 512         # pygame.mixer.pre_init buffer
