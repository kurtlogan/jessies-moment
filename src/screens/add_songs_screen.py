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

"""Add Songs screen — paste a YouTube URL, fetch metadata, confirm,
add to queue. Multiple songs can be queued; they process in order."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk

from src.processing import youtube_downloader
from src.processing_queue import ProcessingItem
from src.screens.ui import Pill

# Shared design tokens
BG = "#0e0e10"
PANEL = "#18181b"
PANEL_HOVER = "#27272a"
INPUT_BG = "#1c1c20"
BORDER = "#2a2a30"
TEXT = "#f4f4f5"
TEXT_DIM = "#bcbcc2"
MUTED = "#8a8a92"
ACCENT = "#FFD700"
ACCENT_HOVER = "#ffe14a"
DANGER = "#ef4444"

FONT_TITLE = ("Helvetica", 22, "bold")
FONT_SECTION = ("Helvetica", 12, "bold")
FONT_BODY = ("Helvetica", 12)
FONT_SMALL = ("Helvetica", 10)


def _bind_mac_clipboard(entry: tk.Entry) -> None:
    bindings = {
        "<Command-v>": "<<Paste>>", "<Command-V>": "<<Paste>>",
        "<Command-c>": "<<Copy>>",  "<Command-C>": "<<Copy>>",
        "<Command-x>": "<<Cut>>",   "<Command-X>": "<<Cut>>",
        "<Command-a>": "<<SelectAll>>", "<Command-A>": "<<SelectAll>>",
    }
    for key, event in bindings.items():
        entry.bind(
            key,
            lambda e, ev=event: (e.widget.event_generate(ev), "break")[1],
        )


def _entry_field(parent, var: tk.StringVar) -> tk.Frame:
    """Bordered entry styled to match the palette."""
    wrap = tk.Frame(parent, bg=INPUT_BG, highlightthickness=1, highlightbackground=BORDER)
    entry = tk.Entry(
        wrap, textvariable=var, font=FONT_BODY,
        bg=INPUT_BG, fg=TEXT, insertbackground=TEXT,
        relief="flat", bd=0, highlightthickness=0,
    )
    entry.pack(fill="x", padx=10, ipady=6)
    _bind_mac_clipboard(entry)
    wrap.entry = entry  # type: ignore[attr-defined]
    return wrap


# ── Queue row ────────────────────────────────────────────────────────────

class QueueRow(tk.Frame):
    def __init__(self, master, item: ProcessingItem, on_remove):
        super().__init__(master, bg=PANEL, highlightthickness=0, bd=0)
        self.item = item
        self.on_remove = on_remove
        self._build()

    def _build(self) -> None:
        text_col = tk.Frame(self, bg=PANEL)
        text_col.pack(side="left", fill="both", expand=True, padx=14, pady=10)

        self.title_label = tk.Label(
            text_col, text=self.item.title or self.item.url,
            bg=PANEL, fg=TEXT, font=("Helvetica", 12, "bold"), anchor="w",
        )
        self.title_label.pack(fill="x", anchor="w")

        self.sub_label = tk.Label(
            text_col, text=self._sub_text(),
            bg=PANEL, fg=MUTED, font=FONT_SMALL, anchor="w",
        )
        self.sub_label.pack(fill="x", anchor="w")

        self.progress_canvas = tk.Canvas(
            text_col, bg=PANEL, height=4, highlightthickness=0, bd=0,
        )
        self.progress_canvas.pack(fill="x", anchor="w", pady=(6, 0))
        self.progress_canvas.bind("<Configure>", lambda _e: self._draw_progress())

        right = tk.Frame(self, bg=PANEL)
        right.pack(side="right", padx=12, pady=10)

        self.percent_label = tk.Label(
            right, text=self._percent_text(),
            bg=PANEL, fg=ACCENT, font=("Helvetica", 12, "bold"),
            width=6, anchor="e",
        )
        self.percent_label.pack(side="left", padx=(0, 8))

        self.remove_btn = tk.Label(
            right, text="✕", bg=PANEL, fg=MUTED,
            font=("Helvetica", 12, "bold"), cursor="hand2", padx=6,
        )
        self.remove_btn.pack(side="left")
        self.remove_btn.bind("<Button-1>", self._handle_remove)

    def _sub_text(self) -> str:
        artist = self.item.artist or "Unknown artist"
        return f"{artist}  •  {self.item.message}"

    def _percent_text(self) -> str:
        if self.item.status == "queued":
            return "queued"
        if self.item.status == "completed":
            return "done"
        if self.item.status == "failed":
            return "failed"
        return f"{int(self.item.progress * 100)}%"

    def update_state(self, item: ProcessingItem) -> None:
        self.item = item
        self.title_label.configure(text=item.title or item.url)
        self.sub_label.configure(text=self._sub_text())
        self.percent_label.configure(
            text=self._percent_text(),
            fg=DANGER if item.status == "failed" else ACCENT,
        )
        self._draw_progress()

    def _draw_progress(self) -> None:
        self.progress_canvas.delete("all")
        w = self.progress_canvas.winfo_width()
        if w <= 1:
            return
        self.progress_canvas.create_rectangle(0, 0, w, 4, fill=BORDER, width=0)
        if self.item.status in ("queued",):
            return
        filled = max(0, min(int(w * self.item.progress), w))
        if filled > 0:
            colour = DANGER if self.item.status == "failed" else ACCENT
            self.progress_canvas.create_rectangle(
                0, 0, filled, 4, fill=colour, width=0,
            )

    def _handle_remove(self, _event):
        self.on_remove(self.item)
        return "break"


# ── AddSongsScreen ───────────────────────────────────────────────────────

class AddSongsScreen(tk.Frame):
    """Three-state form: paste URL → fetch → confirm metadata → enqueue."""

    STATE_INPUT = "input"
    STATE_FETCHING = "fetching"
    STATE_CONFIRM = "confirm"

    def __init__(self, master, app) -> None:
        super().__init__(master, bg=BG)
        self.app = app
        self._state = self.STATE_INPUT
        self._fetch_thread: threading.Thread | None = None
        self._queue_rows: list[QueueRow] = []

        self.url_var = tk.StringVar()
        self.artist_var = tk.StringVar()
        self.title_var = tk.StringVar()

        self._build()
        self._set_state(self.STATE_INPUT)
        self._render_queue()

        self.app.processing_queue.add_listener(self._queue_changed)
        self._poll_job = self.after(300, self._poll)

    # ──────────── Layout ────────────

    def _build(self) -> None:
        # Header
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=24, pady=(20, 8))

        Pill(
            header, text="←  Library",
            command=self.app.show_library,
            bg=PANEL, fg=TEXT_DIM,
            hover_bg=PANEL_HOVER, hover_fg=TEXT,
            font=("Helvetica", 12, "bold"), padx=14, pady=6,
        ).pack(side="left")

        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side="left", padx=(16, 0))
        tk.Label(
            title_box, text="🎤  Jessie's Moment",
            bg=BG, fg=TEXT, font=FONT_TITLE,
        ).pack(anchor="w")
        tk.Label(
            title_box, text="Add songs",
            bg=BG, fg=MUTED, font=("Helvetica", 11),
        ).pack(anchor="w")

        # Input panel
        panel = tk.Frame(self, bg=BG)
        panel.pack(fill="x", padx=24, pady=(8, 8))

        # URL row (always visible)
        url_label = tk.Label(
            panel, text="YouTube URL",
            bg=BG, fg=MUTED, font=FONT_SMALL, anchor="w",
        )
        url_label.pack(fill="x", pady=(8, 2))

        url_row = tk.Frame(panel, bg=BG)
        url_row.pack(fill="x")

        self.url_field = _entry_field(url_row, self.url_var)
        self.url_field.pack(side="left", fill="x", expand=True)

        self.fetch_btn = Pill(
            url_row, text="Fetch",
            command=self._on_fetch_click,
            bg=ACCENT, fg="#0e0e10",
            hover_bg=ACCENT_HOVER, hover_fg="#0e0e10",
            disabled_bg=PANEL, disabled_fg=MUTED,
            font=("Helvetica", 12, "bold"),
            padx=20, pady=8,
        )
        self.fetch_btn.pack(side="left", padx=(8, 0))

        # Confirm form (shown after a successful fetch)
        self.confirm_frame = tk.Frame(panel, bg=BG)
        # Pack later when entering CONFIRM state.

        confirm_grid = tk.Frame(self.confirm_frame, bg=BG)
        confirm_grid.pack(fill="x", pady=(12, 0))

        tk.Label(confirm_grid, text="Artist", bg=BG, fg=MUTED, font=FONT_SMALL).grid(
            row=0, column=0, sticky="w", padx=(0, 8),
        )
        tk.Label(confirm_grid, text="Title", bg=BG, fg=MUTED, font=FONT_SMALL).grid(
            row=0, column=1, sticky="w", padx=(8, 0),
        )

        self.artist_field = _entry_field(confirm_grid, self.artist_var)
        self.artist_field.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(2, 0))

        self.title_field = _entry_field(confirm_grid, self.title_var)
        self.title_field.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(2, 0))

        confirm_grid.columnconfigure(0, weight=1)
        confirm_grid.columnconfigure(1, weight=1)

        button_row = tk.Frame(self.confirm_frame, bg=BG)
        button_row.pack(fill="x", pady=(10, 0))

        self.cancel_btn = Pill(
            button_row, text="Cancel",
            command=self._reset_form,
            bg=PANEL, fg=TEXT_DIM,
            hover_bg=PANEL_HOVER, hover_fg=TEXT,
            font=("Helvetica", 12), padx=18, pady=8,
        )
        self.cancel_btn.pack(side="right", padx=(8, 0))

        self.add_btn = Pill(
            button_row, text="Add to queue",
            command=self._on_add_to_queue,
            bg=ACCENT, fg="#0e0e10",
            hover_bg=ACCENT_HOVER, hover_fg="#0e0e10",
            disabled_bg=PANEL, disabled_fg=MUTED,
            font=("Helvetica", 12, "bold"),
            padx=18, pady=8,
        )
        self.add_btn.pack(side="right")

        self.artist_var.trace_add("write", lambda *_: self._update_add_state())
        self.title_var.trace_add("write", lambda *_: self._update_add_state())

        # Status line under the form (for fetch state).
        self.status_var = tk.StringVar(value="")
        self.status_label = tk.Label(
            panel, textvariable=self.status_var,
            bg=BG, fg=MUTED, font=FONT_SMALL, anchor="w",
        )
        self.status_label.pack(fill="x", pady=(6, 0))

        # ── Queue list ──
        queue_wrap = tk.Frame(self, bg=BG)
        queue_wrap.pack(fill="both", expand=True, padx=24, pady=(16, 24))

        head = tk.Frame(queue_wrap, bg=BG)
        head.pack(fill="x", pady=(0, 6))
        tk.Label(
            head, text="Queue",
            bg=BG, fg=TEXT_DIM, font=FONT_SECTION,
        ).pack(side="left")
        self.queue_count_label = tk.Label(
            head, text="", bg=BG, fg=MUTED, font=FONT_SMALL,
        )
        self.queue_count_label.pack(side="right")

        outer = tk.Frame(
            queue_wrap, bg=PANEL,
            highlightthickness=1, highlightbackground=BORDER,
        )
        outer.pack(fill="both", expand=True)

        self._queue_canvas = tk.Canvas(
            outer, bg=PANEL, highlightthickness=0, bd=0,
        )
        scrollbar = ttk.Scrollbar(
            outer, orient="vertical", command=self._queue_canvas.yview,
        )
        self._queue_canvas.configure(yscrollcommand=scrollbar.set)
        self._queue_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._queue_inner = tk.Frame(self._queue_canvas, bg=PANEL)
        self._queue_inner_window = self._queue_canvas.create_window(
            (0, 0), window=self._queue_inner, anchor="nw",
        )
        self._queue_inner.bind(
            "<Configure>",
            lambda e: self._queue_canvas.configure(
                scrollregion=self._queue_canvas.bbox("all"),
            ),
        )
        self._queue_canvas.bind(
            "<Configure>",
            lambda e: self._queue_canvas.itemconfigure(
                self._queue_inner_window, width=e.width,
            ),
        )
        self._queue_canvas.bind(
            "<Enter>",
            lambda _e: self._queue_canvas.bind_all(
                "<MouseWheel>",
                lambda ev: self._queue_canvas.yview_scroll(
                    -1 if ev.delta > 0 else 1, "units"
                ),
            ),
        )
        self._queue_canvas.bind(
            "<Leave>",
            lambda _e: self._queue_canvas.unbind_all("<MouseWheel>"),
        )

    # ──────────── State machine ────────────

    def _set_state(self, state: str) -> None:
        self._state = state
        if state == self.STATE_INPUT:
            self.confirm_frame.pack_forget()
            self.fetch_btn.set_text("Fetch")
            self.fetch_btn.set_enabled(True)
            self.url_field.entry.configure(state="normal")  # type: ignore[attr-defined]
            self.status_var.set("")
        elif state == self.STATE_FETCHING:
            self.confirm_frame.pack_forget()
            self.fetch_btn.set_text("Fetching…")
            self.fetch_btn.set_enabled(False)
            self.url_field.entry.configure(state="disabled")  # type: ignore[attr-defined]
            self.status_var.set("Resolving video metadata…")
        elif state == self.STATE_CONFIRM:
            self.confirm_frame.pack(fill="x", pady=(0, 0))
            self.fetch_btn.set_text("Fetch")
            self.fetch_btn.set_enabled(True)
            self.url_field.entry.configure(state="normal")  # type: ignore[attr-defined]
            self.status_var.set("Confirm or correct artist and title, then add to queue.")
            self._update_add_state()
            try:
                self.title_field.entry.focus_set()  # type: ignore[attr-defined]
            except Exception:
                pass

    def _update_add_state(self) -> None:
        if self._state != self.STATE_CONFIRM:
            return
        ready = bool(self.artist_var.get().strip() and self.title_var.get().strip())
        self.add_btn.set_enabled(ready)

    # ──────────── URL fetch ────────────

    def _on_fetch_click(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showinfo("Add a song", "Paste a YouTube URL first.")
            return
        if self._state == self.STATE_FETCHING:
            return
        self._set_state(self.STATE_FETCHING)
        self._fetch_thread = threading.Thread(
            target=self._fetch_worker, args=(url,), daemon=True,
        )
        self._fetch_thread.start()

    def _fetch_worker(self, url: str) -> None:
        try:
            artist, title, _video_id = youtube_downloader.fetch_metadata(url)
        except Exception as exc:
            self.after(0, lambda e=exc: self._on_fetch_failed(str(e)))
            return
        self.after(0, lambda: self._on_fetch_done(artist, title))

    def _on_fetch_failed(self, message: str) -> None:
        self._set_state(self.STATE_INPUT)
        self.status_var.set(f"Couldn't resolve URL: {message}")

    def _on_fetch_done(self, artist: str, title: str) -> None:
        self.artist_var.set(artist or "")
        self.title_var.set(title or "")
        self._set_state(self.STATE_CONFIRM)

    # ──────────── Queue actions ────────────

    def _on_add_to_queue(self) -> None:
        if self._state != self.STATE_CONFIRM:
            return
        artist = self.artist_var.get().strip()
        title = self.title_var.get().strip()
        if not artist or not title:
            return
        url = self.url_var.get().strip()
        self.app.processing_queue.enqueue(url, artist, title)
        self._reset_form()
        self.status_var.set("Added to queue. Paste another URL or head back to the library.")

    def _reset_form(self) -> None:
        self.url_var.set("")
        self.artist_var.set("")
        self.title_var.set("")
        self._set_state(self.STATE_INPUT)
        try:
            self.url_field.entry.focus_set()  # type: ignore[attr-defined]
        except Exception:
            pass

    def _on_remove_queue_item(self, item: ProcessingItem) -> None:
        # Only removable when queued, completed, or failed (not actively processing).
        if item.status in ("downloading", "separating", "lyrics", "onsets",
                           "aligning", "saving"):
            messagebox.showinfo(
                "Cannot remove",
                "This song is currently being processed. Wait for it to finish.",
            )
            return
        if not messagebox.askyesno(
            "Remove from queue", f"Remove “{item.display_label()}” from the queue?",
        ):
            return
        self.app.processing_queue.remove(item.id)

    # ──────────── Queue render ────────────

    def _render_queue(self) -> None:
        for row in self._queue_rows:
            try:
                row.destroy()
            except Exception:
                pass
        self._queue_rows = []

        items = self.app.processing_queue.items()
        # Show in-progress / queued first, then recently completed/failed.
        items.sort(key=lambda i: (
            0 if i.status not in ("completed", "failed") else 1,
            -(i.added_at or 0),
        ))

        if not items:
            empty = tk.Label(
                self._queue_inner,
                text="The queue is empty. Add a song above to get started.",
                bg=PANEL, fg=MUTED, font=FONT_BODY, pady=40,
            )
            empty.pack(fill="both", expand=True)
            self._queue_rows.append(empty)  # type: ignore[arg-type]
            self.queue_count_label.configure(text="")
            return

        active_n = sum(1 for i in items if i.is_active())
        if active_n:
            self.queue_count_label.configure(
                text=f"{active_n} active / {len(items)} total"
            )
        else:
            self.queue_count_label.configure(text=f"{len(items)} done")

        for i, item in enumerate(items):
            row = QueueRow(self._queue_inner, item, on_remove=self._on_remove_queue_item)
            row.pack(fill="x", pady=(0 if i == 0 else 1, 0))
            self._queue_rows.append(row)

    # ──────────── Polling ────────────

    def _queue_changed(self) -> None:
        try:
            self.after(0, self._render_queue)
        except Exception:
            pass

    def _poll(self) -> None:
        items_by_id = {i.id: i for i in self.app.processing_queue.items()}
        for row in self._queue_rows:
            if isinstance(row, QueueRow) and row.item.id in items_by_id:
                row.update_state(items_by_id[row.item.id])
        self._poll_job = self.after(300, self._poll)

    def destroy(self) -> None:
        try:
            self.after_cancel(self._poll_job)
        except Exception:
            pass
        try:
            self.app.processing_queue.remove_listener(self._queue_changed)
        except Exception:
            pass
        super().destroy()
