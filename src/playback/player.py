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

"""Audio playback engine backed by pygame.mixer.music + a vocals overlay."""
from __future__ import annotations

import os
import time

import pygame


class Player:
    """Plays the instrumental and (optionally) the vocals stem in lock-step.

    The instrumental goes through ``pygame.mixer.music`` (streamed). The
    vocals stem, when supplied, is loaded as a ``pygame.mixer.Sound`` and
    played on a dedicated channel that's started at the same moment, then
    paused/resumed/stopped alongside the music. Volume defaults to 0 so the
    overlay is silent until the user moves the slider — useful for sanity
    checking lyric sync against the actual sung audio.

    pygame.mixer.music.get_pos() is unreliable across pauses on macOS, so
    we track elapsed time with ``time.monotonic()``.
    """

    def __init__(
        self,
        audio_path: str,
        lyrics: list[dict],
        lyric_offset: float = 0.0,
        vocals_path: str | None = None,
        vocal_onsets: list[float] | None = None,
        word_timings: list[list[dict]] | None = None,
    ) -> None:
        if not os.path.exists(audio_path):
            raise FileNotFoundError(audio_path)

        self.audio_path = audio_path
        self.lyrics = lyrics
        self.lyric_offset = float(lyric_offset)
        self.vocals_path = vocals_path if vocals_path and os.path.exists(vocals_path) else None
        # In audio time (seconds from start of the file), sorted ascending.
        self.vocal_onsets: list[float] = sorted(vocal_onsets or [])
        # Per-line word timings from forced alignment (audio time), or empty.
        self.word_timings: list[list[dict]] = word_timings or []

        if not pygame.mixer.get_init():
            pygame.mixer.init()

        pygame.mixer.music.load(audio_path)

        self._started = False
        self._paused = False
        self._start_time: float | None = None
        self._paused_position = 0.0

        self._vocals_sound: pygame.mixer.Sound | None = None
        self._vocals_channel: pygame.mixer.Channel | None = None
        self._vocals_volume = 0.0

    # ─────────── Transport ───────────

    def play(self) -> None:
        if self._started:
            return
        pygame.mixer.music.play()
        self._start_time = time.monotonic()
        self._paused_position = 0.0
        self._started = True
        self._paused = False
        self._start_vocals()

    def pause(self) -> None:
        if not self._started or self._paused:
            return
        self._paused_position = self.get_position()
        pygame.mixer.music.pause()
        if self._vocals_channel is not None:
            self._vocals_channel.pause()
        self._paused = True

    def resume(self) -> None:
        if not self._started or not self._paused:
            return
        self._start_time = time.monotonic() - self._paused_position
        pygame.mixer.music.unpause()
        if self._vocals_channel is not None:
            self._vocals_channel.unpause()
        self._paused = False

    def stop(self) -> None:
        if self._started:
            pygame.mixer.music.stop()
        try:
            pygame.mixer.music.unload()
        except Exception:
            pass
        self._stop_vocals()
        self._started = False
        self._paused = False
        self._start_time = None
        self._paused_position = 0.0

    def is_paused(self) -> bool:
        return self._paused

    def is_playing(self) -> bool:
        return self._started and pygame.mixer.music.get_busy()

    # ─────────── Vocals overlay ───────────

    def has_vocals(self) -> bool:
        return self.vocals_path is not None

    def set_vocals_volume(self, volume: float) -> None:
        """Set the vocals overlay volume in 0.0–1.0."""
        self._vocals_volume = max(0.0, min(1.0, float(volume)))
        if self._vocals_sound is not None:
            self._vocals_sound.set_volume(self._vocals_volume)

    def _start_vocals(self) -> None:
        if self.vocals_path is None:
            return
        try:
            sound = pygame.mixer.Sound(self.vocals_path)
            sound.set_volume(self._vocals_volume)
            channel = sound.play()
        except Exception:
            # Don't let an overlay failure kill main playback.
            self._vocals_sound = None
            self._vocals_channel = None
            return
        self._vocals_sound = sound
        self._vocals_channel = channel

    def _stop_vocals(self) -> None:
        if self._vocals_channel is not None:
            try:
                self._vocals_channel.stop()
            except Exception:
                pass
        self._vocals_channel = None
        self._vocals_sound = None

    # ─────────── Lyric tracking ───────────

    def set_lyric_offset(self, offset: float) -> None:
        """Shift lyric lookup by ``offset`` seconds. Positive = lyrics earlier."""
        self.lyric_offset = float(offset)

    def get_position(self) -> float:
        """Seconds elapsed since play() was called (excluding paused time)."""
        if not self._started or self._start_time is None:
            return 0.0
        if self._paused:
            return self._paused_position
        return time.monotonic() - self._start_time

    def get_current_lyric_index(self) -> int:
        if not self.lyrics:
            return -1
        position = self.get_position() + self.lyric_offset
        index = -1
        for i, entry in enumerate(self.lyrics):
            if entry["time"] <= position:
                index = i
            else:
                break
        return index
