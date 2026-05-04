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

"""Export and import the library as a single zip archive.

The exported zip contains:

* ``library.json``  — every ``LibraryEntry`` serialised
* the cached audio + artwork files referenced by those entries

Files are stored under the same relative paths used in the entries
(``cache/<file_key>/no_vocals.wav``, ``cache/artwork/<file_key>.jpg``,
``cache/youtube/<video_id>.<ext>``), so importing on another machine
restores them in place. Lyrics + word-level timings are inline in the
JSON, so no ``.lrc`` files need to travel.

Imports merge into the existing library; entries whose ``(artist, title)``
already exist locally (case-insensitive) are skipped — that way you can
share collections without clobbering anything.
"""
from __future__ import annotations

import json
import shutil
import zipfile
from dataclasses import asdict
from pathlib import Path

from src.library import Library, LibraryEntry


def export_library(library: Library, dest: str | Path) -> tuple[Path, int, int]:
    """Write ``library`` and its referenced cache files to ``dest`` (a .zip).

    Returns ``(zip_path, entries_written, files_written)``.
    """
    out = Path(dest)
    if out.suffix.lower() != ".zip":
        out = out.with_suffix(".zip")

    files_written = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "library.json",
            json.dumps(
                [asdict(e) for e in library.entries],
                indent=2, ensure_ascii=False,
            ),
        )
        for entry in library.entries:
            for path_str in _entry_referenced_paths(entry):
                p = Path(path_str)
                if not (p.exists() and p.is_file()):
                    continue
                arc = str(p).replace("\\", "/")
                zf.write(p, arcname=arc)
                files_written += 1
    return out, len(library.entries), files_written


def import_library(library: Library, source: str | Path) -> tuple[int, int]:
    """Extract a library zip and merge into ``library``.

    Returns ``(imported, skipped_as_duplicate)``. Duplicates are detected by
    case-insensitive ``(artist, title)`` match against the current library.
    """
    src = Path(source)
    if not src.exists():
        raise FileNotFoundError(src)

    existing_keys: set[tuple[str, str]] = {
        _key(e.artist, e.title) for e in library.entries
    }

    imported = 0
    skipped = 0
    with zipfile.ZipFile(src, "r") as zf:
        try:
            raw_index = zf.read("library.json")
        except KeyError as exc:
            raise RuntimeError(
                "Zip is not a valid Jessie's Moment library export "
                "(missing library.json)."
            ) from exc

        try:
            data = json.loads(raw_index)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"library.json inside the zip is corrupt: {exc}"
            ) from exc

        if not isinstance(data, list):
            raise RuntimeError("library.json must contain a JSON array.")

        for raw in data:
            if not isinstance(raw, dict):
                continue
            try:
                entry = LibraryEntry(**raw)
            except TypeError:
                # Schema drift between exporter and importer — skip rather
                # than abort the whole import.
                continue

            key = _key(entry.artist, entry.title)
            if key in existing_keys:
                skipped += 1
                continue

            extracted_any_audio = False
            for path_str in _entry_referenced_paths(entry):
                if _extract_member(zf, path_str):
                    if path_str.endswith("no_vocals.wav"):
                        extracted_any_audio = True

            if not extracted_any_audio and entry.instrumental_path:
                # No instrumental in the zip — skip rather than register
                # an unplayable entry.
                continue

            library.add_or_update(entry)
            existing_keys.add(key)
            imported += 1

    return imported, skipped


# ───────── Helpers ─────────

def _entry_referenced_paths(entry: LibraryEntry) -> list[str]:
    paths: list[str] = []
    if entry.instrumental_path:
        paths.append(entry.instrumental_path)
        # vocals.wav is the sibling stem Demucs produces.
        paths.append(str(Path(entry.instrumental_path).with_name("vocals.wav")))
    if entry.source_path:
        paths.append(entry.source_path)
    if entry.artwork_path:
        paths.append(entry.artwork_path)
    return paths


def _extract_member(zf: zipfile.ZipFile, arcname: str) -> bool:
    """Extract a file from the zip, preserving its relative path on disk."""
    target_arc = arcname.replace("\\", "/")
    try:
        info = zf.getinfo(target_arc)
    except KeyError:
        return False
    dest = Path(arcname)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zf.open(info) as src, dest.open("wb") as out:
        shutil.copyfileobj(src, out)
    return True


def _key(artist: str, title: str) -> tuple[str, str]:
    return (artist or "").strip().lower(), (title or "").strip().lower()
