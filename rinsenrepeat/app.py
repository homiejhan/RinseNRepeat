"""The RinseNRepeat window, and what its buttons and hotkeys do."""

from __future__ import annotations

import gc
import logging
import logging.handlers
import queue
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Optional

from . import __version__, hotkeys
from .dialogs import RepeatDialog, SaveDialog, SettingsDialog, describe
from .player import Player, PynputMouse
from .recorder import MouseHook, Recorder
from .storage import RecordingStore, data_dir, load_settings, save_settings

log = logging.getLogger("rinsenrepeat")

GC_INTERVAL_MS = 2000

COLORS = {"idle": "#95a5a6", "recording": "#e74c3c", "playing": "#27ae60"}
GREY = "#666666"
WARN = "#b9770e"

MAC_PERMISSIONS = (
    "macOS has to allow RinseNRepeat to see your hotkeys and clicks.\n\n"
    "Open System Settings > Privacy & Security, and under both Accessibility and "
    "Input Monitoring turn on the app you opened RinseNRepeat with (Terminal, or "
    "RinseNRepeat itself). Then quit and reopen RinseNRepeat."
)


class App:
    def __init__(self, root: tk.Tk, folder: Optional[Path] = None):
        self.root = root
        self.folder = Path(folder or data_dir())
        self.settings_path = self.folder / "settings.json"
        self.settings = load_settings(self.settings_path)
        self.store = RecordingStore(self.folder / "recordings")

        self.events: "queue.Queue" = queue.Queue()  # work handed from other threads to Tk
        self.state = "idle"  # idle | recording | playing
        self.dialog = None
        self.recorder = Recorder()
        self.mouse_hook: Optional[MouseHook] = None
        self.player: Optional[Player] = None
        self._notice_job = None
        self._play_name = ""

        self.hotkeys = hotkeys.HotkeyManager(lambda action: self.call_soon(self.on_hotkey, action))
        self.hotkeys.set_bindings(self.settings["hotkeys"])
        self.keyboard = hotkeys.KeyboardHook(self.hotkeys)

        self._build()
        self._apply_window_settings()
        self.refresh_recordings(self.settings.get("last_recording"))
        self._place_window()
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.bind("<Configure>", self._on_configure, add="+")
        root.after(30, self._pump)
        root.after(100, self._start_keyboard)
        root.after(GC_INTERVAL_MS, self._collect_garbage)

    # -- plumbing -----------------------------------------------------------

    def call_soon(self, fn, *args) -> None:
        """Run ``fn(*args)`` on the Tk thread. Safe to call from any thread."""
        self.events.put((fn, args))

    def _pump(self) -> None:
        while True:
            try:
                fn, args = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception as exc:
                log.exception("error handling %s", getattr(fn, "__name__", fn))
                self.notice("Something went wrong: %s" % exc)
        self.root.after(30, self._pump)

    def _collect_garbage(self) -> None:
        # Automatic garbage collection is off (see main), so clean up here, on Tk's thread.
        # It holds up every thread, for 0.15 s with an hour of mouse movement: not during a replay.
        if self.state != "playing":
            gc.collect()
        self.root.after(GC_INTERVAL_MS, self._collect_garbage)

    def _start_keyboard(self) -> None:
        try:
            self.keyboard.start()
        except Exception as exc:
            log.exception("keyboard hook failed")
            messagebox.showerror(
                "Hotkeys unavailable",
                "RinseNRepeat couldn't listen for hotkeys, so use the buttons instead.\n\n%s" % exc,
                parent=self.root)
            return
        log.info("ready for hotkeys" if self.keyboard.trusted else "hotkeys need macOS's permission")
        if not self.keyboard.trusted:
            messagebox.showwarning("Permission needed", MAC_PERMISSIONS, parent=self.root)

    # -- the window ---------------------------------------------------------

    def _build(self) -> None:
        root = self.root
        root.title("RinseNRepeat")
        root.resizable(False, False)
        frame = ttk.Frame(root, padding=10)
        frame.pack(fill="both", expand=True)

        self.record_button = ttk.Button(frame, width=22, command=self.toggle_record)
        self.record_button.grid(row=0, column=0, sticky="we", padx=(0, 6))
        self.repeat_button = ttk.Button(frame, width=22, command=self.toggle_repeat)
        self.repeat_button.grid(row=0, column=1, sticky="we")

        pick = ttk.Frame(frame)
        pick.grid(row=1, column=0, columnspan=2, sticky="we", pady=(8, 0))
        ttk.Label(pick, text="Recording").pack(side="left")
        self.choice = tk.StringVar()
        self.picker = ttk.Combobox(pick, textvariable=self.choice, state="readonly", width=20)
        self.picker.pack(side="left", fill="x", expand=True, padx=6)
        self.picker.bind("<<ComboboxSelected>>", lambda event: self._picked())
        self.settings_button = ttk.Button(pick, text="⚙ Settings", command=self.open_settings)
        self.settings_button.pack(side="left")

        status = ttk.Frame(frame)
        status.grid(row=2, column=0, columnspan=2, sticky="we", pady=(8, 0))
        self.dot = ttk.Label(status, text="●")
        self.dot.pack(side="left")
        self.status = ttk.Label(status, text="")
        self.status.pack(side="left", padx=(4, 0))
        self.detail = ttk.Label(frame, text="", foreground=GREY, wraplength=330)
        self.detail.grid(row=3, column=0, columnspan=2, sticky="w")
        frame.columnconfigure(0, weight=1, uniform="buttons")
        frame.columnconfigure(1, weight=1, uniform="buttons")
        self._show_state()

    def _key(self, action: str) -> str:
        return hotkeys.display(self.settings["hotkeys"][action])

    def _show_state(self, status: Optional[str] = None, detail: Optional[str] = None) -> None:
        record, repeat = self._key("record"), self._key("repeat")
        if self.state == "recording":
            self.record_button.configure(text="■ Stop recording  (%s)" % record)
        else:
            self.record_button.configure(text="● Record  (%s)" % record)
        if self.state == "playing":
            self.repeat_button.configure(text="■ Stop repeating  (%s)" % repeat)
        else:
            self.repeat_button.configure(text="▶ Repeat  (%s)" % repeat)
        self.record_button.state(["disabled"] if self.state == "playing" else ["!disabled"])
        self.repeat_button.state(["disabled"] if self.state == "recording" else ["!disabled"])
        idle = self.state == "idle"
        self.settings_button.state(["!disabled"] if idle else ["disabled"])
        self.picker.state(["readonly", "!disabled"] if idle else ["disabled"])
        self.dot.configure(foreground=COLORS[self.state])

        if status is None:
            status = {"idle": "Ready", "recording": "Recording…", "playing": "Repeating…"}[self.state]
        if detail is None:
            detail = self._default_detail()
        self.status.configure(text=status)
        self.detail.configure(text=detail, foreground=GREY)

    def _default_detail(self) -> str:
        if self.state == "recording":
            return "Press %s to stop. Clicks on this window aren't recorded." % self._key("record")
        if self.state == "playing":
            how = " or move the mouse" if self.settings["stop_on_mouse_move"] else ""
            return "“%s” · press %s%s to stop" % (self._play_name, self._key("repeat"), how)
        name = self.choice.get()
        if not name:
            return "No recordings yet. Press %s to record one." % self._key("record")
        try:
            return "“%s” · %s" % (name, describe(self.store.load(name)))
        except (OSError, ValueError):
            return "“%s” can't be read." % name

    def notice(self, text: str, seconds: float = 5.0) -> None:
        """Show a message under the status for a few seconds."""
        self.detail.configure(text=text, foreground=WARN)
        if self._notice_job is not None:
            self.root.after_cancel(self._notice_job)
        self._notice_job = self.root.after(int(seconds * 1000), self._clear_notice)

    def _clear_notice(self) -> None:
        self._notice_job = None
        self.detail.configure(text=self._default_detail(), foreground=GREY)

    def _apply_window_settings(self) -> None:
        self.root.attributes("-topmost", bool(self.settings["always_on_top"]))
        try:
            self.root.attributes("-alpha", float(self.settings["opacity"]))
        except tk.TclError:
            pass

    def _virtual_screen(self):
        """(left, top, width, height) of the whole desktop, all monitors included."""
        if sys.platform == "win32":
            try:
                import ctypes

                metric = ctypes.windll.user32.GetSystemMetrics
                return metric(76), metric(77), metric(78), metric(79)
            except Exception:
                pass
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _place_window(self) -> None:
        self.root.update_idletasks()
        width = self.root.winfo_reqwidth()
        left, top, screen_w, screen_h = self._virtual_screen()
        pos = self.settings.get("window_position")
        if pos and (left - width + 60 <= pos[0] <= left + screen_w - 60
                    and top <= pos[1] <= top + screen_h - 60):
            x, y = pos
        else:  # top right corner of the main screen
            x, y = self.root.winfo_screenwidth() - width - 40, 60
        self.root.geometry("+%d+%d" % (x, y))

    def _window_position(self):
        try:
            geometry = self.root.geometry()  # "WxH+X+Y"
            _, x, y = geometry.replace("+-", "-").replace("-", "+-").split("+")[:3]
            return [int(x), int(y)]
        except (ValueError, tk.TclError):
            return None

    def _window_rect(self):
        """The window on screen, title bar and border included, plus a margin."""
        r = self.root
        rx, ry = r.winfo_rootx(), r.winfo_rooty()
        fx, fy = r.winfo_x(), r.winfo_y()
        border = max(0, rx - fx)
        margin = 6
        return (min(rx, fx) - margin, min(ry, fy) - margin,
                rx + r.winfo_width() + border + margin, ry + r.winfo_height() + border + margin)

    def _on_configure(self, event) -> None:
        if event.widget is self.root:
            self.recorder.set_ignore_regions([self._window_rect()])

    def _screen(self):
        return self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    # -- recordings list ----------------------------------------------------

    def refresh_recordings(self, select: Optional[str] = None) -> None:
        names = self.store.names()
        self.picker.configure(values=names)
        current = self.choice.get()
        if select in names:
            self.choice.set(select)
        elif current not in names:
            self.choice.set(names[0] if names else "")
        if self.state == "idle":
            self._show_state()

    def _picked(self) -> None:
        self.settings["last_recording"] = self.choice.get()
        self._save_settings()
        self._show_state()

    def _save_settings(self) -> None:
        try:
            save_settings(self.settings_path, self.settings)
        except OSError as exc:
            log.exception("could not save settings")
            self.notice("Couldn't save settings: %s" % exc)

    # -- hotkeys ------------------------------------------------------------

    def on_hotkey(self, action: str) -> None:
        if self.dialog is not None:
            # A second press of the repeat key closes its prompt.
            if action == "repeat" and isinstance(self.dialog, RepeatDialog):
                self.dialog.cancel()
            return
        if action == "record":
            self.toggle_record()
        elif action == "repeat":
            self.toggle_repeat()

    # -- recording ----------------------------------------------------------

    def toggle_record(self) -> None:
        if self.dialog is not None:
            return
        if self.state == "playing":
            self.notice("Stop repeating first (%s)." % self._key("repeat"))
        elif self.state == "recording":
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self) -> None:
        self.recorder.set_ignore_regions([self._window_rect()])
        self.recorder.start(record_moves=bool(self.settings["record_mouse_movement"]))
        self.mouse_hook = MouseHook(self.recorder)
        try:
            self.mouse_hook.start()
        except Exception as exc:
            log.exception("mouse hook failed")
            self.recorder.stop()
            self.mouse_hook = None
            messagebox.showerror("Can't record", "RinseNRepeat couldn't watch the mouse.\n\n%s" % exc,
                                 parent=self.root)
            return
        log.info("recording started")
        self.state = "recording"
        self._show_state()
        self._tick()

    def _tick(self) -> None:
        if self.state != "recording":
            return
        seconds = int(self.recorder.elapsed())
        clicks = self.recorder.click_count()
        self.status.configure(text="Recording…  %d:%02d · %d click%s"
                              % (seconds // 60, seconds % 60, clicks, "" if clicks == 1 else "s"))
        self.root.after(200, self._tick)

    def stop_recording(self) -> None:
        recording = self.recorder.stop(screen=self._screen())
        if self.mouse_hook is not None:
            self.mouse_hook.stop()
            self.mouse_hook = None
        self.state = "idle"
        log.info("recording stopped: %d clicks", len(recording.clicks))
        if not recording.clicks:
            self._show_state()
            self.notice("Nothing to save: no clicks were recorded.")
            return
        self._show_state(status="Saving…")
        self.dialog = SaveDialog(self.root, recording, self.store, self._saved)

    def _saved(self, name: Optional[str]) -> None:
        self.dialog = None
        if name is None:
            self._show_state()
            self.notice("Recording discarded.")
            return
        self.settings["last_recording"] = name
        self._save_settings()
        self.refresh_recordings(select=name)
        self._show_state(status="Saved “%s”" % name)

    # -- repeating ----------------------------------------------------------

    def toggle_repeat(self) -> None:
        if self.dialog is not None:
            return
        if self.state == "recording":
            self.notice("Stop recording first (%s)." % self._key("record"))
        elif self.state == "playing":
            if self.player is not None:
                self.player.stop()
            self.status.configure(text="Stopping…")
        else:
            self.ask_repeat()

    def ask_repeat(self) -> None:
        if not self.store.names():
            self.notice("Record something first: press %s." % self._key("record"))
            return
        self.dialog = RepeatDialog(self.root, self.store, self.choice.get(), self.settings,
                                   self._screen(), self._repeat_answered)

    def _repeat_answered(self, answer: Optional[dict]) -> None:
        self.dialog = None
        if answer is None:
            return
        name = answer["name"]
        try:
            recording = self.store.load(name)
            mouse = PynputMouse()
        except Exception as exc:
            log.exception("could not start playback")
            messagebox.showerror("Can't repeat", "Couldn't start “%s”.\n\n%s" % (name, exc),
                                 parent=self.root)
            return
        self.choice.set(name)
        self.settings["last_recording"] = name
        self._save_settings()
        s = self.settings
        self.player = Player(
            recording, mouse,
            repeats=answer["repeats"], pause=answer["pause"],
            speed=s["playback_speed"], skip_initial_wait=s["skip_initial_wait"],
            stop_on_mouse_move=s["stop_on_mouse_move"],
            on_status=lambda text: self.call_soon(self._player_status, text),
            on_done=lambda reason, runs: self.call_soon(self._player_done, reason, runs),
        )
        self._play_name = name
        self.state = "playing"
        self._show_state()
        log.info("repeating %r: repeats=%s pause=%s", name, answer["repeats"], answer["pause"])
        self.player.start()

    def _player_status(self, text: str) -> None:
        if self.state == "playing":
            self.status.configure(text=text)

    def _player_done(self, reason: str, runs: int) -> None:
        player, self.player = self.player, None
        self.state = "idle"
        done = "%d full run%s" % (runs, "" if runs == 1 else "s")
        if reason == "finished":
            self._show_state(status="Done: ran “%s” %d time%s"
                             % (self._play_name, runs, "" if runs == 1 else "s"))
        elif reason == "mouse":
            self._show_state(status="Stopped: the mouse moved (%s)" % done)
            self.notice("Moving the mouse stops repeating. You can turn this off in Settings.",
                        seconds=8)
        elif reason == "error":
            error = getattr(player, "error", None)
            self._show_state(status="Stopped: playback failed")
            self.notice("Playback failed: %s" % error, seconds=10)
        else:
            self._show_state(status="Stopped (%s)" % done)
        log.info("repeat ended: %s after %d runs", reason, runs)

    # -- settings -----------------------------------------------------------

    def open_settings(self) -> None:
        if self.dialog is not None or self.state != "idle":
            return
        self.dialog = SettingsDialog(
            self.root, self.settings, self.store,
            capture=lambda done: self.hotkeys.capture_next(
                lambda combo: self.call_soon(done, combo)),
            cancel_capture=self.hotkeys.cancel_capture,
            on_added=self._recordings_added,
            on_done=self._settings_done)

    def _recordings_added(self, names) -> None:
        self.settings["last_recording"] = names[0]
        self._save_settings()
        self.refresh_recordings(select=names[0])

    def _settings_done(self, changes: Optional[dict]) -> None:
        self.dialog = None
        self.hotkeys.cancel_capture()
        if changes is None:
            return
        self.settings.update(changes)
        self._save_settings()
        self.hotkeys.set_bindings(self.settings["hotkeys"])
        self._apply_window_settings()
        self._show_state(status="Settings saved")

    # -- quitting -----------------------------------------------------------

    def quit(self) -> None:
        if self.state == "recording":
            if not messagebox.askyesno("Quit", "Stop recording and quit without saving it?",
                                       parent=self.root):
                return
            self.recorder.stop()
        if self.mouse_hook is not None:
            self.mouse_hook.stop()
        if self.player is not None:
            self.player.stop()
            self.player.join(1.0)
        self.keyboard.stop()
        position = self._window_position()
        if position:
            self.settings["window_position"] = position
        self._save_settings()
        self.root.destroy()


def _setup_logging(folder: Path) -> None:
    handlers = [logging.StreamHandler()]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            folder / "rinsenrepeat.log", maxBytes=500_000, backupCount=1, encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _make_dpi_aware() -> None:
    """On Windows, use real pixels so recorded and replayed positions agree at any display scale."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def main() -> int:
    folder = data_dir()
    _setup_logging(folder)
    _make_dpi_aware()
    log.info("RinseNRepeat %s starting; files in %s", __version__, folder)
    # Tk objects must only ever be destroyed on Tk's own thread. Python's automatic
    # garbage collector can run on any thread, including the mouse and keyboard
    # hooks', and deleting a closed dialog's Tk variables there deadlocks the app.
    # So it's turned off, and the App collects garbage on Tk's thread instead.
    gc.disable()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print("RinseNRepeat needs a desktop to run on: %s" % exc, file=sys.stderr)
        return 1
    if sys.platform.startswith("linux"):
        try:
            ttk.Style(root).theme_use("clam")
        except tk.TclError:
            pass
    try:
        import pynput  # noqa: F401  (fails early if the mouse/keyboard can't be reached)
    except Exception as exc:
        log.exception("can't reach the mouse and keyboard")
        root.withdraw()
        messagebox.showerror(
            "RinseNRepeat can't start",
            "It couldn't get access to the mouse and keyboard.\n\n%s" % exc)
        return 1

    def report(exc_type, exc, tb):
        log.error("unexpected error", exc_info=(exc_type, exc, tb))

    root.report_callback_exception = report
    App(root, folder)
    root.mainloop()
    return 0
