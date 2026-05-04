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

"""Persistent library of processed songs.

Stored at ``cache/library.json`` so it survives app restarts. Each entry
captures everything needed to jump straight to the player: the cached
instrumental path, parsed lyrics, the auto-aligned offset, and metadata.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from src import config

LIBRARY_PATH = config.LIBRARY_FILE


# Bump this when the onset-detection algorithm changes meaningfully so cached
# results from older app versions get re-detected on first playback.
ONSETS_ALGORITHM_VERSION = 2
# Bumped when the forced-alignment algorithm changes (model, format, etc.).
WORD_ALIGNMENT_VERSION = 1


@dataclass
class LibraryEntry:
    id: str
    artist: str
    title: str
    instrumental_path: str
    lyrics: list[dict]
    auto_offset: float = 0.0
    duration: float = 0.0
    source_path: str = ""
    added_at: float = field(default_factory=time.time)
    last_played_at: float = 0.0
    # Vocal onset times (in audio seconds) used for word-level lyric sync.
    # Treated as empty when onsets_version doesn't match the current algo.
    vocal_onsets: list[float] = field(default_factory=list)
    onsets_version: int = 0
    # Forced-alignment word timings — one inner list per LRC line, each item
    # is {"word": str, "start": float, "end": float} in audio seconds.
    # Empty lists for unaligned lines. Treated as missing when version mismatches.
    word_timings: list[list[dict]] = field(default_factory=list)
    word_alignment_version: int = 0
    # Path to cached album art (preferred from iTunes, fallback to YouTube
    # thumbnail). Empty if none could be fetched.
    artwork_path: str = ""

    def display_artist(self) -> str:
        return self.artist or "Unknown artist"

    def display_title(self) -> str:
        return self.title or "Untitled"


class Library:
    def __init__(self, path: Path = LIBRARY_PATH) -> None:
        self.path = path
        self.entries: list[LibraryEntry] = []
        self._load()

    # ---------------- I/O ----------------

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, list):
            return

        loaded: list[LibraryEntry] = []
        for raw in data:
            if not isinstance(raw, dict):
                continue
            try:
                loaded.append(LibraryEntry(**raw))
            except TypeError:
                # Schema drift — skip rows that don't match the dataclass.
                continue
        self.entries = loaded

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [asdict(e) for e in self.entries]
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    # ---------------- Mutation ----------------

    def add_or_update(self, entry: LibraryEntry) -> None:
        """Replace any existing entry with the same id, then move to the top."""
        kept = [e for e in self.entries if e.id != entry.id]
        kept.insert(0, entry)
        self.entries = kept
        self._save()

    def remove(self, entry_id: str) -> bool:
        before = len(self.entries)
        self.entries = [e for e in self.entries if e.id != entry_id]
        if len(self.entries) != before:
            self._save()
            return True
        return False

    def touch(self, entry_id: str) -> None:
        """Mark an entry as just played and bump it to the top."""
        for i, entry in enumerate(self.entries):
            if entry.id == entry_id:
                entry.last_played_at = time.time()
                if i != 0:
                    self.entries.pop(i)
                    self.entries.insert(0, entry)
                self._save()
                return

    # ---------------- Read ----------------

    def get(self, entry_id: str) -> LibraryEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    def search(self, query: str) -> list[LibraryEntry]:
        q = (query or "").lower().strip()
        if not q:
            return list(self.entries)
        return [
            e for e in self.entries
            if q in e.artist.lower() or q in e.title.lower()
        ]

    def __iter__(self) -> Iterable[LibraryEntry]:
        return iter(self.entries)

    def __len__(self) -> int:
        return len(self.entries)
