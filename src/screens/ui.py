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

"""Custom widgets that work around macOS Tk styling limitations.

On macOS, ``tk.Button`` renders with the system Aqua button face regardless
of the ``bg`` colour you set. The result is light-grey buttons with whatever
``fg`` colour the developer picked, often producing low-contrast text. The
``Pill`` widget below is a Frame+Label that's fully styleable and behaves
like a button (click, hover, enabled/disabled).
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable


class Pill(tk.Frame):
    """A clickable rectangular button drawn from a Frame + Label.

    Honours bg/fg/hover colours on macOS, where ``tk.Button`` does not.
    """

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Callable[[], None] | None = None,
        *,
        bg: str = "#27272a",
        fg: str = "#ffffff",
        hover_bg: str | None = None,
        hover_fg: str | None = None,
        disabled_bg: str | None = None,
        disabled_fg: str = "#5a5a60",
        font: tuple = ("Helvetica", 12, "bold"),
        padx: int = 18,
        pady: int = 8,
        radius: int = 0,  # Reserved for future canvas-based rounded version.
    ) -> None:
        super().__init__(master, bg=bg, highlightthickness=0, bd=0)
        self._command = command
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg or bg
        self._hover_fg = hover_fg or fg
        self._disabled_bg = disabled_bg or bg
        self._disabled_fg = disabled_fg
        self._enabled = True
        self._hovering = False

        self.label = tk.Label(
            self,
            text=text,
            bg=bg,
            fg=fg,
            font=font,
            padx=padx,
            pady=pady,
        )
        self.label.pack()

        for w in (self, self.label):
            w.bind("<Button-1>", self._on_press)
            w.bind("<ButtonRelease-1>", self._on_release)
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

        self.configure(cursor="hand2")
        # Track the press so we only fire on release-over-self (real button feel).
        self._pressed = False

    # ───────── Public API ─────────

    def set_text(self, text: str) -> None:
        self.label.configure(text=text)

    def set_command(self, command: Callable[[], None] | None) -> None:
        self._command = command

    def set_colors(
        self,
        bg: str | None = None,
        fg: str | None = None,
        hover_bg: str | None = None,
        hover_fg: str | None = None,
    ) -> None:
        if bg is not None:
            self._bg = bg
        if fg is not None:
            self._fg = fg
        if hover_bg is not None:
            self._hover_bg = hover_bg
        if hover_fg is not None:
            self._hover_fg = hover_fg
        self._repaint()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._repaint()

    # ───────── Internals ─────────

    def _repaint(self) -> None:
        if not self._enabled:
            bg, fg = self._disabled_bg, self._disabled_fg
        elif self._hovering:
            bg, fg = self._hover_bg, self._hover_fg
        else:
            bg, fg = self._bg, self._fg
        super().configure(bg=bg)
        self.label.configure(bg=bg, fg=fg)

    def _on_enter(self, _event=None) -> None:
        self._hovering = True
        self._repaint()

    def _on_leave(self, _event=None) -> None:
        self._hovering = False
        self._pressed = False
        self._repaint()

    def _on_press(self, _event=None) -> None:
        if self._enabled:
            self._pressed = True

    def _on_release(self, _event=None) -> None:
        was_pressed = self._pressed
        self._pressed = False
        if was_pressed and self._enabled and self._hovering and self._command:
            self._command()
