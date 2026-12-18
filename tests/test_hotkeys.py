from types import SimpleNamespace

from rinsenrepeat import hotkeys
from rinsenrepeat.hotkeys import HotkeyManager


def test_parse_and_normalize():
    assert hotkeys.normalize("F5") == "f5"
    assert hotkeys.normalize("Shift+Ctrl+R") == "ctrl+shift+r"
    assert hotkeys.normalize("control + option + Page Up") == "ctrl+alt+page_up"
    assert hotkeys.normalize("win+f6") == "cmd+f6"
    assert hotkeys.normalize("ctrl") is None          # modifiers alone
    assert hotkeys.normalize("a+b") is None           # two ordinary keys
    assert hotkeys.normalize("") is None
    assert hotkeys.normalize("ctrl++") is None        # the + key is spelled "plus"
    assert hotkeys.normalize("ctrl+plus") == "ctrl+plus"


def test_display():
    assert hotkeys.display("f5") == "F5"
    assert hotkeys.display("ctrl+shift+r") == "Ctrl+Shift+R"
    assert hotkeys.display("alt+page_down") == "Alt+Page Down"
    assert hotkeys.display("cmd+f6", platform="darwin") == "Cmd+F6"
    assert hotkeys.display("cmd+f6", platform="win32") == "Win+F6"
    assert hotkeys.display("ctrl+plus") == "Ctrl++"
    assert hotkeys.display("num7") == "Num 7"


def test_windows_virtual_keys():
    assert hotkeys.win_vk_name(0x74) == "f5"
    assert hotkeys.win_vk_name(0x75) == "f6"
    assert hotkeys.win_vk_name(0x87) == "f24"
    assert hotkeys.win_vk_name(0x41) == "a"
    assert hotkeys.win_vk_name(0x39) == "9"
    assert hotkeys.win_vk_name(0xA2) == "ctrl"
    assert hotkeys.win_vk_name(0x5B) == "cmd"
    assert hotkeys.win_vk_name(0xFF) is None


class FakeKey:
    """Stands in for a pynput Key enum member (has .name)."""

    def __init__(self, name):
        self.name = name


def test_pynput_key_names():
    assert hotkeys.pynput_key_name(FakeKey("f5")) == "f5"
    assert hotkeys.pynput_key_name(FakeKey("ctrl_l")) == "ctrl"
    assert hotkeys.pynput_key_name(FakeKey("alt_gr")) == "alt"
    code = lambda char=None, vk=None: SimpleNamespace(char=char, vk=vk)
    assert hotkeys.pynput_key_name(code("R"), platform="linux") == "r"
    assert hotkeys.pynput_key_name(code("+"), platform="linux") == "plus"
    # Ctrl+R on Windows arrives as a control character; the key code still says R.
    assert hotkeys.pynput_key_name(code("\x12", 0x52), platform="win32") == "r"
    # Shift+1 on macOS arrives as "!"; the key code still says 1.
    assert hotkeys.pynput_key_name(code("!", 18), platform="darwin") == "1"
    assert hotkeys.pynput_key_name(code(None, 999), platform="linux") == "vk999"
    assert hotkeys.pynput_key_name(None) is None


def make_manager(bindings=None):
    fired = []
    manager = HotkeyManager(fired.append)
    manager.set_bindings(bindings or {"record": "f5", "repeat": "f6"})
    return manager, fired


def test_plain_hotkeys_fire_once_per_press():
    manager, fired = make_manager()
    assert manager.feed("f5", True) is True
    assert manager.feed("f5", True) is True   # held key auto-repeats: swallowed, not re-fired
    assert manager.feed("f5", False) is True  # its release is swallowed too
    assert manager.feed("f6", True) is True
    manager.feed("f6", False)
    assert fired == ["record", "repeat"]


def test_other_keys_pass_through():
    manager, fired = make_manager()
    assert manager.feed("a", True) is False
    assert manager.feed("a", False) is False
    assert manager.feed("f7", True) is False
    assert fired == []


def test_modifiers_must_match_exactly():
    manager, fired = make_manager({"record": "ctrl+alt+r", "repeat": "f6"})
    manager.feed("r", True)
    manager.feed("r", False)
    manager.feed("ctrl", True)
    manager.feed("r", True)       # ctrl+r: not the binding
    manager.feed("r", False)
    manager.feed("alt", True)
    manager.feed("r", True)       # ctrl+alt+r
    manager.feed("r", False)
    manager.feed("alt", False)
    manager.feed("ctrl", False)
    manager.feed("f6", True)      # nothing held any more
    manager.feed("f6", False)
    manager.feed("shift", True)
    manager.feed("f6", True)      # shift+f6 is not f6
    assert fired == ["record", "repeat"]


def test_mods_override_ignores_stuck_state():
    manager, fired = make_manager()
    manager.feed("cmd", True)                 # its release never arrives (e.g. Win+L)
    manager.feed("f5", True, mods=set())      # Windows asks the OS instead
    assert fired == ["record"]


def test_disabled_manager_does_nothing():
    manager, fired = make_manager()
    manager.enabled = False
    assert manager.feed("f5", True) is False
    assert fired == []


def test_capture_reports_the_next_combination_instead_of_firing():
    manager, fired = make_manager()
    captured = []
    manager.capture_next(captured.append)
    manager.feed("ctrl", True)
    manager.feed("shift", True)
    assert manager.feed("f5", True) is True
    manager.feed("f5", False)
    manager.feed("shift", False)
    manager.feed("ctrl", False)
    assert captured == ["ctrl+shift+f5"]
    assert fired == []
    manager.feed("f5", True)                  # back to normal afterwards
    assert fired == ["record"]


def test_capture_escape_cancels():
    manager, _ = make_manager()
    captured = []
    manager.capture_next(captured.append)
    manager.feed("esc", True)
    assert captured == [None]


def test_set_bindings_replaces_old_ones():
    manager, fired = make_manager()
    manager.set_bindings({"record": "f9", "repeat": "f10"})
    manager.feed("f5", True)
    manager.feed("f5", False)
    manager.feed("f9", True)
    assert fired == ["record"]
