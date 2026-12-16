#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
srt_translator_gui.py — Παράθυρο για μετάφραση υποτίτλων SRT με AI.

Σύρε το αγγλικό .srt μέσα στο παράθυρο, πάτα «Μετάφραση» και έτοιμο.
Το πρόγραμμα ελέγχει μόνο του το key και το μοντέλο στην εκκίνηση.

Εκκίνηση σε Windows: διπλό κλικ στο SRT_Translator.bat
"""

import os
import queue
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import srt_ai_el as core

import tkinter as tk
from tkinter import filedialog, messagebox

# ------------------------------------------------------------------ εμφάνιση
BG = "#0f141c"
CARD = "#171f2b"
CARD2 = "#1d2736"
TEXT = "#e8eef6"
MUTED = "#93a3b8"
ACCENT = "#2dd4bf"
ACCENT_DARK = "#0d9488"
BLUE = "#38bdf8"
RED = "#f87171"
GREEN = "#4ade80"
BORDER = "#2a3648"
FONT = "Segoe UI"
FONT_FALLBACK = "DejaVu Sans"
APP_VERSION = "6.2"


def pick_font(size, bold=False):
    return (FONT, size, "bold" if bold else "normal")


def rounded_rect(canvas, x1, y1, x2, y2, r, **kw):
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
        x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kw)


class Splash:
    """Οθόνη φόρτωσης: εμφανίζεται αμέσως ώστε ο χρήστης να ξέρει ότι το πρόγραμμα άνοιξε."""

    def __init__(self, root):
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.configure(bg=BG)
        w, h = 440, 250
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        self.win.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
        self.win.attributes("-topmost", True)
        frame = tk.Frame(self.win, bg=BG, highlightbackground=BORDER, highlightthickness=1)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="Μεταφραστής SRT με AI", font=pick_font(17, True),
                 fg=TEXT, bg=BG).pack(pady=(34, 4))
        tk.Label(frame, text="Αγγλικά → Ελληνικά", font=pick_font(10),
                 fg=MUTED, bg=BG).pack()
        self.bar = tk.Canvas(frame, width=320, height=8, bg=CARD2, highlightthickness=0)
        self.bar.pack(pady=(26, 10))
        self.block = self.bar.create_rectangle(0, 0, 90, 8, fill=ACCENT, outline="")
        self.status = tk.Label(frame, text="Φορτώνει...", font=pick_font(10), fg=MUTED, bg=BG)
        self.status.pack()
        self._x = 0
        self._dir = 1
        self._closed = False
        self._animate()
        self.win.update()

    def _animate(self):
        if self._closed:
            return
        self._x += 7 * self._dir
        if self._x >= 230:
            self._dir = -1
        elif self._x <= 0:
            self._dir = 1
        self.bar.coords(self.block, self._x, 0, self._x + 90, 8)
        self.win.after(30, self._animate)

    def set_status(self, text):
        if not self._closed:
            try:
                self.status.configure(text=text)
            except Exception:
                pass

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.win.destroy()
        except Exception:
            pass


class App:
    def __init__(self, root, splash=None):
        self.root = root
        self.splash = splash
        self.root.title(f"Μεταφραστής Υποτίτλων AI — Αγγλικά → Ελληνικά  •  v{APP_VERSION}")
        self.root.geometry("780x680")
        self.root.minsize(680, 580)
        self.root.configure(bg=BG)
        try:
            self.root.tk.call("tk", "scaling", 1.15)
        except Exception:
            pass

        self.in_path = None
        self.cues_count = 0
        self.provider, self.model, self.api_key = core.resolve_settings()
        self.ready = False
        self.running = False
        self.cancel_event = threading.Event()
        self.ui_queue = queue.Queue()
        self.tone = tk.StringVar(value="natural")
        self.out_path = None

        core._LOG_HOOK = lambda msg: self.ui_queue.put(("log", msg))

        self._build_menu()
        self._build_ui()
        self._setup_drag_drop()
        self.root.after(60, self._poll_queue)
        self._startup_check()

    # ------------------------------------------------------------------ μενού
    def _build_menu(self):
        menubar = tk.Menu(self.root, tearoff=0)
        self.root.configure(menu=menubar)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="Άνοιγμα αρχείου .srt...", accelerator="Ctrl+O", command=self._browse)
        m_file.add_separator()
        m_file.add_command(label="Άνοιγμα ελληνικού αρχείου", command=self._open_file)
        m_file.add_command(label="Άνοιγμα φακέλου αποτελέσματος", command=self._open_folder)
        m_file.add_separator()
        m_file.add_command(label="Έξοδος", accelerator="Ctrl+Q", command=self.root.destroy)
        menubar.add_cascade(label="Αρχείο", menu=m_file)

        self.m_translate = tk.Menu(menubar, tearoff=0)
        self.m_translate.add_command(label="Μετάφραση ▶", accelerator="Ctrl+Enter", command=self._start)
        self.m_translate.add_command(label="Ακύρωση", accelerator="Esc", command=self._cancel, state="disabled")
        self.m_translate.add_separator()
        self.m_translate.add_radiobutton(label="Τόνος: Φυσικός", variable=self.tone, value="natural",
                                         command=lambda: self._set_tone("natural"))
        self.m_translate.add_radiobutton(label="Τόνος: Επίσημος", variable=self.tone, value="formal",
                                         command=lambda: self._set_tone("formal"))
        menubar.add_cascade(label="Μετάφραση", menu=self.m_translate)

        m_key = tk.Menu(menubar, tearoff=0)
        m_key.add_command(label="Βάλε / άλλαξε key...", accelerator="Ctrl+K", command=self._key_dialog)
        m_key.add_command(label="Έλεγχος key τώρα", command=self._startup_check)
        m_key.add_separator()
        m_key.add_command(label="Πάρε δωρεάν key Gemini", command=lambda: webbrowser.open("https://aistudio.google.com/apikey"))
        m_key.add_command(label="Πάρε δωρεάν key Groq", command=lambda: webbrowser.open("https://console.groq.com/keys"))
        m_key.add_separator()
        m_key.add_command(label="Άνοιγμα αρχείου ρυθμίσεων (.env)", command=self._open_settings)
        m_key.add_command(label="Άνοιγμα φακέλου προγράμματος", command=self._open_program_folder)
        menubar.add_cascade(label="Key & Ρυθμίσεις", menu=m_key)

        m_help = tk.Menu(menubar, tearoff=0)
        m_help.add_command(label="Οδηγός χρήσης", accelerator="F1", command=self._open_guide)
        m_help.add_command(label="Έκδοση browser (χωρίς εγκατάσταση)", command=self._open_browser_edition)
        m_help.add_command(label="Αρχείο σφαλμάτων (crash log)", command=self._open_crash_log)
        m_help.add_separator()
        m_help.add_command(label=f"Σχετικά — Έκδοση {APP_VERSION}", command=self._about_dialog)
        menubar.add_cascade(label="Βοήθεια", menu=m_help)

        self.root.bind_all("<Control-o>", lambda e: self._browse())
        self.root.bind_all("<Control-Return>", lambda e: self._start())
        self.root.bind_all("<Escape>", lambda e: self._cancel() if self.running else None)
        self.root.bind_all("<Control-k>", lambda e: self._key_dialog())
        self.root.bind_all("<Control-q>", lambda e: self.root.destroy())
        self.root.bind_all("<F1>", lambda e: self._open_guide())

    def _sync_menu(self):
        try:
            ok = bool(self.in_path) and self.ready and not self.running
            self.m_translate.entryconfigure(0, state="normal" if ok else "disabled")
            self.m_translate.entryconfigure(1, state="normal" if self.running else "disabled")
        except Exception:
            pass

    def _open_settings(self):
        env = Path(__file__).resolve().parent / ".env"
        if env.exists():
            self._open_path(env)
        else:
            self._log("Δεν υπάρχει ακόμη .env — βάλε πρώτα key από το μενού «Key & Ρυθμίσεις».")
            self._key_dialog()

    def _open_program_folder(self):
        self._open_path(Path(__file__).resolve().parent)

    def _open_guide(self):
        guide = Path(__file__).resolve().parent / "START_HERE_EL.md"
        if guide.exists():
            self._open_path(guide)
        else:
            messagebox.showinfo("Οδηγός", "Σύρε ένα αγγλικό .srt στο παράθυρο και πάτα «Μετάφραση».\n"
                                          "Το ελληνικό αρχείο βγαίνει δίπλα στο αγγλικό ως .el.srt.")

    def _open_browser_edition(self):
        here = Path(__file__).resolve().parent
        for cand in (here / "SRT_Translator.html", here.parent / "SRT_Translator.html"):
            if cand.exists():
                webbrowser.open(cand.as_uri())
                return
        messagebox.showwarning("Έκδοση browser", "Δεν βρήκα το SRT_Translator.html δίπλα στο πρόγραμμα.")

    def _open_crash_log(self):
        log = Path(__file__).resolve().parent / "srt_translator_crash.log"
        if log.exists():
            self._open_path(log)
        else:
            messagebox.showinfo("Αρχείο σφαλμάτων", "Δεν υπάρχουν καταγεγραμμένα σφάλματα. Όλα καλά!")

    def _about_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Σχετικά")
        dlg.geometry("460x380")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        tk.Label(dlg, text="Μεταφραστής SRT με AI", font=pick_font(16, True), fg=TEXT, bg=BG).pack(pady=(22, 2))
        tk.Label(dlg, text=f"Έκδοση {APP_VERSION}", font=pick_font(11, True), fg=ACCENT, bg=BG).pack()
        info = (
            "Μεταφράζει αγγλικούς υπότιτλους (.srt) σε ελληνικά με AI,\n"
            "όχι Google Translate: φυσική γλώσσα, ιδιωματισμοί,\n"
            "σωστοί χρόνοι και γραμμές έως 42 χαρακτήρες.\n\n"
            f"Τρέχων provider: {self.provider or '—'}\n"
            f"Τρέχον μοντέλο: {self.model or '—'}\n"
            f"Σύρσιμο αρχείων: {'ενεργό (' + str(self.dnd_method) + ')' if getattr(self, 'dnd_ready', False) else 'με κλικ στη ζώνη'}\n\n"
            "Δωρεάν όριο Gemini: περίπου 500 αιτήματα/ημέρα\n"
            "(μία ταινία ≈ 60), ανανέωση 10:00 το πρωί.\n"
            "Το key σου μένει μόνο στον υπολογιστή σου (.env)."
        )
        tk.Label(dlg, text=info, font=pick_font(10), fg=MUTED, bg=BG, justify="center").pack(pady=14)
        row = tk.Frame(dlg, bg=BG)
        row.pack(pady=6)
        tk.Button(row, text="Οδηγός χρήσης", font=pick_font(10, True), bd=0, cursor="hand2",
                  bg=CARD2, fg=TEXT, padx=14, pady=7, command=self._open_guide).pack(side="left", padx=5)
        tk.Button(row, text="Κλείσιμο", font=pick_font(10, True), bd=0, cursor="hand2",
                  bg=ACCENT_DARK, fg="white", padx=14, pady=7, command=dlg.destroy).pack(side="left", padx=5)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        pad = {"padx": 22}
        # Κεφαλίδα
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", pady=(18, 4), **pad)
        tk.Label(head, text="Μεταφραστής Υποτίτλων AI", font=pick_font(20, True),
                 fg=TEXT, bg=BG).pack(side="left")
        self.status_label = tk.Label(head, text="● Ελέγχω…", font=pick_font(10, True),
                                     fg=MUTED, bg=BG)
        self.status_label.pack(side="right", pady=8)
        tk.Label(self.root, text=f"Αγγλικά → Ελληνικά με AI, όχι Google Translate  •  Έκδοση {APP_VERSION}",
                 font=pick_font(10), fg=MUTED, bg=BG).pack(anchor="w", **pad)

        # Ζώνη σύρσιματος
        self.drop = tk.Canvas(self.root, height=170, bg=BG, highlightthickness=0, cursor="hand2")
        self.drop.pack(fill="x", pady=(14, 6), **pad)
        self.drop.bind("<Configure>", lambda e: self._draw_drop())
        self.drop.bind("<Button-1>", lambda e: self._browse())
        self._draw_drop()

        # Κάρτα αρχείου
        self.file_card = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        self.file_card.pack(fill="x", pady=(4, 6), **pad)
        self.file_label = tk.Label(self.file_card, text="Δεν έχει επιλεγεί αρχείο ακόμη",
                                   font=pick_font(11, True), fg=MUTED, bg=CARD)
        self.file_label.pack(anchor="w", padx=14, pady=(10, 0))
        self.file_detail = tk.Label(self.file_card, text="Σύρε ένα .srt παραπάνω ή κάνε κλικ στη ζώνη.",
                                    font=pick_font(9), fg=MUTED, bg=CARD)
        self.file_detail.pack(anchor="w", padx=14, pady=(2, 10))

        # Επιλογές
        opt = tk.Frame(self.root, bg=BG)
        opt.pack(fill="x", pady=(6, 2), **pad)
        tk.Label(opt, text="Τόνος:", font=pick_font(10, True), fg=TEXT, bg=BG).pack(side="left")
        self.tone_btns = {}
        for val, label in (("natural", "Φυσικός"), ("formal", "Επίσημος")):
            b = tk.Button(opt, text=label, font=pick_font(9, True), bd=0, cursor="hand2",
                          padx=12, pady=5, command=lambda v=val: self._set_tone(v))
            b.pack(side="left", padx=(8, 0))
            self.tone_btns[val] = b
        self._set_tone("natural")
        self.model_label = tk.Label(opt, text="", font=pick_font(9), fg=MUTED, bg=BG)
        self.model_label.pack(side="right")
        tk.Button(opt, text="Key", font=pick_font(9, True), bd=0, cursor="hand2",
                  bg=CARD2, fg=TEXT, padx=12, pady=5,
                  command=self._key_dialog).pack(side="right", padx=(0, 10))

        # Κουμπί μετάφρασης
        btn_row = tk.Frame(self.root, bg=BG)
        btn_row.pack(fill="x", pady=(12, 4), **pad)
        self.convert_btn = tk.Button(btn_row, text="Μετάφραση  ▶", font=pick_font(14, True),
                                     bg=ACCENT_DARK, fg="white", bd=0, cursor="hand2",
                                     pady=12, state="disabled", command=self._start)
        self.convert_btn.pack(side="left", fill="x", expand=True)
        self.cancel_btn = tk.Button(btn_row, text="Σταμάτα", font=pick_font(11, True),
                                    bg=CARD2, fg=TEXT, bd=0, cursor="hand2",
                                    padx=16, pady=12, state="disabled", command=self._cancel)
        self.cancel_btn.pack(side="left", padx=(10, 0))

        # Πρόοδος
        self.progress_canvas = tk.Canvas(self.root, height=14, bg=BG, highlightthickness=0)
        self.progress_canvas.pack(fill="x", pady=(8, 2), **pad)
        self.progress_canvas.bind("<Configure>", lambda e: self._draw_progress(self._pct))
        self._pct = 0.0
        self._draw_progress(0.0)
        self.progress_label = tk.Label(self.root, text="", font=pick_font(9), fg=MUTED, bg=BG)
        self.progress_label.pack(anchor="w", **pad)

        # Καταγραφή
        tk.Label(self.root, text="Καταγραφή", font=pick_font(9, True), fg=MUTED, bg=BG).pack(anchor="w", pady=(8, 2), **pad)
        self.log = tk.Text(self.root, height=7, font=("Consolas", 9), bg=CARD, fg="#c9d6e8",
                           bd=0, highlightbackground=BORDER, highlightthickness=1,
                           state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, pady=(0, 6), **pad)

        # Κουμπιά αποτελέσματος
        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", pady=(0, 16), **pad)
        self.open_file_btn = tk.Button(foot, text="Άνοιγμα ελληνικού αρχείου", font=pick_font(9, True),
                                       bg=CARD2, fg=TEXT, bd=0, cursor="hand2", padx=12, pady=7,
                                       state="disabled", command=self._open_file)
        self.open_file_btn.pack(side="left")
        self.open_folder_btn = tk.Button(foot, text="Άνοιγμα φακέλου", font=pick_font(9, True),
                                         bg=CARD2, fg=TEXT, bd=0, cursor="hand2", padx=12, pady=7,
                                         state="disabled", command=self._open_folder)
        self.open_folder_btn.pack(side="left", padx=(8, 0))
        tk.Label(foot, text="Το key μένει μόνο στον υπολογιστή σου (.env)",
                 font=pick_font(8), fg=MUTED, bg=BG).pack(side="right", pady=6)

    def _draw_drop(self, highlight=False):
        c = self.drop
        c.delete("all")
        w, h = max(c.winfo_width(), 100), 170
        fill = "#13202b" if highlight else CARD
        outline = ACCENT if highlight else BORDER
        rounded_rect(c, 2, 2, w - 2, h - 2, 18, fill=fill, outline=outline, width=2)
        c.create_text(w / 2, 62, text="⬇", font=pick_font(26, True), fill=ACCENT)
        c.create_text(w / 2, 102, text="Σύρε εδώ το αγγλικό .srt", font=pick_font(14, True), fill=TEXT)
        c.create_text(w / 2, 128, text="ή κάνε κλικ για επιλογή αρχείου", font=pick_font(10), fill=MUTED)

    def _draw_progress(self, pct):
        self._pct = pct
        c = self.progress_canvas
        c.delete("all")
        w = max(c.winfo_width(), 100)
        rounded_rect(c, 0, 2, w, 12, 5, fill=CARD2, outline="")
        if pct > 0:
            rounded_rect(c, 0, 2, max(12, int(w * pct)), 12, 5, fill=ACCENT, outline="")

    def _set_tone(self, val):
        self.tone.set(val)
        for v, b in self.tone_btns.items():
            if v == val:
                b.configure(bg=ACCENT_DARK, fg="white")
            else:
                b.configure(bg=CARD2, fg=MUTED)

    def _set_status(self, text, color):
        self.status_label.configure(text=text, fg=color)

    def _log(self, msg):
        self.log.configure(state="normal")
        self.log.insert("end", str(msg) + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _update_convert(self):
        ok = bool(self.in_path) and self.ready and not self.running
        self.convert_btn.configure(state="normal" if ok else "disabled",
                                   bg=ACCENT_DARK if ok else "#23403c")
        self._sync_menu()

    # ------------------------------------------------------------ drag & drop
    def _setup_drag_drop(self):
        self.dnd_ready = False
        self.dnd_method = None
        # 1) tkinterdnd2: ο αξιόπιστος τρόπος (το .bat το εγκαθιστά αυτόματα)
        try:
            from tkinterdnd2 import DND_FILES
            targets = [self.root, self.drop, self.file_card, self.file_label, self.file_detail]
            for w in targets:
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<DropEnter>>", lambda e: self._draw_drop(True))
                    w.dnd_bind("<<DropLeave>>", lambda e: self._draw_drop(False))
                    w.dnd_bind("<<Drop>>", self._on_drop_tkdnd)
                except Exception:
                    continue
            self.dnd_ready = True
            self.dnd_method = "tkinterdnd2"
            self._log("Το σύρσιμο αρχείων είναι ενεργό: σύρε το .srt οπουδήποτε στο παράθυρο.")
            return
        except Exception:
            pass
        # 2) windnd (Windows) με ασφάλεια: το callback βάζει μόνο ουρά, δεν αγγίζει Tk
        try:
            import windnd
            self._windnd_ref = windnd  # κράτα αναφορά ώστε να μην χαθεί το callback

            def _cb(files):
                try:
                    paths = []
                    for f in files or []:
                        if isinstance(f, bytes):
                            try:
                                paths.append(f.decode("utf-8"))
                            except UnicodeDecodeError:
                                paths.append(f.decode("mbcs", errors="replace"))
                        else:
                            paths.append(str(f))
                    self.ui_queue.put(("drop", paths))
                except Exception:
                    pass

            self._windnd_cb = _cb

            def _hook():
                try:
                    windnd.hook_dropfiles(self.root, func=_cb)
                    self.dnd_ready = True
                    self.dnd_method = "windnd"
                    self._log("Το σύρσιμο αρχείων είναι ενεργό: σύρε το .srt στο παράθυρο.")
                except Exception as e:
                    self._log(f"Το σύρσιμο δεν ενεργοποιήθηκε ({e}). Χρησιμοποίησε κλικ στη ζώνη.")

            self.root.after(300, _hook)
            return
        except Exception:
            pass
        self._log("Σημείωση: το σύρσιμο δεν είναι διαθέσιμο σε αυτό το περιβάλλον· κάνε κλικ στη ζώνη για επιλογή.")

    def _on_drop_tkdnd(self, event):
        try:
            self._draw_drop(False)
            raw = getattr(event, "data", "") or ""
            try:
                paths = list(self.root.tk.splitlist(raw))
            except Exception:
                paths = [p.strip("{}") for p in raw.split("} {")] if raw else []
            self.ui_queue.put(("drop", paths))
        except Exception as e:
            self._log(f"Σφάλμα στο σύρσιμο: {e}")
        return event.action if hasattr(event, "action") else None

    @staticmethod
    def _clean_path(p):
        p = str(p).strip().strip('"')
        if p.startswith("file://"):
            from urllib.parse import unquote, urlparse
            p = unquote(urlparse(p).path)
            if len(p) > 2 and p[0] == "/" and p[2] == ":":
                p = p[1:]
        return p

    def _handle_paths(self, paths):
        try:
            cleaned = [self._clean_path(p) for p in (paths or [])]
            srts = [p for p in cleaned if p.lower().endswith(".srt")]
            if not srts:
                messagebox.showwarning("Μόνο .srt", "Σύρε ένα αρχείο υποτίτλων με κατάληξη .srt.")
                return
            if len(srts) > 1:
                self._log(f"Έριξες {len(srts)} αρχεία· παίρνω το πρώτο: {Path(srts[0]).name}")
            self._set_file(srts[0])
        except Exception as e:
            self._log(f"Σφάλμα στο άνοιγμα αρχείου: {e}")
            try:
                messagebox.showerror("Σφάλμα αρχείου", f"Δεν μπόρεσα να ανοίξω το αρχείο:\n{e}")
            except Exception:
                pass

    def _browse(self):
        if self.running:
            return
        f = filedialog.askopenfilename(title="Διάλεξε αγγλικό .srt",
                                       filetypes=[("Υπότιτλοι SRT", "*.srt"), ("Όλα τα αρχεία", "*.*")])
        if f:
            self._set_file(f)

    def _set_file(self, path):
        p = Path(path)
        try:
            cues = core.parse_srt(core.read_text(p))
        except Exception as e:
            messagebox.showerror("Σφάλμα αρχείου", f"Δεν μπόρεσα να διαβάσω το αρχείο:\n{e}")
            return
        if not cues:
            messagebox.showerror("Κενό αρχείο", "Δεν βρέθηκαν υπότιτλοι σε αυτό το αρχείο.")
            return
        self.in_path = p
        self.cues_count = len(cues)
        self.out_path = p.with_suffix("").with_suffix(".el.srt")
        batches = (len(cues) + 19) // 20
        est_min = max(1, round(batches * 12 / 60))
        self.file_label.configure(text=f"📄  {p.name}", fg=TEXT)
        self.file_detail.configure(
            text=f"{len(cues)} υπότιτλοι  •  έξοδος: {self.out_path.name}  •  εκτίμηση ~{est_min} λεπτά με δωρεάν όρια")
        self._draw_progress(0.0)
        self.progress_label.configure(text="")
        self.open_file_btn.configure(state="disabled")
        self.open_folder_btn.configure(state="normal")
        self._log(f"Επιλέχθηκε: {p.name} ({len(cues)} υπότιτλοι)")
        self._update_convert()

    # ------------------------------------------------------------ έλεγχος key
    def _show_main(self):
        """Κλείνει την οθόνη φόρτωσης και δείχνει το κύριο παράθυρο."""
        if self.splash:
            self.splash.close()
            self.splash = None
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def _startup_check(self):
        def work():
            self.ui_queue.put(("splash", "Ελέγχω key και μοντέλο..."))
            provider, model, key = core.resolve_settings()
            self.provider, self.model, self.api_key = provider, model, key
            if provider in ("mock", "ollama"):
                self.ui_queue.put(("ready", (True, f"{provider} • {model}")))
                return
            if not key:
                self.ui_queue.put(("ready", (False, "Λείπει key — πάτα «Key»")))
                return
            # Αν το μοντέλο έχει ήδη επιβεβαιωθεί σε προηγούμενη εκτέλεση, μην ξοδεύεις κλήση.
            if provider == "gemini" and os.environ.get("GEMINI_MODEL"):
                self.ui_queue.put(("ready", (True, f"Gemini • {os.environ['GEMINI_MODEL']}")))
                self.ui_queue.put(("log", "Χρησιμοποιώ το key που είχες ήδη βάλει. Δεν χρειάζεται επικόλληση."))
                return
            ok, msg, chosen = core.check_key(provider, model, key)
            if ok:
                self.model = chosen
                label = f"{'Gemini' if provider == 'gemini' else provider} • {chosen}"
                self.ui_queue.put(("ready", (True, label)))
                self.ui_queue.put(("log", "Ο αυτόματος έλεγχος πέρασε:\n" + msg))
            else:
                self.ui_queue.put(("ready", (False, "Ο έλεγχος key απέτυχε")))
                self.ui_queue.put(("log", "Ο αυτόματος έλεγχος δεν πέρασε:\n" + msg))
        self._set_status("● Ελέγχω key…", MUTED)
        threading.Thread(target=work, daemon=True).start()

    def _key_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Δωρεάν AI key")
        dlg.geometry("520x360")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        dlg.grab_set()
        tk.Label(dlg, text="Βάλε το δωρεάν key σου", font=pick_font(14, True), fg=TEXT, bg=BG).pack(anchor="w", padx=18, pady=(16, 4))
        tk.Label(dlg, text="Μένει μόνο στον υπολογιστή σου, στο αρχείο .env. Μην το στείλεις σε κανέναν.",
                 font=pick_font(9), fg=MUTED, bg=BG).pack(anchor="w", padx=18)
        prov = tk.StringVar(value="gemini" if self.provider != "groq" else "groq")
        row = tk.Frame(dlg, bg=BG)
        row.pack(anchor="w", padx=18, pady=(14, 6))
        for val, label in (("gemini", "Gemini AI"), ("groq", "Groq")):
            tk.Radiobutton(row, text=label, variable=prov, value=val, font=pick_font(10, True),
                           fg=TEXT, bg=BG, selectcolor=CARD2, activebackground=BG,
                           activeforeground=TEXT).pack(side="left", padx=(0, 14))
        entry = tk.Entry(dlg, font=("Consolas", 10), bg=CARD, fg=TEXT, bd=0,
                         highlightbackground=BORDER, highlightthickness=1, show="•",
                         insertbackground=TEXT)
        entry.pack(fill="x", padx=18, pady=6, ipady=7)
        # Ρητές συντομεύσεις επικόλλησης + δεξί κλικ (το Tk δεν έχει πάντα μενού δεξιού κλικ)
        entry.bind("<Control-v>", lambda e: self._paste_into(entry))
        entry.bind("<Control-V>", lambda e: self._paste_into(entry))
        entry.bind("<Shift-Insert>", lambda e: self._paste_into(entry))
        menu = tk.Menu(dlg, tearoff=0, bg=CARD2, fg=TEXT, activebackground=ACCENT_DARK)
        menu.add_command(label="Επικόλληση", command=lambda: self._paste_into(entry))
        menu.add_command(label="Επιλογή όλων", command=lambda: (entry.focus_set(), entry.selection_range(0, "end")))
        menu.add_command(label="Καθαρισμός", command=lambda: entry.delete(0, "end"))
        entry.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        paste_row = tk.Frame(dlg, bg=BG)
        paste_row.pack(fill="x", padx=18, pady=(2, 2))
        tk.Button(paste_row, text="📋  Επικόλληση από πρόχειρο", font=pick_font(10, True), bd=0,
                  cursor="hand2", bg=ACCENT_DARK, fg="white", padx=12, pady=6,
                  command=lambda: self._paste_into(entry, prov)).pack(side="left")
        self._clip_hint = tk.Label(paste_row, text="", font=pick_font(8), fg=GREEN, bg=BG)
        self._clip_hint.pack(side="left", padx=(10, 0))
        clip_provider, clip_key = core.detect_key_in_text(core.read_clipboard_text())
        if clip_key:
            self._clip_hint.configure(text=f"Βρέθηκε {clip_provider} key στο πρόχειρο ✓")
            prov.set(clip_provider)
        links = tk.Frame(dlg, bg=BG)
        links.pack(anchor="w", padx=18, pady=4)
        tk.Button(links, text="Πάρε δωρεάν Gemini key", font=pick_font(9, True), bd=0, cursor="hand2",
                  bg=CARD2, fg=BLUE, padx=10, pady=5,
                  command=lambda: webbrowser.open("https://aistudio.google.com/apikey")).pack(side="left")
        tk.Button(links, text="Πάρε δωρεάν Groq key", font=pick_font(9, True), bd=0, cursor="hand2",
                  bg=CARD2, fg=BLUE, padx=10, pady=5,
                  command=lambda: webbrowser.open("https://console.groq.com/keys")).pack(side="left", padx=(8, 0))

        def save():
            key = entry.get().strip()
            if not key:
                messagebox.showwarning("Κενό key", "Επικόλλησε πρώτα το key.", parent=dlg)
                return
            env_name = core.PROVIDERS[prov.get()]["env"]
            core.save_env_value(env_name, key)
            if prov.get() == "gemini":
                core.save_env_value("GEMINI_MODEL", "")  # καθάρισε παλιό μοντέλο για νέο έλεγχο
                os.environ.pop("GEMINI_MODEL", None)
                core._chosen_gemini_model = None
            dlg.destroy()
            self._log("Το key σώθηκε. Ξανακάνω αυτόματο έλεγχο…")
            self._startup_check()

        tk.Button(dlg, text="Αποθήκευση και έλεγχος", font=pick_font(11, True), bd=0, cursor="hand2",
                  bg=ACCENT_DARK, fg="white", pady=9, command=save).pack(fill="x", padx=18, pady=(14, 6))
        entry.focus_set()

    def _paste_into(self, entry, prov_var=None):
        """Επικολλά από το πρόχειρο στο πεδίο key, χωρίς να βασίζεται σε συντομεύσεις."""
        text = None
        try:
            text = self.root.clipboard_get()
        except Exception:
            text = core.read_clipboard_text()
        if not text:
            messagebox.showwarning("Κενό πρόχειρο",
                                   "Δεν βρήκα κείμενο στο πρόχειρο.\nΑντίγραψε πρώτα το key από τη σελίδα του provider.")
            return "break"
        provider_found, key_found = core.detect_key_in_text(text)
        value = key_found or text.strip()
        entry.delete(0, "end")
        entry.insert(0, value)
        entry.focus_set()
        if provider_found and prov_var is not None:
            prov_var.set(provider_found)
        if hasattr(self, "_clip_hint"):
            self._clip_hint.configure(text=f"Επικολλήθηκε ({len(value)} χαρακτήρες) ✓")
        return "break"

    # ------------------------------------------------------------ μετάφραση
    def _start(self):
        if not self.in_path or self.running:
            return
        if self.out_path.exists():
            if not messagebox.askyesno("Υπάρχει ήδη",
                                       f"Το {self.out_path.name} υπάρχει ήδη.\nΝα αντικατασταθεί;"):
                return
        self.running = True
        self._sync_menu()
        self.cancel_event.clear()
        self.convert_btn.configure(state="disabled", text="Μεταφράζω…")
        self.cancel_btn.configure(state="normal")
        self.open_file_btn.configure(state="disabled")
        self._draw_progress(0.0)
        self._log(f"Ξεκινάω: {self.in_path.name} → {self.out_path.name}")

        def progress(done, total):
            self.ui_queue.put(("progress", (done, total)))

        def work():
            try:
                result = core.translate_file(
                    self.in_path, self.out_path, self.provider, self.model, self.api_key,
                    tone=self.tone.get(), progress_cb=progress, cancel_event=self.cancel_event)
                self.ui_queue.put(("done", result))
            except Exception as e:
                self.ui_queue.put(("error", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _cancel(self):
        self.cancel_event.set()
        self.cancel_btn.configure(state="disabled")
        self._log("Ζητήθηκε σταμάτημα…")

    def _open_file(self):
        if self.out_path and self.out_path.exists():
            self._open_path(self.out_path)

    def _open_folder(self):
        if self.in_path:
            self._open_path(self.in_path.parent)

    @staticmethod
    def _open_path(p):
        try:
            if sys.platform.startswith("win"):
                os.startfile(p)  # noqa: S606 - άνοιγμα αρχείου/φακέλου χρήστη
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except Exception:
            pass

    # ------------------------------------------------------------ ουρά UI
    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "drop":
                    self._handle_paths(payload)
                elif kind == "progress":
                    done, total = payload
                    pct = done / total if total else 0
                    self._draw_progress(pct)
                    self.progress_label.configure(text=f"{done} / {total} υπότιτλοι  •  {int(pct * 100)}%")
                elif kind == "splash":
                    if self.splash:
                        self.splash.set_status(payload)
                elif kind == "ready":
                    ok, label = payload
                    self.ready = ok
                    self._show_main()
                    self._set_status("● Έτοιμο" if ok else "● Χρειάζεται key", GREEN if ok else RED)
                    self.model_label.configure(text=label)
                    if not ok:
                        self._log("Πάτα το κουμπί «Key» για να βάλεις δωρεάν key.")
                    self._update_convert()
                elif kind == "done":
                    self.running = False
                    self._sync_menu()
                    self.cancel_btn.configure(state="disabled")
                    self.convert_btn.configure(text="Μετάφραση  ▶")
                    if payload.get("cancelled"):
                        if payload.get("error"):
                            self._log(f"⚠️ Σταμάτησε στο {payload.get('done', 0)}/{payload.get('total', 0)}: "
                                      f"{payload['error']}")
                            self._log("Η πρόοδος σώθηκε. Πάτα ξανά «Μετάφραση» αργότερα για συνέχεια "
                                      "από εκεί — δεν χάθηκε τίποτα.")
                            messagebox.showwarning(
                                "Σταμάτησε, πρόοδος σωσμένη",
                                f"Η μετάφραση σταμάτησε στο {payload.get('done', 0)}/{payload.get('total', 0)}.\n\n"
                                f"{payload['error']}\n\n"
                                "Η πρόοδος σώθηκε. Πάτα ξανά «Μετάφραση» αργότερα "
                                "και θα συνεχίσει από εκεί που έμεινε.")
                        else:
                            self._log("Σταμάτησε. Πάτα ξανά «Μετάφραση» για συνέχεια από εκεί που έμεινε.")
                    else:
                        self._draw_progress(1.0)
                        self.progress_label.configure(text=f"Ολοκληρώθηκε: {self.out_path.name}")
                        self.open_file_btn.configure(state="normal")
                        self._log(f"✅ Έτοιμο το ελληνικό αρχείο: {self.out_path}")
                        if payload.get("untranslated"):
                            self._log(f"⚠️ {payload['untranslated']} υπότιτλοι έμειναν στα αγγλικά. "
                                      "Αν θέλεις, ξανατρέξε τη μετάφραση για να ξαναπροσπαθήσει.")
                            messagebox.showwarning(
                                "Έτοιμο με προσοχή",
                                f"Η μετάφραση ολοκληρώθηκε:\n{self.out_path.name}\n\n"
                                f"Όμως {payload['untranslated']} υπότιτλοι έμειναν στα αγγλικά.")
                        else:
                            messagebox.showinfo("Έτοιμο", f"Η μετάφραση ολοκληρώθηκε:\n{self.out_path.name}")
                    self._update_convert()
                elif kind == "error":
                    self.running = False
                    self._sync_menu()
                    self.cancel_btn.configure(state="disabled")
                    self.convert_btn.configure(text="Μετάφραση  ▶")
                    self._log(f"❌ Σφάλμα: {payload}")
                    messagebox.showerror("Σφάλμα", str(payload))
                    self._update_convert()
        except queue.Empty:
            pass
        self.root.after(60, self._poll_queue)


def _install_crash_guard(root):
    """Καταγράφει σφάλματα σε αρχείο αντί να κλείνει σιωπηλά το παράθυρο."""
    import traceback

    log_path = Path(__file__).resolve().parent / "srt_translator_crash.log"

    def write_log(text):
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass

    def hook(exc_type, exc, tb):
        write_log("".join(traceback.format_exception(exc_type, exc, tb)))
        try:
            messagebox.showerror("Σφάλμα", f"Κάτι πήγε στραβά:\n{exc}\n\nΛεπτομέρειες: {log_path.name}")
        except Exception:
            pass

    sys.excepthook = hook

    def thread_hook(args):
        write_log("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    threading.excepthook = thread_hook

    def tk_hook(exc_type, exc, tb):
        write_log("".join(traceback.format_exception(exc_type, exc, tb)))

    root.report_callback_exception = tk_hook


def main():
    # Drag & drop με tkinterdnd2 θέλει δικό του Tk· αλλιώς απλό Tk + windnd.
    root = None
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    _install_crash_guard(root)
    # Οθόνη φόρτωσης αμέσως, ώστε να φαίνεται ότι το πρόγραμμα άνοιξε και δουλεύει.
    root.withdraw()
    splash = Splash(root)
    splash.set_status("Φορτώνω παράθυρο...")

    def build():
        splash.set_status("Ενεργοποιώ σύρσιμο αρχείων...")
        app = App(root, splash=splash)
        if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".srt"):
            app._set_file(sys.argv[1])
        # Ασφάλεια: αν ο έλεγχος αργήσει πάνω από 25s, δείξε το παράθυρο ούτως ή άλλως.
        root.after(25000, app._show_main)

    root.after(80, build)
    root.mainloop()


if __name__ == "__main__":
    main()
