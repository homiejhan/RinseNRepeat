"""Where RinseNRepeat keeps its files, and how it reads and writes them.

Everything lives in one folder per user:

* Windows: %APPDATA%\\RinseNRepeat
* macOS:   ~/Library/Application Support/RinseNRepeat
* Linux:   ~/.local/share/RinseNRepeat

Set the RINSENREPEAT_HOME environment variable to use another folder.
Inside it, ``settings.json`` holds the settings and ``recordings/`` holds one
JSON file per recording, named after the recording.
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
import tempfile
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Sequence, Tuple

from . import hotkeys

APP_NAME = "RinseNRepeat"
FORMAT_VERSION = 1
BUTTONS = ("left", "right")


def data_dir() -> Path:
    override = os.environ.get("RINSENREPEAT_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / APP_NAME


def write_json(path: Path, data) -> None:
    """Write JSON so that a crash midway never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------
# Settings

DEFAULT_SETTINGS = {
    "hotkeys": {"record": "f5", "repeat": "f6"},
    # Recording
    "record_mouse_movement": False,
    # Repeating: the values the "Start repeating" prompt starts with
    "repeat_count": 5,
    "repeat_forever": False,
    "repeat_pause": 1.0,
    "playback_speed": 1.0,
    "skip_initial_wait": False,
    "stop_on_mouse_move": True,
    # Window
    "always_on_top": True,
    "opacity": 0.95,
    # Remembered between launches
    "last_recording": None,
    "window_position": None,
}

LIMITS = {
    "repeat_count": (1, 1_000_000),
    "repeat_pause": (0.0, 86_400.0),
    "playback_speed": (0.1, 10.0),
    "opacity": (0.3, 1.0),
}


def _finite(value) -> bool:
    """True for an int or float that is an ordinary number: not a bool, NaN or infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too big to be a float
        return False


def _number(value, low, high, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or not (low <= value <= high):  # NaN or out of range
        return None
    return int(value) if integer else float(value)


def clean_settings(raw) -> dict:
    """Merge whatever was on disk over the defaults, dropping invalid values."""
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    if not isinstance(raw, dict):
        return settings

    keys = raw.get("hotkeys")
    if isinstance(keys, dict):
        chosen = {}
        for action in settings["hotkeys"]:
            combo = hotkeys.normalize(keys.get(action)) if isinstance(keys.get(action), str) else None
            if combo:
                chosen[action] = combo
        merged = dict(settings["hotkeys"], **chosen)
        if len(set(merged.values())) == len(merged):  # no two actions on one key
            settings["hotkeys"] = merged

    for name in ("record_mouse_movement", "repeat_forever", "skip_initial_wait",
                 "stop_on_mouse_move", "always_on_top"):
        if isinstance(raw.get(name), bool):
            settings[name] = raw[name]

    for name, (low, high) in LIMITS.items():
        value = _number(raw.get(name), low, high, integer=(name == "repeat_count"))
        if value is not None:
            settings[name] = value

    if isinstance(raw.get("last_recording"), str):
        settings["last_recording"] = raw["last_recording"]

    pos = raw.get("window_position")
    if (isinstance(pos, list) and len(pos) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) for v in pos)):
        settings["window_position"] = pos
    return settings


def load_settings(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = None
    return clean_settings(raw)


def save_settings(path: Path, settings: dict) -> None:
    write_json(path, clean_settings(settings))


# --------------------------------------------------------------------------
# Recordings

@dataclass
class Click:
    time: float     # seconds after the recording started
    x: int          # screen position of the click
    y: int
    button: str     # "left" or "right"
    hold: float = 0.0  # seconds the button was held down
    # Where the button was let go, if known (older recordings don't say).
    release_x: Optional[int] = None
    release_y: Optional[int] = None

    def to_dict(self) -> dict:
        data = asdict(self)
        if self.release_x is None or self.release_y is None:
            del data["release_x"], data["release_y"]
        return data


@dataclass
class Move:
    time: float
    x: int
    y: int


@dataclass
class Recording:
    name: str = ""
    clicks: List[Click] = field(default_factory=list)
    moves: List[Move] = field(default_factory=list)
    duration: float = 0.0
    created: str = ""
    screen: Optional[Tuple[int, int]] = None

    @property
    def length(self) -> float:
        """Seconds from the start of the recording to the end of its last click."""
        ends = [c.time + c.hold for c in self.clicks] + [m.time for m in self.moves]
        return max(ends) if ends else 0.0

    def to_dict(self) -> dict:
        return {
            "format": FORMAT_VERSION,
            "name": self.name,
            "created": self.created,
            "duration": round(self.duration, 3),
            "screen": list(self.screen) if self.screen else None,
            "clicks": [c.to_dict() for c in self.clicks],
            "moves": [asdict(m) for m in self.moves],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Recording":
        """Read a recording's JSON. Anything wrong with it raises ValueError."""
        if not isinstance(data, dict):
            raise ValueError("not a recording")

        def num(value, what):
            if not _finite(value):
                raise ValueError("bad %s: %r" % (what, value))
            return value

        def entries(what):
            items = data.get(what)
            if items is None:
                return []
            if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
                raise ValueError("bad %s: should be a list of objects" % what)
            return items

        clicks = []
        for item in entries("clicks"):
            button = item.get("button")
            if button not in BUTTONS:
                raise ValueError("bad button: %r" % (button,))
            release_x, release_y = item.get("release_x"), item.get("release_y")
            if (release_x is None) != (release_y is None):
                raise ValueError("bad release position: needs both release_x and release_y")
            if release_x is not None:
                release_x = int(num(release_x, "release_x"))
                release_y = int(num(release_y, "release_y"))
            clicks.append(Click(
                time=max(0.0, float(num(item.get("time"), "time"))),
                x=int(num(item.get("x"), "x")),
                y=int(num(item.get("y"), "y")),
                button=button,
                hold=max(0.0, float(num(item.get("hold", 0.0), "hold"))),
                release_x=release_x,
                release_y=release_y,
            ))
        moves = []
        for item in entries("moves"):
            moves.append(Move(
                time=max(0.0, float(num(item.get("time"), "time"))),
                x=int(num(item.get("x"), "x")),
                y=int(num(item.get("y"), "y")),
            ))
        clicks.sort(key=lambda c: c.time)
        moves.sort(key=lambda m: m.time)
        screen = data.get("screen")
        if not (isinstance(screen, (list, tuple)) and len(screen) == 2
                and all(isinstance(v, int) for v in screen)):
            screen = None
        duration = data.get("duration")
        return cls(
            name=str(data.get("name") or ""),
            clicks=clicks,
            moves=moves,
            duration=float(duration) if _finite(duration) else 0.0,
            created=str(data.get("created") or ""),
            screen=tuple(screen) if screen else None,
        )


_BAD_CHARS = set('<>:"/\\|?*')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {
    "LPT%d" % i for i in range(1, 10)}
MAX_NAME = 80


def check_name(raw: str) -> str:
    """Return the cleaned-up name, or raise ValueError with a message for the user."""
    name = " ".join((raw or "").split())
    if not name:
        raise ValueError("Give the recording a name.")
    bad = sorted({c for c in name if c in _BAD_CHARS or ord(c) < 32})
    if bad:
        raise ValueError("A name can't contain " + " ".join(bad))
    if name.startswith(".") or name.endswith("."):
        raise ValueError("A name can't start or end with a dot.")
    if name.split(".")[0].strip().upper() in _RESERVED:
        raise ValueError('"%s" is a name Windows reserves. Pick another.' % name)
    if len(name) > MAX_NAME:
        raise ValueError("Keep the name under %d characters." % MAX_NAME)
    return name


MAX_FILE = 200_000_000  # bytes; an hour of recorded mouse movement is about 30 MB


def read_files(paths: Sequence) -> Tuple[List[Recording], List[str]]:
    """Read recordings from .json files and from .zip files holding them.

    Returns the recordings, named after their files, and a line for each file
    that couldn't be used. Nothing is saved or unpacked.
    """
    recordings: Dict[str, Recording] = {}
    problems: List[str] = []

    def take(filename: str, content: bytes) -> None:
        try:
            recording = Recording.from_dict(json.loads(content.decode("utf-8-sig")))
            recording.name = check_name(PurePosixPath(filename).stem)
        except (ValueError, RecursionError) as exc:
            problems.append("%s: %s" % (filename, exc))
        else:
            recordings[recording.name.casefold()] = recording

    for path in map(Path, paths):
        try:
            if path.suffix.lower() != ".zip":
                if path.stat().st_size > MAX_FILE:
                    raise ValueError("too big to be a recording")
                take(path.name, path.read_bytes())
                continue
            with zipfile.ZipFile(path) as archive:
                files = [i for i in archive.infolist() if i.filename.lower().endswith(".json")
                         and not i.filename.startswith("__MACOSX/")]
                if not files:
                    raise ValueError("no recordings in it")
                for info in files:
                    # Some Windows programs write folder\\file.json into a zip.
                    name = PurePosixPath(info.filename.replace("\\", "/")).name
                    if info.file_size > MAX_FILE:
                        problems.append("%s: too big to be a recording" % name)
                    else:
                        take(name, archive.read(info))
        except (OSError, ValueError, RuntimeError, NotImplementedError,
                zipfile.BadZipFile, zlib.error) as exc:
            problems.append("%s: %s" % (path.name, exc))
    return list(recordings.values()), problems


class RecordingStore:
    """The folder of recordings. A recording's name is its file name."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def _path(self, name: str) -> Path:
        return self.folder / (name + ".json")

    def names(self) -> List[str]:
        """Saved recordings, most recently saved first."""
        if not self.folder.is_dir():
            return []
        files = [p for p in self.folder.glob("*.json") if not p.name.startswith(".")]
        files.sort(key=lambda p: (-p.stat().st_mtime, p.stem.lower()))
        return [p.stem for p in files]

    def find(self, name: str) -> Optional[str]:
        """The saved name matching ``name`` ignoring case, if there is one."""
        wanted = name.casefold()
        for existing in self.names():
            if existing.casefold() == wanted:
                return existing
        return None

    def load(self, name: str) -> Recording:
        """Raises OSError if the file can't be read, ValueError if it isn't a recording."""
        with open(self._path(name), encoding="utf-8") as f:
            recording = Recording.from_dict(json.load(f))
        recording.name = name
        return recording

    def save(self, recording: Recording, name: str) -> str:
        """Save under ``name``, replacing a recording with the same name."""
        name = check_name(name)
        existing = self.find(name)
        recording.name = name
        write_json(self._path(name), recording.to_dict())
        if existing and existing != name:
            old = self._path(existing)
            # On a case-sensitive disk "Foo" and "foo" are two files: drop the old one.
            if old.exists() and not old.samefile(self._path(name)):
                old.unlink()
        return name

    def add(self, recordings: Sequence[Recording]) -> List[str]:
        """Save recordings from ``read_files``, listed in the order given."""
        # The list shows the newest file first, so save the first one last.
        return [self.save(r, r.name) for r in reversed(recordings)][::-1]

    def delete(self, name: str) -> None:
        path = self._path(name)
        if path.exists():
            path.unlink()
