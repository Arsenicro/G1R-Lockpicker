"""Keys & Delays dialog."""

from __future__ import annotations

import dataclasses
from tkinter import messagebox

import customtkinter as ctk

from automation import ABORT_VK
from settings import Settings
from ui_common import C

PRESETS = {
    "WASD (game default)": {"key_up": "w", "key_down": "s", "key_left": "a", "key_right": "d"},
    "Arrow keys": {"key_up": "up", "key_down": "down", "key_left": "left", "key_right": "right"},
}


class SettingsDialog(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Keys & Delays")
        self.geometry("620x780")
        self.configure(fg_color=C["panel"])
        self.transient(app)
        self.after(100, self.grab_set)
        s = app.settings
        self.vars: dict[str, ctk.Variable] = {}

        body = ctk.CTkScrollableFrame(self, fg_color=C["panel"])
        body.pack(fill="both", expand=True, padx=10, pady=10)
        body.grid_columnconfigure(1, weight=1)
        self.body = body
        self.row = 0

        # ---- game keys
        self._section("Game keys", "The keys YOUR game uses in the lockpicking minigame. "
                      "Type a letter, or a name like up, down, left, right, space, f5.")
        preset_row = ctk.CTkFrame(body, fg_color="transparent")
        preset_row.grid(row=self.row, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ctk.CTkLabel(preset_row, text="Quick preset:", text_color=C["muted"]).pack(side="left", padx=(0, 8))
        for name, values in PRESETS.items():
            ctk.CTkButton(preset_row, text=name, width=150, fg_color=C["panel2"], hover_color=C["border"],
                          command=lambda v=values: self._apply_preset(v)).pack(side="left", padx=(0, 6))
        self.row += 1
        self._entry("key_up", "Up", s.key_up, "default W - moves the selection up to the next gate")
        self._entry("key_down", "Down", s.key_down, "default S - moves the selection down towards Gate 1")
        self._entry("key_left", "Left", s.key_left, "default A - slides the selected gate left")
        self._entry("key_right", "Right", s.key_right, "default D - slides the selected gate right")
        self._entry("key_reset", "Reset", s.key_reset,
                    "default R - puts the lock back to its start and the selection on Gate 1")
        self._check("use_reset", "Press Reset first (the plan then always starts from Gate 1)", s.use_reset)
        self._option("abort_key", "Emergency stop key", s.abort_key, list(ABORT_VK),
                     "Hold this key to stop key presses immediately.")

        # ---- timing
        self._section("Timing", "If the game misses inputs, raise these values a little.")
        self._entry("focus_delay_ms", "Wait after focusing the game (ms)", s.focus_delay_ms, "default 300")
        self._entry("reset_delay_ms", "Wait after Reset (ms)", s.reset_delay_ms, "default 1000")
        self._entry("key_hold_ms", "Hold each key for (ms)", s.key_hold_ms, "default 40")
        self._entry("between_keys_ms", "Pause between keys (ms)", s.between_keys_ms, "default 10")
        self._entry("countdown_s", "Countdown if the game window is not found (s)", s.countdown_s, "default 5")

        # ---- game window
        self._section("Game window")
        self._entry("window_keywords", "Window title contains", ", ".join(s.window_keywords),
                    "Comma-separated, most specific first. Browsers/launchers are ignored automatically.")

        # ---- advanced
        self._section("Advanced (change only if solutions come out wrong in game)")
        self._option("selection_starts_at", "Selection starts on (when Reset is off)", s.selection_starts_at,
                     ["first", "last"], "'first' = Gate 1 (bottom).")
        self._check("invert_slide", "Pin number moves opposite to the slide key (game default)", s.invert_slide)
        self._option("boundary", "Pin at the edge", s.boundary, ["block", "wrap"],
                     "'block' = a slide that would push any pin past -3/+3 is impossible (game behaviour).")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 10))
        ctk.CTkButton(bar, text="Save", width=110, fg_color=C["gold_dim"], hover_color=C["gold"],
                      command=self._save).pack(side="right")
        ctk.CTkButton(bar, text="Cancel", width=90, fg_color=C["panel2"], hover_color=C["border"],
                      command=self.destroy).pack(side="right", padx=8)
        ctk.CTkButton(bar, text="Restore defaults", fg_color=C["panel2"], hover_color=C["border"],
                      command=self._defaults).pack(side="left")

    # ---- builders
    def _section(self, title, note=""):
        ctk.CTkLabel(self.body, text=title, font=self.app.f_h, text_color=C["gold"]).grid(
            row=self.row, column=0, columnspan=2, sticky="w", pady=(16, 2))
        self.row += 1
        if note:
            ctk.CTkLabel(self.body, text=note, font=self.app.f_small, text_color=C["muted"], wraplength=560,
                         justify="left").grid(row=self.row, column=0, columnspan=2, sticky="w", pady=(0, 6))
            self.row += 1

    def _hint(self, text):
        if text:
            ctk.CTkLabel(self.body, text=text, font=self.app.f_small, text_color=C["muted"], wraplength=560,
                         justify="left").grid(row=self.row, column=0, columnspan=2, sticky="w", padx=4)
            self.row += 1

    def _entry(self, name, label, value, hint=""):
        var = ctk.StringVar(value=str(value))
        self.vars[name] = var
        ctk.CTkLabel(self.body, text=label, anchor="w", font=self.app.f_body).grid(
            row=self.row, column=0, sticky="w", pady=(4, 0))
        ctk.CTkEntry(self.body, textvariable=var, width=200, font=self.app.f_body).grid(
            row=self.row, column=1, sticky="w", pady=(4, 0))
        self.row += 1
        self._hint(hint)

    def _option(self, name, label, value, values, hint=""):
        var = ctk.StringVar(value=value)
        self.vars[name] = var
        ctk.CTkLabel(self.body, text=label, anchor="w", font=self.app.f_body).grid(
            row=self.row, column=0, sticky="w", pady=(4, 0))
        ctk.CTkOptionMenu(self.body, values=values, variable=var, width=200, fg_color=C["panel2"],
                          button_color=C["border"], font=self.app.f_body).grid(
            row=self.row, column=1, sticky="w", pady=(4, 0))
        self.row += 1
        self._hint(hint)

    def _check(self, name, label, value):
        var = ctk.BooleanVar(value=value)
        self.vars[name] = var
        ctk.CTkCheckBox(self.body, text=label, variable=var, font=self.app.f_body, fg_color=C["gold_dim"],
                        hover_color=C["gold"]).grid(row=self.row, column=0, columnspan=2, sticky="w", pady=6)
        self.row += 1

    # ---- actions
    def _apply_preset(self, values):
        for k, v in values.items():
            self.vars[k].set(v)

    def _defaults(self):
        d = Settings()
        for name, var in self.vars.items():
            val = getattr(d, name)
            var.set(", ".join(val) if isinstance(val, list) else val)

    def _save(self):
        new = dataclasses.replace(self.app.settings)
        try:
            for name, var in self.vars.items():
                default = getattr(new, name)
                val = var.get()
                if isinstance(default, bool):
                    setattr(new, name, bool(val))
                elif isinstance(default, int):
                    setattr(new, name, int(str(val).strip()))
                elif isinstance(default, list):
                    setattr(new, name, [k.strip() for k in str(val).split(",") if k.strip()])
                else:
                    setattr(new, name, str(val).strip().lower())
        except ValueError:
            messagebox.showerror("Settings", "Timing fields must be whole numbers.", parent=self)
            return
        errors = new.validate()
        if errors:
            messagebox.showerror("Settings", "\n".join(errors), parent=self)
            return
        self.app.apply_settings(new)
        self.destroy()
