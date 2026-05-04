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

"""Persisted user settings — mic state, gain, vocals overlay volume.

Survives restarts. Stored as JSON next to the library so it travels with
the cache when the user moves the project directory.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from src import config


@dataclass
class UserSettings:
    # Defaults are applied for any field that's missing or unparseable in
    # the on-disk JSON, so older settings files keep working as the schema
    # grows.
    mic_enabled: bool = True
    mic_gain: float = 1.0
    vocals_volume: float = 0.0


class SettingsStore:
    """Load + atomically save a single ``UserSettings`` blob."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else config.SETTINGS_FILE
        self.settings = self._load()

    # ───────── I/O ─────────

    def _load(self) -> UserSettings:
        if not self.path.exists():
            return UserSettings()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return UserSettings()
        if not isinstance(raw, dict):
            return UserSettings()

        valid_keys = {f.name for f in fields(UserSettings)}
        kwargs = {k: raw[k] for k in raw if k in valid_keys}
        try:
            return UserSettings(**kwargs)
        except (TypeError, ValueError):
            return UserSettings()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(asdict(self.settings), indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    # ───────── Public API ─────────

    def update(self, **changes) -> None:
        """Apply ``changes`` and write to disk in one go."""
        if not changes:
            return
        for key, value in changes.items():
            if hasattr(self.settings, key):
                setattr(self.settings, key, value)
        self._save()

    def reset(self) -> None:
        self.settings = UserSettings()
        self._save()
