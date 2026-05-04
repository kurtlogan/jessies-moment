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

"""Demucs wrapper that runs htdemucs --two-stems=vocals and reports progress."""
from __future__ import annotations

import hashlib
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from src import config

CACHE_ROOT = config.CACHE_DIR
PROGRESS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def file_key(input_path: str) -> str:
    """Hash absolute path + mtime so the cache invalidates if the source changes."""
    abspath = os.path.abspath(input_path)
    try:
        mtime = os.path.getmtime(abspath)
    except OSError:
        mtime = 0
    raw = f"{abspath}|{mtime}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# Backwards-compatible alias.
_file_key = file_key


def _cache_dir(input_path: str) -> Path:
    return CACHE_ROOT / file_key(input_path)


def _cached_output(input_path: str) -> Path:
    return _cache_dir(input_path) / "no_vocals.wav"


def cached_vocals_path(input_path: str) -> Path:
    """Path to the cached vocals stem next to no_vocals.wav."""
    return _cache_dir(input_path) / "vocals.wav"


def _pump_stream(stream, progress_queue: "queue.Queue[str]", buffer: list[str]) -> None:
    """Forward Demucs output, parsing progress percentages as we go."""
    last_emit = 0.0
    last_pct = -1.0
    for chunk in iter(lambda: stream.read(1024), ""):
        if not chunk:
            break
        buffer.append(chunk)
        match = PROGRESS_RE.findall(chunk)
        if not match:
            continue
        pct = float(match[-1])
        now = time.time()
        if pct != last_pct and (now - last_emit) >= 1.5:
            progress_queue.put(f"Separating stems... {pct:.0f}%")
            last_emit = now
            last_pct = pct
    stream.close()


def separate(input_path: str, output_dir: str, progress_queue: "queue.Queue[str]") -> str:
    """Run Demucs htdemucs on input_path; return the no_vocals.wav path.

    Cached results (same path + mtime) are reused. Progress strings are
    pushed onto progress_queue so the UI can poll them on the main thread.
    """
    if not os.path.exists(input_path):
        raise RuntimeError(f"Input file not found: {input_path}")

    cached = _cached_output(input_path)
    if cached.exists():
        progress_queue.put("Using cached stems")
        return str(cached)

    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    work_dir = Path(output_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    progress_queue.put("Loading Demucs (htdemucs)...")

    cmd = [
        sys.executable,
        "-m",
        "demucs",
        "--two-stems=vocals",
        "-n",
        "htdemucs",
        "-o",
        str(work_dir),
        input_path,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"Could not launch Demucs: {exc}") from exc

    output_buffer: list[str] = []
    pump_thread = threading.Thread(
        target=_pump_stream,
        args=(proc.stdout, progress_queue, output_buffer),
        daemon=True,
    )
    pump_thread.start()
    return_code = proc.wait()
    pump_thread.join(timeout=5)

    if return_code != 0:
        tail = "".join(output_buffer)[-2000:]
        raise RuntimeError(f"Demucs failed (exit {return_code}):\n{tail}")

    stem = Path(input_path).stem
    produced = work_dir / "htdemucs" / stem / "no_vocals.wav"
    if not produced.exists():
        # Try to locate via glob in case Demucs sanitised the stem name.
        candidates = list((work_dir / "htdemucs").glob("*/no_vocals.wav"))
        if not candidates:
            raise RuntimeError(
                f"Demucs finished but no_vocals.wav was not found in {work_dir}"
            )
        produced = candidates[0]

    cached.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(produced, cached)

    # Cache the vocals stem too — the aligner uses it to auto-sync the LRC.
    vocals_produced = produced.parent / "vocals.wav"
    if vocals_produced.exists():
        shutil.copy2(vocals_produced, cached_vocals_path(input_path))

    progress_queue.put("Separation complete")
    return str(cached)
