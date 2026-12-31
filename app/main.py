"""
G1R Lockpick Helper -- lockpicking assistant for Gothic 1 Remake.

Run:  double-click run.bat (Windows) or ./run.sh (Linux)
"""

from __future__ import annotations

import copy
import os
import queue
import sys
import threading
from tkinter import font as tkfont, messagebox, ttk

import customtkinter as ctk

import lock_db
from automation import (IS_WINDOWS, KeyPlayer, build_key_plan, build_key_runs, find_game_window,
                        format_key_runs, privilege_warning)
from db_tab import LockDatabaseTab
from lock_db import SKILLS
from settings import Settings, load_settings, save_settings
from settings_dialog import SettingsDialog
from solver import SolverCancelled, group_steps, slide_label, solve
from ui_common import C, MONO_FONT, UI_FONT, LinkMatrix, PinGrid, pins_text, px_font

# Data files (locks_db.json, settings.json) live in the top-level folder next to run.bat / run.sh.
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "locks_db.json")
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")

APP_TITLE = "G1R Lockpick Helper"   # must not contain "Gothic" (window search)
GATE_CHOICES = ["4", "5", "6", "7"]
TAB_GATES = "By gate"
TAB_KEYS = "Key presses"
CANDIDATE_LIMIT = 15
MAX_DELAY_MS = 5000


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.title(APP_TITLE)
        self.geometry("1200x900")
        self.minsize(1040, 760)
        self.configure(fg_color=C["bg"])

        self.f_title = ctk.CTkFont(UI_FONT, 22, "bold")
        self.f_h = ctk.CTkFont(UI_FONT, 16, "bold")
        self.f_body = ctk.CTkFont(UI_FONT, 14)
        self.f_small = ctk.CTkFont(UI_FONT, 13)
        self.f_hole = ctk.CTkFont(UI_FONT, 15, "bold")
        self.f_mono = ctk.CTkFont(MONO_FONT, 14)

        self.settings: Settings = load_settings(SETTINGS_PATH)
        self.db, db_warnings = self._load_db_safely()
        self.similar = lock_db.find_similar(self.db)     # look-alikes, refreshed on every save
        self.events: queue.Queue = queue.Queue()

        self.gates = 4
        self.matches: list[dict] = []
        self.match_labels: list[str] = []
        self.current_lock: dict | None = None
        self.current_skill: str | None = None
        self.solution = None
        self._shown = None
        self.solve_token = 0
        self.solve_cancel: threading.Event | None = None
        self.link_source: dict | None = None     # stored lock whose links are shown in the links panel
        self.link_dirty = False                  # links were changed by hand -> Solve uses them
        self._flash: str | None = None           # message shown once, after the next solve
        self.player: KeyPlayer | None = None
        self.game = None

        self._build_topbar()
        self.tabs = ctk.CTkTabview(self, fg_color=C["panel"], segmented_button_selected_color=C["gold_dim"],
                                   segmented_button_selected_hover_color=C["gold"], border_color=C["border"],
                                   border_width=1)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._build_solve_tab(self.tabs.add("Solve"))
        db_frame = self.tabs.add("Lock Database")
        db_frame.configure(fg_color=C["panel"])
        self.db_tab = LockDatabaseTab(db_frame, self)
        self.db_tab.pack(fill="both", expand=True)
        self.refresh_candidates()

        self.bind("<F5>", lambda _e: self._find_and_solve())
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(50, self._poll_events)
        self.after(300, self._poll_window)
        if db_warnings:
            self.after(400, lambda: messagebox.showwarning(
                "locks_db.json", "Some locks were skipped:\n\n" + "\n".join(db_warnings[:12])))

    # ------------------------------------------------------------------ setup
    def _load_db_safely(self):
        try:
            return lock_db.load_db(DB_PATH)
        except (OSError, ValueError) as e:
            messagebox.showerror("locks_db.json",
                                 f"Could not read the lock database:\n{e}\n\nStarting with an empty one. "
                                 "The broken file will not be overwritten until you save.")
            return lock_db.empty_db(), []

    def persist_db(self) -> bool:
        try:
            lock_db.save_db(DB_PATH, self.db)
            self.similar = lock_db.find_similar(self.db)
            return True
        except OSError as e:
            messagebox.showerror("Save failed",
                                 f"Could not write {DB_PATH}:\n{e}\n\nIs the folder read-only or the file "
                                 "open in another program? Try moving the app out of Program Files.")
            return False

    def _build_topbar(self):
        bar = ctk.CTkFrame(self, fg_color=C["panel"], corner_radius=10, border_width=1, border_color=C["border"])
        bar.pack(fill="x", padx=12, pady=12)
        ctk.CTkLabel(bar, text="⚿  " + APP_TITLE, font=self.f_title, text_color=C["gold"]).pack(
            side="left", padx=(16, 28), pady=10)
        ctk.CTkLabel(bar, text="Your lockpicking skill", font=self.f_small, text_color=C["muted"]).pack(
            side="left", padx=(0, 8))
        self.skill_seg = ctk.CTkSegmentedButton(bar, values=list(SKILLS), command=self._on_skill, font=self.f_body,
                                                selected_color=C["gold_dim"], selected_hover_color=C["gold"])
        self.skill_seg.set(self.settings.skill)
        self.skill_seg.pack(side="left")
        ctk.CTkButton(bar, text="⚙  Keys & Delays", width=150, height=34, command=self._open_settings,
                      fg_color=C["panel2"], hover_color=C["border"], font=self.f_body).pack(side="right", padx=16)
        self.win_status = ctk.CTkLabel(bar, text="● Checking…", font=self.f_body, text_color=C["muted"])
        self.win_status.pack(side="right", padx=8)

    # ------------------------------------------------------------- solve tab
    def _build_solve_tab(self, tab):
        tab.configure(fg_color=C["panel"])
        body = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        body.pack(fill="both", expand=True)

        steps = ctk.CTkFrame(body, fg_color="transparent")
        steps.pack(fill="x", padx=8, pady=(4, 0))
        for i, text in enumerate(("1  Enter the pins you see in the game", "2  Press Find & Solve",
                                  "3  Press Execute (or follow the steps yourself)")):
            ctk.CTkLabel(steps, text=text, font=self.f_small, text_color=C["gold"],
                         fg_color=C["panel2"], corner_radius=8, padx=12, pady=6).pack(side="left", padx=(0, 8))

        top = ctk.CTkFrame(body, fg_color="transparent")
        top.pack(fill="x", padx=8, pady=(12, 0))
        ctk.CTkLabel(top, text="Gates", font=self.f_h).pack(side="left", padx=(0, 8))
        self.gate_seg = ctk.CTkSegmentedButton(top, values=GATE_CHOICES, command=self._on_gate_count,
                                               font=self.f_h, width=200, selected_color=C["gold_dim"],
                                               selected_hover_color=C["gold"])
        self.gate_seg.set(str(self.gates))
        self.gate_seg.pack(side="left")
        self.use_target = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(top, text="Set target pins (rare)",
                        variable=self.use_target, command=self._on_target_toggle, font=self.f_small,
                        fg_color=C["gold_dim"], hover_color=C["gold"]).pack(side="left", padx=(20, 10))
        self.use_links = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(top, text="Set gate links (interactions)",
                        variable=self.use_links, command=self._on_links_toggle, font=self.f_small,
                        fg_color=C["gold_dim"], hover_color=C["gold"]).pack(side="left")
        ctk.CTkButton(top, text="Clear pins", width=90, command=self._clear_positions, fg_color=C["panel2"],
                      hover_color=C["border"], font=self.f_small).pack(side="right")
        ctk.CTkButton(top, text="📖  Browse lock database", width=190, command=lambda: self.tabs.set("Lock Database"),
                      fg_color=C["panel2"], hover_color=C["border"], font=self.f_small).pack(side="right", padx=8)

        # --- action bar: the buttons live at the top so they are always visible -----------------
        act = ctk.CTkFrame(body, fg_color=C["panel2"], corner_radius=10)
        act.pack(fill="x", padx=8, pady=(10, 0))
        row1 = ctk.CTkFrame(act, fg_color="transparent")
        row1.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkButton(row1, text="🔍  Find & Solve   (F5)", height=50, width=250, font=self.f_h,
                      fg_color=C["gold_dim"], hover_color=C["gold"], text_color="#fff8e6",
                      command=self._find_and_solve).pack(side="left")
        self.exec_btn = ctk.CTkButton(row1, text="▶  Focus Game & Execute", height=50, width=270, font=self.f_h,
                                      fg_color=C["green"], hover_color=C["green_hover"],
                                      command=self._execute, state="disabled")
        self.exec_btn.pack(side="left", padx=(12, 0))
        self.stop_btn = ctk.CTkButton(row1, text="■  Stop", height=50, width=100, font=self.f_h,
                                      fg_color=C["red"], hover_color=C["red_hover"],
                                      command=self._stop_playback, state="disabled")
        self.stop_btn.pack(side="left", padx=8)
        prog = ctk.CTkFrame(row1, fg_color="transparent")
        prog.pack(side="left", fill="x", expand=True, padx=8)
        self.progress = ctk.CTkProgressBar(prog, progress_color=C["gold"])
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(8, 4))
        self.exec_status = ctk.CTkLabel(prog, text="", font=self.f_small, text_color=C["muted"], anchor="w")
        self.exec_status.pack(fill="x")

        row2 = ctk.CTkFrame(act, fg_color="transparent")
        row2.pack(fill="x", padx=10, pady=(0, 8))
        delay = ctk.CTkFrame(act, fg_color="transparent")
        delay.pack(fill="x", padx=10, pady=(0, 8), before=row2)
        ctk.CTkLabel(delay, text="Delay between keys", font=self.f_small, text_color=C["muted"]).pack(
            side="left", padx=(2, 6))
        self.delay_var = ctk.StringVar(value=str(self.settings.between_keys_ms))
        entry = ctk.CTkEntry(delay, textvariable=self.delay_var, width=64, height=32, justify="right",
                             font=self.f_body, fg_color=C["panel"], border_color=C["border"])
        entry.pack(side="left")
        entry.bind("<Return>", lambda _e: self._commit_delay())
        entry.bind("<FocusOut>", lambda _e: self._commit_delay())
        ctk.CTkLabel(delay, text="ms", font=self.f_small, text_color=C["muted"]).pack(side="left", padx=(4, 2))
        self.skip_reset_var = ctk.BooleanVar(value=not self.settings.use_reset)
        ctk.CTkCheckBox(delay, text="Skip Reset  (only on an untouched lock, with Gate 1 selected)",
                        variable=self.skip_reset_var, command=self._on_skip_reset, font=self.f_small,
                        fg_color=C["gold_dim"], hover_color=C["gold"]).pack(side="left", padx=(24, 0))
        self.match_label_hdr = ctk.CTkLabel(row2, text="Matched lock", font=self.f_small, text_color=C["muted"])
        self.match_label_hdr.pack(side="left", padx=(2, 6))
        self.match_menu = ctk.CTkOptionMenu(row2, values=["—"], width=380, dynamic_resizing=False,
                                            command=self._on_match_selected,
                                            fg_color=C["panel"], button_color=C["border"],
                                            button_hover_color=C["gold_dim"], font=self.f_body)
        self.match_menu.pack(side="left")
        self.match_menu.configure(state="disabled")
        self.add_btn = ctk.CTkButton(row2, text="＋ Add to database", width=170, height=32,
                                     command=self._new_lock_from_solve, fg_color=C["panel"],
                                     hover_color=C["border"], font=self.f_small)
        self.edit_btn = ctk.CTkButton(row2, text="✎  Edit lock", width=120, height=32,
                                      command=self._edit_current, fg_color=C["panel"],
                                      hover_color=C["border"], font=self.f_small)
        self.solve_status = ctk.CTkLabel(act, text="", font=self.f_body, text_color=C["muted"], anchor="w",
                                         justify="left", wraplength=1050)
        self.solve_status.pack(fill="x", padx=14, pady=(0, 8))

        # shown when the chosen lock has no links for the chosen skill
        self.skill_warn = ctk.CTkFrame(body, fg_color="#4a3a12", corner_radius=10, border_width=1,
                                       border_color=C["gold"])
        self.skill_warn_text = ctk.CTkLabel(self.skill_warn, text="", font=self.f_body, text_color="#ffe9a8",
                                            anchor="w", justify="left", wraplength=1000)
        self.skill_warn_text.pack(fill="x", padx=14, pady=(10, 6))
        warn_btns = ctk.CTkFrame(self.skill_warn, fg_color="transparent")
        warn_btns.pack(anchor="w", padx=14, pady=(0, 10))
        self.skill_warn_btns = {
            s: ctk.CTkButton(warn_btns, text=f"Switch to {s}", height=32, width=150, font=self.f_body,
                             fg_color=C["gold_dim"], hover_color=C["gold"],
                             command=lambda s=s: self._switch_skill(s)) for s in SKILLS}
        self.skill_warn_enter = ctk.CTkButton(warn_btns, text="", height=32, font=self.f_body, fg_color=C["panel"],
                                              hover_color=C["border"], command=self._show_links_panel)
        self.skill_warn_enter.pack(side="left")

        # --- pins -------------------------------------------------------------------------------
        self.pin_area = ctk.CTkFrame(body, fg_color="transparent")
        self.pin_area.pack(fill="x", padx=8, pady=8)
        self.pin_area.grid_columnconfigure(1, weight=1)
        self.grid_pins = PinGrid(self.pin_area, self, gates=self.gates, on_change=self._on_pins_changed)
        self.grid_pins.grid(row=0, column=0, sticky="nw")
        self._build_candidates(self.pin_area)
        self._build_links_panel(body)

        # --- solution: two separate tabs --------------------------------------------------------
        self.sol_tabs = ctk.CTkTabview(body, height=360, fg_color=C["bg"], border_width=1,
                                       border_color=C["border"], command=self._on_sol_tab,
                                       segmented_button_selected_color=C["gold_dim"],
                                       segmented_button_selected_hover_color=C["gold"])
        self.sol_tabs.pack(fill="x", padx=8, pady=(0, 10))
        self.boxes = {}
        for name in (TAB_GATES, TAB_KEYS):
            t = self.sol_tabs.add(name)
            box = ctk.CTkTextbox(t, font=self.f_mono, fg_color=C["bg"], wrap="word", height=300)
            box.pack(fill="both", expand=True)
            self.boxes[name] = box
        self.sol_tabs.set(TAB_KEYS if self.settings.view_mode == "keys" else TAB_GATES)
        self._set_solution_text("Click the pins you see in the game, then press Find & Solve.\n\n"
                                "Don't know the pins? Open the Lock Database tab, search for the chest by name "
                                "and press 'Solve with this lock'.")

    # candidates: locks that fit the pins set so far ------------------------
    def _build_candidates(self, master):
        self.cand_frame = ctk.CTkFrame(master, fg_color=C["panel2"], corner_radius=10)
        self.cand_title = ctk.CTkLabel(self.cand_frame, text="", font=self.f_small, text_color=C["muted"],
                                       anchor="w")
        self.cand_title.pack(fill="x", padx=12, pady=(8, 2))
        style = ttk.Style(self)
        style.theme_use("clam")
        row_font = tkfont.Font(font=px_font(self, 13))
        style.configure("Cand.Treeview", bordercolor=C["bg"], lightcolor=C["bg"], darkcolor=C["bg"],
                        background=C["bg"], fieldbackground=C["bg"], foreground=C["text"],
                        rowheight=row_font.metrics("linespace") + 7, borderwidth=0, font=px_font(self, 13))
        style.map("Cand.Treeview", background=[("selected", C["gold_dim"])], foreground=[("selected", "#fff8e6")])
        self.cand_tree = ttk.Treeview(self.cand_frame, columns=("name", "pins"), show="", height=10,
                                      selectmode="browse", style="Cand.Treeview")
        self.cand_tree.column("name", width=300, minwidth=120, anchor="w", stretch=True)
        self.cand_tree.column("pins", width=row_font.measure("+3 +3 +3 +3 +3 +3 +3") + 16, anchor="w",
                              stretch=False)
        self.cand_tree.tag_configure("doubt", foreground=C["gold_hover"])
        self.cand_tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.cand_tree.bind("<ButtonRelease-1>", self._pick_candidate)
        self.cand_tree.bind("<Return>", self._pick_candidate)
        self._place_candidates()

    def _place_candidates(self):
        if self.use_target.get():                 # two pin blocks need the full width
            self.cand_frame.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=0, pady=(8, 0))
        else:
            self.cand_frame.grid(row=0, column=1, columnspan=1, sticky="nsew", padx=(10, 0), pady=0)

    def refresh_candidates(self):
        start = self.grid_pins.get_start()
        target = self.grid_pins.get_target() if self.use_target.get() else None
        self.cand_tree.delete(*self.cand_tree.get_children())
        count = sum(p is not None for p in start)
        if not count:
            self.cand_tree.configure(height=CANDIDATE_LIMIT)
            self.cand_title.configure(text="Set a pin - matching locks appear here, click one to use it.")
            return
        hits = lock_db.find_candidates(self.db, self.gates, start, target)
        for lock in hits[:CANDIDATE_LIMIT]:
            doubt = bool(lock.get("doubt"))
            mark = ("⚠ " if doubt else "") + ("≈ " if lock["id"] in self.similar else "")
            self.cand_tree.insert("", "end", iid=lock["id"], tags=("doubt",) if doubt else (),
                                  values=(mark + lock["name"], pins_text(lock["start_positions"])))
        if not hits:
            text = f"No {self.gates}-gate lock fits these {count} pin(s)."
        elif len(hits) > CANDIDATE_LIMIT:
            text = f"{len(hits)} locks fit {count}/{self.gates} pins (first {CANDIDATE_LIMIT} shown) - set more pins."
        else:
            text = f"{len(hits)} lock(s) fit {count}/{self.gates} pins - click one to use it."
        self.cand_title.configure(text=text)

    def _pick_candidate(self, event=None):
        if event is not None and event.type.name == "ButtonRelease":
            iid = self.cand_tree.identify_row(event.y)
        else:
            iid = next(iter(self.cand_tree.selection()), "")
        lock = next((l for l in self.db["locks"] if l["id"] == iid), None)
        if lock:                                  # the list stays, so another lock can be tried
            self._load_into_solve_tab(lock)
            self._find_and_solve(prefer=lock)

    # gate links (interactions) ---------------------------------------------
    def _build_links_panel(self, master):
        self.links_panel = ctk.CTkFrame(master, fg_color=C["panel2"], corner_radius=10)
        self.link_matrix = LinkMatrix(self.links_panel, on_change=self._on_links_edit)
        self.link_matrix.pack(side="left", anchor="n", padx=10, pady=10)
        side = ctk.CTkFrame(self.links_panel, fg_color="transparent")
        side.pack(side="left", fill="both", expand=True, padx=(4, 12), pady=10)
        self.links_info = ctk.CTkLabel(side, text="", font=self.f_small, text_color=C["muted"], anchor="w",
                                       justify="left", wraplength=400)
        self.links_info.pack(fill="x", pady=(0, 8))
        btn = dict(height=34, font=self.f_body, anchor="w", hover_color=C["border"], fg_color=C["panel"])
        ctk.CTkButton(side, text="▶  Solve with these links", command=self._solve_with_links,
                      **{**btn, "fg_color": C["green"], "hover_color": C["green_hover"]}).pack(fill="x", pady=2)
        self.link_from = ctk.CTkFrame(side, fg_color="transparent")
        self.link_from_btns = {s: ctk.CTkButton(self.link_from, text=f"Start from {s}", width=150, height=30,
                                                font=self.f_small, fg_color=C["panel"], hover_color=C["border"],
                                                command=lambda s=s: self._links_start_from(s)) for s in SKILLS}
        self.link_replace_btn = ctk.CTkButton(side, text="", command=lambda: self._save_links(True),
                                              **{**btn, "fg_color": C["gold_dim"], "hover_color": C["gold"]})
        self.link_new_btn = ctk.CTkButton(side, text="＋  Save as new lock…",
                                          command=lambda: self._save_links(False), **btn)
        self.link_new_btn.pack(fill="x", pady=2)
        self.link_reset_btn = ctk.CTkButton(side, text="", command=self._reset_links, **btn)
        self.link_reset_btn.pack(fill="x", pady=2)
        self._set_links(None, None)

    def _on_links_toggle(self):
        if self.use_links.get():
            self.links_panel.pack(fill="x", padx=8, pady=(0, 8), after=self.pin_area)
        else:
            self.links_panel.pack_forget()
            if self.link_dirty:                   # hidden edits must not influence Find & Solve
                self._reset_links()

    def _set_links(self, source: dict | None, matrix, dirty: bool = False):
        self.link_source = source
        self.link_dirty = dirty
        self.link_matrix.set(self.gates, copy.deepcopy(matrix))
        self._update_links_info()

    def _update_links_info(self):
        src, skill = self.link_source, self.settings.skill
        missing = bool(src) and lock_db.matrix_for_skill(src, skill) is None
        known = lock_db.available_skills(src) if src else []
        self._show_skill_warning(src if missing and not self.link_dirty else None, skill, known)
        self.link_from.pack_forget()
        for s, btn in self.link_from_btns.items():
            btn.pack_forget()
            if s in known and s != skill:
                btn.pack(side="left", padx=(0, 6))
        if any(s != skill for s in known):
            self.link_from.pack(fill="x", pady=(0, 8), after=self.links_info)
        if src:
            text = (f"The {skill} links of '{src['name']}' are not known. Click the cells to enter them, or start "
                    "from another skill and change what is different." if missing else
                    f"Links of '{src['name']}' for {skill}. Wrong? Click a cell to change it: none, Same, Opp.")
            self.link_replace_btn.configure(text=f"💾  Save {skill} links to '{src['name'][:24]}'" if missing
                                            else f"💾  Replace '{src['name'][:34]}'")
            self.link_replace_btn.pack(fill="x", pady=2, before=self.link_new_btn)
            self.edit_btn.pack(side="left", padx=10)
        else:
            text = (f"Your own links for {skill}. Row = the gate you slide, column = the gate that moves with it. "
                    "Click a cell to change it: none, Same, Opp.")
            self.link_replace_btn.pack_forget()
            self.edit_btn.pack_forget()
        if self.link_dirty:
            text = "✎ Edited, not saved.  " + text
        self.links_info.configure(text=text, text_color=C["gold"] if self.link_dirty else C["muted"])
        self.link_reset_btn.configure(text="↺  Reset to the stored links" if src else "↺  Clear links")

    def _show_skill_warning(self, lock: dict | None, skill: str, known: list[str]):
        if lock is None:
            self.skill_warn.pack_forget()
            return
        self.skill_warn_text.configure(
            text=f"⚠  We don't have the {skill} links for '{lock['name']}'. Known for: {', '.join(known)}.\n"
                 f"You can solve it with another skill level, but the game uses fewer links at higher skills, so that "
                 f"solution may not work if your character is {skill}.")
        self.skill_warn_enter.pack_forget()
        for s, btn in self.skill_warn_btns.items():
            btn.pack_forget()
            if s in known:
                btn.pack(side="left", padx=(0, 8))
        self.skill_warn_enter.configure(text=f"Enter the {skill} links")
        self.skill_warn_enter.pack(side="left")
        self.skill_warn.pack(fill="x", padx=8, pady=(8, 0), before=self.pin_area)

    def _switch_skill(self, skill: str):
        self.skill_seg.set(skill)
        self._on_skill(skill)

    def _show_links_panel(self):
        self.use_links.set(True)
        self._on_links_toggle()

    def _links_start_from(self, skill: str):
        """Fill the links panel with another skill's links, to be corrected by hand."""
        if self.link_dirty and not messagebox.askyesno(
                "Start from another skill", f"Replace the links on screen with a copy of the {skill} links?"):
            return
        self._set_links(self.link_source, lock_db.matrix_for_skill(self.link_source, skill), dirty=True)
        self._drop_solution(f"Links copied from {skill}. Change what is different at {self.settings.skill}, "
                            "then press Find & Solve.")

    def _on_links_edit(self, _m):
        if not self.link_dirty:
            self.link_dirty = True
            self._update_links_info()
        self._drop_solution("Links changed - press Find & Solve.")   # Execute must not use old links

    def _reset_links(self):
        src = self.link_source
        self._set_links(src, lock_db.matrix_for_skill(src, self.settings.skill) if src else None)
        self._drop_solution("Links reset - press Find & Solve.")

    def _links_as_lock(self, name: str) -> dict | None:
        """The pins and links on screen as an unsaved lock, or None (with a message) if incomplete."""
        pins = self._read_pins()
        if pins is None:
            return None
        if self.link_matrix.matrix is None:
            self._set_status("No links set yet - click the cells in the gate links panel. If every gate moves "
                             "alone, click one cell three times.", C["red"])
            return None
        return lock_db.validate_lock({
            "id": "custom-links", "name": name, "gates": self.gates, "start_positions": pins[0],
            "target_positions": pins[1],
            "interactions": {self.settings.skill: copy.deepcopy(self.link_matrix.matrix)}})

    def _solve_with_links(self):
        lock = self._links_as_lock("Your links")
        if lock is None:
            return
        self.add_btn.pack_forget()
        self.matches, self.match_labels = [lock], ["Your links (not from the database)"]
        self.match_menu.configure(values=self.match_labels, state="disabled")
        self.match_menu.set(self.match_labels[0])
        self._solve_lock(lock, keep_links=True)

    def _save_links(self, replace: bool):
        src, skill = self.link_source, self.settings.skill
        lock = self._links_as_lock(src["name"] if replace and src else "New lock")
        if lock is None:
            return
        if replace and src:
            raw = copy.deepcopy(src)
            raw["interactions"][skill] = copy.deepcopy(self.link_matrix.matrix)
            if not self.db_tab.confirm_copies(raw["interactions"]):
                return
            raw["start_positions"], raw["target_positions"] = lock["start_positions"], lock.get("target_positions")
            saved = self.db_tab.save_lock(lock_db.validate_lock(raw), src["id"])
        else:
            name = (ctk.CTkInputDialog(text="Name for the new lock:", title="Save as new lock").get_input()
                    or "").strip()
            if not name:
                return
            lock["name"] = name
            saved = self.db_tab.save_lock(lock)
        if saved is None:
            return
        self.db_tab.refresh_details()
        self._flash = f"✔ Saved '{saved['name']}' to the database."
        self._find_and_solve(prefer=saved, from_db=True)

    # pins ----------------------------------------------------------------
    def _read_pins(self):
        """(start, target) from the pin grid, or None (with a message) if incomplete."""
        start = self.grid_pins.get_start()
        if None in start:
            missing = ", ".join(str(i + 1) for i, p in enumerate(start) if p is None)
            self._set_status(f"Pick a hole for gate(s) {missing} (Gate 1 is the bottom row).", C["red"])
            return None
        target = None
        if self.use_target.get():
            target = self.grid_pins.get_target()
            if None in target:
                self._set_status("Target pins are switched on - pick one for every gate (or untick the box).",
                                 C["red"])
                return None
        return start, target

    def _on_pins_changed(self):
        if self.link_source is not None:          # these links belong to the lock that no longer matches
            self._set_links(None, None)
        self._invalidate_solution()
        self.refresh_candidates()

    def _clear_positions(self):
        self.grid_pins.clear()
        self._set_links(None, None)
        self._invalidate_solution()
        self.refresh_candidates()

    def _on_gate_count(self, value):
        self.gates = int(value)
        self.grid_pins.set_gates(self.gates)
        self._set_links(None, None)
        self._invalidate_solution()
        self.refresh_candidates()

    def _on_target_toggle(self):
        self.grid_pins.set_show_target(self.use_target.get())
        self._place_candidates()
        self._on_pins_changed()

    def _on_skill(self, value):
        self.settings.skill = value
        save_settings(SETTINGS_PATH, self.settings)
        if self.current_lock is not None:
            self._solve_lock(self.current_lock, value)
        else:
            self._update_links_info()
        self.db_tab.refresh_details()

    def _on_sol_tab(self):
        self.settings.view_mode = "keys" if self.sol_tabs.get() == TAB_KEYS else "gates"
        save_settings(SETTINGS_PATH, self.settings)

    def _invalidate_solution(self):
        if self.current_lock is None and self.solution is None:
            return
        if self.solve_cancel:
            self.solve_cancel.set()
        self.solve_token += 1
        self.current_lock = None
        self._shown = None
        self.match_menu.configure(values=["—"], state="disabled")
        self.match_menu.set("—")
        self.add_btn.pack_forget()
        self._set_status("")
        self._reset_solution("Pins changed - press Find & Solve.")

    def _drop_solution(self, message: str):
        """Forget the shown solution (and any solve still running) but keep the matched lock."""
        if self.solve_cancel:
            self.solve_cancel.set()
        self.solve_token += 1
        self._shown = None
        self._set_status(message)
        self._reset_solution(message)

    # ---------------------------------------------------------- solve logic
    def _set_status(self, text, color=None):
        self.solve_status.configure(text=text, text_color=color or C["muted"])

    def _set_solution_text(self, text, tab: str | None = None):
        """Write text into one solution tab, or into both when tab is None."""
        for name, box in self.boxes.items():
            if tab is None or tab == name:
                box.configure(state="normal")
                box.delete("1.0", "end")
                box.insert("1.0", text)
                box.configure(state="disabled")

    def _reset_solution(self, message=""):
        self.solution = None
        self.exec_btn.configure(state="disabled")
        if message:
            self._set_solution_text(message)

    def _find_and_solve(self, prefer: dict | None = None, from_db: bool = False):
        if self.link_dirty and prefer is None and not from_db:
            self._solve_with_links()              # links set by hand win over the database
            return
        n = self.gates
        self.add_btn.pack_forget()
        pins = self._read_pins()
        if pins is None:
            return
        start, target = pins
        self.matches = lock_db.find_matches(self.db, n, start, target)
        if prefer is not None:
            self.matches.sort(key=lambda l: l["id"] != prefer["id"])
        if not self.matches:
            self.current_lock = None
            self.match_menu.configure(values=["— no match —"], state="disabled")
            self.match_menu.set("— no match —")
            self.add_btn.pack(side="left", padx=10)
            self._set_links(None, None)
            self._set_status(f"No {n}-gate lock with these pins is in the database. Tick 'Set gate links' to enter "
                             "its links and solve it here, or add it to the database.", C["gold"])
            self._reset_solution("No matching lock.")
            return
        labels, seen = [], {}
        for lock in self.matches:
            label = lock_db.describe(lock)
            seen[label] = seen.get(label, 0) + 1
            labels.append(label if seen[label] == 1 else f"{label} (#{seen[label]})")
        self.match_labels = labels
        self.match_menu.configure(values=labels, state="normal" if len(labels) > 1 else "disabled")
        self.match_menu.set(labels[0])
        self._solve_lock(self.matches[0])
        if len(labels) > 1:
            self.after(50, lambda: self._set_status(
                f"{len(labels)} locks share these pins - pick the right one in 'Matched lock'. "
                + self.solve_status.cget("text"), C["gold"]))

    def _on_match_selected(self, label):
        if label in self.match_labels:
            self._solve_lock(self.matches[self.match_labels.index(label)])

    def _solve_lock(self, lock: dict, skill: str | None = None, keep_links: bool = False):
        skill = skill or self.settings.skill
        self.current_lock = lock
        self.current_skill = skill
        matrix = lock_db.matrix_for_skill(lock, skill)
        if not keep_links:                        # show this lock's links in the links panel
            stored = any(l is lock for l in self.db["locks"])
            self._set_links(lock if stored else None, matrix, dirty=not stored and matrix is not None)
        if matrix is None:
            self._set_status(f"⚠ No {skill} links for '{lock['name']}' - see below.", C["gold"])
            self._reset_solution("No links for this skill level.")
            return
        if self.solve_cancel:
            self.solve_cancel.set()
        cancel = threading.Event()
        self.solve_cancel = cancel
        self.solve_token += 1
        token = self.solve_token
        target = lock_db.effective_target(lock)
        sel0 = self.settings.start_selection(lock["gates"])
        boundary = self.settings.boundary
        self._reset_solution("Solving…")
        self._set_status(f"Solving '{lock['name']}' ({skill})…")

        def work():
            try:
                sol = solve(lock["start_positions"], target, matrix, lock_db.HOLES, sel0, boundary, cancel)
                self.events.put(("solved", token, lock, skill, sol))
            except SolverCancelled:
                pass
            except Exception as e:
                self.events.put(("solve_error", token, str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _show_solution(self, lock, skill, sol):
        self._shown = (lock, skill, sol)
        if sol is None:
            self._reset_solution("No solution: these links cannot reach the target from the start. "
                                 "Re-check the links stored for this skill level.")
            self._set_status(((self._flash + "  But it") if self._flash else "This lock")
                             + " cannot be solved with these links - check them.", C["red"])
            self._flash = None
            return
        self.solution = sol
        if not sol.actions:
            self._set_solution_text("Already solved - every pin is in place.")
            self._set_status("Nothing to do.", C["green_hover"])
            self.exec_btn.configure(state="disabled")
            return
        ks = self.settings.key_settings()
        steps = group_steps(sol)
        runs = build_key_runs(sol.actions, ks)
        summary = (f"{sol.key_count} key presses  =  {sol.slide_count} slides + {sol.switch_count} gate switches"
                   f"   ·   skill: {skill}")
        start_note = ("After Reset the selection is on Gate 1." if ks.use_reset
                      else f"Selection starts on Gate {sol.start_selection + 1}.")

        # --- tab 1: by gate -------------------------------------------------------------
        lines = [summary, "", "Slide each gate this many times (Gate 1 = bottom):", ""]
        for i, st in enumerate(steps, 1):
            d = slide_label(st.pin_delta, ks.invert_slide)
            key = (ks.left if d == "Left" else ks.right).upper()
            lines.append(f"  {i:>2}.  Gate {st.gate}:  {d} ×{st.count:<2}  [{key}]"
                         f"        pins after: {pins_text(st.state_after)}")
        self._set_solution_text("\n".join(lines), TAB_GATES)

        # --- tab 2: key presses ---------------------------------------------------------
        lines = [summary, start_note, "", "What Execute sends:", "", "  " + format_key_runs(runs), ""]
        idx = 0
        for i, r in enumerate(runs, 1):
            text = r.label if r.count == 1 else f"{r.label} ×{r.count}"
            if r.label == "Reset":
                tail = "lock back to its start"
            else:
                idx += r.count
                tail = f"pins after: {pins_text(sol.states[idx])}"
            lines.append(f"  {i:>2}.  {text:<10} [{r.key.upper()}]        {tail}")
        self._set_solution_text("\n".join(lines), TAB_KEYS)

        if lock.get("doubt"):
            self._set_status(f"⚠ {summary.split('   ·')[0]}.  Other lock catalogs describe this lock differently - "
                             "compare the pins with the game before executing.", C["gold"])
        else:
            self._set_status(f"✔ Solved:  {summary.split('   ·')[0]}", C["green_hover"])
        if self._flash:
            self._set_status(f"{self._flash}   {summary.split('   ·')[0]}", C["green_hover"])
            self._flash = None
        self.exec_btn.configure(state="normal" if self.player is None else "disabled")

    # ------------------------------------- entry points used by the DB tab
    def solve_with_lock(self, lock: dict):
        """Load a database lock into the Solve tab and solve it."""
        self._load_into_solve_tab(lock)
        self.refresh_candidates()
        self._find_and_solve(prefer=lock)

    def test_solve_lock(self, lock: dict, skill: str):
        """Solve a lock that is not saved (editor preview)."""
        self._load_into_solve_tab(lock)
        self.refresh_candidates()
        self.match_labels = [lock["name"]]
        self.matches = [lock]
        self.match_menu.configure(values=[lock["name"]], state="disabled")
        self.match_menu.set(lock["name"])
        self.add_btn.pack_forget()
        self._solve_lock(lock, skill)

    def _load_into_solve_tab(self, lock: dict):
        self.gates = lock["gates"]
        self.gate_seg.set(str(self.gates))
        self.use_target.set(bool(lock.get("target_positions")))
        self.grid_pins.gates = self.gates
        self.grid_pins.show_target = bool(lock.get("target_positions"))
        self.grid_pins.set_values(lock["start_positions"], lock.get("target_positions"))
        self._place_candidates()
        self.tabs.set("Solve")

    def _edit_current(self):
        """Open the chosen lock in the editor, including links changed here but not saved yet."""
        src = self.link_source
        lock = next((l for l in self.db["locks"] if src and l["id"] == src["id"]), None)
        if lock is None:
            self._set_status("This lock is no longer in the database.", C["red"])
            return
        links = self.link_matrix.matrix if self.link_dirty else None
        self.tabs.set("Lock Database")
        self.db_tab.edit_from_solve(lock, self.settings.skill, links)

    def db_changed(self):
        """A lock was saved, deleted or imported: never keep a solution for an outdated lock."""
        src = self.link_source
        if src is not None and not any(l is src for l in self.db["locks"]):
            self._set_links(None, None)
            self._invalidate_solution()
            self._set_status("This lock was changed in the database - press Find & Solve.", C["gold"])
        self.refresh_candidates()

    def _new_lock_from_solve(self):
        n = self.gates
        start = self.grid_pins.get_start()
        target = self.grid_pins.get_target() if self.use_target.get() else None
        self.tabs.set("Lock Database")
        self.db_tab.start_new_lock(n, [p for p in start if p], target if target and None not in target else None,
                                   links=self.link_matrix.matrix if self.link_dirty else None)

    # ----------------------------------------------------------- execution
    def _commit_delay(self) -> bool:
        """Save the delay typed on the Solve tab. An invalid value is replaced by the last saved one."""
        text = self.delay_var.get().strip()
        ok = text.isdecimal() and int(text) <= MAX_DELAY_MS
        if ok:
            if int(text) != self.settings.between_keys_ms:
                self.settings.between_keys_ms = int(text)
                save_settings(SETTINGS_PATH, self.settings)
        else:
            self._set_status(f"Delay between keys must be a whole number from 0 to {MAX_DELAY_MS} ms.", C["red"])
        self.delay_var.set(str(self.settings.between_keys_ms))
        return ok

    def _on_skip_reset(self):
        self.settings.use_reset = not self.skip_reset_var.get()
        errors = self.settings.validate()
        if errors:                                   # e.g. the Reset key clashes with another key
            self.settings.use_reset = False
            self.skip_reset_var.set(True)
            self._set_status(errors[0] + " Change it in Keys & Delays.", C["red"])
            return
        save_settings(SETTINGS_PATH, self.settings)
        if self.solution is not None:                # the key plan changes, so show it again
            self._solve_lock(self.current_lock, self.current_skill, keep_links=True)

    def _execute(self):
        if self.player is not None or not self.solution or not self.solution.actions:
            return
        if not self._commit_delay():     # clicking a button doesn't leave the entry, so read it here
            return
        if not IS_WINDOWS:
            messagebox.showerror("Windows only", "Key playback uses the Windows SendInput API.")
            return
        keys = build_key_plan(self.solution.actions, self.settings.key_settings())
        cfg = self.settings.playback_config()
        win = find_game_window(self.settings.window_keywords)
        if win is None:
            if not messagebox.askyesno(
                    "Game window not found",
                    "No window matching " + ", ".join(self.settings.window_keywords) + " was found.\n\n"
                    f"Start a {cfg.countdown_s}s countdown so you can switch to the game manually?\n"
                    "(Focus cannot be verified in this mode.)"):
                return
        else:
            warning = privilege_warning(win)
            if warning and not messagebox.askyesno("Permission problem", warning + "\n\nTry anyway?"):
                return
        q = self.events
        self.player = KeyPlayer(
            keys, cfg, win,
            on_status=lambda m: q.put(("exec_status", m)),
            on_progress=lambda i, n: q.put(("exec_progress", i, n)),
            on_done=lambda ok, m: q.put(("exec_done", ok, m)))
        self.exec_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress.set(0)
        self.exec_status.configure(text="Starting…", text_color=C["muted"])
        self.player.start()

    def _stop_playback(self):
        if self.player:
            self.player.stop()

    # -------------------------------------------------------------- polling
    def _poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "solved" and ev[1] == self.solve_token:
                    self._show_solution(ev[2], ev[3], ev[4])
                elif kind == "solve_error" and ev[1] == self.solve_token:
                    self._reset_solution(f"Solver error: {ev[2]}")
                    self._set_status(ev[2], C["red"])
                elif kind == "exec_status":
                    self.exec_status.configure(text=ev[1], text_color=C["muted"])
                elif kind == "exec_progress":
                    self.progress.set(ev[1] / max(ev[2], 1))
                    self.exec_status.configure(text=f"Key {ev[1]}/{ev[2]}…")
                elif kind == "exec_done":
                    self.player = None
                    self.stop_btn.configure(state="disabled")
                    self.exec_btn.configure(state="normal" if self.solution and self.solution.actions
                                            else "disabled")
                    self.exec_status.configure(text=ev[2], text_color=C["green_hover"] if ev[1] else C["red"])
                    if ev[1]:
                        self.progress.set(1)
        except queue.Empty:
            pass
        self.after(30, self._poll_events)

    def _poll_window(self):
        if not IS_WINDOWS:
            self.win_status.configure(text="● Auto-play: Windows only", text_color=C["muted"])
            return
        try:
            self.game = find_game_window(self.settings.window_keywords)
        except Exception:
            self.game = None
        if self.game:
            title = self.game.title.strip()
            title = title if len(title) <= 32 else title[:30] + "…"
            self.win_status.configure(text=f"● Game Found: {title}", text_color=C["green_hover"])
        else:
            self.win_status.configure(text="● Game Not Running", text_color=C["red_hover"])
        self.after(2000, self._poll_window)

    def _on_close(self):
        if self.player:
            self.player.stop()
        if self.solve_cancel:
            self.solve_cancel.set()
        self._commit_delay()
        save_settings(SETTINGS_PATH, self.settings)
        self.destroy()

    # ------------------------------------------------------------- settings
    def _open_settings(self):
        self._commit_delay()
        SettingsDialog(self)

    def apply_settings(self, new: Settings):
        new.skill = self.settings.skill
        self.settings = new
        self.delay_var.set(str(new.between_keys_ms))
        self.skip_reset_var.set(not new.use_reset)
        save_settings(SETTINGS_PATH, new)
        if self.current_lock is not None:
            self._solve_lock(self.current_lock, self.current_skill)


def main():
    if IS_WINDOWS:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("G1R.LockpickHelper")
        except Exception:
            pass
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
