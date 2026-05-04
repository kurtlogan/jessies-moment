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

"""Library screen — the start page. Lists processed songs and shows
in-progress items inline with their progress."""
from __future__ import annotations

import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageTk
    _HAS_PIL = True
except Exception:
    _HAS_PIL = False

from src.library import LibraryEntry
from src.processing_queue import ProcessingItem
from src.screens.ui import Pill

# Process-lifetime cache of PhotoImage objects so cards don't reload bytes
# every time the library re-renders. Keyed by (entry_id, size).
_THUMB_CACHE: dict[tuple[str, int], "ImageTk.PhotoImage"] = {}


def _load_thumbnail(path: str, entry_id: str, size: int = 56):
    """Load and square-crop ``path`` into a ``size`` × ``size`` PhotoImage."""
    if not _HAS_PIL or not path or not os.path.exists(path):
        return None
    cache_key = (entry_id, size)
    if cache_key in _THUMB_CACHE:
        return _THUMB_CACHE[cache_key]
    try:
        img = Image.open(path).convert("RGB")
        w, h = img.size
        s = min(w, h)
        left = (w - s) // 2
        top = (h - s) // 2
        img = img.crop((left, top, left + s, top + s))
        img = img.resize((size, size), Image.LANCZOS)
        photo = ImageTk.PhotoImage(img)
    except Exception:
        return None
    _THUMB_CACHE[cache_key] = photo
    return photo

# ── Design tokens ────────────────────────────────────────────────────────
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
FONT_CARD_TITLE = ("Helvetica", 13, "bold")
FONT_CARD_SUB = ("Helvetica", 10)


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


def _format_duration(seconds: float) -> str:
    if not seconds or seconds <= 0:
        return "—"
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _ago(timestamp: float) -> str:
    if not timestamp:
        return ""
    delta = time.time() - timestamp
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    days = int(delta // 86400)
    if days < 30:
        return f"{days}d ago"
    return time.strftime("%b %d", time.localtime(timestamp))


# ── Cards ────────────────────────────────────────────────────────────────

class LibraryCard(tk.Frame):
    """A clickable row representing a finished library entry."""

    def __init__(self, master, entry: LibraryEntry, on_play, on_remove):
        super().__init__(master, bg=PANEL, highlightthickness=0, bd=0)
        self.entry = entry
        self.on_play = on_play
        self.on_remove = on_remove
        self._build()
        self._wire_hover()

    def _build(self) -> None:
        # ── Thumbnail (left) ──
        thumb_wrap = tk.Frame(self, bg=PANEL)
        thumb_wrap.pack(side="left", padx=(14, 0), pady=10)

        self._thumb_photo = _load_thumbnail(
            self.entry.artwork_path, self.entry.id, size=56
        )
        if self._thumb_photo is not None:
            self.thumb_label = tk.Label(
                thumb_wrap, image=self._thumb_photo, bg=PANEL, bd=0,
            )
        else:
            self.thumb_label = tk.Label(
                thumb_wrap, text="♪", bg=PANEL_HOVER, fg=MUTED,
                font=("Helvetica", 22, "bold"),
                width=3, height=2, bd=0,
            )
        self.thumb_label.pack()

        # ── Text (centre, expanding) ──
        text_col = tk.Frame(self, bg=PANEL)
        text_col.pack(side="left", fill="both", expand=True, padx=14, pady=10)

        self.title_label = tk.Label(
            text_col, text=self.entry.display_title(),
            bg=PANEL, fg=TEXT, font=FONT_CARD_TITLE, anchor="w",
        )
        self.title_label.pack(fill="x", anchor="w")

        sub = self.entry.display_artist()
        played = _ago(self.entry.last_played_at or self.entry.added_at)
        if played:
            sub = f"{sub}  •  {played}"
        self.sub_label = tk.Label(
            text_col, text=sub,
            bg=PANEL, fg=MUTED, font=FONT_CARD_SUB, anchor="w",
        )
        self.sub_label.pack(fill="x", anchor="w")

        # ── Right column ──
        right = tk.Frame(self, bg=PANEL)
        right.pack(side="right", padx=12, pady=10)

        self.duration_label = tk.Label(
            right, text=_format_duration(self.entry.duration),
            bg=PANEL, fg=TEXT_DIM, font=FONT_SMALL,
        )
        self.duration_label.pack(side="left", padx=(0, 12))

        self.remove_btn = tk.Label(
            right, text="✕", bg=PANEL, fg=PANEL,
            font=("Helvetica", 12, "bold"), cursor="hand2", padx=6,
        )
        self.remove_btn.pack(side="left")
        self.remove_btn.bind("<Button-1>", self._handle_remove)

    def _wire_hover(self) -> None:
        widgets = [
            self, self.title_label, self.sub_label, self.duration_label,
            self.thumb_label,
        ]
        for w in widgets:
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<Button-1>", self._handle_play)
            w.configure(cursor="hand2")
        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")

    def _set_bg(self, colour: str) -> None:
        for w in (self, self.title_label, self.sub_label, self.duration_label):
            w.configure(bg=colour)
        # The thumbnail's parent frame; the inner label keeps its own bg (the
        # placeholder shows its own panel-hover colour, the image label is
        # invisible behind the image so we still flip to match).
        if self._thumb_photo is not None:
            self.thumb_label.configure(bg=colour)
        self.remove_btn.configure(
            bg=colour, fg=MUTED if colour == PANEL_HOVER else colour
        )

    def _on_enter(self, _e=None): self._set_bg(PANEL_HOVER)
    def _on_leave(self, _e=None): self._set_bg(PANEL)
    def _handle_play(self, _e=None): self.on_play(self.entry)
    def _handle_remove(self, _e):
        self.on_remove(self.entry)
        return "break"


class ProcessingCard(tk.Frame):
    """Non-clickable row representing a song being processed."""

    def __init__(self, master, item: ProcessingItem):
        super().__init__(master, bg=PANEL, highlightthickness=0, bd=0)
        self.item = item
        self._build()

    def _build(self) -> None:
        text_col = tk.Frame(self, bg=PANEL)
        text_col.pack(side="left", fill="both", expand=True, padx=16, pady=10)

        self.title_label = tk.Label(
            text_col,
            text=self.item.title or self.item.url,
            bg=PANEL, fg=TEXT_DIM, font=FONT_CARD_TITLE, anchor="w",
        )
        self.title_label.pack(fill="x", anchor="w")

        self.sub_label = tk.Label(
            text_col,
            text=self._sub_text(),
            bg=PANEL, fg=MUTED, font=FONT_CARD_SUB, anchor="w",
        )
        self.sub_label.pack(fill="x", anchor="w")

        # Thin progress bar across the bottom.
        self.progress_canvas = tk.Canvas(
            text_col, bg=PANEL, height=3, highlightthickness=0, bd=0,
        )
        self.progress_canvas.pack(fill="x", anchor="w", pady=(6, 0))
        self.progress_canvas.bind("<Configure>", lambda e: self._draw_progress())

        right = tk.Frame(self, bg=PANEL)
        right.pack(side="right", padx=12, pady=10)
        self.percent_label = tk.Label(
            right,
            text=self._percent_text(),
            bg=PANEL, fg=ACCENT, font=("Helvetica", 11, "bold"),
        )
        self.percent_label.pack(side="left")

    def _sub_text(self) -> str:
        artist = self.item.artist or "Unknown artist"
        return f"{artist}  •  {self.item.message}"

    def _percent_text(self) -> str:
        if self.item.status == "queued":
            return "queued"
        if self.item.status == "failed":
            return "failed"
        return f"{int(self.item.progress * 100)}%"

    def update_state(self, item: ProcessingItem) -> None:
        self.item = item
        self.title_label.configure(text=item.title or item.url)
        self.sub_label.configure(text=self._sub_text())
        self.percent_label.configure(text=self._percent_text())
        self._draw_progress()

    def _draw_progress(self) -> None:
        self.progress_canvas.delete("all")
        w = self.progress_canvas.winfo_width()
        if w <= 1:
            return
        self.progress_canvas.create_rectangle(
            0, 0, w, 3, fill=BORDER, width=0,
        )
        if self.item.status == "queued":
            return
        filled = max(0, min(int(w * self.item.progress), w))
        if filled > 0:
            self.progress_canvas.create_rectangle(
                0, 0, filled, 3,
                fill=DANGER if self.item.status == "failed" else ACCENT,
                width=0,
            )


# ── LibraryScreen ────────────────────────────────────────────────────────

class LibraryScreen(tk.Frame):
    def __init__(self, master, app) -> None:
        super().__init__(master, bg=BG)
        self.app = app
        self._cards: list[tk.Widget] = []
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._render())

        self._build()
        self._render()

        # Subscribe to queue updates to refresh in-progress rows.
        self.app.processing_queue.add_listener(self._queue_changed)
        # Also poll every 0.5s so progress bars animate even when no new
        # listener events fire (e.g. progress within a single stage).
        self._poll_job = self.after(500, self._poll)

    # ──────────── Build ────────────

    def _build(self) -> None:
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=24, pady=(20, 8))

        tk.Label(
            header, text="🎤  Jessie's Moment",
            bg=BG, fg=TEXT, font=FONT_TITLE,
        ).pack(side="left")

        right_group = tk.Frame(header, bg=BG)
        right_group.pack(side="right")

        Pill(
            right_group, text="+  Add songs",
            command=self.app.show_add_songs,
            bg=ACCENT, fg="#0e0e10",
            hover_bg=ACCENT_HOVER, hover_fg="#0e0e10",
            font=("Helvetica", 12, "bold"),
            padx=18, pady=8,
        ).pack(side="right", padx=(8, 0))

        # Overflow menu — Import / Export library.
        self._overflow_menu = tk.Menu(self, tearoff=0)
        self._overflow_menu.add_command(
            label="Import library…", command=self._on_import_library,
        )
        self._overflow_menu.add_command(
            label="Export library…", command=self._on_export_library,
        )
        self._menu_btn = Pill(
            right_group, text="···",
            command=self._show_overflow_menu,
            bg=PANEL, fg=TEXT_DIM,
            hover_bg=PANEL_HOVER, hover_fg=TEXT,
            font=("Helvetica", 13, "bold"),
            padx=14, pady=8,
        )
        self._menu_btn.pack(side="right", padx=(8, 0))

        search_wrap = tk.Frame(
            right_group, bg=INPUT_BG,
            highlightthickness=1, highlightbackground=BORDER,
        )
        search_wrap.pack(side="right")
        tk.Label(
            search_wrap, text="🔍",
            bg=INPUT_BG, fg=MUTED, font=FONT_BODY, padx=8,
        ).pack(side="left")
        search_entry = tk.Entry(
            search_wrap, textvariable=self._search_var,
            font=FONT_BODY, width=24,
            bg=INPUT_BG, fg=TEXT, insertbackground=TEXT,
            relief="flat", bd=0, highlightthickness=0,
        )
        search_entry.pack(side="left", padx=(0, 8), ipady=6)
        _bind_mac_clipboard(search_entry)

        # ── Library list ──
        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=24, pady=(8, 24))

        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x", pady=(0, 6))
        tk.Label(
            head, text="Library",
            bg=BG, fg=TEXT_DIM, font=FONT_SECTION,
        ).pack(side="left")
        self.count_label = tk.Label(
            head, text="", bg=BG, fg=MUTED, font=FONT_SMALL,
        )
        self.count_label.pack(side="right")

        outer = tk.Frame(
            wrap, bg=PANEL,
            highlightthickness=1, highlightbackground=BORDER,
        )
        outer.pack(fill="both", expand=True)

        self._canvas = tk.Canvas(
            outer, bg=PANEL, highlightthickness=0, bd=0,
        )
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._inner = tk.Frame(self._canvas, bg=PANEL)
        self._inner_window = self._canvas.create_window(
            (0, 0), window=self._inner, anchor="nw",
        )

        self._inner.bind(
            "<Configure>",
            lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")),
        )
        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfigure(self._inner_window, width=e.width),
        )
        self._canvas.bind(
            "<Enter>",
            lambda _e: self._canvas.bind_all(
                "<MouseWheel>",
                lambda ev: self._canvas.yview_scroll(-1 if ev.delta > 0 else 1, "units"),
            ),
        )
        self._canvas.bind(
            "<Leave>",
            lambda _e: self._canvas.unbind_all("<MouseWheel>"),
        )

    # ──────────── Render ────────────

    def _render(self) -> None:
        for card in self._cards:
            try:
                card.destroy()
            except Exception:
                pass
        self._cards = []

        query = self._search_var.get().strip()
        entries = self.app.library.search(query)

        active = self.app.processing_queue.active_items()
        active_filtered = [
            i for i in active
            if not query
            or query.lower() in (i.title or "").lower()
            or query.lower() in (i.artist or "").lower()
        ]

        total_lib = len(self.app.library)
        if not entries and not active_filtered:
            if total_lib == 0 and not active:
                self._show_empty(
                    "No songs yet — click \"+ Add songs\" to start your library."
                )
            else:
                self._show_empty("No matches.")
            self.count_label.configure(text=f"0 of {total_lib}" if query else "")
            return

        if query:
            self.count_label.configure(text=f"{len(entries)} of {total_lib}")
        else:
            self.count_label.configure(
                text=f"{total_lib} song{'s' if total_lib != 1 else ''}"
            )

        # Active items first (top of list), then library entries.
        for i, item in enumerate(active_filtered):
            card = ProcessingCard(self._inner, item)
            card.pack(fill="x", pady=(0 if i == 0 else 1, 0))
            self._cards.append(card)

        for j, entry in enumerate(entries):
            card = LibraryCard(
                self._inner, entry,
                on_play=self._on_play_entry,
                on_remove=self._on_remove_entry,
            )
            top = 1 if (active_filtered or j > 0) else 0
            card.pack(fill="x", pady=(top, 0))
            self._cards.append(card)

    def _show_empty(self, message: str) -> None:
        empty = tk.Label(
            self._inner, text=message,
            bg=PANEL, fg=MUTED, font=FONT_BODY, pady=40,
        )
        empty.pack(fill="both", expand=True)
        self._cards.append(empty)

    # ──────────── Actions ────────────

    def _on_play_entry(self, entry: LibraryEntry) -> None:
        if not os.path.exists(entry.instrumental_path):
            messagebox.showerror(
                "File missing",
                "The instrumental for this song is no longer in the cache.\n"
                "Add the song again to rebuild it.",
            )
            return
        self.app.play_library_entry(entry)

    # ── Import / Export ─────────────────────────────────────────────────

    def _show_overflow_menu(self) -> None:
        x = self._menu_btn.winfo_rootx()
        y = self._menu_btn.winfo_rooty() + self._menu_btn.winfo_height() + 2
        try:
            self._overflow_menu.tk_popup(x, y)
        finally:
            self._overflow_menu.grab_release()

    def _on_export_library(self) -> None:
        if len(self.app.library) == 0:
            messagebox.showinfo(
                "Nothing to export",
                "Your library is empty — add a song first.",
            )
            return
        dest = filedialog.asksaveasfilename(
            title="Export library",
            defaultextension=".zip",
            filetypes=[("Zip archive", "*.zip"), ("All files", "*.*")],
            initialfile="jessies-moment-library.zip",
        )
        if not dest:
            return
        try:
            zip_path, entries, files = self.app.export_library(dest)
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))
            return
        messagebox.showinfo(
            "Library exported",
            f"Wrote {entries} song{'s' if entries != 1 else ''} "
            f"({files} cached files) to:\n\n{zip_path}",
        )

    def _on_import_library(self) -> None:
        source = filedialog.askopenfilename(
            title="Import library",
            filetypes=[("Zip archive", "*.zip"), ("All files", "*.*")],
        )
        if not source:
            return
        try:
            imported, skipped = self.app.import_library(source)
        except Exception as exc:
            messagebox.showerror("Import failed", str(exc))
            return
        if imported == 0 and skipped == 0:
            messagebox.showinfo(
                "Nothing imported",
                "The zip didn't contain any usable library entries.",
            )
        else:
            parts = [f"Imported {imported} song{'s' if imported != 1 else ''}"]
            if skipped:
                parts.append(
                    f"skipped {skipped} duplicate"
                    f"{'s' if skipped != 1 else ''} "
                    "(matching artist + title)"
                )
            messagebox.showinfo("Library imported", " — ".join(parts) + ".")
        self._render()

    def _on_remove_entry(self, entry: LibraryEntry) -> None:
        if not messagebox.askyesno(
            "Remove from library",
            f"Remove “{entry.display_title()}” by {entry.display_artist()}?\n\n"
            "Cached audio files are kept on disk.",
        ):
            return
        self.app.library.remove(entry.id)
        self._render()

    # ──────────── Polling / queue updates ────────────

    def _queue_changed(self) -> None:
        # Called from worker thread — bounce to UI thread.
        try:
            self.after(0, self._render)
        except Exception:
            pass

    def _poll(self) -> None:
        # Cheap refresh: only update progress text/bars on existing
        # processing cards. Full re-render kicks in on _queue_changed.
        active = {i.id: i for i in self.app.processing_queue.active_items()}
        for card in self._cards:
            if isinstance(card, ProcessingCard) and card.item.id in active:
                card.update_state(active[card.item.id])
        self._poll_job = self.after(500, self._poll)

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
