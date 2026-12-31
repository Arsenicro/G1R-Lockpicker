"""Shared UI pieces: colours, signed pin labels, the clickable pin grid and the gate-link matrix.

PinGrid and LinkMatrix are drawn on a single tk.Canvas each. That keeps them instant: a click only
recolours the cell that changed instead of rebuilding dozens of heavy widgets.
"""

from __future__ import annotations

import sys
import tkinter as tk
from typing import Callable

import customtkinter as ctk

UI_FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
MONO_FONT = "Consolas" if sys.platform == "win32" else "DejaVu Sans Mono"

C = {
    "bg": "#12100e", "panel": "#1c1916", "panel2": "#25211c", "border": "#3a332a",
    "text": "#ece6da", "muted": "#a39b8d", "gold": "#c9a227", "gold_hover": "#e0b93a",
    "gold_dim": "#7a6420", "green": "#2f8f46", "green_hover": "#38a853", "red": "#b83a2e",
    "red_hover": "#d04a3c", "same": "#2e7d4f", "opp": "#a8432f", "none": "#2a2622",
    "hole": "#2a2622", "hole_hover": "#3a342c",
}

HOLES = 7
CENTER_HOLE = 4          # hole 4 of 7 is the open position, shown as 0
POS_HELP = "-3 = far left, 0 = centre (open), +3 = far right"


def pos_label(p: int) -> str:
    """Internal hole 1..7 -> signed label -3..+3 with 0 in the middle (left = -, right = +)."""
    d = int(p) - CENTER_HOLE
    return "0" if d == 0 else f"{d:+d}"


def pos_from_label(text: str) -> int:
    return int(str(text).strip().replace("+", "")) + CENTER_HOLE


def pins_text(pins) -> str:
    return " ".join(pos_label(p) for p in pins)


def parse_pins_query(text: str) -> list[int] | None:
    """'+3 +3 +2 -3' / '3,3,2,-3' -> internal holes, or None if it is not a pin list."""
    tokens = text.replace(",", " ").split()
    if len(tokens) < 2:
        return None
    try:
        vals = [int(t.replace("+", "")) for t in tokens]
    except ValueError:
        return None
    if all(-3 <= v <= 3 for v in vals) and any(t.startswith(("+", "-")) or t == "0" for t in tokens):
        return [v + CENTER_HOLE for v in vals]
    return None


def ui_scale(widget) -> float:
    """The display scaling CustomTkinter applies (1.5 on a 150 % screen)."""
    return ctk.ScalingTracker.get_widget_scaling(widget)


def px_font(widget, size: int, *style: str) -> tuple:
    """Font for plain tk widgets that matches CTkFont(size) on scaled displays (negative = pixels)."""
    return (UI_FONT, -round(size * ui_scale(widget)), *style)


class PinGrid(ctk.CTkFrame):
    """One row of 7 clickable holes per gate. Gate 1 is the BOTTOM row, as in the game.
    Holes are labelled -3 .. 0 .. +3 (left to right)."""

    LABEL_W, DIA, STEP, ROW_H, TOP = 128, 40, 50, 48, 32

    def __init__(self, master, app, gates: int = 4, show_target: bool = False,
                 on_change: Callable[[], None] | None = None):
        super().__init__(master, fg_color=C["panel2"], corner_radius=10)
        self.app = app
        self.gates = gates
        self.show_target = show_target
        self.on_change = on_change
        self.start: list[int | None] = [None] * 7
        self.target: list[int | None] = [None] * 7
        self.canvas = tk.Canvas(self, bg=C["panel2"], highlightthickness=0, bd=0)
        self.canvas.pack(padx=8, pady=8)
        self._items: dict[tuple[str, int, int], tuple[int, int]] = {}
        self._hover: tuple[str, int, int] | None = None
        self.render()

    # ---- state
    def set_gates(self, n: int):
        self.gates = n
        self.render()

    def set_show_target(self, value: bool):
        self.show_target = value
        self.render()

    def clear(self):
        self.start = [None] * 7
        self.target = [None] * 7
        self._refresh()

    def set_values(self, start, target=None):
        self.start = list(start) + [None] * (7 - len(start))
        if target:
            self.target = list(target) + [None] * (7 - len(target))
            self.show_target = True
        else:
            self.target = [None] * 7
        self.render()

    def get_start(self) -> list[int | None]:
        return self.start[:self.gates]

    def get_target(self) -> list[int | None]:
        return self.target[:self.gates]

    # ---- drawing
    def render(self):
        cv, s = self.canvas, ui_scale(self)
        cv.delete("all")
        self._items.clear()
        lw, dia, step, rh, top = (int(v * s) for v in (self.LABEL_W, self.DIA, self.STEP, self.ROW_H, self.TOP))
        block = 7 * step
        gap = int(30 * s)
        width = lw + block + (gap + block if self.show_target else 0) + int(10 * s)
        height = top + self.gates * rh + int(30 * s)
        cv.configure(width=width, height=height)
        small = px_font(self, 13)
        cv.create_text(lw, top // 2, anchor="w", fill=C["muted"], font=small,
                       text="Starting pins" + ("   (what you see now)" if self.show_target else ""))
        if self.show_target:
            cv.create_text(lw + block + gap, top // 2, anchor="w", fill=C["muted"], font=small,
                           text="Target pins  (where the lock opens)")
        for g in range(self.gates):
            y = top + (self.gates - 1 - g) * rh + rh // 2          # Gate N on top ... Gate 1 at the bottom
            name = f"Gate {g + 1}" + ("  (bottom)" if g == 0 else "  (top)" if g == self.gates - 1 else "")
            cv.create_text(int(12 * s), y, anchor="w", fill=C["text"], font=px_font(self, 14), text=name)
            kinds = [("start", lw)] + ([("target", lw + block + gap)] if self.show_target else [])
            for kind, x0 in kinds:
                for h in range(1, HOLES + 1):
                    cx = x0 + (h - 1) * step + step // 2
                    key = (kind, g, h)
                    oval = cv.create_oval(cx - dia // 2, y - dia // 2, cx + dia // 2, y + dia // 2,
                                          fill=C["hole"], outline=C["hole"], width=2)
                    txt = cv.create_text(cx, y, text=pos_label(h), font=px_font(self, 14, "bold"),
                                         fill=C["text"])
                    self._items[key] = (oval, txt)
                    for item in (oval, txt):
                        cv.tag_bind(item, "<Button-1>", lambda _e, k=key: self._pick(*k))
                        cv.tag_bind(item, "<Enter>", lambda _e, k=key: self._set_hover(k))
                        cv.tag_bind(item, "<Leave>", lambda _e, k=key: self._set_hover(None, k))
        cv.create_text(lw, top + self.gates * rh + int(14 * s), anchor="w", fill=C["muted"], font=small,
                       text=POS_HELP)
        self._refresh()

    def _paint(self, key):
        kind, g, p = key
        oval, txt = self._items[key]
        chosen = (self.start if kind == "start" else self.target)[g] == p
        center = p == CENTER_HOLE
        hover = key == self._hover
        fill = (C["gold_hover"] if hover else C["gold"]) if chosen else (C["hole_hover"] if hover else C["hole"])
        self.canvas.itemconfigure(oval, fill=fill, outline=C["gold_dim"] if center and not chosen else fill)
        self.canvas.itemconfigure(txt, fill="#1a1408" if chosen else (C["gold"] if center else C["text"]))

    def _refresh(self):
        for key in self._items:
            self._paint(key)

    def _set_hover(self, key, leaving=None):
        old = self._hover
        if key is None and leaving is not None and old != leaving:
            return
        self._hover = key
        for k in (old, key):
            if k in self._items:
                self._paint(k)

    def _pick(self, kind: str, gate: int, pos: int):
        arr = self.start if kind == "start" else self.target
        old = arr[gate]
        arr[gate] = None if old == pos else pos
        for p in {old, pos}:                      # only this gate's row changes
            if p:
                self._paint((kind, gate, p))
        if self.on_change:
            self.on_change()


class PinView(ctk.CTkFrame):
    """Read-only pin diagram on one canvas (cheap to redraw when browsing locks)."""

    def __init__(self, master):
        super().__init__(master, fg_color=C["panel"], corner_radius=10)
        self.canvas = tk.Canvas(self, bg=C["panel"], highlightthickness=0, bd=0, width=10, height=10)
        self.canvas.pack(padx=10, pady=8)

    def set(self, pins: list[int]):
        cv, s = self.canvas, ui_scale(self)
        cv.delete("all")
        lw, step, rh, r = int(70 * s), int(38 * s), int(34 * s), int(14 * s)
        n = len(pins)
        cv.configure(width=lw + HOLES * step, height=n * rh)
        for g, pin in enumerate(pins):
            y = (n - 1 - g) * rh + rh // 2                        # Gate 1 at the bottom
            cv.create_text(2, y, anchor="w", fill=C["text"], font=px_font(self, 13), text=f"Gate {g + 1}")
            for h in range(1, HOLES + 1):
                x = lw + (h - 1) * step + step // 2
                fill = C["gold"] if h == pin else (C["border"] if h == CENTER_HOLE else C["hole"])
                cv.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline=fill)
                if h == pin:
                    cv.create_text(x, y, text=pos_label(h), fill="#1a1408", font=px_font(self, 13, "bold"))


class LinkMatrix(ctk.CTkFrame):
    """Editable gate-link matrix. Row = the gate you slide, column = the gate that moves with it.
    Click a cell to cycle  none -> same direction -> opposite direction.
    `matrix` is edited in place; it is None until the first click (then the identity + the click)."""

    LABEL_W, CELL_W, CELL_H, TOP = 120, 66, 36, 38
    STYLE = {0: ("-", "none"), 1: ("Same", "same"), -1: ("Opp", "opp")}

    def __init__(self, master, on_change: Callable[[list[list[int]]], None] | None = None):
        super().__init__(master, fg_color=C["bg"], corner_radius=8)
        self.on_change = on_change
        self.n = 4
        self.matrix: list[list[int]] | None = None
        self.canvas = tk.Canvas(self, bg=C["bg"], highlightthickness=0, bd=0)
        self.canvas.pack(padx=8, pady=8)
        self._cells: dict[tuple[int, int], tuple[int, int]] = {}
        self.render()

    def set(self, n: int, matrix: list[list[int]] | None):
        self.n = n
        self.matrix = matrix
        self.render()

    def render(self):
        cv, s = self.canvas, ui_scale(self)
        cv.delete("all")
        self._cells.clear()
        n = self.n
        lw, cw, ch, top = (int(v * s) for v in (self.LABEL_W, self.CELL_W, self.CELL_H, self.TOP))
        cv.configure(width=lw + n * cw + int(8 * s), height=top + n * ch + int(8 * s))
        small = px_font(self, 13)
        cv.create_text(int(6 * s), top // 2, anchor="w", fill=C["muted"], font=small, text="Slide ↓   moves →")
        for j in range(n):
            cv.create_text(lw + j * cw + cw // 2, top // 2, fill=C["muted"], font=small, text=f"Gate {j + 1}")
        for i in range(n):
            y = top + (n - 1 - i) * ch                           # Gate N on top, Gate 1 at the bottom
            cv.create_text(lw - int(10 * s), y + ch // 2, anchor="e", fill=C["text"], font=px_font(self, 14),
                           text=f"Gate {i + 1}")
            for j in range(n):
                x = lw + j * cw
                rect = cv.create_rectangle(x + 2, y + 2, x + cw - 2, y + ch - 2, fill=C["none"], outline="")
                txt = cv.create_text(x + cw // 2, y + ch // 2, font=px_font(self, 13, "bold"), fill=C["text"])
                self._cells[(i, j)] = (rect, txt)
                if i != j:
                    for item in (rect, txt):
                        cv.tag_bind(item, "<Button-1>", lambda _e, a=i, b=j: self._cycle(a, b))
                        cv.tag_bind(item, "<Enter>", lambda _e: cv.configure(cursor="hand2"))
                        cv.tag_bind(item, "<Leave>", lambda _e: cv.configure(cursor=""))
                self._paint(i, j)

    def _paint(self, i: int, j: int):
        rect, txt = self._cells[(i, j)]
        if i == j:
            self.canvas.itemconfigure(rect, fill="#1a1612")
            self.canvas.itemconfigure(txt, text="itself", fill="#5a5248")
            return
        if self.matrix is None:
            self.canvas.itemconfigure(rect, fill=C["none"])
            self.canvas.itemconfigure(txt, text="·", fill="#6a6258")
            return
        label, colour = self.STYLE[self.matrix[i][j]]
        self.canvas.itemconfigure(rect, fill=C[colour])
        self.canvas.itemconfigure(txt, text=label, fill=C["text"])

    def _cycle(self, i: int, j: int):
        first = self.matrix is None
        if first:
            self.matrix = [[1 if a == b else 0 for b in range(self.n)] for a in range(self.n)]
        m = self.matrix
        m[i][j] = {0: 1, 1: -1, -1: 0}[m[i][j]]
        if first:
            for a in range(self.n):
                for b in range(self.n):
                    self._paint(a, b)
        else:
            self._paint(i, j)
        if self.on_change:
            self.on_change(m)
