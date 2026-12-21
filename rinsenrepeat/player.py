"""Playing a recording back, over and over."""

from __future__ import annotations

import logging
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

from .storage import Recording

log = logging.getLogger(__name__)

MIN_HOLD = 0.015          # seconds a button stays down at the very least
DOUBLE_CLICK_TIME = 0.5   # presses closer than this count as a double click (macOS)
DOUBLE_CLICK_DISTANCE = 4

# Ties at the same instant: let go of buttons first, then move, then press.
_ORDER = {"release": 0, "move": 1, "press": 2}


@dataclass
class Step:
    time: float
    kind: str               # "move", "press" or "release"
    x: Optional[int] = 0    # a release with no position lets go wherever the pointer is
    y: Optional[int] = 0
    button: str = ""

    def sort_key(self):
        return (self.time, _ORDER[self.kind])


def build_timeline(recording: Recording, speed: float = 1.0,
                   skip_initial_wait: bool = False) -> List[Step]:
    """Turn a recording into timed steps, in seconds from the start of a run."""
    speed = max(float(speed), 0.01)
    clicks = sorted(recording.clicks, key=lambda c: c.time)
    offset = clicks[0].time if (skip_initial_wait and clicks) else 0.0
    steps: List[Step] = []
    for move in recording.moves:
        if move.time >= offset:
            steps.append(Step((move.time - offset) / speed, "move", move.x, move.y))
    for click in clicks:
        down = (click.time - offset) / speed
        up = max((click.time + click.hold - offset) / speed, down + MIN_HOLD)
        steps.append(Step(down, "press", click.x, click.y, click.button))
        steps.append(Step(up, "release", click.release_x, click.release_y, click.button))
    steps.sort(key=Step.sort_key)
    return steps


class PynputMouse:
    """Moves and clicks the real mouse."""

    def __init__(self):
        from pynput.mouse import Button, Controller

        self._mouse = Controller()
        self._buttons = {"left": Button.left, "right": Button.right}

    def position(self):
        return self._mouse.position

    def move_to(self, x, y):
        self._mouse.position = (x, y)

    def press(self, button, count=1):
        # macOS only treats presses as a double click when told the click
        # count; Windows and Linux work it out from the timing themselves.
        if sys.platform == "darwin" and hasattr(self._mouse, "_click"):
            self._mouse._click = count - 1
        self._mouse.press(self._buttons[button])

    def release(self, button):
        self._mouse.release(self._buttons[button])
        if sys.platform == "darwin" and hasattr(self._mouse, "_click"):
            self._mouse._click = None


class Player:
    """Runs a recording ``repeats`` times (None = until stopped) on a thread.

    ``on_status(text)`` and ``on_done(reason, runs)`` are called from the
    player's thread. ``reason`` is "finished", "stopped", "mouse" (you moved
    the mouse) or "error".
    """

    def __init__(self, recording: Recording, mouse, repeats: Optional[int] = 1,
                 pause: float = 0.0, speed: float = 1.0, skip_initial_wait: bool = False,
                 stop_on_mouse_move: bool = True,
                 on_status: Optional[Callable[[str], None]] = None,
                 on_done: Optional[Callable[[str, int], None]] = None,
                 clock: Callable[[], float] = time.perf_counter,
                 tolerance: float = 12.0):
        self.recording = recording
        self.mouse = mouse
        self.repeats = repeats
        self.pause = max(0.0, float(pause))
        self.speed = speed
        self.skip_initial_wait = skip_initial_wait
        self.stop_on_mouse_move = stop_on_mouse_move
        self.on_status = on_status or (lambda text: None)
        self.on_done = on_done or (lambda reason, runs: None)
        self.tolerance = tolerance
        self.runs_done = 0
        self.error: Optional[BaseException] = None
        self._clock = clock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._held = set()
        self._expected = None   # where we last put the pointer
        self._reason = "finished"
        self._last_press = None  # (button, x, y, time, count)

    # -- control ------------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self.run, name="player", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout=None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # -- the run loop -------------------------------------------------------

    def run(self) -> None:
        reason = "finished"
        try:
            timeline = build_timeline(self.recording, self.speed, self.skip_initial_wait)
            while self.repeats is None or self.runs_done < self.repeats:
                number = self.runs_done + 1
                if self.repeats is None:
                    self.on_status("Run %d (until you stop it)" % number)
                else:
                    self.on_status("Run %d of %d" % (number, self.repeats))
                if not self._play_once(timeline):
                    reason = self._reason
                    break
                self.runs_done += 1
                if self.repeats is not None and self.runs_done >= self.repeats:
                    break
                if self.pause > 0:
                    self.on_status("Waiting %s s before run %d"
                                   % (_seconds(self.pause), self.runs_done + 1))
                    if not self._wait_until(self._clock() + self.pause):
                        reason = self._reason
                        break
        except Exception as exc:  # report, don't crash the app
            log.exception("playback failed")
            self.error = exc
            reason = "error"
        finally:
            self._release_all()
            self.on_done(reason, self.runs_done)

    def _play_once(self, timeline: List[Step]) -> bool:
        start = self._clock()
        for step in timeline:
            if not self._wait_until(start + step.time):
                return False
            if step.kind == "move":
                self._move(step.x, step.y)
            elif step.kind == "press":
                self._move(step.x, step.y)
                if step.button in self._held:  # never press a button that's already down
                    self.mouse.release(step.button)
                    self._held.discard(step.button)
                self.mouse.press(step.button, self._click_count(step))
                self._held.add(step.button)
            elif step.button in self._held:
                if step.x is not None and step.y is not None:
                    self._move(step.x, step.y)  # let go where it was let go when recorded
                self.mouse.release(step.button)
                self._held.discard(step.button)
        return True

    def _click_count(self, step: Step) -> int:
        now = self._clock()
        count = 1
        last = self._last_press
        if (last and last[0] == step.button and now - last[3] <= DOUBLE_CLICK_TIME
                and abs(step.x - last[1]) <= DOUBLE_CLICK_DISTANCE
                and abs(step.y - last[2]) <= DOUBLE_CLICK_DISTANCE):
            count = last[4] + 1
        self._last_press = (step.button, step.x, step.y, now, count)
        return count

    def _move(self, x, y) -> None:
        self.mouse.move_to(x, y)
        self._expected = (x, y)

    def _user_moved_mouse(self) -> bool:
        if not self.stop_on_mouse_move or self._expected is None:
            return False
        try:
            x, y = self.mouse.position()
        except Exception:
            return False
        ex, ey = self._expected
        return abs(x - ex) > self.tolerance or abs(y - ey) > self.tolerance

    def _wait_until(self, deadline: float) -> bool:
        """Sleep until ``deadline``. False if stopped (or the mouse moved) first."""
        while True:
            if self._stop.is_set():
                self._reason = "stopped"
                return False
            if self._user_moved_mouse():
                self._reason = "mouse"
                return False
            remaining = deadline - self._clock()
            if remaining <= 0:
                return True
            self._stop.wait(min(remaining, 0.03))

    def _release_all(self) -> None:
        for button in list(self._held):
            try:
                self.mouse.release(button)
            except Exception:
                log.exception("could not release %s button", button)
        self._held.clear()


def _seconds(value: float) -> str:
    text = ("%.2f" % value).rstrip("0").rstrip(".")
    return text or "0"
