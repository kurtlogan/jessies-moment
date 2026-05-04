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

"""Player screen — karaoke display + transport controls."""
from __future__ import annotations

import os
import re
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox, ttk

try:
    from PIL import Image, ImageEnhance, ImageFilter, ImageTk
    _HAS_PIL = True
except Exception:
    _HAS_PIL = False

from src import config

# Stroke radius around lyric letters (px). Letters are drawn at 8 surrounding
# offsets in black, then once on top in the foreground colour, producing the
# black-outline effect that lets words read against any artwork colour.
_STROKE_RADIUS = config.LYRIC_STROKE_RADIUS
_STROKE_OFFSETS = [
    (-_STROKE_RADIUS, 0), (_STROKE_RADIUS, 0),
    (0, -_STROKE_RADIUS), (0, _STROKE_RADIUS),
    (-_STROKE_RADIUS, -_STROKE_RADIUS), (-_STROKE_RADIUS, _STROKE_RADIUS),
    (_STROKE_RADIUS, -_STROKE_RADIUS), (_STROKE_RADIUS, _STROKE_RADIUS),
]

from src.playback.mic_monitor import MicMonitor
from src.playback.player import Player
from src.screens.ui import Pill

BG = "#000000"
HEADER_BG = "#0e0e10"
PANEL = "#18181b"
PANEL_HOVER = "#27272a"
TEXT = "#ffffff"
TEXT_DIM = "#bcbcc2"
MUTED = "#8a8a92"
ACCENT = "#FFD700"
ACCENT_HOVER = "#ffe14a"

MIC_OFF_COLOUR = PANEL
MIC_ON_COLOUR = "#3fa34d"
MIC_ON_HOVER = "#4cb35a"

WORD_SPLIT_RE = re.compile(r"\S+")
_VOWELS = set("aeiouy")
_NON_LETTER_RE = re.compile(r"[^a-z']")
# Onsets within a small window before the LRC line start still count — auto
# alignment can leave the line boundary a few frames off the actual onset.
_ONSET_LOOKBACK = config.ONSET_LOOKBACK_SECONDS
# silencedetect reports when audio crosses the threshold, slightly after the
# actual word/syllable starts. Pulling sung_start back a touch makes the
# highlight feel less laggy.
_ONSET_LATENCY_COMPENSATION = config.ONSET_LATENCY_COMPENSATION
# Pull these into module-level shorthands so the render path stays tight.
_PIXELS_PER_SECOND = config.LYRIC_PIXELS_PER_SECOND
_ACTIVE_LINE_Y_FRACTION = config.LYRIC_ACTIVE_LINE_Y_FRACTION
_TICK_INTERVAL_MS = config.LYRIC_TICK_INTERVAL_MS
_OFFSCREEN_MARGIN = config.LYRIC_OFFSCREEN_MARGIN
_COUNTDOWN_SECONDS = config.COUNTDOWN_SECONDS
_LOOKAHEAD = config.LYRIC_LOOKAHEAD_SECONDS  # None = unbounded


def _count_syllables(word: str) -> int:
    """Cheap syllable estimate: count contiguous vowel groups, drop a silent 'e'."""
    cleaned = _NON_LETTER_RE.sub("", word.lower())
    if not cleaned:
        return 1
    count = 0
    prev_vowel = False
    for ch in cleaned:
        is_vowel = ch in _VOWELS
        if is_vowel and not prev_vowel:
            count += 1
        prev_vowel = is_vowel
    if cleaned.endswith("e") and count > 1:
        count -= 1
    return max(1, count)


def _word_starts_from_onsets(
    onsets: list[float],
    syllables: list[int],
    audio_end: float,
) -> list[float]:
    """Map each word's start time to a detected onset, weighted by syllables.

    Onsets from spectral-flux detection roughly correspond to syllable starts
    in sung audio. Given the syllable count of each word, we compute the
    cumulative-syllable position of each word boundary and map it to the
    proportional onset in the line. The result is word-start times that
    follow how the singer actually paced the line — long words consume
    more of the line, short words less, and held notes don't run away from
    the highlight.
    """
    if not onsets or not syllables:
        return []
    total = sum(syllables) or len(syllables)
    n = len(onsets)
    starts: list[float] = []
    cumulative = 0
    for syl in syllables:
        ratio = cumulative / total if total else 0.0
        idx = min(int(round(ratio * n)), n - 1)
        starts.append(onsets[idx])
        cumulative += syl
    # Make sure each word's start is monotonically non-decreasing.
    for i in range(1, len(starts)):
        if starts[i] < starts[i - 1]:
            starts[i] = starts[i - 1]
    return starts


def _index_from_word_starts(starts: list[float], audio_pos: float) -> int:
    if not starts or audio_pos < starts[0]:
        return -1
    active = 0
    for i, t in enumerate(starts):
        if audio_pos >= t:
            active = i
        else:
            break
    return active


def _index_from_syllables(
    word_texts: list[str],
    elapsed_in_line: float,
    line_duration: float,
) -> int:
    """Time-into-line → word index, weighted by syllable count."""
    if not word_texts or elapsed_in_line < 0:
        return -1
    if line_duration <= 0:
        return 0
    syllables = [_count_syllables(w) for w in word_texts]
    total = sum(syllables) or 1
    fraction = min(1.0, elapsed_in_line / line_duration)
    target = fraction * total
    cumsum = 0
    for i, s in enumerate(syllables):
        cumsum += s
        if cumsum >= target:
            return i
    return len(word_texts) - 1


def _format_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _audio_duration(path: str) -> float:
    """Best-effort duration lookup; returns 0.0 on failure."""
    try:
        from mutagen import File as MutagenFile  # type: ignore

        meta = MutagenFile(path)
        if meta is not None and meta.info is not None:
            return float(meta.info.length)
    except Exception:
        pass

    try:
        import wave

        with wave.open(path, "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate() or 1
            return frames / float(rate)
    except Exception:
        return 0.0


class PlayerScreen(tk.Frame):
    def __init__(
        self,
        master,
        app,
        instrumental_path: str,
        lyrics: list[dict],
        artist: str,
        title: str,
        initial_offset: float = 0.0,
        vocal_onsets: list[float] | None = None,
        word_timings: list[list[dict]] | None = None,
        on_onsets_computed=None,
        artwork_path: str = "",
    ) -> None:
        super().__init__(master, bg=BG)
        self.app = app
        self.instrumental_path = instrumental_path
        self.lyrics = lyrics
        self.artist = artist
        self.title = title
        self.duration = _audio_duration(instrumental_path)
        self._on_onsets_computed = on_onsets_computed

        # Vocals stem usually sits next to the cached instrumental.
        vocals_candidate = Path(instrumental_path).with_name("vocals.wav")
        vocals_path = str(vocals_candidate) if vocals_candidate.exists() else None

        # Lazy backfill: if no onsets supplied but the vocals stem exists, run
        # detection synchronously here. It takes ~1–2 s per song and persists
        # via on_onsets_computed so subsequent playbacks skip it.
        if not vocal_onsets and vocals_path is not None:
            try:
                from src.processing import lyric_aligner
                vocal_onsets = lyric_aligner.detect_vocal_onsets(vocals_path)
            except Exception:
                vocal_onsets = []
            if vocal_onsets and self._on_onsets_computed is not None:
                try:
                    self._on_onsets_computed(vocal_onsets)
                except Exception:
                    pass

        self.player = Player(
            instrumental_path,
            lyrics,
            lyric_offset=initial_offset,
            vocals_path=vocals_path,
            vocal_onsets=vocal_onsets,
            word_timings=word_timings,
        )
        # Persisted user settings (mic on/off + last-used gain & vocals volume).
        self._user_settings = app.settings
        saved = self._user_settings.settings

        self.mic = MicMonitor(gain=saved.mic_gain)
        self.player.set_vocals_volume(saved.vocals_volume)

        self._update_job: str | None = None
        self._countdown_job: str | None = None
        self._countdown_remaining = 0
        # Debounced settings-write job and pending diff.
        self._settings_save_job: str | None = None
        self._pending_settings: dict[str, object] = {}

        # Artwork backdrop state.
        self.artwork_path = artwork_path if (
            artwork_path and os.path.exists(artwork_path)
        ) else ""
        self._bg_photo: ImageTk.PhotoImage | None = None
        self._bg_image_id: int | None = None
        self._bg_drawn_size: tuple[int, int] = (0, 0)

        self._build()
        # Reflect any auto-applied offset in the UI.
        if initial_offset:
            self._set_offset(initial_offset)

    # ---------------- UI ----------------

    def _build(self) -> None:
        header = tk.Frame(self, bg=HEADER_BG, height=58)
        header.pack(side="top", fill="x")
        header.pack_propagate(False)

        back = Pill(
            header,
            text="←  Back",
            command=self._on_stop,
            bg=HEADER_BG,
            fg=TEXT_DIM,
            hover_bg=PANEL_HOVER,
            hover_fg=TEXT,
            font=("Helvetica", 12, "bold"),
            padx=14,
            pady=6,
        )
        back.pack(side="left", padx=12, pady=12)

        title_wrap = tk.Frame(header, bg=HEADER_BG)
        title_wrap.pack(side="left", padx=12)

        tk.Label(
            title_wrap,
            text=self.title or "Untitled",
            bg=HEADER_BG,
            fg=TEXT,
            font=("Helvetica", 14, "bold"),
        ).pack(anchor="w")

        if self.artist:
            tk.Label(
                title_wrap,
                text=self.artist,
                bg=HEADER_BG,
                fg=MUTED,
                font=("Helvetica", 10),
            ).pack(anchor="w")

        # Lyric display area: a Canvas so we can paint album art behind text
        # drawn directly with create_text. Drawing letters with a black
        # stroke (instead of a solid background block) keeps the album art
        # visible behind the words.
        self.lyric_canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        self.lyric_canvas.pack(fill="both", expand=True)

        family = config.LYRIC_FONT_FAMILY
        self._main_font = tkfont.Font(
            family=family, size=config.LYRIC_FONT_SIZE, weight="bold",
        )
        self._sub_font = tkfont.Font(
            family=family, size=config.LYRIC_PREVIEW_FONT_SIZE,
        )
        self._countdown_font = tkfont.Font(
            family=family, size=config.LYRIC_COUNTDOWN_FONT_SIZE, weight="bold",
        )
        self._countdown_title_font = tkfont.Font(
            family=family, size=config.COUNTDOWN_TITLE_FONT_SIZE, weight="bold",
        )
        self._countdown_artist_font = tkfont.Font(
            family=family, size=config.COUNTDOWN_ARTIST_FONT_SIZE,
        )

        # Persistent per-line state for the smooth-scrolling renderer.
        # Maps lyric index -> dict with keys
        #   "y_centre"      latest Y position of the line's vertical centre
        #   "word_strokes"  list of list[int] — 8 stroke item ids per word
        #   "word_fgs"      list[int] — foreground item id per word
        #   "active_idx"    most recently set active word index
        self._line_states: dict[int, dict] = {}
        # Most-recent rendering inputs so we can redraw on resize.
        self._last_render: dict | None = None
        # Cached canvas dimensions, updated on <Configure>. Avoids forcing
        # an idle update inside the render path.
        self._canvas_size: tuple[int, int] = (1, 1)
        # Countdown rendering state — separate id list so it can persist
        # across countdown ticks without flicker.
        self._countdown_item_ids: list[int] = []
        self._countdown_state: dict | None = None

        self.lyric_canvas.bind("<Configure>", self._on_lyric_canvas_resize)

        # Transport bar.
        controls = tk.Frame(self, bg=HEADER_BG)
        controls.pack(side="bottom", fill="x")

        time_row = tk.Frame(controls, bg=HEADER_BG)
        time_row.pack(fill="x", padx=20, pady=(10, 4))

        self.elapsed_var = tk.StringVar(value="0:00")
        self.total_var = tk.StringVar(value=_format_time(self.duration))

        tk.Label(
            time_row,
            textvariable=self.elapsed_var,
            bg=HEADER_BG,
            fg=TEXT,
            font=("Helvetica", 11),
            width=6,
            anchor="w",
        ).pack(side="left")

        style = ttk.Style()
        try:
            style.theme_use(style.theme_use())
        except Exception:
            pass
        style.configure(
            "Karaoke.Horizontal.TProgressbar",
            troughcolor=PANEL,
            background=ACCENT,
            bordercolor=PANEL,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=4,
        )
        self.progress = ttk.Progressbar(
            time_row,
            orient="horizontal",
            mode="determinate",
            maximum=max(self.duration, 1.0),
            style="Karaoke.Horizontal.TProgressbar",
        )
        self.progress.pack(side="left", fill="x", expand=True, padx=10)

        tk.Label(
            time_row,
            textvariable=self.total_var,
            bg=HEADER_BG,
            fg=MUTED,
            font=("Helvetica", 11),
            width=6,
            anchor="e",
        ).pack(side="left")

        button_row = tk.Frame(controls, bg=HEADER_BG)
        button_row.pack(pady=(8, 12))

        self.pause_btn = Pill(
            button_row,
            text="⏸  Pause",
            command=self._on_pause_toggle,
            bg=ACCENT,
            fg="#0e0e10",
            hover_bg=ACCENT_HOVER,
            hover_fg="#0e0e10",
            font=("Helvetica", 13, "bold"),
            padx=22,
            pady=10,
        )
        self.pause_btn.pack(side="left", padx=6)

        stop_btn = Pill(
            button_row,
            text="■  Stop",
            command=self._on_stop,
            bg=PANEL,
            fg=TEXT,
            hover_bg=PANEL_HOVER,
            hover_fg=TEXT,
            font=("Helvetica", 13, "bold"),
            padx=22,
            pady=10,
        )
        stop_btn.pack(side="left", padx=6)

        self.mic_btn = Pill(
            button_row,
            text="🎤  Mic off",
            command=self._on_mic_toggle,
            bg=MIC_OFF_COLOUR,
            fg=TEXT,
            hover_bg=PANEL_HOVER,
            hover_fg=TEXT,
            font=("Helvetica", 13, "bold"),
            padx=22,
            pady=10,
        )
        self.mic_btn.pack(side="left", padx=6)

        # Mic gain + lyric sync share a row to keep the controls bar compact.
        extras = tk.Frame(controls, bg=HEADER_BG)
        extras.pack(pady=(0, 14), padx=20, fill="x")

        gain_block = tk.Frame(extras, bg=HEADER_BG)
        gain_block.pack(side="left")

        tk.Label(
            gain_block,
            text="MIC GAIN",
            bg=HEADER_BG,
            fg=MUTED,
            font=("Helvetica", 9, "bold"),
        ).pack(anchor="w")

        self.gain_var = tk.DoubleVar(value=self._user_settings.settings.mic_gain)
        gain_slider = ttk.Scale(
            gain_block,
            from_=0.0,
            to=config.MIC_GAIN_SLIDER_MAX,
            length=160,
            variable=self.gain_var,
            command=self._on_gain_change,
        )
        gain_slider.pack(anchor="w", pady=(2, 0))

        if not MicMonitor.available():
            self.mic_btn.set_text("🎤  Mic n/a")
            self.mic_btn.set_enabled(False)
            gain_slider.configure(state="disabled")

        # Vocals overlay slider — lets the user fade the vocal stem in to
        # check whether the on-screen lyrics line up with the actual singing.
        vocals_block = tk.Frame(extras, bg=HEADER_BG)
        vocals_block.pack(side="left", padx=(28, 0))

        tk.Label(
            vocals_block,
            text="VOCALS",
            bg=HEADER_BG,
            fg=MUTED,
            font=("Helvetica", 9, "bold"),
        ).pack(anchor="w")

        self.vocals_var = tk.DoubleVar(value=self._user_settings.settings.vocals_volume)
        vocals_slider = ttk.Scale(
            vocals_block,
            from_=0.0,
            to=1.0,
            length=160,
            variable=self.vocals_var,
            command=self._on_vocals_volume,
        )
        vocals_slider.pack(anchor="w", pady=(2, 0))

        if not self.player.has_vocals():
            vocals_slider.configure(state="disabled")
            tk.Label(
                vocals_block,
                text="(vocals stem unavailable)",
                bg=HEADER_BG,
                fg=MUTED,
                font=("Helvetica", 8),
            ).pack(anchor="w")

        sync_block = tk.Frame(extras, bg=HEADER_BG)
        sync_block.pack(side="right")

        tk.Label(
            sync_block,
            text="LYRIC SYNC",
            bg=HEADER_BG,
            fg=MUTED,
            font=("Helvetica", 9, "bold"),
        ).pack(anchor="e")

        sync_row = tk.Frame(sync_block, bg=HEADER_BG)
        sync_row.pack(anchor="e", pady=(2, 0))

        def nudge_button(label: str, delta: float) -> Pill:
            return Pill(
                sync_row,
                text=label,
                command=lambda d=delta: self._nudge_offset(d),
                bg=PANEL,
                fg=TEXT,
                hover_bg=PANEL_HOVER,
                hover_fg=TEXT,
                font=("Helvetica", 11, "bold"),
                padx=8,
                pady=4,
            )

        nudge_button("−5s", -5.0).pack(side="left", padx=1)
        nudge_button("−1s", -1.0).pack(side="left", padx=1)
        nudge_button("−¼", -0.25).pack(side="left", padx=1)

        self.offset_var = tk.StringVar(value="0.00s")
        tk.Label(
            sync_row,
            textvariable=self.offset_var,
            bg=HEADER_BG,
            fg=ACCENT,
            font=("Helvetica", 11, "bold"),
            width=8,
            anchor="center",
        ).pack(side="left", padx=6)

        nudge_button("+¼", 0.25).pack(side="left", padx=1)
        nudge_button("+1s", 1.0).pack(side="left", padx=1)
        nudge_button("+5s", 5.0).pack(side="left", padx=1)

        reset_btn = Pill(
            sync_row,
            text="reset",
            command=lambda: self._set_offset(0.0),
            bg=HEADER_BG,
            fg=MUTED,
            hover_bg=PANEL_HOVER,
            hover_fg=TEXT,
            font=("Helvetica", 10, "bold"),
            padx=8,
            pady=4,
        )
        reset_btn.pack(side="left", padx=(6, 0))

        # Keyboard shortcuts: arrow keys = ±0.25s, Shift+arrow = ±1s.
        self._bind_keyboard_shortcuts()

    # ---------------- Lyric canvas / artwork backdrop ----------------

    def _on_lyric_canvas_resize(self, event) -> None:
        w, h = max(1, event.width), max(1, event.height)
        size_changed = (w, h) != self._canvas_size
        self._canvas_size = (w, h)
        self._refresh_artwork_backdrop(w, h)
        # On size change, scrap cached line states so they re-layout for the
        # new width.
        if size_changed:
            self._clear_all_line_states()
        if self._countdown_state is not None:
            self._draw_countdown(self._countdown_state)
        elif self._last_render is not None:
            self._render_scrolling_lyrics(**self._last_render)

    def _refresh_artwork_backdrop(self, w: int, h: int) -> None:
        """Render and stamp the album-art backdrop sized to (w, h)."""
        if not self.artwork_path or not _HAS_PIL:
            return
        if (w, h) == self._bg_drawn_size and self._bg_photo is not None:
            return
        try:
            img = Image.open(self.artwork_path).convert("RGB")
        except Exception:
            return

        # Cover-fit: crop the source to the canvas aspect ratio, then resize.
        src_w, src_h = img.size
        target_aspect = w / h
        src_aspect = src_w / max(src_h, 1)
        if src_aspect > target_aspect:
            new_src_w = max(1, int(src_h * target_aspect))
            left = (src_w - new_src_w) // 2
            img = img.crop((left, 0, left + new_src_w, src_h))
        else:
            new_src_h = max(1, int(src_w / target_aspect))
            top = (src_h - new_src_h) // 2
            img = img.crop((0, top, src_w, top + new_src_h))

        img = img.resize((w, h), Image.LANCZOS)
        # Subtle blur + gentle darken — keep the album art recognisable.
        img = img.filter(ImageFilter.GaussianBlur(radius=config.ARTWORK_BLUR_RADIUS))
        img = ImageEnhance.Brightness(img).enhance(config.ARTWORK_BRIGHTNESS)

        photo = ImageTk.PhotoImage(img)
        if self._bg_image_id is None:
            self._bg_image_id = self.lyric_canvas.create_image(
                0, 0, image=photo, anchor="nw",
            )
            # Push the image to the back so the embedded widgets stay on top.
            self.lyric_canvas.tag_lower(self._bg_image_id)
        else:
            self.lyric_canvas.itemconfigure(self._bg_image_id, image=photo)
            self.lyric_canvas.coords(self._bg_image_id, 0, 0)
        self._bg_photo = photo  # keep reference; PhotoImage is GC-sensitive
        self._bg_drawn_size = (w, h)

    # ---------------- Lifecycle ----------------

    def start(self) -> None:
        # Run a pre-roll countdown so the singer has time to prepare, then
        # kick off playback. The countdown screen shows the song's title and
        # artist rather than upcoming lyrics, so the user has a clean
        # "what am I about to sing?" frame.
        self._countdown_remaining = _COUNTDOWN_SECONDS

        self._countdown_state = {
            "remaining": self._countdown_remaining,
            "title": self.title or "",
            "artist": self.artist or "",
        }
        self._draw_countdown(self._countdown_state)

        # Auto-enable the mic if the user had it on in their last session.
        # Failures here are silent — the user can still toggle manually, and
        # _set_mic_state writes ``mic_enabled=False`` in that case so we
        # don't keep poking a broken setup.
        if (
            self._user_settings.settings.mic_enabled
            and MicMonitor.available()
        ):
            self._set_mic_state(True, show_errors=False)
        else:
            self._update_mic_button(False)

        self._tick_countdown()

    def _tick_countdown(self) -> None:
        if self._countdown_remaining > 0:
            assert self._countdown_state is not None
            self._countdown_state["remaining"] = self._countdown_remaining
            self._draw_countdown(self._countdown_state)
            self._countdown_remaining -= 1
            self._countdown_job = self.after(1000, self._tick_countdown)
        else:
            self._countdown_job = None
            self._countdown_state = None
            self._clear_countdown_items()
            self.player.play()
            self._tick()

    def _on_pause_toggle(self) -> None:
        if self.player.is_paused():
            self.player.resume()
            self.pause_btn.set_text("⏸  Pause")
        else:
            self.player.pause()
            self.pause_btn.set_text("▶  Resume")

    def _on_stop(self) -> None:
        try:
            self.mic.stop()
        except Exception:
            pass
        try:
            self.player.stop()
        except Exception:
            pass
        self.app.show_library()

    def _on_mic_toggle(self) -> None:
        target = not self.mic.is_running()
        self._set_mic_state(target, show_errors=True)

    def _set_mic_state(self, enabled: bool, *, show_errors: bool) -> None:
        """Bring the mic to ``enabled``, update the button, and persist."""
        currently_running = self.mic.is_running()
        if enabled and not currently_running:
            try:
                self.mic.start()
            except Exception as exc:
                if show_errors:
                    messagebox.showerror(
                        "Microphone unavailable",
                        f"Could not start microphone passthrough.\n\n{exc}",
                    )
                self._update_mic_button(False)
                # Save state as off so we don't keep auto-trying on a broken setup.
                self._user_settings.update(mic_enabled=False)
                return
        elif not enabled and currently_running:
            try:
                self.mic.stop()
            except Exception:
                pass

        running = self.mic.is_running()
        self._update_mic_button(running)
        self._user_settings.update(mic_enabled=running)

    def _update_mic_button(self, running: bool) -> None:
        if running:
            self.mic_btn.set_text("🎤  Mic on")
            self.mic_btn.set_colors(
                bg=MIC_ON_COLOUR, fg=TEXT,
                hover_bg=MIC_ON_HOVER, hover_fg=TEXT,
            )
        else:
            self.mic_btn.set_text("🎤  Mic off")
            self.mic_btn.set_colors(
                bg=MIC_OFF_COLOUR, fg=TEXT,
                hover_bg=PANEL_HOVER, hover_fg=TEXT,
            )

    def _on_gain_change(self, value) -> None:
        try:
            gain = float(value)
        except (TypeError, ValueError):
            return
        self.mic.set_gain(gain)
        self._schedule_settings_save(mic_gain=gain)

    def _on_vocals_volume(self, value) -> None:
        try:
            vol = float(value)
        except (TypeError, ValueError):
            return
        self.player.set_vocals_volume(vol)
        self._schedule_settings_save(vocals_volume=vol)

    def _schedule_settings_save(self, **changes) -> None:
        """Coalesce slider drag events into a single write 250 ms after the
        last change."""
        self._pending_settings.update(changes)
        if self._settings_save_job is not None:
            try:
                self.after_cancel(self._settings_save_job)
            except Exception:
                pass
        self._settings_save_job = self.after(250, self._flush_settings)

    def _flush_settings(self) -> None:
        self._settings_save_job = None
        if not self._pending_settings:
            return
        pending, self._pending_settings = self._pending_settings, {}
        try:
            self._user_settings.update(**pending)
        except Exception:
            pass

    def _set_offset(self, offset: float) -> None:
        offset = max(-60.0, min(60.0, offset))
        self.player.set_lyric_offset(offset)
        sign = "+" if offset >= 0 else ""
        self.offset_var.set(f"{sign}{offset:.2f}s")

    def _nudge_offset(self, delta: float) -> None:
        self._set_offset(self.player.lyric_offset + delta)

    def _bind_keyboard_shortcuts(self) -> None:
        """Bind ←/→ for ±0.25s, Shift+←/→ for ±1s, on the toplevel window."""
        top = self.winfo_toplevel()
        top.bind("<Left>", lambda _e: self._nudge_offset(-0.25))
        top.bind("<Right>", lambda _e: self._nudge_offset(0.25))
        top.bind("<Shift-Left>", lambda _e: self._nudge_offset(-1.0))
        top.bind("<Shift-Right>", lambda _e: self._nudge_offset(1.0))

    def destroy(self) -> None:
        if self._update_job is not None:
            try:
                self.after_cancel(self._update_job)
            except Exception:
                pass
            self._update_job = None
        if self._countdown_job is not None:
            try:
                self.after_cancel(self._countdown_job)
            except Exception:
                pass
            self._countdown_job = None
        # Drop any debounced settings write to disk before we tear down.
        if self._settings_save_job is not None:
            try:
                self.after_cancel(self._settings_save_job)
            except Exception:
                pass
            self._settings_save_job = None
        if self._pending_settings:
            try:
                self._user_settings.update(**self._pending_settings)
            except Exception:
                pass
            self._pending_settings = {}
        try:
            self.mic.stop()
        except Exception:
            pass
        try:
            self.player.stop()
        except Exception:
            pass
        super().destroy()

    # ---------------- Update loop ----------------

    def _tick(self) -> None:
        position = self.player.get_position()
        self._update_progress(position)
        self._update_lyrics(position)
        self._update_job = self.after(_TICK_INTERVAL_MS, self._tick)

    def _update_progress(self, position: float) -> None:
        if self.duration > 0:
            self.progress["value"] = min(position, self.duration)
        else:
            self.progress["value"] = position
        self.elapsed_var.set(_format_time(position))

    def _update_lyrics(self, audio_position: float) -> None:
        # LRC space lookup so lyric times line up with our stored timestamps.
        position_lrc = audio_position + self.player.lyric_offset
        self._last_render = {"position_lrc": position_lrc}
        self._render_scrolling_lyrics(position_lrc)

    def _line_end_lrc(self, line_idx: int) -> float:
        """Best-available estimate of when ``lyrics[line_idx]`` ends, in LRC time."""
        # Forced-alignment word timings give us a real end time.
        if (
            line_idx < len(self.player.word_timings)
            and self.player.word_timings[line_idx]
        ):
            last = self.player.word_timings[line_idx][-1]
            try:
                return float(last["end"]) + self.player.lyric_offset
            except (KeyError, TypeError, ValueError):
                pass

        # Without alignment, the next entry's time is the closest signal we
        # have for "this line is over" (LRC convention).
        if line_idx + 1 < len(self.lyrics):
            return float(self.lyrics[line_idx + 1]["time"])

        # Last line — no next-entry to bound it.
        return float(self.lyrics[line_idx]["time"]) + 4.0

    # ---------------- Canvas-text rendering helpers ----------------

    def _clear_countdown_items(self) -> None:
        for item_id in self._countdown_item_ids:
            try:
                self.lyric_canvas.delete(item_id)
            except Exception:
                pass
        self._countdown_item_ids = []

    def _draw_stroked_text(
        self,
        x: float,
        y: float,
        text: str,
        fill: str,
        font: tkfont.Font,
        anchor: str,
        target_list: list[int],
    ) -> None:
        """Create a black-outlined text item on the canvas at (x, y)."""
        if not text:
            return
        # Outline first (so it renders behind), then the foreground colour.
        for dx, dy in _STROKE_OFFSETS:
            target_list.append(self.lyric_canvas.create_text(
                x + dx, y + dy,
                text=text, fill="#000000", font=font, anchor=anchor,
            ))
        target_list.append(self.lyric_canvas.create_text(
            x, y,
            text=text, fill=fill, font=font, anchor=anchor,
        ))

    def _layout_words(
        self,
        text: str,
        max_width: int,
        font: tkfont.Font,
    ) -> tuple[list[dict], int]:
        """Wrap ``text`` to ``max_width`` and return per-word position info.

        Returns (positions, n_lines) where each position is
        ``{"word": str, "x_offset": int, "line": int, "width": int}``.
        ``x_offset`` is the word's pixel offset from the left edge of its line.
        """
        matches = list(WORD_SPLIT_RE.finditer(text))
        if not matches:
            return [], 0

        space_width = font.measure(" ")
        words = [
            {"word": m.group(), "width": font.measure(m.group())}
            for m in matches
        ]

        lines: list[list[int]] = [[]]
        line_used = 0
        for i, w in enumerate(words):
            extra = w["width"] + (space_width if lines[-1] else 0)
            if line_used + extra > max_width and lines[-1]:
                lines.append([i])
                line_used = w["width"]
            else:
                lines[-1].append(i)
                line_used += extra

        positions: list[dict] = [{} for _ in words]
        for line_idx, idx_list in enumerate(lines):
            x = 0
            for n, i in enumerate(idx_list):
                if n > 0:
                    x += space_width
                positions[i] = {
                    "word": words[i]["word"],
                    "x_offset": x,
                    "line": line_idx,
                    "width": words[i]["width"],
                }
                x += words[i]["width"]
        return positions, len(lines)

    def _draw_countdown(self, state: dict) -> None:
        """Draw the pre-roll countdown: large digit at the top, then song
        title + artist filling the rest of the canvas."""
        self._clear_countdown_items()
        self._clear_all_line_states()
        self.lyric_canvas.update_idletasks()
        w = max(self.lyric_canvas.winfo_width(), 1)
        h = max(self.lyric_canvas.winfo_height(), 1)
        cx = w / 2

        # Big countdown digit, sitting near the top of the canvas.
        self._draw_stroked_text(
            cx, h * 0.25,
            str(state["remaining"]),
            ACCENT, self._countdown_font, "center",
            self._countdown_item_ids,
        )

        # Song title and artist underneath, both noticeably larger than the
        # in-song lyric type so they read as a "now playing" splash.
        title = state.get("title") or ""
        if title:
            self._draw_line_centered(
                title, h * 0.60,
                active_word_idx=-1,
                font=self._countdown_title_font,
                target_list=self._countdown_item_ids,
            )
        artist = state.get("artist") or ""
        if artist:
            self._draw_line_centered(
                artist, h * 0.78,
                active_word_idx=-1,
                font=self._countdown_artist_font,
                target_list=self._countdown_item_ids,
            )

    def _draw_line_centered(
        self,
        text: str,
        center_y: float,
        active_word_idx: int,
        font: tkfont.Font,
        target_list: list[int],
    ) -> None:
        """Render a (possibly multi-line) lyric line centred at ``center_y``,
        with words up to ``active_word_idx`` painted in the accent colour."""
        w = max(self.lyric_canvas.winfo_width(), 1)
        max_width = int(w * 0.9)
        positions, n_lines = self._layout_words(text, max_width, font)
        if not positions:
            return
        line_height = font.metrics("linespace")
        total_height = n_lines * line_height
        top_y = center_y - total_height / 2

        # Each line of wrapped text is centred individually.
        line_widths: dict[int, int] = {}
        for p in positions:
            ln = p["line"]
            line_widths[ln] = max(line_widths.get(ln, 0), p["x_offset"] + p["width"])

        for i, p in enumerate(positions):
            ln = p["line"]
            line_total = line_widths[ln]
            x_start = (w - line_total) / 2
            x = x_start + p["x_offset"]
            y = top_y + ln * line_height
            colour = ACCENT if i <= active_word_idx else TEXT
            self._draw_stroked_text(
                x, y, p["word"], colour, font, "nw", target_list,
            )

    def _render_scrolling_lyrics(self, position_lrc: float) -> None:
        """Smoothly slide every visible lyric line by its time delta.

        Position formula::

            y_centre = anchor_y + (line_time - position_lrc) * PIXELS_PER_SECOND

        The active line sits at ``_ACTIVE_LINE_Y_FRACTION`` of the canvas
        height; past lines drift upward, future lines wait below.

        Performance: canvas items for each visible line are created once on
        entry, moved with ``canvas.move`` each frame, and recoloured with
        ``itemconfigure`` only when the active word index changes. This keeps
        Tk from rebuilding ~250 items every frame at 60 Hz.
        """
        w, h = self._canvas_size
        anchor_y = h * _ACTIVE_LINE_Y_FRACTION
        viewport_top = -_OFFSCREEN_MARGIN
        viewport_bottom = h + _OFFSCREEN_MARGIN

        visible: set[int] = set()
        for i, entry in enumerate(self.lyrics):
            text = (entry.get("text") or "").strip()
            if not text:
                continue

            line_time = float(entry["time"])

            # Hide lines further in the future than the configured lookahead
            # so the screen isn't pre-loaded with lyrics at song start.
            if _LOOKAHEAD is not None:
                future_delta = line_time - position_lrc
                if future_delta > _LOOKAHEAD:
                    continue

            y_centre = anchor_y + (line_time - position_lrc) * _PIXELS_PER_SECOND
            if y_centre < viewport_top or y_centre > viewport_bottom:
                continue
            visible.add(i)

            line_end = self._line_end_lrc(i)
            words = list(WORD_SPLIT_RE.finditer(text))
            if words:
                active_idx = self._active_word_index(
                    words, position_lrc, line_time, line_end, i
                )
            else:
                active_idx = -1

            state = self._line_states.get(i)
            if state is None:
                state = self._create_line_state(text, words, y_centre, w)
                if state is None:
                    continue
                self._line_states[i] = state

            # Slide the whole line into its new position.
            dy = y_centre - state["y_centre"]
            if abs(dy) > 0.001:
                for stroke_ids in state["word_strokes"]:
                    for sid in stroke_ids:
                        self.lyric_canvas.move(sid, 0, dy)
                for fg_id in state["word_fgs"]:
                    self.lyric_canvas.move(fg_id, 0, dy)
                state["y_centre"] = y_centre

            # Repaint only the words whose active state flipped.
            old = state["active_idx"]
            if active_idx != old:
                lo = min(old, active_idx) + 1
                hi = max(old, active_idx) + 1
                for j in range(lo, hi):
                    if 0 <= j < len(state["word_fgs"]):
                        colour = ACCENT if j <= active_idx else TEXT
                        self.lyric_canvas.itemconfigure(
                            state["word_fgs"][j], fill=colour,
                        )
                state["active_idx"] = active_idx

        # Drop states for lines that left the viewport.
        for idx in list(self._line_states.keys()):
            if idx not in visible:
                self._destroy_line_state(self._line_states.pop(idx))

    def _create_line_state(
        self,
        text: str,
        word_matches: list,
        y_centre: float,
        canvas_w: int,
    ) -> dict | None:
        """Materialise canvas items for a newly-visible lyric line."""
        font = self._main_font
        max_width = int(max(canvas_w * 0.9, 1))
        positions, n_lines = self._layout_words(text, max_width, font)
        if not positions:
            return None

        line_height = font.metrics("linespace")
        total_height = n_lines * line_height
        top_y = y_centre - total_height / 2

        line_widths: dict[int, int] = {}
        for p in positions:
            ln = p["line"]
            line_widths[ln] = max(
                line_widths.get(ln, 0), p["x_offset"] + p["width"],
            )

        word_strokes: list[list[int]] = []
        word_fgs: list[int] = []
        for p in positions:
            ln = p["line"]
            x_start = (canvas_w - line_widths[ln]) / 2
            x = x_start + p["x_offset"]
            y = top_y + ln * line_height
            word = p["word"]
            strokes = []
            for dx, dy in _STROKE_OFFSETS:
                strokes.append(self.lyric_canvas.create_text(
                    x + dx, y + dy,
                    text=word, fill="#000000", font=font, anchor="nw",
                ))
            word_strokes.append(strokes)
            word_fgs.append(self.lyric_canvas.create_text(
                x, y,
                text=word, fill=TEXT, font=font, anchor="nw",
            ))
        return {
            "y_centre": y_centre,
            "word_strokes": word_strokes,
            "word_fgs": word_fgs,
            "active_idx": -1,
        }

    def _destroy_line_state(self, state: dict) -> None:
        for stroke_ids in state["word_strokes"]:
            for sid in stroke_ids:
                try:
                    self.lyric_canvas.delete(sid)
                except Exception:
                    pass
        for fg_id in state["word_fgs"]:
            try:
                self.lyric_canvas.delete(fg_id)
            except Exception:
                pass

    def _clear_all_line_states(self) -> None:
        for state in self._line_states.values():
            self._destroy_line_state(state)
        self._line_states.clear()

    def _active_word_index(
        self,
        words: list,
        position_lrc: float,
        line_start_lrc: float,
        line_end_lrc: float,
        line_index: int = -1,
    ) -> int:
        """Return the index of the word currently being sung, or -1 if not yet.

        Priority of strategies (best to worst):
          0. Forced-alignment word timings from stable-ts — exact start/end
             of every word in audio time. This is what we use whenever the
             song was processed with the alignment pipeline.
          1. Dense spectral-flux onsets — map cumulative syllables to onsets.
          2. Sparse onsets — anchor line-start, syllable-weight the rest.
          3. No onsets at all — pure syllable weighting.
        """
        if not words:
            return -1
        if position_lrc < line_start_lrc:
            return -1

        offset = self.player.lyric_offset
        audio_start = line_start_lrc - offset
        audio_end = line_end_lrc - offset
        audio_pos = position_lrc - offset
        word_texts = [m.group() for m in words]
        syllables = [_count_syllables(w) for w in word_texts]

        # 0) Use exact word timings from forced alignment if we have them.
        if (
            line_index >= 0
            and line_index < len(self.player.word_timings)
        ):
            line_word_timings = self.player.word_timings[line_index]
            if line_word_timings and len(line_word_timings) == len(words):
                starts = [
                    float(w.get("start", 0.0)) - _ONSET_LATENCY_COMPENSATION
                    for w in line_word_timings
                ]
                idx = _index_from_word_starts(starts, audio_pos)
                # Before the first aligned word, treat the line as not yet
                # started rather than highlighting word 0 prematurely.
                if idx < 0 and audio_pos < starts[0]:
                    return -1
                return max(idx, 0)

        onsets_in_line: list[float] = []
        if self.player.vocal_onsets:
            window_start = audio_start - _ONSET_LOOKBACK
            onsets_in_line = [
                t for t in self.player.vocal_onsets
                if window_start <= t <= audio_end
            ]

        # Dense onsets — map cumulative syllables to onsets directly.
        if len(onsets_in_line) >= max(len(words), 2):
            starts = _word_starts_from_onsets(
                onsets_in_line, syllables, audio_end
            )
            # Pull each start back slightly to compensate for silencedetect-
            # style latency in onset reporting.
            starts = [s - _ONSET_LATENCY_COMPENSATION for s in starts]
            return _index_from_word_starts(starts, audio_pos)

        # Sparse — anchor line start to first onset, syllable-weight rest.
        if onsets_in_line:
            sung_start = onsets_in_line[0] - _ONSET_LATENCY_COMPENSATION
            if audio_pos < sung_start:
                return -1
        else:
            sung_start = audio_start

        duration = max(audio_end - sung_start, 0.1)
        elapsed = max(0.0, audio_pos - sung_start)
        return _index_from_syllables(word_texts, elapsed, duration)
