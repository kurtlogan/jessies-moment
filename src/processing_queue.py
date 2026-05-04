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

"""Background processing queue for songs being added to the library.

A single worker thread pops queued items in order and runs the full
pipeline against each: download → Demucs → LRCLIB → onset detection →
forced alignment → save to library.

Screens poll ``app.processing_queue`` to show queued/in-progress items.
The queue is in-memory only — closing the app discards anything not yet
processed.
"""
from __future__ import annotations

import queue as _queue_mod
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

import requests

from src import config
from src.library import (
    LibraryEntry,
    Library,
    ONSETS_ALGORITHM_VERSION,
    WORD_ALIGNMENT_VERSION,
)
from src.processing import (
    artwork,
    lyric_aligner,
    lyrics_fetcher,
    stem_separator,
    word_aligner,
    youtube_downloader,
)


# Cumulative progress allocation per stage. The worker fills sub-progress
# within each stage's range, so the per-item bar climbs smoothly across the
# whole pipeline.
_STAGE_PROGRESS = {
    "queued":      (0.00, 0.00),
    "downloading": (0.00, 0.20),
    "separating":  (0.20, 0.55),
    "lyrics":      (0.55, 0.62),
    "onsets":      (0.62, 0.70),
    "aligning":    (0.70, 0.97),
    "saving":      (0.97, 1.00),
    "completed":   (1.00, 1.00),
    "failed":      (0.00, 0.00),
}

_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


@dataclass
class ProcessingItem:
    id: str
    url: str
    artist: str
    title: str
    status: str = "queued"
    progress: float = 0.0
    message: str = "Queued"
    error: str | None = None
    library_entry_id: str | None = None
    added_at: float = field(default_factory=time.time)

    def is_active(self) -> bool:
        return self.status not in ("completed", "failed")

    def display_label(self) -> str:
        if self.artist and self.title:
            return f"{self.artist} — {self.title}"
        return self.title or self.artist or self.url


class ProcessingQueue:
    """Owns a single worker thread that drains queued items in order."""

    def __init__(self, library: Library) -> None:
        self.library = library
        self._items: list[ProcessingItem] = []
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._listeners: list[Callable[[], None]] = []

    # ───────── Public API ─────────

    def items(self) -> list[ProcessingItem]:
        with self._lock:
            return list(self._items)

    def active_items(self) -> list[ProcessingItem]:
        with self._lock:
            return [i for i in self._items if i.is_active()]

    def has_active(self) -> bool:
        return any(i.is_active() for i in self.items())

    def enqueue(self, url: str, artist: str, title: str) -> ProcessingItem:
        item = ProcessingItem(
            id=str(uuid.uuid4()),
            url=url.strip(),
            artist=artist.strip(),
            title=title.strip(),
        )
        with self._lock:
            self._items.append(item)
        self._notify()
        self._ensure_worker()
        return item

    def remove(self, item_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            # Don't remove items that are actively being worked on — only
            # queued, completed, or failed ones.
            self._items = [
                i for i in self._items
                if i.id != item_id or i.status in ("downloading", "separating",
                                                   "lyrics", "onsets",
                                                   "aligning", "saving")
            ]
            removed = len(self._items) != before
        if removed:
            self._notify()
        return removed

    def clear_finished(self) -> None:
        with self._lock:
            self._items = [i for i in self._items if i.is_active()]
        self._notify()

    # ───────── Listener support ─────────

    def add_listener(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        try:
            self._listeners.remove(callback)
        except ValueError:
            pass

    def _notify(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:
                pass

    # ───────── Worker ─────────

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(
            target=self._worker_loop, daemon=True, name="ProcessingQueue"
        )
        self._worker.start()

    def _next_queued(self) -> ProcessingItem | None:
        with self._lock:
            for item in self._items:
                if item.status == "queued":
                    return item
        return None

    def _worker_loop(self) -> None:
        while True:
            item = self._next_queued()
            if item is None:
                return
            self._process(item)

    def _set_stage(
        self,
        item: ProcessingItem,
        stage: str,
        message: str,
        sub_progress: float = 0.0,
    ) -> None:
        lo, hi = _STAGE_PROGRESS.get(stage, (0.0, 1.0))
        item.status = stage
        item.message = message
        item.progress = max(item.progress, lo + (hi - lo) * max(0.0, min(sub_progress, 1.0)))
        self._notify()

    def _run_with_progress(
        self,
        item: ProcessingItem,
        stage: str,
        default_message: str,
        target,
        *args,
        **kwargs,
    ):
        """Run ``target(*args, queue, **kwargs)`` in a sub-thread and pump its
        progress queue into the item until the target returns.
        """
        msg_q: _queue_mod.Queue[str] = _queue_mod.Queue()
        result_holder: list = [None]
        error_holder: list = [None]

        def runner():
            try:
                result_holder[0] = target(*args, msg_q, **kwargs)
            except BaseException as exc:
                error_holder[0] = exc

        t = threading.Thread(target=runner, daemon=True)
        self._set_stage(item, stage, default_message, 0.0)
        t.start()

        while t.is_alive() or not msg_q.empty():
            try:
                msg = msg_q.get(timeout=0.15)
            except _queue_mod.Empty:
                continue
            match = _PERCENT_RE.search(msg or "")
            sub = float(match.group(1)) / 100.0 if match else 0.0
            self._set_stage(item, stage, msg or default_message, sub)

        t.join()
        if error_holder[0] is not None:
            raise error_holder[0]
        return result_holder[0]

    # ───────── Pipeline ─────────

    def _process(self, item: ProcessingItem) -> None:
        try:
            # 1) Download audio.
            audio_path, _, _ = self._run_with_progress(
                item, "downloading", "Downloading audio…",
                youtube_downloader.download_audio, item.url,
            )

            # 2) Demucs separation.
            instrumental = self._run_with_progress(
                item, "separating", "Separating stems…",
                stem_separator.separate, audio_path, str(config.DEMUCS_WORK_DIR),
            )

            # 3) Lyrics from LRCLIB.
            self._set_stage(item, "lyrics", "Fetching lyrics from LRCLIB…", 0.0)
            try:
                lyrics = lyrics_fetcher.fetch_synced_lyrics(item.artist, item.title)
            except requests.RequestException as exc:
                raise RuntimeError(f"Lyrics network error: {exc}") from exc
            if not lyrics:
                raise RuntimeError(
                    "No synced lyrics found on LRCLIB for this artist/title"
                )

            # 4) Vocal onsets (heuristic, used as fallback if alignment fails).
            self._set_stage(item, "onsets", "Detecting vocal onsets…", 0.0)
            vocals_path = stem_separator.cached_vocals_path(audio_path)
            onsets: list[float] = []
            if vocals_path.exists():
                try:
                    onsets = lyric_aligner.detect_vocal_onsets(str(vocals_path))
                except Exception:
                    onsets = []

            # 5) Heuristic auto-offset (fallback if alignment fails).
            heuristic_offset = 0.0
            if vocals_path.exists():
                try:
                    heuristic_offset = lyric_aligner.compute_auto_offset(
                        lyrics, str(vocals_path)
                    )
                except Exception:
                    heuristic_offset = 0.0

            # 6) Forced alignment (Whisper).
            self._set_stage(item, "aligning", "Aligning words to vocals…", 0.0)
            offset = heuristic_offset
            word_timings: list[list[dict]] = []
            if vocals_path.exists():
                try:
                    aligned_offset, aligned_timings = word_aligner.align_lyrics(
                        str(vocals_path),
                        lyrics,
                        progress_callback=lambda m: self._set_stage(
                            item, "aligning", m, 0.5,
                        ),
                    )
                    if aligned_timings:
                        word_timings = aligned_timings
                        if aligned_offset is not None:
                            offset = aligned_offset
                except Exception:
                    pass

            # 7) Save to library.
            self._set_stage(item, "saving", "Saving to library…", 0.3)
            entry_id = stem_separator.file_key(audio_path)
            duration = _audio_duration(instrumental)
            has_alignment = any(line for line in word_timings)

            # 7a) Album art — best-effort, won't fail the song if it 404s.
            self._set_stage(item, "saving", "Fetching album art…", 0.6)
            artwork_path = ""
            try:
                youtube_video_id = _video_id_from_url(item.url)
                fetched = artwork.fetch_artwork(
                    entry_id, item.artist, item.title, youtube_video_id
                )
                if fetched:
                    artwork_path = fetched
            except Exception:
                artwork_path = ""

            entry = LibraryEntry(
                id=entry_id,
                artist=item.artist,
                title=item.title,
                instrumental_path=instrumental,
                lyrics=lyrics,
                auto_offset=offset,
                duration=duration,
                source_path=audio_path,
                vocal_onsets=list(onsets),
                onsets_version=ONSETS_ALGORITHM_VERSION if onsets else 0,
                word_timings=word_timings,
                word_alignment_version=WORD_ALIGNMENT_VERSION if has_alignment else 0,
                artwork_path=artwork_path,
            )
            self.library.add_or_update(entry)
            item.library_entry_id = entry_id
            self._set_stage(item, "completed", "Ready", 1.0)
        except BaseException as exc:
            item.status = "failed"
            item.error = str(exc)
            item.message = f"Failed: {exc}"
            item.progress = 0.0
            self._notify()


# ───────── Helpers ─────────

def _video_id_from_url(url: str) -> str | None:
    """Extract the YouTube video id from common URL forms."""
    import urllib.parse as urlparse
    try:
        parsed = urlparse.urlparse(url)
    except Exception:
        return None
    if "youtube.com" in (parsed.netloc or ""):
        qs = urlparse.parse_qs(parsed.query)
        v = qs.get("v")
        if v:
            return v[0]
    if "youtu.be" in (parsed.netloc or ""):
        return (parsed.path or "/").lstrip("/").split("/")[0] or None
    return None


def _audio_duration(path: str) -> float:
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
