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

"""Forced alignment of LRC lyrics to audio using stable-ts (Whisper).

This is the accurate path for word-level karaoke sync. We pass the LRC text
and the song audio to stable-ts, which performs forced alignment via Whisper
(handles sung audio well, unlike pure speech models like wav2vec2/MMS).

The result is a list of word-level timings in *audio* seconds:

    word_timings[line_idx] = [{"word": str, "start": float, "end": float}, ...]

We also recover an accurate ``auto_offset`` from the alignment by comparing
the first aligned word's audio time to the first lyric line's LRC time —
this replaces the silencedetect-based heuristic, which is fooled by
non-lyric vocal content (intro hums, backing "ohhs", etc.).
"""
from __future__ import annotations

import os
import threading

from src import config

DEFAULT_MODEL_NAME = config.WHISPER_MODEL

_model = None
_model_lock = threading.Lock()
_model_load_error: str | None = None


def _resolve_device(preference: str) -> str:
    """Map a config device preference to a concrete torch device string.

    ``"auto"`` prefers CUDA, then MPS, then CPU. An explicit value is passed
    through unchanged; if the user picks something unavailable, model load
    will surface a clear error rather than silently falling back.
    """
    pref = (preference or "auto").strip().lower()
    if pref != "auto":
        return pref

    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


def _load_model(model_name: str = DEFAULT_MODEL_NAME):
    """Load the Whisper model once and reuse it across alignments."""
    global _model, _model_load_error
    with _model_lock:
        if _model is not None:
            return _model
        try:
            import stable_whisper  # heavy import; defer until needed
        except Exception as exc:
            _model_load_error = f"stable-ts not installed: {exc}"
            return None

        device = _resolve_device(config.WHISPER_DEVICE)
        # MPS lacks kernels for some Whisper ops; allow CPU fallback so the
        # transcribe/align path doesn't crash on those.
        if device == "mps":
            os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

        try:
            _model = stable_whisper.load_model(model_name, device=device)
        except Exception as exc:
            _model_load_error = (
                f"failed to load whisper model {model_name!r} on {device}: {exc}"
            )
            return None
        return _model


def is_available() -> bool:
    """True if stable_whisper can be imported and a model loads."""
    return _load_model() is not None


def get_load_error() -> str | None:
    return _model_load_error


def align_lyrics(
    audio_path: str,
    lyrics: list[dict],
    *,
    language: str = config.WHISPER_LANGUAGE,
    progress_callback=None,
) -> tuple[float, list[list[dict]]] | tuple[None, None]:
    """Force-align ``lyrics`` to the audio at ``audio_path``.

    Returns ``(auto_offset_seconds, word_timings_per_line)`` where
    ``word_timings_per_line`` has one inner list per entry in ``lyrics``
    (empty lists for instrumental/empty lines). ``auto_offset_seconds`` is the
    inferred LRC-vs-audio offset based on the first aligned line.

    Returns ``(None, None)`` if alignment fails or stable-ts is unavailable.
    """
    if not lyrics or not os.path.exists(audio_path):
        return None, None

    # Build the alignment transcript and remember which original LRC entry
    # each non-empty line came from.
    line_texts: list[str] = []
    text_line_indices: list[int] = []
    for i, entry in enumerate(lyrics):
        text = (entry.get("text") or "").strip()
        if text:
            line_texts.append(text)
            text_line_indices.append(i)

    if not line_texts:
        return None, None

    model = _load_model()
    if model is None:
        return None, None

    if progress_callback:
        try:
            progress_callback("Loading alignment model...")
        except Exception:
            pass

    full_transcript = "\n".join(line_texts)

    try:
        if progress_callback:
            progress_callback("Aligning words to audio...")
        result = model.align(
            audio_path,
            full_transcript,
            language=language,
            original_split=True,
            verbose=None,  # silence stable-ts's progress bars
        )
    except Exception:
        return None, None

    segments = list(getattr(result, "segments", []) or [])
    if len(segments) != len(line_texts):
        # Couldn't recover the original line structure — bail rather than
        # mis-attribute words to lines.
        return None, None

    word_timings: list[list[dict]] = [[] for _ in lyrics]
    for seg, line_idx in zip(segments, text_line_indices):
        line_words: list[dict] = []
        for w in getattr(seg, "words", []) or []:
            try:
                start = float(w.start)
                end = float(w.end)
            except (TypeError, ValueError):
                continue
            text = (getattr(w, "word", "") or "").strip()
            if not text:
                continue
            line_words.append({"word": text, "start": start, "end": end})
        word_timings[line_idx] = line_words

    # Derive the line-level offset from the first successfully aligned line.
    auto_offset = 0.0
    for orig_idx, words in enumerate(word_timings):
        if not words:
            continue
        lrc_time = float(lyrics[orig_idx].get("time", 0.0))
        audio_time = words[0]["start"]
        auto_offset = lrc_time - audio_time
        break

    return auto_offset, word_timings
