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

"""yt-dlp wrapper that downloads a YouTube video's audio track.

Returns the local file path plus best-effort guesses for artist and title.
Files are cached under ``cache/youtube/<video_id>.<ext>`` so repeat fetches
of the same video are instant.
"""
from __future__ import annotations

import os
import queue
import re
from pathlib import Path

import yt_dlp

from src import config

CACHE_DIR = config.YOUTUBE_CACHE_DIR


def _hook_factory(progress_queue: "queue.Queue[str]"):
    last_emit = {"pct": -1.0}

    def hook(status: dict) -> None:
        state = status.get("status")
        if state == "downloading":
            total = status.get("total_bytes") or status.get("total_bytes_estimate")
            done = status.get("downloaded_bytes") or 0
            if total:
                pct = (done / total) * 100
                if abs(pct - last_emit["pct"]) >= 2:
                    progress_queue.put(f"Downloading audio... {pct:.0f}%")
                    last_emit["pct"] = pct
            else:
                progress_queue.put("Downloading audio...")
        elif state == "finished":
            progress_queue.put("Download complete")

    return hook


def _split_artist_title(raw_title: str) -> tuple[str, str]:
    """Best-effort parse of "Artist - Title" style YouTube titles."""
    if not raw_title:
        return "", ""
    # Strip common suffixes that pollute the title.
    cleaned = re.sub(
        r"\s*[\(\[](official.*?|lyric.*?|audio|hd|4k|mv|m/v|video)[\)\]]\s*",
        "",
        raw_title,
        flags=re.IGNORECASE,
    ).strip()
    for sep in (" — ", " – ", " - "):
        if sep in cleaned:
            artist, _, title = cleaned.partition(sep)
            return artist.strip(), title.strip()
    return "", cleaned


def _find_cached(video_id: str) -> Path | None:
    if not CACHE_DIR.exists():
        return None
    for candidate in CACHE_DIR.glob(f"{video_id}.*"):
        if candidate.suffix.lower() != ".part":
            return candidate
    return None


def fetch_metadata(url: str) -> tuple[str, str, str]:
    """Resolve a YouTube URL to ``(artist_guess, title_guess, video_id)``.

    Lightweight — does not download the audio. Raises ``RuntimeError`` with
    a user-presentable message on failure.
    """
    if not url or not url.strip():
        raise RuntimeError("No URL provided")

    info_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(info_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        raise RuntimeError(f"Could not resolve URL: {exc}") from exc

    if info is None:
        raise RuntimeError("yt-dlp returned no metadata for this URL")
    if "entries" in info and info.get("entries"):
        info = info["entries"][0]

    artist, title = _resolve_metadata(info)
    video_id = info.get("id") or ""
    return artist, title, video_id


def download_audio(
    url: str,
    progress_queue: "queue.Queue[str]",
) -> tuple[str, str, str]:
    """Download bestaudio for the given URL.

    Returns (audio_path, artist_guess, title_guess). Raises RuntimeError on
    failure with a user-presentable message.
    """
    if not url or not url.strip():
        raise RuntimeError("No URL provided")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    progress_queue.put("Resolving video metadata...")

    info_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    try:
        with yt_dlp.YoutubeDL(info_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        raise RuntimeError(f"Could not resolve URL: {exc}") from exc

    if info is None:
        raise RuntimeError("yt-dlp returned no metadata for this URL")
    if "entries" in info and info.get("entries"):
        # Playlist URL — pick the first entry.
        info = info["entries"][0]

    video_id = info.get("id") or "video"

    cached = _find_cached(video_id)
    if cached is not None:
        progress_queue.put("Using cached YouTube download")
        artist, title = _resolve_metadata(info)
        return str(cached), artist, title

    download_opts = {
        "format": config.YT_AUDIO_FORMAT,
        "outtmpl": str(CACHE_DIR / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "progress_hooks": [_hook_factory(progress_queue)],
        "retries": config.YT_RETRIES,
    }

    try:
        with yt_dlp.YoutubeDL(download_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as exc:
        raise RuntimeError(f"Download failed: {exc}") from exc

    if info is None:
        raise RuntimeError("yt-dlp returned no metadata after download")
    if "entries" in info and info.get("entries"):
        info = info["entries"][0]

    video_id = info.get("id") or video_id
    audio_path = _find_cached(video_id)
    if audio_path is None:
        # Fall back to whatever yt-dlp recorded for the path.
        recorded = (info.get("requested_downloads") or [{}])[0].get("filepath")
        if recorded and os.path.exists(recorded):
            audio_path = Path(recorded)
        else:
            raise RuntimeError("Downloaded file could not be located on disk")

    artist, title = _resolve_metadata(info)
    return str(audio_path), artist, title


def _resolve_metadata(info: dict) -> tuple[str, str]:
    """Pick the best artist/title pair from a yt-dlp info dict."""
    # YouTube Music videos sometimes carry explicit fields.
    artist = (info.get("artist") or "").strip()
    title = (info.get("track") or "").strip()
    if artist and title:
        return artist, title

    raw_title = (info.get("title") or "").strip()
    parsed_artist, parsed_title = _split_artist_title(raw_title)

    if not artist:
        artist = parsed_artist or (info.get("uploader") or "").strip()
        # Channel names often have " - Topic" trailing for auto-generated music channels.
        artist = re.sub(r"\s*-\s*Topic$", "", artist, flags=re.IGNORECASE).strip()
    if not title:
        title = parsed_title or raw_title

    return artist, title
