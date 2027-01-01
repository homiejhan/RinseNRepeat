"""Global hotkeys: naming keys, parsing bindings, and matching key presses.

A hotkey is written as lowercase names joined by "+", modifiers first in a
fixed order and one ordinary key last: "f5", "ctrl+shift+r", "alt+f6".
The "+" key itself is called "plus".

Everything above ``KeyboardHook`` is plain Python, so it can be tested
without a display. ``KeyboardHook`` connects it to pynput.
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Callable, Dict, Iterable, Optional, Tuple

log = logging.getLogger(__name__)

MODIFIERS = ("ctrl", "alt", "shift", "cmd")

# pynput's names for left/right modifier variants -> our modifier names.
_MODIFIER_ALIASES = {
    "ctrl": "ctrl", "ctrl_l": "ctrl", "ctrl_r": "ctrl",
    "alt": "alt", "alt_l": "alt", "alt_r": "alt", "alt_gr": "alt",
    "shift": "shift", "shift_l": "shift", "shift_r": "shift",
    "cmd": "cmd", "cmd_l": "cmd", "cmd_r": "cmd",
}

# Other spellings a person might type into settings.json.
_TYPED_ALIASES = {
    "control": "ctrl", "option": "alt", "opt": "alt",
    "win": "cmd", "windows": "cmd", "super": "cmd", "command": "cmd", "meta": "cmd",
    "escape": "esc", "return": "enter", "del": "delete", "ins": "insert",
    "pgup": "page_up", "pgdn": "page_down", "+": "plus",
}

# Windows virtual-key codes -> key names. Matches pynput's names for special keys.
_WIN_VK: Dict[int, str] = {
    0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x13: "pause",
    0x14: "caps_lock", 0x1B: "esc", 0x20: "space", 0x21: "page_up",
    0x22: "page_down", 0x23: "end", 0x24: "home", 0x25: "left", 0x26: "up",
    0x27: "right", 0x28: "down", 0x2C: "print_screen", 0x2D: "insert",
    0x2E: "delete", 0x5D: "menu", 0x90: "num_lock", 0x91: "scroll_lock",
    0x10: "shift", 0xA0: "shift", 0xA1: "shift",
    0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt",
    0x5B: "cmd", 0x5C: "cmd",
    0x6A: "num_multiply", 0x6B: "num_add", 0x6D: "num_subtract",
    0x6E: "num_decimal", 0x6F: "num_divide",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}
_WIN_VK.update({0x70 + i: "f%d" % (i + 1) for i in range(24)})      # F1-F24
_WIN_VK.update({0x41 + i: chr(ord("a") + i) for i in range(26)})    # A-Z
_WIN_VK.update({0x30 + i: str(i) for i in range(10)})               # 0-9
_WIN_VK.update({0x60 + i: "num%d" % i for i in range(10)})          # numpad 0-9

# macOS key codes (US layout positions) for letters, digits and punctuation.
# Used so that Ctrl+A or Shift+1 still read as "a" and "1".
_MAC_VK: Dict[int, str] = {
    0: "a", 1: "s", 2: "d", 3: "f", 4: "h", 5: "g", 6: "z", 7: "x", 8: "c",
    9: "v", 11: "b", 12: "q", 13: "w", 14: "e", 15: "r", 16: "y", 17: "t",
    18: "1", 19: "2", 20: "3", 21: "4", 22: "6", 23: "5", 24: "=", 25: "9",
    26: "7", 27: "-", 28: "8", 29: "0", 30: "]", 31: "o", 32: "u", 33: "[",
    34: "i", 35: "p", 37: "l", 38: "j", 39: "'", 40: "k", 41: ";", 42: "\\",
    43: ",", 44: "/", 45: "n", 46: "m", 47: ".", 50: "`",
}

_DISPLAY = {
    "esc": "Esc", "enter": "Enter", "space": "Space", "tab": "Tab",
    "backspace": "Backspace", "delete": "Delete", "insert": "Insert",
    "home": "Home", "end": "End", "page_up": "Page Up", "page_down": "Page Down",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "print_screen": "Print Screen", "scroll_lock": "Scroll Lock",
    "num_lock": "Num Lock", "caps_lock": "Caps Lock", "pause": "Pause",
    "menu": "Menu", "plus": "+", "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift",
}


def _cmd_label(platform: str = sys.platform) -> str:
    if platform == "darwin":
        return "Cmd"
    if platform == "win32":
        return "Win"
    return "Super"


def _clean_part(part: str) -> str:
    part = part.strip().lower().replace(" ", "_")
    return _TYPED_ALIASES.get(part, part)


def parse(text: str) -> Optional[Tuple[frozenset, str]]:
    """Split a hotkey string into (modifiers, key). Returns None if invalid."""
    if not isinstance(text, str):
        return None
    parts = [_clean_part(p) for p in text.split("+")]
    if not parts or any(not p for p in parts):
        return None
    mods = set()
    key = None
    for part in parts:
        if part in MODIFIERS:
            mods.add(part)
        elif key is None:
            key = part
        else:
            return None  # two ordinary keys
    if key is None:
        return None  # modifiers alone are not a hotkey
    return frozenset(mods), key


def format_hotkey(mods: Iterable[str], key: str) -> str:
    mods = set(mods)
    return "+".join([m for m in MODIFIERS if m in mods] + [key])


def normalize(text: str) -> Optional[str]:
    parsed = parse(text)
    if parsed is None:
        return None
    return format_hotkey(*parsed)


def display(text: str, platform: str = sys.platform) -> str:
    """Human-readable form: "ctrl+shift+f5" -> "Ctrl+Shift+F5"."""
    parsed = parse(text)
    if parsed is None:
        return text or "(none)"
    mods, key = parsed
    labels = []
    for name in [m for m in MODIFIERS if m in mods] + [key]:
        if name == "cmd":
            labels.append(_cmd_label(platform))
        elif name in _DISPLAY:
            labels.append(_DISPLAY[name])
        elif len(name) == 1:
            labels.append(name.upper())
        elif name[0] == "f" and name[1:].isdigit():
            labels.append(name.upper())
        elif name.startswith("num") and name[3:].isdigit():
            labels.append("Num " + name[3:])
        else:
            labels.append(name.replace("_", " ").title())
    return "+".join(labels)


def win_vk_name(vk: int) -> Optional[str]:
    """Name of a Windows virtual-key code, or None for keys we don't name."""
    return _WIN_VK.get(vk)


def pynput_key_name(key, platform: str = sys.platform) -> Optional[str]:
    """Name of a pynput ``Key`` or ``KeyCode``, regardless of modifiers held."""
    if key is None:
        return None
    name = getattr(key, "name", None)
    if isinstance(name, str):  # a pynput Key enum member such as Key.f5
        return _MODIFIER_ALIASES.get(name, name)
    vk = getattr(key, "vk", None)
    char = getattr(key, "char", None)
    if platform == "darwin" and vk in _MAC_VK:
        return _MAC_VK[vk]
    if platform == "win32" and vk in _WIN_VK:
        return _WIN_VK[vk]
    if char:
        if char == "+":
            return "plus"
        if char.isprintable() and not char.isspace():
            return char.lower()
    if vk is not None:
        return "vk%d" % vk
    return None


class HotkeyManager:
    """Matches a stream of key presses against the bindings.

    ``feed`` is called from the keyboard hook's thread for every key press
    and release. When a binding matches, ``on_action(action)`` is called on
    that same thread, so it must be quick and thread-safe (the app just puts
    the action on a queue).
    """

    def __init__(self, on_action: Callable[[str], None]):
        self._on_action = on_action
        self._lock = threading.Lock()
        self._bindings: Dict[str, str] = {}  # hotkey string -> action
        self._mods: set = set()
        self._down: Dict[str, bool] = {}     # held ordinary keys -> was it consumed
        self._capture: Optional[Callable[[Optional[str]], None]] = None
        self.enabled = True

    def set_bindings(self, bindings: Dict[str, str]) -> None:
        """``bindings`` maps action -> hotkey string, e.g. {"record": "f5"}."""
        table = {}
        for action, text in bindings.items():
            combo = normalize(text)
            if combo:
                table[combo] = action
        with self._lock:
            self._bindings = table

    def capture_next(self, callback: Callable[[Optional[str]], None]) -> None:
        """Report the next key combination to ``callback`` instead of acting on it.

        Esc on its own cancels and reports None.
        """
        with self._lock:
            self._capture = callback

    def cancel_capture(self) -> None:
        with self._lock:
            self._capture = None

    def feed(self, name: str, down: bool, mods: Optional[Iterable[str]] = None) -> bool:
        """Process one key event. Returns True if the event was used as a hotkey.

        ``mods`` overrides the tracked modifier state (Windows reads it from
        the OS, which never gets stuck).
        """
        callback = None
        argument = None
        with self._lock:
            if name in MODIFIERS:
                if down:
                    self._mods.add(name)
                else:
                    self._mods.discard(name)
                return False
            if not down:
                return self._down.pop(name, False)
            if name in self._down:  # key auto-repeat while held
                return self._down[name]
            held = set(mods) if mods is not None else set(self._mods)
            combo = format_hotkey(held, name)
            if self._capture is not None:
                callback, self._capture = self._capture, None
                argument = None if (name == "esc" and not held) else combo
                self._down[name] = True
            else:
                action = self._bindings.get(combo) if self.enabled else None
                self._down[name] = action is not None
                if action is not None:
                    callback, argument = self._on_action, action
        if callback is not None:
            try:
                callback(argument)
            except Exception:  # never let a callback kill the keyboard hook
                log.exception("hotkey callback failed")
            return True
        return False


def _mac_listener_class():
    """pynput's keyboard listener, without its keyboard layout lookup.

    pynput looks the layout up on the listener's own thread, and then never
    uses it. macOS only allows that on the main thread, and can end the whole
    app over it, so skip it.
    """
    from pynput import keyboard

    class MacListener(keyboard.Listener):
        def _run(self):
            super(keyboard.Listener, self)._run()  # past keyboard.Listener's own _run

    return MacListener


class KeyboardHook:
    """Feeds system-wide key events into a HotkeyManager, using pynput.

    On Windows, keys used as hotkeys are swallowed so that, for example, F5
    stops the recording without also reloading the browser you were in.
    """

    _WM_KEYDOWN, _WM_KEYUP, _WM_SYSKEYDOWN, _WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105

    def __init__(self, manager: HotkeyManager):
        self.manager = manager
        self._listener = None
        self._get_key_state = None

    def start(self) -> None:
        from pynput import keyboard

        if sys.platform == "win32":
            try:
                import ctypes

                self._get_key_state = ctypes.windll.user32.GetAsyncKeyState
            except Exception:
                self._get_key_state = None
            self._listener = keyboard.Listener(win32_event_filter=self._win32_filter)
        else:
            listener = _mac_listener_class() if sys.platform == "darwin" else keyboard.Listener
            self._listener = listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()
        self._listener.wait()

    @property
    def trusted(self) -> bool:
        """False on macOS when the app lacks Accessibility / Input Monitoring access."""
        return bool(getattr(self._listener, "IS_TRUSTED", True))

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _on_press(self, key, injected=False):
        name = pynput_key_name(key)
        if name:
            self.manager.feed(name, True)

    def _on_release(self, key, injected=False):
        name = pynput_key_name(key)
        if name:
            self.manager.feed(name, False)

    def _win_mods(self):
        if self._get_key_state is None:
            return None
        pressed = lambda vk: bool(self._get_key_state(vk) & 0x8000)
        mods = set()
        if pressed(0x11):
            mods.add("ctrl")
        if pressed(0x12):
            mods.add("alt")
        if pressed(0x10):
            mods.add("shift")
        if pressed(0x5B) or pressed(0x5C):
            mods.add("cmd")
        return mods

    def _win32_filter(self, msg, data):
        # Runs inside the Windows keyboard hook: keep it short.
        suppress = False
        try:
            down = msg in (self._WM_KEYDOWN, self._WM_SYSKEYDOWN)
            up = msg in (self._WM_KEYUP, self._WM_SYSKEYUP)
            if down or up:
                name = win_vk_name(data.vkCode)
                if name:
                    mods = self._win_mods() if down and name not in MODIFIERS else None
                    suppress = self.manager.feed(name, down, mods)
        except Exception:
            log.exception("keyboard filter failed")
        if suppress and self._listener is not None:
            self._listener.suppress_event()  # raises; pynput swallows the key
        return True
