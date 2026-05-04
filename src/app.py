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

"""Top-level Tk application that routes between library, add-songs, and player."""
from __future__ import annotations

import tkinter as tk

from src import library_io
from src.library import (
    Library,
    LibraryEntry,
    ONSETS_ALGORITHM_VERSION,
    WORD_ALIGNMENT_VERSION,
)
from src.processing_queue import ProcessingQueue
from src.settings import SettingsStore
from src.screens.add_songs_screen import AddSongsScreen
from src.screens.library_screen import LibraryScreen
from src.screens.player_screen import PlayerScreen


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.library = Library()
        self.processing_queue = ProcessingQueue(self.library)
        self.settings = SettingsStore()

        self.container = tk.Frame(root, bg="#0e0e10")
        self.container.pack(fill="both", expand=True)

        self._current = None
        self._player_ref = None
        self.show_library()

    # ── Routing ──────────────────────────────────────────────────────────

    def _clear(self) -> None:
        if self._current is not None:
            try:
                self._current.destroy()
            except tk.TclError:
                pass
            self._current = None

    def _stop_player(self) -> None:
        if self._player_ref is not None:
            try:
                self._player_ref.stop()
            except Exception:
                pass
            self._player_ref = None

    def show_library(self) -> None:
        self._stop_player()
        self._clear()
        self._current = LibraryScreen(self.container, self)
        self._current.pack(fill="both", expand=True)

    def show_add_songs(self) -> None:
        self._stop_player()
        self._clear()
        self._current = AddSongsScreen(self.container, self)
        self._current.pack(fill="both", expand=True)

    def show_player(
        self,
        instrumental_path: str,
        lyrics: list[dict],
        artist: str,
        title: str,
        initial_offset: float = 0.0,
        entry_id: str | None = None,
        vocal_onsets: list[float] | None = None,
        word_timings: list[list[dict]] | None = None,
        artwork_path: str = "",
    ) -> None:
        self._clear()

        def _on_backfill(onsets: list[float]) -> None:
            if entry_id is None:
                return
            entry = self.library.get(entry_id)
            if entry is None:
                return
            entry.vocal_onsets = list(onsets)
            entry.onsets_version = ONSETS_ALGORITHM_VERSION
            self.library.add_or_update(entry)

        screen = PlayerScreen(
            self.container,
            self,
            instrumental_path=instrumental_path,
            lyrics=lyrics,
            artist=artist,
            title=title,
            initial_offset=initial_offset,
            vocal_onsets=vocal_onsets,
            word_timings=word_timings,
            on_onsets_computed=_on_backfill,
            artwork_path=artwork_path,
        )
        self._current = screen
        self._player_ref = screen.player
        screen.pack(fill="both", expand=True)
        screen.start()
        if entry_id is not None:
            self.library.touch(entry_id)

    # ── Library import / export ──────────────────────────────────────────

    def export_library(self, dest: str) -> tuple:
        """Write the current library to ``dest`` as a zip. Returns
        ``(zip_path, entries_written, files_written)``."""
        return library_io.export_library(self.library, dest)

    def import_library(self, source: str) -> tuple[int, int]:
        """Read a library zip and merge into the current library.
        Returns ``(imported, skipped)``."""
        return library_io.import_library(self.library, source)

    def play_library_entry(self, entry: LibraryEntry) -> None:
        """Open the player using a previously processed library entry."""
        onsets = (
            entry.vocal_onsets
            if entry.onsets_version == ONSETS_ALGORITHM_VERSION
            else []
        )
        word_timings = (
            entry.word_timings
            if entry.word_alignment_version == WORD_ALIGNMENT_VERSION
            else []
        )
        self.show_player(
            instrumental_path=entry.instrumental_path,
            lyrics=entry.lyrics,
            artist=entry.artist,
            title=entry.title,
            initial_offset=entry.auto_offset,
            entry_id=entry.id,
            vocal_onsets=onsets,
            word_timings=word_timings,
            artwork_path=entry.artwork_path,
        )
