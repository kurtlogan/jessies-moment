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

"""Album-art fetcher.

Tries the iTunes Search API first (returns proper studio cover art when the
song is in their catalogue) and falls back to the YouTube video thumbnail
via yt-dlp. Cached per library entry under ``cache/artwork/<id>.jpg``.
"""
from __future__ import annotations

import os
from pathlib import Path

import requests

from src import config

CACHE_DIR = config.ARTWORK_CACHE_DIR
ITUNES_URL = config.ITUNES_SEARCH_URL


def cached_path(entry_id: str) -> Path:
    return CACHE_DIR / f"{entry_id}.jpg"


def _download(url: str, dest: Path, *, timeout: float = 15.0) -> bool:
    try:
        with requests.get(url, stream=True, timeout=timeout) as r:
            if r.status_code != 200:
                return False
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            with tmp.open("wb") as f:
                for chunk in r.iter_content(64 * 1024):
                    if chunk:
                        f.write(chunk)
            tmp.replace(dest)
            return dest.stat().st_size > 0
    except (requests.RequestException, OSError):
        try:
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False


def _itunes_artwork_url(artist: str, title: str) -> str | None:
    try:
        r = requests.get(
            ITUNES_URL,
            params={
                "term": f"{artist} {title}",
                "media": "music",
                "entity": "song",
                "limit": 1,
            },
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        return None

    results = data.get("results") or []
    if not results:
        return None
    art = results[0].get("artworkUrl100") or results[0].get("artworkUrl60")
    if not art:
        return None
    # Bump from the default 100x100 thumbnail to the configured size.
    big = config.ITUNES_ARTWORK_SIZE
    return art.replace("100x100bb.jpg", f"{big}bb.jpg").replace("100x100", big)


def _youtube_thumbnail_url(video_id: str | None) -> str | None:
    if not video_id:
        return None
    # maxres → hq fallback chain. We'll just try maxresdefault; YouTube serves
    # a fallback image when the requested size is unavailable.
    return f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg"


def fetch_artwork(
    entry_id: str,
    artist: str,
    title: str,
    youtube_video_id: str | None = None,
) -> str | None:
    """Fetch and cache album art for ``entry_id``.

    Returns the local file path on success, ``None`` if every source failed.
    Existing cached files are returned as-is without refetching.
    """
    dest = cached_path(entry_id)
    if dest.exists() and dest.stat().st_size > 0:
        return str(dest)

    # 1) Try iTunes for genuine cover art.
    url = _itunes_artwork_url(artist, title) if (artist and title) else None
    if url and _download(url, dest):
        return str(dest)

    # 2) Fall back to the YouTube thumbnail.
    yt_url = _youtube_thumbnail_url(youtube_video_id)
    if yt_url and _download(yt_url, dest):
        return str(dest)

    return None
