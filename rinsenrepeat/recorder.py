"""Recording clicks and drags: where, when, which button, and the way the pointer went."""

from __future__ import annotations

import sys
import threading
import time
from datetime import datetime
from typing import Callable, List, Optional, Sequence, Tuple

from .storage import BUTTONS, Click, Move, Recording

Rect = Tuple[int, int, int, int]  # left, top, right, bottom (inclusive)
MOVE_INTERVAL = 0.005  # seconds between recorded moves, at least: keeps all of a trackpad's


class Recorder:
    """Collects mouse events into a Recording.

    ``on_click`` and ``on_move`` are called from the mouse hook's thread;
    ``start`` and ``stop`` from the app. ``when`` is when it happened, on
    ``clock``'s clock; without it, that's now. Clicks inside the ignored
    regions (the RinseNRepeat window itself) are left out, so pressing its
    Stop button doesn't end up in the routine.

    The pointer's path is always recorded while a button is held, because a
    drag needs it. The way between clicks is only recorded if asked for.
    """

    def __init__(self, clock: Callable[[], float] = time.perf_counter):
        self._clock = clock
        self._lock = threading.Lock()
        self._ignore: List[Rect] = []
        self.active = False
        self._reset()

    def _reset(self):
        self._t0 = 0.0
        self._clicks: List[Click] = []
        self._moves: List[Move] = []
        self._open = {}          # button -> (Click, press time) while held
        self._ignored = set()    # buttons whose press was ignored
        self._record_moves = False
        self._move_interval = 0.0
        self._last_move = None   # time of the latest move we kept
        self._skipped = None     # the move after it, if it came too soon to keep

    def set_ignore_regions(self, rects: Sequence[Rect]) -> None:
        with self._lock:
            self._ignore = list(rects)

    def _ignored_at(self, x, y) -> bool:
        return any(l <= x <= r and t <= y <= b for l, t, r, b in self._ignore)

    def start(self, record_moves: bool = False, move_interval: float = MOVE_INTERVAL) -> None:
        with self._lock:
            self._reset()
            self._record_moves = record_moves
            self._move_interval = move_interval
            self._t0 = self._clock()
            self.active = True

    def elapsed(self) -> float:
        with self._lock:
            return self._clock() - self._t0 if self.active else 0.0

    def click_count(self) -> int:
        with self._lock:
            return len(self._clicks)

    def _time(self, when: Optional[float]) -> float:
        return max(0.0, (self._clock() if when is None else when) - self._t0)

    def on_click(self, x, y, button: str, pressed: bool, when: Optional[float] = None) -> None:
        if button not in BUTTONS:
            return
        with self._lock:
            if not self.active:
                return
            t = self._time(when)
            self._keep_skipped()  # where the pointer came to rest before this
            if pressed:
                if self._ignored_at(x, y):
                    self._ignored.add(button)
                    return
                click = Click(time=round(t, 3), x=int(round(x)), y=int(round(y)), button=button)
                self._clicks.append(click)
                self._open[button] = (click, t)
                self._last_move = None  # don't miss the start of a drag
            else:
                if button in self._ignored:
                    self._ignored.discard(button)
                    return
                held = self._open.pop(button, None)
                if held is not None:
                    click, pressed_at = held
                    click.hold = round(max(0.0, t - pressed_at), 3)
                    click.release_x, click.release_y = int(round(x)), int(round(y))

    def on_move(self, x, y, when: Optional[float] = None) -> None:
        with self._lock:
            if not (self.active and (self._record_moves or self._open)):
                return
            if not self._open and self._ignored_at(x, y):
                return
            t = self._time(when)
            move = Move(time=round(t, 3), x=int(round(x)), y=int(round(y)))
            if self._last_move is not None and t - self._last_move < self._move_interval:
                self._skipped = move
                return
            if self._skipped is not None and t - self._skipped.time >= self._move_interval:
                self._keep_skipped()  # the pointer rested there
            self._skipped = None
            self._last_move = t
            self._moves.append(move)

    def _keep_skipped(self) -> None:
        if self._skipped is not None:
            self._moves.append(self._skipped)
            self._last_move, self._skipped = self._skipped.time, None

    def stop(self, screen: Optional[Tuple[int, int]] = None) -> Recording:
        with self._lock:
            end = self._clock() - self._t0
            self.active = False
            for click, pressed_at in self._open.values():  # still held at stop
                click.hold = round(max(0.0, end - pressed_at), 3)
            clicks = list(self._clicks)
            # The routine ends with its last click: drop the wandering after it
            # (usually the trip to the Stop button).
            last = max((c.time + c.hold for c in clicks), default=0.0)
            moves = [m for m in self._moves if m.time <= last] if clicks else []
            self._reset()
        return Recording(
            clicks=clicks,
            moves=moves,
            duration=round(end, 3),
            created=datetime.now().isoformat(timespec="seconds"),
            screen=screen,
        )


class MouseHook:
    """Feeds system-wide mouse events into a Recorder, using pynput."""

    def __init__(self, recorder: Recorder):
        self.recorder = recorder
        self._listener = None

    def start(self) -> None:
        if sys.platform == "darwin":
            from .mac import MouseListener as Listener
        else:
            from pynput.mouse import Listener
        self._listener = Listener(on_click=self._on_click, on_move=self._on_move)
        self._listener.daemon = True
        self._listener.start()
        self._listener.wait()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _on_click(self, x, y, button, pressed, injected=False):
        self.recorder.on_click(x, y, getattr(button, "name", ""), pressed, self._when())

    def _on_move(self, x, y, injected=False):
        self.recorder.on_move(x, y, self._when())

    def _when(self) -> Optional[float]:
        return getattr(self._listener, "when", None)  # only the Mac's knows
