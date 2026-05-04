# Jessie's Moment

A personal Mac karaoke app. Paste a YouTube URL, the app:

1. Downloads the audio (yt-dlp)
2. Splits the vocals from the instrumental (Demucs `htdemucs`)
3. Pulls time-synced lyrics (LRCLIB)
4. Force-aligns lyrics to the vocals stem (Whisper, via `stable-ts`)
5. Fetches album art (iTunes Search API → YouTube thumbnail fallback)
6. Saves everything to a local library

You then click the song from the library, get a 3-second countdown, and sing
to scrolling lyrics over a blurred album-art backdrop with a live mic
passthrough option.

## Setup

> **Recommended Python: the python.org installer for 3.13.**
> Homebrew's Python bottles have repeatedly produced dlopen failures on
> macOS (missing `_tkinter`, expat symbol mismatches). The python.org build
> bundles its own Tk and expat and avoids the whole class of issues. See
> [Troubleshooting](#troubleshooting) below if you've already hit one.

```bash
# 1. Install Python 3.13 from python.org
#    https://www.python.org/downloads/macos/ — universal2 .pkg installer.

# 2. Run the SSL-certificate bootstrap script the installer drops in.
#    Without this, urllib / torch / requests will fail with
#    "CERTIFICATE_VERIFY_FAILED" when downloading models or hitting LRCLIB.
/Applications/Python\ 3.13/Install\ Certificates.command

# 3. Install FFmpeg (required by torchcodec, which Demucs uses to load audio).
brew install ffmpeg

# 4. From the project directory, create a venv using the python.org binary.
cd jessies-moment
/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m venv .venv
source .venv/bin/activate

# 5. Install dependencies.
pip install -r requirements.txt

# 6. Run.
python main.py
```

**First-run downloads** (one-time, cached locally):

- `htdemucs` model (~2 GB) → `~/.cache/torch/hub/`
- Whisper `small.en` (~470 MB) → `~/.cache/whisper/`
- ~1.1 GB MMS_FA model is *not* used; you can ignore it if it's there from
  earlier versions.

## Usage

1. Launch the app — you start on the **Library** page.
2. Click **+ Add songs** in the top right.
3. Paste a YouTube URL into the field, click **Fetch**. The app fetches the
   video metadata and pre-fills artist + title.
4. Correct the artist / title if needed, then click **Add to queue**.
5. The form resets so you can immediately paste another URL. Each song
   processes in order; the queue list at the bottom of the page shows live
   percentage and current step. The library page also shows in-progress
   songs as non-clickable rows with a thin progress bar.
6. When a song finishes, click it from the library. The player runs a
   3-second countdown (with the first lyric line previewed), then begins
   playback with scrolling lyrics over the album-art backdrop.
7. **🎤 Mic** toggles a low-latency passthrough so you can sing along.
   **Use headphones** — speaker output will feed back into the mic.

### Sharing or backing up your library

Click the **···** button on the library page for **Import library…** /
**Export library…**.

- **Export** writes a single `.zip` containing `library.json` plus every
  cached audio + artwork file referenced by the entries. Lyrics and
  word-level timings live inside `library.json`, so the zip is fully
  self-contained — no external `.lrc` files or model state required.
- **Import** reads such a zip, copies cached files into your local
  `cache/` directory, and merges entries into the library. Duplicates
  (case-insensitive `(artist, title)` match) are skipped, so importing
  a friend's library is non-destructive.

## Caching

All caches live under the project's `cache/` directory:

| Path | Contents |
|------|----------|
| `cache/library.json` | Library index — one entry per processed song |
| `cache/<file_key>/no_vocals.wav` | Demucs instrumental stem |
| `cache/<file_key>/vocals.wav` | Demucs vocals stem (used for alignment + overlay) |
| `cache/<artist>_<title>.lrc` | LRCLIB synced lyrics |
| `cache/youtube/<video_id>.<ext>` | Original audio download |
| `cache/artwork/<file_key>.jpg` | Album cover |
| `cache/_demucs_work/` | Scratch for Demucs (safe to delete) |

`<file_key>` = SHA-256 of the source file's absolute path + mtime, so editing
a source invalidates the stem cache automatically.

## Configuration

All tunables live in **`src/config.py`**. Edit the values there and restart
the app. Sections below describe each setting; the file itself is also
heavily commented.

### Window

| Setting | Default | Effect |
|---------|---------|--------|
| `WINDOW_TITLE` | `"Jessie's Moment"` | Title-bar text |
| `WINDOW_WIDTH` × `WINDOW_HEIGHT` | `1024` × `720` | Initial window size (used when not full-screen) |
| `WINDOW_MIN_WIDTH` × `WINDOW_MIN_HEIGHT` | `960` × `660` | Resize floor |
| `START_FULLSCREEN` | `True` | Open the app in full-screen on launch and pull focus to it. Press **Escape** at any time to leave full-screen. |

### Player: scrolling lyrics

| Setting | Default | Effect |
|---------|---------|--------|
| `LYRIC_PIXELS_PER_SECOND` | `80` | Scroll speed. Higher = lines pass faster, more density on screen for the same tempo. |
| `LYRIC_ACTIVE_LINE_Y_FRACTION` | `0.58` | Vertical position of the line being sung (0 = top, 1 = bottom). |
| `LYRIC_LOOKAHEAD_SECONDS` | `1.5` | How far ahead to show upcoming lines. `0` = appear exactly when sung, `None` = unbounded. |
| `LYRIC_TICK_INTERVAL_MS` | `16` | Animation frame interval. 16 ≈ 60 Hz, 8 ≈ 120 Hz, 33 ≈ 30 Hz. |
| `LYRIC_OFFSCREEN_MARGIN` | `100` | Pixels above/below the canvas where lines are still rendered (smooth enter/exit). |
| `COUNTDOWN_SECONDS` | `3` | Length of pre-roll countdown before playback. |

### Player: text styling

| Setting | Default | Effect |
|---------|---------|--------|
| `LYRIC_FONT_FAMILY` | `"Helvetica"` | Font for all lyric text. |
| `LYRIC_FONT_SIZE` | `40` | Active-line size (and all scrolling lyrics). |
| `LYRIC_PREVIEW_FONT_SIZE` | `20` | Font for the second-line preview during the countdown. |
| `LYRIC_COUNTDOWN_FONT_SIZE` | `120` | Font for the big "3 / 2 / 1" digit. |
| `COUNTDOWN_TITLE_FONT_SIZE` | `56` | Font for the song title shown during the countdown. |
| `COUNTDOWN_ARTIST_FONT_SIZE` | `32` | Font for the artist shown during the countdown. |
| `LYRIC_STROKE_RADIUS` | `2` | Pixel radius of the black outline around each letter. Higher = thicker stroke. |

### Player: word sync

| Setting | Default | Effect |
|---------|---------|--------|
| `ONSET_LATENCY_COMPENSATION` | `0.06` | Pulls each word's perceived start back by this many seconds (compensates for detector lag). |
| `ONSET_LOOKBACK_SECONDS` | `0.25` | Onsets within this many seconds before an LRC line's start still count as part of that line. |

### Player: artwork backdrop

| Setting | Default | Effect |
|---------|---------|--------|
| `ARTWORK_BLUR_RADIUS` | `6` | Gaussian blur radius applied to the cover. `0` = sharp; higher = softer. |
| `ARTWORK_BRIGHTNESS` | `0.55` | Brightness multiplier (0 = black, 1 = original colours). Lower = darker for better lyric contrast. |

### Forced alignment (Whisper)

| Setting | Default | Effect |
|---------|---------|--------|
| `WHISPER_MODEL` | `"small.en"` | Whisper variant. `tiny.en` (75 MB, fast/rough), `base.en` (150 MB), `small.en` (470 MB, recommended), `medium.en` (1.5 GB), `large` (3 GB). Bigger = more accurate, slower processing. |
| `WHISPER_LANGUAGE` | `"en"` | Language hint; skip detection. Set to a different ISO code for non-English songs. |
| `WHISPER_DEVICE` | `"auto"` | Inference device. `"auto"` picks the best available (CUDA → MPS → CPU). Set explicitly to `"cuda"`, `"mps"`, or `"cpu"` to force one. On Apple Silicon, MPS auto-enables `PYTORCH_ENABLE_MPS_FALLBACK=1` so unsupported ops fall back to CPU instead of crashing. |

Changing the model only affects songs processed *after* the change; existing
library entries keep their previously-computed timings. Re-add a song to
re-align it with a new model.

### Spectral-flux onset detection (used as fallback when alignment is unavailable)

| Setting | Default | Effect |
|---------|---------|--------|
| `ONSET_FFT_SIZE` | `1024` | STFT window size. Larger = better frequency resolution, worse time resolution. |
| `ONSET_HOP_SIZE` | `256` | STFT hop size. Smaller = denser onsets but slower. |
| `ONSET_THRESHOLD_FACTOR` | `1.2` | Local-mean × this is the peak threshold. Lower = more onsets (including spurious ones). |
| `ONSET_MIN_GAP_SECONDS` | `0.05` | Minimum spacing between accepted onsets. Avoids double-counting rapid transients. |

### Cache locations

| Setting | Default |
|---------|---------|
| `CACHE_DIR` | `Path("cache")` |
| `LIBRARY_FILE` | `cache/library.json` |
| `DEMUCS_WORK_DIR` | `cache/_demucs_work` |
| `ARTWORK_CACHE_DIR` | `cache/artwork` |
| `YOUTUBE_CACHE_DIR` | `cache/youtube` |

You can move these to e.g. `~/Music/JessiesMoment/` if you'd rather not keep
caches in the repo. Make sure the directories exist or are creatable.

### YouTube downloader

| Setting | Default | Effect |
|---------|---------|--------|
| `YT_AUDIO_FORMAT` | `"bestaudio/best"` | yt-dlp format selector. |
| `YT_RETRIES` | `2` | Retry count for transient network failures. |

### Album-art lookup

| Setting | Default | Effect |
|---------|---------|--------|
| `ITUNES_SEARCH_URL` | `https://itunes.apple.com/search` | iTunes Search API endpoint. |
| `ITUNES_ARTWORK_SIZE` | `"600x600"` | iTunes thumbnails come back at 100×100; this is the larger size we ask for. |

### Mic monitor

| Setting | Default | Effect |
|---------|---------|--------|
| `MIC_DEFAULT_GAIN` | `1.0` | Initial mic gain. |
| `MIC_GAIN_MAX` | `4.0` | Internal clamp; even a stray slider can't go above this. |
| `MIC_GAIN_SLIDER_MAX` | `2.0` | Upper bound of the on-screen gain slider. |
| `MIC_BLOCK_SIZE` | `256` | PortAudio buffer size. Smaller = lower latency, higher CPU. |
| `MIC_SAMPLE_RATES` | `(48000, 44100, 32000, 22050, 16000)` | Sample rates tried in order when opening the mic. PortAudio's duplex mode requires the input and output device to share a rate; the first one both accept is used. If your mic only supports an unusual rate, prepend it to this tuple. |

### Mixer

| Setting | Default | Effect |
|---------|---------|--------|
| `MIXER_SAMPLE_RATE` | `44100` | pygame mixer sample rate. |
| `MIXER_BUFFER_SAMPLES` | `512` | pygame pre-init buffer size; smaller reduces playback startup latency. |

## Notes / gotchas

- Only `pygame.mixer` is initialised — `pygame.display` is intentionally not,
  because it conflicts with Tk's event loop.
- Mic passthrough uses `sounddevice` (PortAudio). The PortAudio binary ships
  with the wheel. If the module fails to import, the mic button shows
  "🎤 Mic n/a".
- The album-art backdrop requires Pillow (in `requirements.txt`); songs
  added before artwork support was added show no backdrop until they're
  re-processed.
- Word-level timings are forced-aligned via Whisper at processing time. The
  player uses these directly when available, with a spectral-flux + syllable
  heuristic as fallback for songs without alignment.

## Troubleshooting

These are real errors hit during setup on Apple Silicon — fixes inline.

### `ModuleNotFoundError: No module named '_tkinter'`

Your Python was built without Tk bindings. Homebrew's `python@3.13` doesn't
ship them by default.

- **Best fix:** use the python.org installer (see [Setup](#setup)) — Tk is
  bundled.
- **Homebrew alternative:** `brew install python-tk@3.13`, then **recreate the
  venv** so it picks up the Tk-enabled interpreter.
- Verify: `python3 -c "import tkinter; print(tkinter.TkVersion)"` should
  print `8.6`.

### `Symbol not found: _XML_SetAllocTrackerActivationThreshold` (pyexpat)

Homebrew's Python bottle was built against a newer `libexpat` than the one
your macOS dyld shared cache provides.

- **Best fix:** switch to the python.org installer (bundles its own expat).
- **Homebrew alternative (slow):**
  `brew install expat && brew reinstall --build-from-source python@3.13`.
- After the swap, recreate the venv so it links against the new interpreter.

### `urllib.error.URLError: [SSL: CERTIFICATE_VERIFY_FAILED]`

python.org's installer doesn't populate Python's certificate store
automatically. Run the bootstrap script:

```
/Applications/Python\ 3.13/Install\ Certificates.command
```

(Or `pip install --upgrade certifi` inside the venv.) Required before
Demucs / Whisper / LRCLIB can hit the network.

### `ImportError: TorchCodec is required for load_with_torchcodec`

Recent Demucs versions load audio via `torchcodec`, which wraps FFmpeg.

```
.venv/bin/pip install torchcodec
brew install ffmpeg
```

`torchcodec` is in `requirements.txt`; you only need `brew install ffmpeg`
explicitly because the wheel doesn't bundle it.

### Fetch button shows `Fetch (yt-dlp n/a)`

`yt-dlp` isn't importable in the active venv. Sync it:

```
.venv/bin/pip install -r requirements.txt
```

### `python3 -m venv` fails with `ensurepip` non-zero exit

The broken Homebrew Python failing one level deeper. Switch to the python.org
Python (see [Setup](#setup)) and recreate the venv with its full path.

### `python3` resolves to the wrong interpreter

After installing python.org's Python, `which python3` may still show
Homebrew's path because `/opt/homebrew/bin` is earlier on `PATH`.

- Use the absolute path when creating the venv:
  `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m venv .venv`
- Or prepend it in `~/.zshrc`:
  `export PATH="/Library/Frameworks/Python.framework/Versions/3.13/bin:$PATH"`

## License

This project is licensed under the GNU General Public License v3.0 (GPLv3).

### What this means:
* Open Source: You are free to use, study, and modify this software.
* Share Alike: If you redistribute this software or a modified version of it, you must keep it open source under the same GPLv3 license.
* No Warranty: This software is provided "as is" without any warranty of any kind.
 
For the full terms, please see the LICENSE file included in this repository.
