"""The three windows that pop up: save a recording, start repeating, settings."""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Dict, List, Optional

from . import hotkeys
from .storage import (DEFAULT_SETTINGS, LIMITS, Recording, RecordingStore, check_name,
                      read_files)

ACTION_LABELS = {"record": "Record / stop recording", "repeat": "Start / stop repeating"}
SPEEDS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0]


def speed_label(speed: float) -> str:
    return ("%g" % speed) + "x"


def describe(recording: Recording) -> str:
    """'12 clicks · 8.4 s'"""
    n = len(recording.clicks)
    return "%d click%s · %.1f s" % (n, "" if n == 1 else "s", recording.length)


def open_folder(path) -> None:
    path = str(path)
    os.makedirs(path, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - opening a folder the app owns
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _parse_count(text: str) -> Optional[int]:
    try:
        value = int(text.strip())
    except ValueError:
        return None
    low, high = LIMITS["repeat_count"]
    return value if low <= value <= high else None


def _parse_pause(text: str) -> Optional[float]:
    try:
        value = float(text.strip())
    except ValueError:
        return None
    low, high = LIMITS["repeat_pause"]
    return value if low <= value <= high else None


def _fmt_number(value: float) -> str:
    return ("%.3f" % value).rstrip("0").rstrip(".") or "0"


class Message(ttk.Label):
    """A line of feedback that takes no room while it has nothing to say."""

    def __init__(self, master, color: str, wraplength: int = 330, **grid):
        super().__init__(master, text="", foreground=color, wraplength=wraplength)
        self.grid(**grid)
        self.grid_remove()

    def set(self, text: str = "") -> None:
        self.configure(text=text)
        if text:
            self.grid()
        else:
            self.grid_remove()


RED, AMBER, GREY = "#c0392b", "#b9770e", "#666666"


class Dialog(tk.Toplevel):
    """A small always-on-top window that keeps the focus until it is answered."""

    def __init__(self, master, title: str):
        super().__init__(master)
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda event: self.cancel())
        self.body = ttk.Frame(self, padding=16)
        self.body.pack(fill="both", expand=True)
        self.initial_focus = None  # the field that gets the keyboard when shown

    def show(self) -> None:
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = (self.winfo_screenwidth() - width) // 2
        y = max(0, (self.winfo_screenheight() - height) // 3)
        self.geometry("+%d+%d" % (x, y))
        self.deiconify()
        self.lift()
        (self.initial_focus or self).focus_force()
        self.after(60, self._grab)

    def _grab(self) -> None:
        if not self.winfo_exists():
            return
        try:
            self.grab_set()
        except tk.TclError:  # not viewable yet
            self.after(60, self._grab)

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def cancel(self) -> None:  # overridden
        self.close()

    def buttons(self, row: int, ok_text: str, ok, cancel_text: str = "Cancel") -> ttk.Frame:
        bar = ttk.Frame(self.body)
        bar.grid(row=row, column=0, columnspan=4, sticky="e", pady=(14, 0))
        ttk.Button(bar, text=cancel_text, command=self.cancel).pack(side="left", padx=(0, 8))
        ok_button = ttk.Button(bar, text=ok_text, command=ok, default="active")
        ok_button.pack(side="left")
        self.bind("<Return>", lambda event: ok())
        self.bind("<KP_Enter>", lambda event: ok())
        return bar


class SaveDialog(Dialog):
    """Asked when a recording stops: name it, or overwrite one you already have."""

    def __init__(self, master, recording: Recording, store: RecordingStore,
                 on_done: Callable[[Optional[str]], None]):
        super().__init__(master, "Save recording")
        self.recording = recording
        self.store = store
        self.on_done = on_done
        self.existing = store.names()
        body = self.body

        ttk.Label(body, text="Save this recording", font=_bold()).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(body, text=describe(recording), foreground=GREY).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 12))

        ttk.Label(body, text="Name").grid(row=2, column=0, sticky="w", padx=(0, 8))
        self.name = tk.StringVar(value=self._suggest())
        entry = ttk.Entry(body, textvariable=self.name, width=34)
        entry.grid(row=2, column=1, sticky="we")
        entry.select_range(0, "end")
        self.entry = self.initial_focus = entry

        row = 3
        if self.existing:
            ttk.Label(body, text="…or click one to overwrite it:").grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(12, 4))
            frame = ttk.Frame(body)
            frame.grid(row=row + 1, column=0, columnspan=2, sticky="we")
            self.listbox = tk.Listbox(frame, height=min(6, len(self.existing)),
                                      activestyle="none", exportselection=False)
            for name in self.existing:
                self.listbox.insert("end", name)
            self.listbox.pack(side="left", fill="both", expand=True)
            if len(self.existing) > 6:
                bar = ttk.Scrollbar(frame, command=self.listbox.yview)
                bar.pack(side="right", fill="y")
                self.listbox.configure(yscrollcommand=bar.set)
            self.listbox.bind("<<ListboxSelect>>", self._picked)
            row += 2

        self.error = Message(body, RED, row=row, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.buttons(row + 1, "Save", self.save, cancel_text="Discard")
        body.columnconfigure(1, weight=1)
        self.show()

    def _suggest(self) -> str:
        taken = {name.casefold() for name in self.existing}
        n = 1
        while ("recording %d" % n) in taken:
            n += 1
        return "Recording %d" % n

    def _picked(self, event=None) -> None:
        selection = self.listbox.curselection()
        if selection:
            self.name.set(self.listbox.get(selection[0]))
            self.error.set("")

    def save(self) -> None:
        try:
            name = check_name(self.name.get())
        except ValueError as exc:
            self.error.set(str(exc))
            self.entry.focus_set()
            return
        existing = self.store.find(name)
        if existing:
            if not messagebox.askyesno(
                    "Overwrite recording",
                    'Replace "%s" with this recording? The old one will be gone.' % existing,
                    icon="warning", parent=self):
                return
        try:
            saved = self.store.save(self.recording, name)
        except (OSError, ValueError) as exc:
            self.error.set("Couldn't save: %s" % exc)
            return
        self.close()
        self.on_done(saved)

    def cancel(self) -> None:
        if messagebox.askyesno("Discard recording",
                               "Throw this recording away without saving it?",
                               icon="warning", parent=self):
            self.close()
            self.on_done(None)


class RepeatDialog(Dialog):
    """Asked before repeating: which recording, how many times, how long to wait."""

    def __init__(self, master, store: RecordingStore, selected: Optional[str],
                 settings: dict, screen, on_done: Callable[[Optional[dict]], None]):
        super().__init__(master, "Start repeating")
        self.store = store
        self.on_done = on_done
        self.screen = tuple(screen) if screen else None
        names = store.names()
        body = self.body

        ttk.Label(body, text="Start repeating", font=_bold()).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))

        ttk.Label(body, text="Recording").grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.recording = tk.StringVar(value=selected if selected in names else names[0])
        combo = ttk.Combobox(body, textvariable=self.recording, values=names,
                             state="readonly", width=28)
        combo.grid(row=1, column=1, columnspan=2, sticky="we")
        combo.bind("<<ComboboxSelected>>", lambda event: self._describe())
        self.info = ttk.Label(body, text="", foreground=GREY)
        self.info.grid(row=2, column=1, columnspan=2, sticky="w", pady=(2, 10))

        ttk.Label(body, text="Repeat").grid(row=3, column=0, sticky="w")
        self.forever = tk.BooleanVar(value=settings["repeat_forever"])
        self.count = tk.StringVar(value=str(settings["repeat_count"]))
        times = ttk.Frame(body)
        times.grid(row=3, column=1, columnspan=2, sticky="w")
        ttk.Radiobutton(times, variable=self.forever, value=False,
                        command=self._toggle).pack(side="left")
        self.count_box = ttk.Spinbox(times, from_=1, to=LIMITS["repeat_count"][1],
                                     textvariable=self.count, width=7)
        self.count_box.pack(side="left")
        ttk.Label(times, text="times").pack(side="left", padx=(6, 0))
        ttk.Radiobutton(body, text="Until I stop it", variable=self.forever, value=True,
                        command=self._toggle).grid(row=4, column=1, columnspan=2,
                                                    sticky="w", pady=(4, 0))

        ttk.Label(body, text="Wait between\nrepetitions").grid(
            row=5, column=0, sticky="w", pady=(10, 0))
        self.pause = tk.StringVar(value=_fmt_number(settings["repeat_pause"]))
        wait = ttk.Frame(body)
        wait.grid(row=5, column=1, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Spinbox(wait, from_=0, to=LIMITS["repeat_pause"][1], increment=0.5,
                    textvariable=self.pause, width=7).pack(side="left")
        ttk.Label(wait, text="seconds").pack(side="left", padx=(6, 0))

        stop_key = hotkeys.display(settings["hotkeys"]["repeat"])
        hint = "Speed %s. Stop any time with %s" % (speed_label(settings["playback_speed"]), stop_key)
        hint += " or by moving the mouse." if settings["stop_on_mouse_move"] else "."
        ttk.Label(body, text=hint, foreground=GREY, wraplength=330).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.warning = Message(body, AMBER, row=7, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.error = Message(body, RED, row=8, column=0, columnspan=3, sticky="w", pady=(8, 0))

        self.buttons(9, "Start", self.start)
        body.columnconfigure(1, weight=1)
        self._toggle()
        self._describe()
        self.initial_focus = self.count_box
        self.show()

    def _toggle(self) -> None:
        self.count_box.configure(state="disabled" if self.forever.get() else "normal")

    def _describe(self) -> None:
        try:
            recording = self.store.load(self.recording.get())
        except (OSError, ValueError) as exc:
            self.info.configure(text="Can't read this recording: %s" % exc)
            self.warning.set("")
            return
        self.info.configure(text=describe(recording))
        if recording.screen and self.screen and tuple(recording.screen) != self.screen:
            self.warning.set(
                "This was recorded on a %d×%d screen and yours is now %d×%d, "
                     "so the clicks may land in the wrong places."
                     % (recording.screen + self.screen))
        else:
            self.warning.set("")

    def start(self) -> None:
        repeats = None
        if not self.forever.get():
            repeats = _parse_count(self.count.get())
            if repeats is None:
                self.error.set("Enter how many times, as a whole number of 1 or more.")
                return
        pause = _parse_pause(self.pause.get())
        if pause is None:
            self.error.set("Enter the wait in seconds, 0 or more (e.g. 2.5).")
            return
        self.close()
        self.on_done({"name": self.recording.get(), "repeats": repeats, "pause": pause})

    def cancel(self) -> None:
        self.close()
        self.on_done(None)


class SettingsDialog(Dialog):
    """Hotkeys, recording and repeating options, and the window."""

    def __init__(self, master, settings: dict, store: RecordingStore,
                 capture: Callable[[Callable[[Optional[str]], None]], None],
                 cancel_capture: Callable[[], None],
                 on_added: Callable[[List[str]], None],
                 on_done: Callable[[Optional[dict]], None]):
        super().__init__(master, "RinseNRepeat settings")
        self.store = store
        self.on_added = on_added
        self.on_done = on_done
        self._capture = capture
        self._cancel_capture = cancel_capture
        self._capturing: Optional[str] = None
        self.keys: Dict[str, str] = dict(settings["hotkeys"])
        self.key_labels: Dict[str, ttk.Label] = {}
        self.change_buttons: Dict[str, ttk.Button] = {}
        body = self.body
        row = 0

        def heading(text):
            nonlocal row
            ttk.Label(body, text=text, font=_bold()).grid(
                row=row, column=0, columnspan=3, sticky="w", pady=(0 if row == 0 else 14, 6))
            row += 1

        heading("Hotkeys")
        for action in ("record", "repeat"):
            ttk.Label(body, text=ACTION_LABELS[action]).grid(row=row, column=0, sticky="w")
            label = ttk.Label(body, text="", width=16, anchor="center", relief="groove",
                              padding=(6, 3))
            label.grid(row=row, column=1, sticky="we", padx=8, pady=2)
            button = ttk.Button(body, text="Change", width=9,
                                command=lambda a=action: self._start_capture(a))
            button.grid(row=row, column=2, sticky="w")
            self.key_labels[action] = label
            self.change_buttons[action] = button
            row += 1
        self.key_hint = Message(body, GREY, wraplength=380, row=row, column=0, columnspan=3,
                                sticky="w", pady=(4, 0))
        row += 1

        heading("Recording")
        self.record_moves = tk.BooleanVar(value=settings["record_mouse_movement"])
        ttk.Checkbutton(body, text="Also record mouse movement between clicks (for hovering)",
                        variable=self.record_moves).grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1

        heading("Repeating")
        ttk.Label(body, text="The Start prompt begins with these values.",
                  foreground=GREY).grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1
        ttk.Label(body, text="Repeat").grid(row=row, column=0, sticky="w")
        times = ttk.Frame(body)
        times.grid(row=row, column=1, columnspan=2, sticky="w", padx=8)
        self.count = tk.StringVar(value=str(settings["repeat_count"]))
        self.count_box = ttk.Spinbox(times, from_=1, to=LIMITS["repeat_count"][1],
                                     textvariable=self.count, width=7)
        self.count_box.pack(side="left")
        ttk.Label(times, text="times").pack(side="left", padx=(6, 12))
        self.forever = tk.BooleanVar(value=settings["repeat_forever"])
        ttk.Checkbutton(times, text="until I stop it", variable=self.forever,
                        command=self._toggle).pack(side="left")
        row += 1

        ttk.Label(body, text="Wait between repetitions").grid(row=row, column=0, sticky="w", pady=4)
        wait = ttk.Frame(body)
        wait.grid(row=row, column=1, columnspan=2, sticky="w", padx=8)
        self.pause = tk.StringVar(value=_fmt_number(settings["repeat_pause"]))
        ttk.Spinbox(wait, from_=0, to=LIMITS["repeat_pause"][1], increment=0.5,
                    textvariable=self.pause, width=7).pack(side="left")
        ttk.Label(wait, text="seconds").pack(side="left", padx=(6, 0))
        row += 1

        ttk.Label(body, text="Playback speed").grid(row=row, column=0, sticky="w")
        speeds = [speed_label(s) for s in SPEEDS]
        current = speed_label(settings["playback_speed"])
        if current not in speeds:
            speeds.append(current)
        self.speed = tk.StringVar(value=current)
        ttk.Combobox(body, textvariable=self.speed, values=speeds, state="readonly",
                     width=8).grid(row=row, column=1, sticky="w", padx=8)
        ttk.Label(body, text="1x = the timing you recorded", foreground=GREY).grid(
            row=row, column=2, sticky="w")
        row += 1

        self.skip_wait = tk.BooleanVar(value=settings["skip_initial_wait"])
        ttk.Checkbutton(body, text="Skip the wait before the first click of each repetition",
                        variable=self.skip_wait).grid(row=row, column=0, columnspan=3,
                                                      sticky="w", pady=(6, 0))
        row += 1
        self.stop_on_move = tk.BooleanVar(value=settings["stop_on_mouse_move"])
        ttk.Checkbutton(body, text="Stop repeating when I move the mouse",
                        variable=self.stop_on_move).grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1

        heading("Window")
        self.on_top = tk.BooleanVar(value=settings["always_on_top"])
        ttk.Checkbutton(body, text="Keep RinseNRepeat on top of other windows",
                        variable=self.on_top).grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1
        ttk.Label(body, text="Opacity").grid(row=row, column=0, sticky="w", pady=4)
        self.opacity = tk.DoubleVar(value=round(settings["opacity"] * 100))
        self.opacity_text = ttk.Label(body, text="", width=5)
        ttk.Scale(body, from_=LIMITS["opacity"][0] * 100, to=100, variable=self.opacity,
                  command=lambda value: self._show_opacity()).grid(
            row=row, column=1, sticky="we", padx=8)
        self.opacity_text.grid(row=row, column=2, sticky="w")
        row += 1

        heading("Files")
        ttk.Label(body, text=str(store.folder), foreground=GREY, wraplength=400).grid(
            row=row, column=0, columnspan=3, sticky="w")
        row += 1
        files = ttk.Frame(body)
        files.grid(row=row, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Button(files, text="Add recordings…", command=self.add_recordings).pack(side="left")
        ttk.Button(files, text="Open folder",
                   command=lambda: open_folder(store.folder)).pack(side="left", padx=(8, 0))
        row += 1
        self.added = Message(body, GREY, wraplength=380, row=row, column=0, columnspan=3,
                             sticky="w", pady=(6, 0))
        row += 1

        self.error = Message(body, RED, wraplength=380, row=row, column=0, columnspan=3,
                             sticky="w", pady=(10, 0))
        row += 1
        bar = self.buttons(row, "Save", self.save)
        ttk.Button(body, text="Restore defaults", command=self.restore_defaults).grid(
            row=row, column=0, sticky="w", pady=(14, 0))
        del bar
        body.columnconfigure(1, weight=1)

        self._show_keys()
        self._toggle()
        self._show_opacity()
        self.show()

    # -- hotkeys ------------------------------------------------------------

    def _show_keys(self) -> None:
        for action, label in self.key_labels.items():
            if action == self._capturing:
                label.configure(text="Press a key…")
                self.change_buttons[action].configure(text="Cancel")
            else:
                label.configure(text=hotkeys.display(self.keys[action]))
                self.change_buttons[action].configure(text="Change")

    def _start_capture(self, action: str) -> None:
        if self._capturing == action:  # the button reads "Cancel"
            self._stop_capture()
            return
        self._capturing = action
        self.error.set("")
        self.key_hint.set(
            "Press the key (or combination, like Ctrl+Alt+R) to use. Esc cancels.")
        self._capture(lambda combo, a=action: self._captured(a, combo))
        self._show_keys()

    def _stop_capture(self) -> None:
        self._cancel_capture()
        self._capturing = None
        self.key_hint.set("")
        self._show_keys()

    def _captured(self, action: str, combo: Optional[str]) -> None:
        """Called on the Tk thread with the key combination that was pressed."""
        if not self.winfo_exists() or self._capturing != action:
            return
        self._capturing = None
        self.key_hint.set("")
        if combo:
            problem = hotkey_problem(combo)
            other = [a for a in self.keys if a != action and self.keys[a] == combo]
            if problem:
                self.error.set(problem)
            elif other:
                self.error.set("%s is already used for “%s”."
                                     % (hotkeys.display(combo), ACTION_LABELS[other[0]].lower()))
            else:
                self.keys[action] = combo
                self.error.set("")
        self._show_keys()

    # -- files --------------------------------------------------------------

    def add_recordings(self) -> None:
        """Copy recordings in from .json files, or a .zip of them."""
        paths = filedialog.askopenfilenames(
            parent=self, title="Add recordings",
            filetypes=[("Recordings", "*.json *.zip"), ("All files", "*")])
        if not paths:
            return
        self.error.set("")
        self.added.set("")
        recordings, problems = read_files(paths)
        taken = [name for name in (self.store.find(r.name) for r in recordings) if name]
        if taken and not messagebox.askyesno(
                "Replace recordings",
                "You already have %s. Replace %s? The old one%s will be gone."
                % (_list(taken), "it" if len(taken) == 1 else "them",
                   "" if len(taken) == 1 else "s"),
                icon="warning", parent=self):
            return
        try:
            names = self.store.add(recordings)
        except OSError as exc:
            self.error.set("Couldn't save: %s" % exc)
            return
        if names:
            self.added.set("Added %s." % _list(names))
            self.on_added(names)
        if problems:
            self.error.set("Couldn't add " + "\n".join(problems[:4]))

    # -- the rest -----------------------------------------------------------

    def _toggle(self) -> None:
        self.count_box.configure(state="disabled" if self.forever.get() else "normal")

    def _show_opacity(self) -> None:
        self.opacity_text.configure(text="%d%%" % round(self.opacity.get()))

    def restore_defaults(self) -> None:
        if self._capturing:
            self._stop_capture()
        d = DEFAULT_SETTINGS
        self.keys = dict(d["hotkeys"])
        self.record_moves.set(d["record_mouse_movement"])
        self.count.set(str(d["repeat_count"]))
        self.forever.set(d["repeat_forever"])
        self.pause.set(_fmt_number(d["repeat_pause"]))
        self.speed.set(speed_label(d["playback_speed"]))
        self.skip_wait.set(d["skip_initial_wait"])
        self.stop_on_move.set(d["stop_on_mouse_move"])
        self.on_top.set(d["always_on_top"])
        self.opacity.set(round(d["opacity"] * 100))
        self.error.set("")
        self._show_keys()
        self._toggle()
        self._show_opacity()

    def save(self) -> None:
        count = _parse_count(self.count.get())
        if count is None:
            self.error.set("Repeat count must be a whole number of 1 or more.")
            return
        pause = _parse_pause(self.pause.get())
        if pause is None:
            self.error.set("The wait must be a number of seconds, 0 or more.")
            return
        try:
            speed = float(self.speed.get().rstrip("x"))
        except ValueError:
            speed = 1.0
        if self._capturing:
            self._stop_capture()
        result = {
            "hotkeys": dict(self.keys),
            "record_mouse_movement": self.record_moves.get(),
            "repeat_count": count,
            "repeat_forever": self.forever.get(),
            "repeat_pause": pause,
            "playback_speed": speed,
            "skip_initial_wait": self.skip_wait.get(),
            "stop_on_mouse_move": self.stop_on_move.get(),
            "always_on_top": self.on_top.get(),
            "opacity": round(self.opacity.get()) / 100.0,
        }
        self.close()
        self.on_done(result)

    def cancel(self) -> None:
        if self._capturing:
            self._cancel_capture()
        self.close()
        self.on_done(None)


_TYPING_KEYS = {"space", "enter", "tab", "backspace", "esc"}


def hotkey_problem(combo: str) -> Optional[str]:
    """Why a key combination would make a bad hotkey, or None if it's fine."""
    parsed = hotkeys.parse(combo)
    if parsed is None:
        return "That key can't be used as a hotkey."
    mods, key = parsed
    if not (mods - {"shift"}) and (len(key) == 1 or key in _TYPING_KEYS):
        return ("%s is needed for typing. Pick a function key (F1–F12) or add Ctrl or Alt."
                % hotkeys.display(combo))
    return None


def _list(names: List[str]) -> str:
    """“A”, “B” and 3 more"""
    shown = ["“%s”" % name for name in names[:3]]
    if len(names) > 3:
        shown = shown[:2] + ["%d more" % (len(names) - 2)]
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def _bold():
    from tkinter import font

    base = font.nametofont("TkDefaultFont").actual()
    size = base["size"]
    # Tk sizes are points when positive and pixels when negative.
    return (base["family"], size + 1 if size > 0 else size - 1, "bold")
