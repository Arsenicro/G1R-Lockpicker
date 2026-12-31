"""The Lock Database tab: find a lock -> use it to solve; fill / edit the database."""

from __future__ import annotations

import copy
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

import lock_db
from lock_db import SKILLS
from ui_common import C, LinkMatrix, PinGrid, PinView, parse_pins_query, pins_text, px_font, ui_scale

MARK_FILTER = ["All locks", "⚠ Uncertain", "≈ Similar"]
SIMILAR_SHOWN = 6
GATE_FILTER = ["All", "4", "5", "6", "7"]


def short(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


class LockDatabaseTab(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color=C["panel"])
        self.app = app
        self.selected_id: str | None = None
        self._search_job = None
        self._visible = None
        self._list_msg = False

        # editor state
        self.ed_id: str | None = None
        self.ed_from_solve = False           # opened from the Solve tab: Save / Cancel go back there
        self.ed_gates = 4
        self.ed_skill = SKILLS[0]
        self.ed_matrices: dict[str, list[list[int]] | None] = {}

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_left()
        self.right = ctk.CTkFrame(self, fg_color=C["panel2"], corner_radius=10)
        self.right.grid(row=0, column=1, sticky="nsew", pady=4)
        self.welcome = self._build_welcome()
        self.details = self._build_details()
        self.editor = self._build_editor()
        self.refresh_list()
        self._show(self.welcome)

    # =================================================================== left
    def _build_left(self):
        a = self.app
        left = ctk.CTkFrame(self, fg_color=C["panel2"], corner_radius=10, width=500)
        left.grid(row=0, column=0, sticky="nsw", padx=(4, 8), pady=4)
        left.grid_propagate(False)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(left, text="Find a lock", font=a.f_h, text_color=C["gold"]).grid(
            row=0, column=0, sticky="w", padx=14, pady=(12, 0))
        ctk.CTkLabel(left, text="Type a name or place, or the pins you see (Gate 1 first), e.g.  +3 +3 +2 -3",
                     font=a.f_small, text_color=C["muted"], wraplength=400, justify="left").grid(
            row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self.search_var = ctk.StringVar()
        self.search_var.trace_add("write", self._on_search)
        ctk.CTkEntry(left, textvariable=self.search_var, height=36, font=a.f_body,
                     placeholder_text="Search…").grid(row=2, column=0, sticky="ew", padx=12)

        flt = ctk.CTkFrame(left, fg_color="transparent")
        flt.grid(row=3, column=0, sticky="ew", padx=12, pady=8)
        ctk.CTkLabel(flt, text="Gates", font=a.f_small, text_color=C["muted"]).pack(side="left", padx=(2, 6))
        self.gate_filter = ctk.CTkSegmentedButton(flt, values=GATE_FILTER, command=lambda _v: self.refresh_list(),
                                                  font=a.f_small, width=200, selected_color=C["gold_dim"],
                                                  selected_hover_color=C["gold"])
        self.gate_filter.set("All")
        self.gate_filter.pack(side="left")
        self.mark_filter = ctk.CTkOptionMenu(flt, values=MARK_FILTER, command=lambda _v: self.refresh_list(),
                                             width=118, height=28, font=a.f_small, fg_color=C["panel"],
                                             button_color=C["border"], button_hover_color=C["gold_dim"])
        self.mark_filter.pack(side="left", padx=8)
        self.count_label = ctk.CTkLabel(flt, text="", font=a.f_small, text_color=C["muted"])
        self.count_label.pack(side="right", padx=4)

        # A real Treeview is used instead of one button per lock: it stays instant with hundreds of rows.
        style, k = ttk.Style(self), ui_scale(self)
        style.theme_use("clam")
        style.configure("Locks.Treeview", bordercolor=C["bg"], lightcolor=C["bg"], darkcolor=C["bg"],
                        background=C["bg"], fieldbackground=C["bg"], foreground=C["text"],
                        rowheight=round(28 * k), borderwidth=0, font=px_font(self, 14))
        style.configure("Locks.Treeview.Heading", background=C["panel"], foreground=C["muted"],
                        font=px_font(self, 13, "bold"), borderwidth=0, relief="flat")
        style.map("Locks.Treeview", background=[("selected", C["gold_dim"])],
                  foreground=[("selected", "#fff8e6")])
        style.map("Locks.Treeview.Heading", background=[("active", C["panel"])])
        holder = ctk.CTkFrame(left, fg_color=C["bg"], corner_radius=6)
        holder.grid(row=4, column=0, sticky="nsew", padx=12, pady=(0, 8))
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(holder, columns=("name", "gates", "pins"), show="headings",
                                 selectmode="browse", style="Locks.Treeview")
        self.tree.heading("name", text="Lock", anchor="w")
        self.tree.heading("gates", text="Gates", anchor="center")
        self.tree.heading("pins", text="Pins (Gate 1 first)", anchor="w")
        self.tree.column("name", width=round(230 * k), minwidth=120, anchor="w", stretch=True)
        self.tree.column("gates", width=round(52 * k), minwidth=44, anchor="center", stretch=False)
        self.tree.column("pins", width=round(170 * k), minwidth=80, anchor="w", stretch=False)
        bar = ctk.CTkScrollbar(holder, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=4)
        bar.grid(row=0, column=1, sticky="ns", pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.tag_configure("doubt", foreground="#e0b93a")

        ctk.CTkLabel(left, text="Fill the database", font=a.f_h, text_color=C["gold"]).grid(
            row=5, column=0, sticky="w", padx=14, pady=(2, 4))
        box = ctk.CTkFrame(left, fg_color="transparent")
        box.grid(row=6, column=0, sticky="ew", padx=12, pady=(0, 6))
        box.grid_columnconfigure((0, 1), weight=1)
        sec = dict(fg_color=C["panel"], hover_color=C["border"], height=32, font=a.f_small)
        ctk.CTkButton(box, text="＋  Add a new lock", height=38, font=a.f_body, fg_color=C["gold_dim"],
                      hover_color=C["gold"], command=lambda: self.start_new_lock()).grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        ctk.CTkButton(box, text="🌐  Download community locks", command=self.update_community, **sec).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=2)
        ctk.CTkButton(box, text="Import JSON file…", command=self.import_json, **sec).grid(
            row=2, column=0, sticky="ew", padx=(0, 2), pady=2)
        ctk.CTkButton(box, text="Export JSON…", command=self.export_json, **sec).grid(
            row=2, column=1, sticky="ew", padx=(2, 0), pady=2)
        ctk.CTkButton(box, text="Paste unlockmyloot code…", command=self.import_uml_code, **sec).grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=2)
        self.msg = ctk.CTkLabel(left, text="", font=a.f_small, text_color=C["muted"], wraplength=400,
                                justify="left")
        self.msg.grid(row=7, column=0, sticky="w", padx=14, pady=(0, 8))

    def say(self, text: str, color: str | None = None):
        self.msg.configure(text=text, text_color=color or C["muted"])

    def _on_search(self, *_):
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(120, self.refresh_list)

    @staticmethod
    def _norm(text: str) -> str:
        """Lower-case; punctuation (' , - ( ) …) becomes spaces so "Cor Kalom's" matches "kalom"."""
        return "".join(ch if ch.isalnum() or ch in "+-" else " " for ch in text.lower())

    def _haystack(self, lock: dict) -> tuple[str, str]:
        name = self._norm(lock["name"])
        rest = self._norm(" ".join([lock.get("location", ""), lock.get("notes", ""),
                                    pins_text(lock["start_positions"])]))
        return name, rest

    def refresh_list(self):
        self._search_job = None
        q = self._norm(self.search_var.get()).strip()
        raw = self.search_var.get().strip().lower()
        pins = parse_pins_query(raw) if raw else None
        gates, mark = self.gate_filter.get(), self.mark_filter.get()
        similar = self.app.similar
        words = q.split()
        total = len(self.app.db["locks"])
        scored = []
        for lock in self.app.db["locks"]:
            if gates != "All" and lock["gates"] != int(gates):
                continue
            if mark == MARK_FILTER[1] and not lock.get("doubt") or mark == MARK_FILTER[2] and lock["id"] not in similar:
                continue
            rank = 0
            if pins:
                if lock["start_positions"][:len(pins)] != pins:
                    continue
            elif words:
                name, rest = self._haystack(lock)
                full = name + " " + rest
                if not all(w in full for w in words):
                    continue
                rank = 0 if all(w in name for w in words) else 1     # name matches first
            scored.append((rank, lock["name"].lower(), lock["gates"], lock))
        scored.sort(key=lambda t: t[:3])
        hits = [t[3] for t in scored]

        self.tree.delete(*self.tree.get_children())
        for lock in hits:
            warn = ("⚠ " if lock.get("doubt") else "") + ("≈ " if lock["id"] in similar else "")
            self.tree.insert("", "end", iid=lock["id"], tags=("doubt",) if lock.get("doubt") else (),
                             values=(warn + lock["name"], lock["gates"], pins_text(lock["start_positions"])))
        self.count_label.configure(text=("empty" if not total else f"{len(hits)} of {total}"))
        if self.selected_id and self.tree.exists(self.selected_id):
            self.tree.selection_set(self.selected_id)
            self.tree.see(self.selected_id)
        if not total:
            self.say("The database is empty. Use 'Download community locks' or 'Add a new lock'.", C["gold"])
            self._list_msg = True
        elif not hits:
            self.say("No lock matches. Try fewer words, another gate filter, or add it yourself.", C["gold"])
            self._list_msg = True
        elif self._list_msg:
            self.say("")
            self._list_msg = False

    def _on_tree_select(self, _event=None):
        # Tk delivers this event later, also for selections made by our own code (after a search or a
        # save). Those are already on screen: rebuilding the panel for them caused the lag.
        sel = self.tree.selection()
        if sel and sel[0] != self.selected_id:
            lock = self._find(sel[0])
            if lock:
                self.select(lock)

    # ================================================================== right
    def _show(self, frame):
        if self._visible is frame:
            return
        self._visible = frame
        for f in (self.welcome, self.details, self.editor):
            f.pack_forget()
        frame.pack(fill="both", expand=True, padx=2, pady=2)

    def _find(self, lock_id):
        return next((l for l in self.app.db["locks"] if l["id"] == lock_id), None)

    # ---- welcome -----------------------------------------------------------
    def _build_welcome(self):
        a = self.app
        f = ctk.CTkScrollableFrame(self.right, fg_color="transparent")
        ctk.CTkLabel(f, text="Lock Database", font=a.f_title, text_color=C["gold"]).pack(
            anchor="w", padx=18, pady=(14, 2))
        ctk.CTkLabel(f, text="Every lock you have saved lives here, in locks_db.json. Once a lock is in the "
                     "database you never have to type its links again.", font=a.f_body, text_color=C["muted"],
                     wraplength=480, justify="left").pack(anchor="w", padx=18)

        def block(num, title, lines):
            card = ctk.CTkFrame(f, fg_color=C["panel"], corner_radius=10)
            card.pack(fill="x", padx=16, pady=8)
            ctk.CTkLabel(card, text=f"{num}   {title}", font=a.f_h, text_color=C["gold"]).pack(
                anchor="w", padx=14, pady=(10, 2))
            for line in lines:
                ctk.CTkLabel(card, text=line, font=a.f_body, wraplength=480, justify="left",
                             anchor="w").pack(anchor="w", padx=14, pady=1)
            ctk.CTkFrame(card, height=6, fg_color="transparent").pack()
            return card

        block("A", "Use a lock to solve", [
            "1.  Search on the left (name, place, or the pins you see).",
            "2.  Click a lock in the list.",
            "3.  Press  ▶ Solve with this lock  - the Solve tab opens with the answer."])
        card = block("B", "Fill the database - pick one", [
            "•  Download community locks: about 450 ready-made locks (Unskilled links), one click.",
            "•  Import JSON file: a lock file someone shared with you.",
            "•  Paste unlockmyloot code: a code like  LagFFgA  from unlockmyloot.com.",
            "•  Add a new lock: enter one yourself (name, pins, links). Saved once, kept for good."])
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(anchor="w", padx=14, pady=(0, 12))
        ctk.CTkButton(row, text="🌐  Download community locks", height=38, font=a.f_body, fg_color=C["gold_dim"],
                      hover_color=C["gold"], command=self.update_community).pack(side="left", padx=(0, 8))
        ctk.CTkButton(row, text="＋  Add a new lock", height=38, font=a.f_body, fg_color=C["panel2"],
                      hover_color=C["border"], command=lambda: self.start_new_lock()).pack(side="left")
        block("C", "Good to know", [
            "•  ⚠ next to a lock means other catalogs disagree about it - compare the pins with the game.",
            "•  ≈ means another lock has the same pins or nearly the same name. It may be the same lock.",
            "•  Gate 1 is the bottom plate. Pin numbers: -3 far left, 0 centre (open), +3 far right.",
            "•  A lock has fewer links at Trained and Master. Skills nobody has recorded are shown as not known."])
        return f

    # ---- details -----------------------------------------------------------
    def _build_details(self):
        a = self.app
        f = ctk.CTkScrollableFrame(self.right, fg_color="transparent")
        self.d_name = ctk.CTkLabel(f, text="", font=a.f_title, text_color=C["gold"], wraplength=480,
                                   justify="left", anchor="w")
        self.d_name.pack(anchor="w", padx=18, pady=(14, 0), fill="x")
        self.d_sub = ctk.CTkLabel(f, text="", font=a.f_body, text_color=C["muted"], wraplength=480,
                                  justify="left", anchor="w")
        self.d_sub.pack(anchor="w", padx=18, fill="x")
        self.d_warn = ctk.CTkLabel(f, text="", font=a.f_body, text_color=C["gold"], wraplength=480,
                                   justify="left", anchor="w")
        self.d_warn.pack(anchor="w", padx=18, pady=(4, 0), fill="x")
        self.d_fix = ctk.CTkFrame(f, fg_color=C["panel"], corner_radius=8)
        ctk.CTkButton(self.d_fix, text="🛠  Fix & replace", height=36, font=a.f_body, fg_color=C["gold_dim"],
                      hover_color=C["gold"], command=self._edit_selected).pack(side="left", padx=8, pady=8)
        ctk.CTkButton(self.d_fix, text="✔  It's correct - remove ⚠", height=36, font=a.f_body,
                      fg_color=C["panel2"], hover_color=C["border"], command=self._clear_doubt).pack(
            side="left", padx=(0, 8), pady=8)

        self.d_similar = ctk.CTkFrame(f, fg_color=C["panel"], corner_radius=8)
        self.d_similar_text = ctk.CTkLabel(self.d_similar, text="", font=a.f_small, wraplength=460, justify="left",
                                           anchor="w")
        self.d_similar_text.pack(anchor="w", padx=12, pady=(8, 4), fill="x")
        self.d_similar_menu = ctk.CTkOptionMenu(self.d_similar, values=[""], command=self._open_similar, width=300,
                                                font=a.f_small, fg_color=C["panel2"], button_color=C["border"],
                                                button_hover_color=C["gold_dim"], dynamic_resizing=False)
        self.d_similar_menu.pack(anchor="w", padx=12, pady=(0, 10))
        self._similar_ids: dict[str, str] = {}

        btns = self.d_btns = ctk.CTkFrame(f, fg_color="transparent")
        btns.pack(anchor="w", padx=16, pady=12)
        ctk.CTkButton(btns, text="▶   Solve with this lock", height=46, width=240, font=a.f_h,
                      fg_color=C["green"], hover_color=C["green_hover"],
                      command=self._solve_selected).pack(side="left")
        ctk.CTkButton(btns, text="✎  Edit", height=46, width=90, font=a.f_body, fg_color=C["panel"],
                      hover_color=C["border"], command=self._edit_selected).pack(side="left", padx=8)
        ctk.CTkButton(btns, text="🗑  Delete", height=46, width=100, font=a.f_body, fg_color=C["panel"],
                      hover_color=C["red"], command=self._delete_selected).pack(side="left")

        ctk.CTkLabel(f, text="Starting pins", font=a.f_h).pack(anchor="w", padx=18, pady=(8, 2))
        self.d_diagram = PinView(f)
        self.d_diagram.pack(anchor="w", padx=16, pady=2)
        self.d_target = ctk.CTkLabel(f, text="", font=a.f_small, text_color=C["muted"], anchor="w")
        self.d_target.pack(anchor="w", padx=18)

        self.d_links_title = ctk.CTkLabel(f, text="Links", font=a.f_h)
        self.d_links_title.pack(anchor="w", padx=18, pady=(14, 2))
        self.d_links = ctk.CTkLabel(f, text="", font=a.f_body, wraplength=480, justify="left", anchor="w")
        self.d_links.pack(anchor="w", padx=18, pady=(0, 14), fill="x")
        return f

    def select(self, lock: dict):
        self.selected_id = lock["id"]
        if self.tree.exists(lock["id"]) and self.tree.selection() != (lock["id"],):
            self.tree.selection_set(lock["id"])
            self.tree.see(lock["id"])
        self._fill_details(lock)
        self._show(self.details)

    def refresh_details(self):
        """Called when the skill changes: links depend on it."""
        lock = self._find(self.selected_id) if self.selected_id else None
        if lock and self._visible is self.details:
            self._fill_details(lock)

    def _fill_details(self, lock: dict):
        self.d_name.configure(text=lock["name"])
        sub = [f"{lock['gates']} gates"]
        if lock.get("location"):
            sub.insert(0, lock["location"])
        self.d_sub.configure(text="  ·  ".join(sub) + (f"\n{lock['notes']}" if lock.get("notes") else ""))
        self.d_warn.configure(text="⚠ Other catalogs describe this lock differently - compare the pins with "
                              "the game before you execute." if lock.get("doubt") else "")
        if lock.get("doubt"):
            self.d_fix.pack(anchor="w", padx=16, pady=(6, 0), after=self.d_warn)
        else:
            self.d_fix.pack_forget()
        self._fill_similar(lock)

        n = lock["gates"]
        self.d_diagram.set(lock["start_positions"])
        target = lock_db.effective_target(lock)
        self.d_target.configure(text="Opens when every pin is at 0 (centre)." if not lock.get("target_positions")
                                else f"Opens with pins: {pins_text(target)}  (Gate 1 first)")

        skill = self.app.settings.skill
        self.d_links_title.configure(text=f"Links  ·  skill: {skill}")
        m = lock_db.matrix_for_skill(lock, skill)
        if m is None:
            self.d_links.configure(
                text=f"⚠ The links for {skill} are not known. Known for: {', '.join(lock_db.available_skills(lock))}.\n"
                     "Choose another skill in the top bar, or press Edit to add them.", text_color=C["gold"])
            return
        lines = []
        for i in range(n):
            moved = [f"Gate {j + 1} ({'same' if m[i][j] > 0 else 'opposite'})"
                     for j in range(n) if j != i and m[i][j] != 0]
            lines.append(f"Gate {i + 1}  also moves  " + ", ".join(moved) if moved
                         else f"Gate {i + 1}  moves alone")
        self.d_links.configure(text="When you slide a gate, these other gates move too:\n\n" + "\n".join(lines),
                               text_color=C["text"])

    def _fill_similar(self, lock: dict):
        """List the locks that may be the same one as this lock."""
        found = [(self._find(i), why) for i, why in self.app.similar.get(lock["id"], ())]
        found = [(other, why) for other, why in found if other]
        if not found:
            self.d_similar.pack_forget()
            return
        lines = [f"•  {short(o['name'], 60)}  ({why}{'' if why.startswith('same') else ': ' + pins_text(o['start_positions'])})"
                 for o, why in found[:SIMILAR_SHOWN]]
        if len(found) > SIMILAR_SHOWN:
            lines.append(f"•  and {len(found) - SIMILAR_SHOWN} more")
        self.d_similar_text.configure(text="≈  May be the same lock as:\n" + "\n".join(lines))
        self._similar_ids = {f"{i}. {short(o['name'], 44)}": o["id"] for i, (o, _w) in enumerate(found, 1)}
        self.d_similar_menu.configure(values=list(self._similar_ids))
        self.d_similar_menu.set("Open a similar lock…")
        self.d_similar.pack(anchor="w", padx=16, pady=(8, 0), fill="x", before=self.d_btns)

    def _open_similar(self, label: str):
        lock = self._find(self._similar_ids.get(label))
        if lock:
            self.select(lock)

    def _solve_selected(self):
        lock = self._find(self.selected_id)
        if lock:
            self.app.solve_with_lock(lock)

    def _edit_selected(self):
        lock = self._find(self.selected_id)
        if lock:
            self.load_into_editor(lock)

    def _clear_doubt(self):
        lock = self._find(self.selected_id)
        if not lock:
            return
        lock.pop("doubt", None)
        if self.app.persist_db():
            self.refresh_list()
            self._fill_details(lock)
            self.say(f"'{lock['name']}' marked as correct.", C["green_hover"])

    def _delete_selected(self):
        lock = self._find(self.selected_id)
        if lock and messagebox.askyesno("Delete lock", f"Delete '{lock['name']}' from the database?"):
            lock_db.delete_lock(self.app.db, lock["id"])
            if self.app.persist_db():
                self.selected_id = None
                self.refresh_list()
                self.app.db_changed()
                self._show(self.welcome)
                self.say(f"Deleted '{lock['name']}'.")

    # ---- editor ------------------------------------------------------------
    def _build_editor(self):
        a = self.app
        f = ctk.CTkScrollableFrame(self.right, fg_color="transparent")
        self.ed_title = ctk.CTkLabel(f, text="Add a new lock", font=a.f_title, text_color=C["gold"])
        self.ed_title.pack(anchor="w", padx=18, pady=(14, 0))
        self.ed_banner = ctk.CTkLabel(f, text="⚠ This lock is marked uncertain (other catalogs disagree). Compare "
                                      "the pins and links with the game, correct them, then press Save - that "
                                      "replaces this entry and removes the ⚠.", font=a.f_body,
                                      text_color=C["gold"], wraplength=480, justify="left", anchor="w")
        ctk.CTkLabel(f, text="Fill the 3 steps once. The lock is saved to locks_db.json and found by its pins "
                     "next time.", font=a.f_body, text_color=C["muted"]).pack(anchor="w", padx=18)

        def step(num, title, hint):
            ctk.CTkLabel(f, text=f"{num}   {title}", font=a.f_h, text_color=C["gold"]).pack(
                anchor="w", padx=18, pady=(18, 0))
            ctk.CTkLabel(f, text=hint, font=a.f_small, text_color=C["muted"], wraplength=480,
                         justify="left").pack(anchor="w", padx=18, pady=(0, 6))

        # step 1
        step(1, "Name", "Any name you will recognise. Location and notes are optional.")
        form = ctk.CTkFrame(f, fg_color="transparent")
        form.pack(fill="x", padx=18)
        form.grid_columnconfigure(1, weight=1)
        self.ed_name = ctk.CTkEntry(form, placeholder_text="e.g. Diego's chest", height=34, font=a.f_body)
        self.ed_location = ctk.CTkEntry(form, placeholder_text="e.g. Old Camp", height=34, font=a.f_body)
        self.ed_notes = ctk.CTkEntry(form, placeholder_text="optional", height=34, font=a.f_body)
        for r, (label, w) in enumerate((("Name", self.ed_name), ("Location", self.ed_location),
                                        ("Notes", self.ed_notes))):
            ctk.CTkLabel(form, text=label, width=80, anchor="w", font=a.f_body).grid(row=r, column=0, pady=3)
            w.grid(row=r, column=1, sticky="ew", pady=3)

        # step 2
        step(2, "Gates and pins", "How many gates, and where each pin sits when you first open the lock "
             "(Gate 1 is the bottom plate).")
        g = ctk.CTkFrame(f, fg_color="transparent")
        g.pack(anchor="w", padx=18, pady=(0, 6))
        ctk.CTkLabel(g, text="Gates", font=a.f_body).pack(side="left", padx=(0, 8))
        self.ed_gate_seg = ctk.CTkSegmentedButton(g, values=["4", "5", "6", "7"], command=self._editor_gates,
                                                  font=a.f_body, selected_color=C["gold_dim"],
                                                  selected_hover_color=C["gold"])
        self.ed_gate_seg.set("4")
        self.ed_gate_seg.pack(side="left")
        self.ed_target_on = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(g, text="Lock opens with pins NOT at 0 (rare)", variable=self.ed_target_on,
                        command=lambda: self.ed_grid.set_show_target(self.ed_target_on.get()),
                        font=a.f_small, fg_color=C["gold_dim"], hover_color=C["gold"]).pack(side="left", padx=18)
        self.ed_grid = PinGrid(f, a, gates=4)
        self.ed_grid.pack(anchor="w", padx=16, pady=2)

        # step 3
        step(3, "Links between gates", "In the game, slide each gate and watch which OTHER gates move. "
             "Click a cell to cycle:  —  none  →  Same direction  →  Opposite direction.")
        sk = ctk.CTkFrame(f, fg_color="transparent")
        sk.pack(anchor="w", padx=18, pady=(0, 4))
        ctk.CTkLabel(sk, text="These links are for", font=a.f_body).pack(side="left", padx=(0, 8))
        self.ed_skill_seg = ctk.CTkSegmentedButton(sk, values=list(SKILLS), command=self._editor_skill,
                                                   font=a.f_body, selected_color=C["gold_dim"],
                                                   selected_hover_color=C["gold"])
        self.ed_skill_seg.pack(side="left")
        ctk.CTkLabel(f, text="Only fill in the skill you play with; the others can stay empty. Trained has one link "
                     "fewer than Unskilled, and Master two fewer.",
                     font=a.f_small, text_color=C["muted"], wraplength=480, justify="left").pack(
            anchor="w", padx=18, pady=(0, 6))
        self.ed_state = ctk.CTkLabel(f, text="", font=a.f_small, text_color=C["gold"])
        self.ed_state.pack(anchor="w", padx=18)
        self.ed_matrix = LinkMatrix(f, on_change=self._on_matrix_edit)
        self.ed_matrix.pack(anchor="w", padx=16, pady=6)
        cp = ctk.CTkFrame(f, fg_color="transparent")
        cp.pack(anchor="w", padx=18, pady=(0, 4))
        self.ed_from_btns = {}
        for s in SKILLS:
            self.ed_from_btns[s] = ctk.CTkButton(cp, text=f"Start from {s}", width=140, height=28, font=a.f_small,
                                                 fg_color=C["gold_dim"], hover_color=C["gold"],
                                                 command=lambda s=s: self._editor_start_from(s))
        self.ed_clear_btn = ctk.CTkButton(cp, text="Clear these links", width=130, height=28, fg_color=C["panel"],
                                          hover_color=C["border"], font=a.f_small, command=self._editor_clear)
        self.ed_clear_btn.pack(side="left")

        # actions
        act = ctk.CTkFrame(f, fg_color="transparent")
        act.pack(anchor="w", padx=16, pady=(18, 20))
        ctk.CTkButton(act, text="💾  Save to database", height=42, font=a.f_body, fg_color=C["gold_dim"],
                      hover_color=C["gold"], command=self._editor_save).pack(side="left")
        ctk.CTkButton(act, text="Save & solve", height=42, font=a.f_body, fg_color=C["green"],
                      hover_color=C["green_hover"], command=lambda: self._editor_save(then_solve=True)
                      ).pack(side="left", padx=8)
        ctk.CTkButton(act, text="Try without saving", height=42, font=a.f_body, fg_color=C["panel"],
                      hover_color=C["border"], command=self._editor_try).pack(side="left")
        ctk.CTkButton(act, text="Cancel", height=42, font=a.f_body, fg_color=C["panel"],
                      hover_color=C["border"], command=self._editor_cancel).pack(side="left", padx=8)
        return f

    # editor entry points
    def start_new_lock(self, gates: int | None = None, start=None, target=None, links=None):
        """Open the editor for a new lock, optionally pre-filled (from the Solve tab)."""
        self.ed_id = None
        self.ed_from_solve = False
        self.ed_banner.pack_forget()
        self.ed_title.configure(text="Add a new lock")
        for e in (self.ed_name, self.ed_location, self.ed_notes):
            e.delete(0, "end")
        self.ed_gates = gates or self.app.gates
        self.ed_gate_seg.set(str(self.ed_gates))
        self.ed_target_on.set(bool(target))
        self.ed_grid.gates = self.ed_gates
        self.ed_grid.show_target = bool(target)
        self.ed_grid.start = [None] * 7
        self.ed_grid.target = [None] * 7
        if start:
            self.ed_grid.start = list(start) + [None] * (7 - len(start))
        if target:
            self.ed_grid.target = list(target) + [None] * (7 - len(target))
        self.ed_grid.render()
        self.ed_matrices = dict.fromkeys(SKILLS)
        self.ed_skill = self.app.settings.skill
        self.ed_matrices[self.ed_skill] = copy.deepcopy(links)
        self.ed_skill_seg.set(self.ed_skill)
        self._render_matrix()
        self._show(self.editor)
        self.ed_name.focus_set()

    def load_into_editor(self, lock: dict):
        self.start_new_lock(lock["gates"], lock["start_positions"], lock.get("target_positions"))
        self.ed_id = lock["id"]
        self.ed_title.configure(text=f"Edit: {short(lock['name'], 50)}")
        if lock.get("doubt"):
            self.ed_banner.pack(anchor="w", padx=18, pady=(6, 0), after=self.ed_title)
        self.ed_name.insert(0, lock["name"])
        self.ed_location.insert(0, lock.get("location", ""))
        self.ed_notes.insert(0, lock.get("notes", ""))
        self.ed_matrices = copy.deepcopy(lock["interactions"])
        self._render_matrix()

    def edit_from_solve(self, lock: dict, skill: str, links=None):
        self.select(lock)
        self.load_into_editor(lock)
        self.ed_from_solve = True
        if links is not None:
            self.ed_matrices[skill] = copy.deepcopy(links)
            self.ed_skill = skill
            self.ed_skill_seg.set(skill)
            self._render_matrix()

    def _editor_gates(self, value):
        n = int(value)
        for s, m in self.ed_matrices.items():
            if m is not None:
                self.ed_matrices[s] = [[(m[i][j] if i < len(m) and j < len(m) else 0) if i != j else 1
                                        for j in range(n)] for i in range(n)]
        self.ed_gates = n
        self.ed_grid.set_gates(n)
        self._render_matrix()

    def _editor_skill(self, value):
        self.ed_skill = value
        self._render_matrix()

    def _editor_start_from(self, skill: str):
        """Fill the current skill with another skill's links, to be corrected by hand."""
        if self.ed_matrices[self.ed_skill] is not None and not messagebox.askyesno(
                "Start from another skill", f"Replace the {self.ed_skill} links with a copy of the {skill} links?"):
            return
        self.ed_matrices[self.ed_skill] = copy.deepcopy(self.ed_matrices[skill])
        self._render_matrix()
        self.ed_state.configure(text=f"Copied from {skill}. Now change what is different at {self.ed_skill}.")

    def _editor_clear(self):
        self.ed_matrices[self.ed_skill] = None
        self._render_matrix()

    def _render_matrix(self):
        m = self.ed_matrices.get(self.ed_skill)
        others = [s for s in SKILLS if s != self.ed_skill and self.ed_matrices[s] is not None]
        for s, btn in self.ed_from_btns.items():
            btn.pack_forget()
            if s in others:
                btn.pack(side="left", padx=(0, 8), before=self.ed_clear_btn)
        self.ed_state.configure(text="" if m is not None else f"The {self.ed_skill} links are not known yet. "
                                + ("Click any cell to start, or start from another skill below." if others
                                   else "Click any cell to start."))
        self.ed_matrix.set(self.ed_gates, m)

    def _on_matrix_edit(self, m):
        self.ed_matrices[self.ed_skill] = m
        self.ed_state.configure(text="")

    def _collect(self) -> dict | None:
        n = self.ed_gates
        start = self.ed_grid.get_start()
        if None in start:
            missing = ", ".join(str(i + 1) for i, p in enumerate(start) if p is None)
            messagebox.showerror("Lock", f"Step 2: pick a starting hole for gate(s) {missing}.")
            return None
        target = None
        if self.ed_target_on.get():
            target = self.ed_grid.get_target()
            if None in target:
                messagebox.showerror("Lock", "Step 2: pick a target hole for every gate, or untick the target box.")
                return None
        raw = {
            "id": self.ed_id or lock_db.new_id(self.ed_name.get() or "lock"),
            "name": self.ed_name.get().strip(), "location": self.ed_location.get().strip(),
            "notes": self.ed_notes.get().strip(), "gates": n,
            "start_positions": start, "target_positions": target,
            "interactions": self.ed_matrices,
        }
        if not raw["name"]:
            messagebox.showerror("Lock", "Step 1: give the lock a name.")
            return None
        if not any(self.ed_matrices.values()):
            messagebox.showerror("Lock", "Step 3: enter the links for at least one skill.")
            return None
        if not self.confirm_copies(self.ed_matrices):
            return None
        try:
            return lock_db.validate_lock(raw)
        except lock_db.LockValidationError as e:
            messagebox.showerror("Lock", str(e))
            return None

    @staticmethod
    def confirm_copies(interactions: dict) -> bool:
        """Links copied from another skill but never changed are not saved: ask before dropping them."""
        copies = [(s, lock_db.copied_from(interactions, s)) for s in SKILLS]
        copies = [f"{s} is the same as {src}" for s, src in copies if src]
        return not copies or messagebox.askokcancel(
            "Same links at two skills", f"{' and '.join(copies)}. The game removes links at higher skills, so "
            "that can not be right.\n\nOK: save, with the higher skill as 'not known'.\n"
            "Cancel: go back and change the links.")

    def _editor_save(self, then_solve=False):
        lock = self._collect()
        if lock is None:
            return
        lock = self.save_lock(lock, self.ed_id)
        if lock is None:
            return
        if then_solve or self.ed_from_solve:
            self.selected_id = lock["id"]
            self._fill_details(lock)
            self._show(self.details)
            self.app.solve_with_lock(lock)
        else:
            self.select(lock)

    def save_lock(self, lock: dict, editing_id: str | None = None) -> dict | None:
        """The only way a lock gets saved by hand (editor and Solve tab). Never creates duplicates:
        the same name replaces the existing lock, and matching pins under another name give a warning.
        Returns the saved lock, or None if the user cancelled."""
        db = self.app.db
        old = self._find(editing_id) if editing_id else None
        key = lock_db.name_key(lock["name"])
        drop: list[dict] = []
        separate = False

        namesake = next((l for l in db["locks"] if l is not old and lock_db.name_key(l["name"]) == key), None)
        if namesake:
            if not messagebox.askyesno(
                    "Name already used", f"A lock named '{namesake['name']}' already exists "
                    f"(pins {pins_text(namesake['start_positions'])}).\n\nReplace it with this one?\n\n"
                    "Choose No to go back and use a different name."):
                return None
            drop.append(namesake)

        if old and lock_db.name_key(old["name"]) != key and not lock_db.same_lock(old, lock):
            answer = messagebox.askyesnocancel(
                "Name changed", f"You changed '{old['name']}' and gave it a new name.\n\n"
                "Yes: replace the old lock.\nNo: keep the old lock and save this as a separate one.")
            if answer is None:
                return None
            separate = not answer

        others = [l for l in lock_db.find_matches(db, lock["gates"], lock["start_positions"],
                                                  lock_db.effective_target(lock))
                  if l is not old and l is not namesake]
        exact = [l for l in others if lock_db.same_lock(l, lock)]
        if exact:
            if not messagebox.askyesno(
                    "Duplicate lock", f"This lock is already saved as '{exact[0]['name']}' (same pins and links)."
                    f"\n\nReplace that entry, so only '{lock['name']}' remains?"):
                return None
            drop += exact
        elif others and (old is None or old["start_positions"] != lock["start_positions"]):
            answer = messagebox.askyesnocancel(
                "Same pins", f"'{others[0]['name']}' has the same pins but different links.\n\n"
                "Yes: replace it with this lock.\nNo: keep both.")
            if answer is None:
                return None
            if answer:
                drop.append(others[0])

        lock = copy.deepcopy(lock)
        lock.pop("doubt", None)                      # saved by hand: this is the checked version
        for l in exact:                              # keep links the replaced lock knows for other skills
            lock_db.fill_unknown(lock, l)
        if old and not separate:
            lock["id"] = old["id"]
        elif drop:                                   # take the replaced lock's place
            lock["id"] = drop[0]["id"]
        else:
            lock["id"] = lock_db.new_id(lock["name"])

        before = list(db["locks"])
        for l in drop:
            if l["id"] != lock["id"]:
                lock_db.delete_lock(db, l["id"])
        replaced = lock_db.upsert_lock(db, lock) or bool(drop)
        if not self.app.persist_db():
            db["locks"] = before
            return None
        self.refresh_list()
        self.app.db_changed()
        self.say(f"{'Replaced' if replaced else 'Saved'} '{lock['name']}'.", C["green_hover"])
        return lock

    def _editor_try(self):
        lock = self._collect()
        if lock is None:
            return
        skill = self.ed_skill
        if lock_db.matrix_for_skill(lock, skill) is None:
            messagebox.showinfo("Try", f"Enter the links for {skill} first.")
            return
        lock["name"] += "  (unsaved)"
        self.app.test_solve_lock(lock, skill)

    def _editor_cancel(self):
        if self.ed_from_solve:
            self.ed_from_solve = False
            self.app.tabs.set("Solve")
        lock = self._find(self.selected_id) if self.selected_id else None
        if lock:
            self.select(lock)
        else:
            self._show(self.welcome)

    # ===================================================== database actions
    def _merge(self, importer, title) -> None:
        backup = copy.deepcopy(self.app.db)
        try:
            added, updated, known, errors = importer()
        except (OSError, ValueError) as e:
            self.app.db = backup
            messagebox.showerror(title, f"{e}")
            return
        if (added or updated) and not self.app.persist_db():
            self.app.db = backup
            return
        self.refresh_list()
        self.app.db_changed()
        msg = f"Added {added} new lock(s), updated {updated}, {known} already in the database."
        if errors:
            msg += f"\n\nSkipped {len(errors)} invalid lock(s):\n" + "\n".join(errors[:10])
        self.say(msg.split("\n")[0], C["green_hover"])
        messagebox.showinfo(title, msg)

    def update_community(self):
        if not messagebox.askyesno(
                "Download community locks",
                "Download the community lock database from GitHub (Demetri0/gothic-lockpick, about 450 "
                "locks)?\n\nOnly locks you do not have yet are added; "
                "your existing locks are not changed. The links are for Unskilled."):
            return
        self.app.configure(cursor="watch")
        self.app.update_idletasks()
        try:
            self._merge(lambda: lock_db.import_data(self.app.db, lock_db.fetch_community_db()),
                        "Download community locks")
        finally:
            self.app.configure(cursor="")

    def import_json(self):
        path = filedialog.askopenfilename(title="Import lock JSON", filetypes=[("JSON", "*.json"), ("All", "*.*")])
        if path:
            self._merge(lambda: lock_db.import_file(self.app.db, path), "Import")

    def export_json(self):
        path = filedialog.asksaveasfilename(title="Export locks", defaultextension=".json",
                                            initialfile="gothic_locks_export.json", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            lock_db.export_file(self.app.db, path)
            self.say(f"Exported {len(self.app.db['locks'])} lock(s).", C["green_hover"])
        except OSError as e:
            messagebox.showerror("Export failed", str(e))

    def import_uml_code(self):
        dlg = ctk.CTkInputDialog(title="unlockmyloot code",
                                 text="Paste an unlockmyloot.com lock code or link\n(e.g. LagFFgA):")
        code = dlg.get_input()
        if not code:
            return
        try:
            raw = lock_db.decode_uml_code(code)
        except lock_db.LockValidationError as e:
            messagebox.showerror("unlockmyloot code", str(e))
            return
        same = [l for l in lock_db.find_matches(self.app.db, raw["gates"], raw["start_positions"])
                if raw["interactions"]["Unskilled"] in l["interactions"].values()]
        if same:
            messagebox.showinfo("unlockmyloot code", f"Already in the database as '{same[0]['name']}'.")
            self.select(same[0])
            return
        self.start_new_lock(raw["gates"], raw["start_positions"])
        self.ed_name.insert(0, raw["name"])
        self.ed_matrices.update(raw["interactions"])
        self.ed_skill = "Unskilled"
        self.ed_skill_seg.set("Unskilled")
        self._render_matrix()
        messagebox.showinfo("unlockmyloot code", "Decoded. Give it a proper name, then press Save to database.")
