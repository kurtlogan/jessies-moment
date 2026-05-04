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

"""LRCLIB API client and .lrc file parser."""
from __future__ import annotations

import os
import re
from pathlib import Path

import requests

from src import config

LRCLIB_URL = "https://lrclib.net/api/get"
CACHE_DIR = config.CACHE_DIR
TIMESTAMP_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
OFFSET_RE = re.compile(r"\[offset\s*:\s*([+-]?\d+)\s*\]", re.IGNORECASE)


def _cache_path(artist: str, title: str) -> Path:
    safe_artist = re.sub(r"[^A-Za-z0-9_-]+", "_", artist).strip("_") or "unknown"
    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_") or "unknown"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / f"{safe_artist}_{safe_title}.lrc"


def _parse_lrc_text(text: str) -> list[dict]:
    """Parse raw LRC content into [{time, text}] entries, sorted by time.

    Honours the LRC ``[offset:+N]`` tag (milliseconds, signed). A positive
    offset in the LRC spec means lyrics should appear *later*, so we add it
    to each timestamp.
    """
    offset_seconds = 0.0
    entries: list[dict] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        if not line:
            continue

        offset_match = OFFSET_RE.match(line.strip())
        if offset_match:
            offset_seconds = int(offset_match.group(1)) / 1000.0
            continue

        timestamps: list[float] = []
        cursor = 0
        while True:
            match = TIMESTAMP_RE.match(line, cursor)
            if not match:
                break
            minutes = int(match.group(1))
            seconds = float(match.group(2))
            timestamps.append(minutes * 60 + seconds)
            cursor = match.end()

        if not timestamps:
            # Likely a metadata line like [ar:Artist] — skip.
            continue

        lyric_text = line[cursor:].strip()
        for t in timestamps:
            entries.append({"time": t + offset_seconds, "text": lyric_text})

    entries.sort(key=lambda e: e["time"])
    return entries


def parse_lrc_file(path: str) -> list[dict]:
    """Parse a local .lrc file."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return _parse_lrc_text(f.read())


def fetch_synced_lyrics(artist: str, title: str) -> list[dict] | None:
    """Query LRCLIB for time-synced lyrics.

    Returns parsed entries, or None when no synced lyrics are available.
    Raises requests.RequestException on network failure.
    """
    cache_file = _cache_path(artist, title)
    if cache_file.exists():
        try:
            entries = parse_lrc_file(str(cache_file))
            if entries:
                return entries
        except OSError:
            pass

    response = requests.get(
        LRCLIB_URL,
        params={"artist_name": artist, "track_name": title},
        timeout=15,
        headers={"User-Agent": "karaoke-madness/1.0 (personal use)"},
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()

    data = response.json()
    synced = data.get("syncedLyrics")
    if not synced:
        return None

    try:
        cache_file.write_text(synced, encoding="utf-8")
    except OSError:
        pass

    return _parse_lrc_text(synced)
