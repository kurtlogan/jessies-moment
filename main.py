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

"""Entry point for Jessie's Moment."""
from __future__ import annotations

import sys
import tkinter as tk

import pygame

from src import config

# Pre-init the mixer with a small buffer before any other pygame use, so
# pygame.mixer.music.play() starts emitting audio with minimal latency.
pygame.mixer.pre_init(
    frequency=config.MIXER_SAMPLE_RATE,
    size=-16,
    channels=2,
    buffer=config.MIXER_BUFFER_SAMPLES,
)
pygame.mixer.init()

from src.app import App  # noqa: E402  — must come after mixer pre-init


def main() -> int:
    root = tk.Tk()
    root.title(config.WINDOW_TITLE)
    root.geometry(f"{config.WINDOW_WIDTH}x{config.WINDOW_HEIGHT}")
    root.minsize(config.WINDOW_MIN_WIDTH, config.WINDOW_MIN_HEIGHT)
    root.configure(bg="#0e0e10")

    if config.START_FULLSCREEN:
        root.attributes("-fullscreen", True)
        # ESC leaves full-screen but keeps the app running.
        root.bind(
            "<Escape>",
            lambda _e: root.attributes("-fullscreen", False),
        )

    # Pull focus to the new window. The topmost flip is the usual macOS
    # workaround so the window actually comes to the front rather than
    # opening behind whatever is currently focused.
    root.lift()
    root.attributes("-topmost", True)
    root.after(150, lambda: root.attributes("-topmost", False))
    root.focus_force()

    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
