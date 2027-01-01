"""Playing a recording back, over and over."""

from __future__ import annotations

import logging
import sys
import threading
import time
from bisect import bisect_left, bisect_right
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import accumulate
from typing import Callable, List, Optional, Tuple

from .storage import Click, Move, Recording

log = logging.getLogger(__name__)

MIN_HOLD = 0.015          # seconds a button stays down, or up between clicks, at the very least
DOUBLE_CLICK_TIME = 0.5   # presses recorded closer together than this were a double click
DOUBLE_CLICK_DISTANCE = 4
DRAG_DISTANCE = 4         # a button let go further away than this was a drag
DRAG_STEP = 0.008         # seconds between the moves that fill in a drag
MIN_DRAG = 0.4            # seconds a drag lasts at the very least when sped up, unless it was quicker
MAX_LATE = 0.03           # seconds behind from which the rest is put off, not rushed...
MAX_PUT_OFF = 0.25        # ...until a run has been put off by this much, plus 5% of its length
ARRIVE = 0.1              # seconds the pointer is in place before a click, if there's time
POINTER_LAG = 0.25        # seconds the system may take to report where we put the pointer

# Ties at the same instant: let go of buttons first, then move, then press.
_ORDER = {"release": 0, "move": 1, "press": 2}


@dataclass
class Step:
    time: float
    kind: str               # "move", "press" or "release"
    x: Optional[int] = 0    # a release with no position lets go wherever the pointer is
    y: Optional[int] = 0
    button: str = ""
    count: int = 1          # for a press: 2 if it makes a double click, 3 a triple, and so on

    def sort_key(self):
        return (self.time, _ORDER[self.kind])


def build_timeline(recording: Recording, speed: float = 1.0,
                   skip_initial_wait: bool = False) -> List[Step]:
    """Turn a recording into timed steps, in seconds from the start of a run."""
    speed = max(float(speed), 0.01)
    clicks = sorted(recording.clicks, key=lambda c: c.time)
    runs = _quick_runs(clicks)
    at = _playback_clock(clicks, runs, speed)
    offset = clicks[0].time if (skip_initial_wait and clicks) else 0.0
    begin = at(offset)
    steps: List[Step] = []
    for move in recording.moves:
        if move.time >= offset:
            steps.append(Step(at(move.time) - begin, "move", move.x, move.y))
    moved = sorted(move.time for move in recording.moves)

    def moves_between(begin, end):
        return bisect_right(moved, begin) < bisect_left(moved, end)

    count, last_down = 0, 0.0
    free, free_since = 0.0, offset  # when every button was up again: replayed, and recorded
    for click, first in ((clicks[i], i == run[0]) for run in runs for i in run):
        down = at(click.time) - begin
        up = max(at(click.time + click.hold) - begin, down + MIN_HOLD)
        count = 1 if first or down - last_down > DOUBLE_CLICK_TIME else count + 1
        last_down = down
        if first and down > free and not moves_between(free_since, click.time):
            # Without the way there, don't arrive and click in the same instant:
            # menus and buttons first have to notice the pointer is on them.
            steps.append(Step(down - min(ARRIVE, (down - free) / 2), "move", click.x, click.y))
        steps.append(Step(down, "press", click.x, click.y, click.button, count))
        steps.append(Step(up, "release", click.release_x, click.release_y, click.button))
        if _is_drag(click) and not moves_between(click.time, click.time + click.hold):
            steps.extend(_glide(click, down, up))
        free, free_since = max(free, up), max(free_since, click.time + click.hold)
    steps.sort(key=Step.sort_key)
    return steps


def _quick_runs(clicks: List[Click]) -> List[List[int]]:
    """Group the clicks: those that made one double, triple... click when recorded go together."""
    runs: List[List[int]] = []
    for i, click in enumerate(clicks):
        last = clicks[i - 1] if i else None
        if (last is not None and last.button == click.button
                and click.time - last.time <= DOUBLE_CLICK_TIME
                and abs(click.x - last.x) <= DOUBLE_CLICK_DISTANCE
                and abs(click.y - last.y) <= DOUBLE_CLICK_DISTANCE):
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def _playback_clock(clicks: List[Click], runs: List[List[int]],
                    speed: float) -> Callable[[float], float]:
    """How to turn a time in the recording into a time in the replay.

    That's the time divided by the speed, except for two things. Slow motion
    leaves double and triple clicks at their recorded pace: slowed down, they
    would come apart into single clicks. (Longer runs are just fast clicking, and
    do slow down.) And speeding up leaves drags MIN_DRAG seconds, because other
    programs take a moment to pick something up and to see where it's dropped.
    """
    own = []  # (begin, end, speed) of the stretches with a speed of their own
    if speed < 1:
        own = [(clicks[run[0]].time, clicks[run[-1]].time + clicks[run[-1]].hold, 1.0)
               for run in runs if len(run) in (2, 3)]
    elif speed > 1:
        own = [(c.time, c.time + c.hold, max(1.0, min(speed, c.hold / MIN_DRAG)))
               for c in clicks if _is_drag(c)]
    # Holding one button while using the other can make two stretches overlap.
    own = [(begin, min([end] + [b for b, _, _ in own[i + 1:i + 2]]), pace)
           for i, (begin, end, pace) in enumerate(own)]
    begins = [begin for begin, _, _ in own]
    extra = [1 / pace - 1 / speed for _, _, pace in own]  # for each second of the stretch
    before = list(accumulate(((end - begin) * more for (begin, end, _), more in zip(own, extra)),
                             initial=0.0))

    def at(when: float) -> float:
        i = bisect_right(begins, when)
        late = before[i]
        if i:
            late -= max(0.0, own[i - 1][1] - when) * extra[i - 1]
        return when / speed + late

    return at


def _is_drag(click: Click) -> bool:
    if click.release_x is None or click.release_y is None:
        return False
    return (abs(click.release_x - click.x) > DRAG_DISTANCE
            or abs(click.release_y - click.y) > DRAG_DISTANCE)


def _glide(click: Click, down: float, up: float) -> List[Step]:
    """Moves in a straight line from the press to the release, for a drag without a path.

    (Before version 1.2.0, recordings had a drag's path only if they had all movement.)
    Programs only start a drag, or notice what it is over, when they see the
    pointer move, so jumping to the end can leave nothing dragged. The pointer
    arrives a little early, to be resting on the target when it lets go.
    """
    span = (up - down) * 0.8
    count = max(4, int(span / DRAG_STEP))
    return [Step(down + span * i / count, "move",
                 round(click.x + (click.release_x - click.x) * i / count),
                 round(click.y + (click.release_y - click.y) * i / count))
            for i in range(1, count + 1)]


@contextmanager
def on_time():
    """While this is open, have the current thread's waits end when they should."""
    close = lambda: None
    try:
        if sys.platform == "darwin":
            from . import mac

            close = mac.begin_activity("Repeating a recording")
            mac.wake_on_time()
        elif sys.platform == "win32":  # where waits otherwise come in steps of 15.6 ms
            import ctypes

            ctypes.windll.winmm.timeBeginPeriod(1)
            close = lambda: ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:  # it still works, only less precisely
        log.exception("could not get precise timing")
    try:
        yield
    finally:
        close()


class PynputMouse:
    """Moves and clicks the real mouse."""

    def __init__(self):
        from pynput.mouse import Button, Controller

        if sys.platform == "darwin":
            from .mac import MouseController as Controller
        self._mouse = Controller()
        self._buttons = {"left": Button.left, "right": Button.right}

    def warm_up(self):
        """Get what only happens the first time out of the way, without moving the pointer."""
        if sys.platform == "darwin":  # where an app's first move can take 0.2 s
            self.move_to(*self.position())

    def position(self):
        """Where the system says the pointer is, which can be a moment behind move_to."""
        if sys.platform == "darwin":
            return self._mouse.reported()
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
        self._changed = {}      # button -> when we last pressed it or let it go
        self._placed = deque()  # (time, x, y): where we put the pointer lately
        self._late = deque(maxlen=10_000)  # how late the latest steps were, in seconds
        self._latest = (0.0, 0.0)          # the latest of them all, and when in the run that was
        self._reason = "finished"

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
        with on_time():
            self._run()

    def _run(self) -> None:
        reason = "finished"
        try:
            timeline = build_timeline(self.recording, self.speed, self.skip_initial_wait)
            self.mouse.warm_up()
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
            if self._late:
                log.info("timing: typically %.1f ms late, at worst %.1f ms (%.1f s into a run)",
                         *self.lateness(), self._latest[1])
            self.on_done(reason, self.runs_done)

    def lateness(self) -> Tuple[float, float]:
        """How late the steps were, in milliseconds: typically, and at worst."""
        late = sorted(self._late) or [0.0]
        return late[len(late) // 2] * 1000, self._latest[0] * 1000

    def _play_once(self, timeline: List[Step]) -> bool:
        start = self._clock()
        put_off = 0.0
        for step in timeline:
            if not self._wait_until(start + step.time):
                return False
            due = start + step.time
            late = self._clock() - due
            if late > MAX_LATE and put_off + late < MAX_PUT_OFF + step.time * 0.05:
                # The computer was busy. Carry on from here at the same pace: rushing to
                # catch up would squash the next clicks and drags together. There's a limit,
                # or a drag would take forever on a computer where every wait ends late.
                start += late
                put_off += late
            if step.kind == "move":
                self._move(step.x, step.y)
            elif step.kind == "press":
                if not self._let_settle(step.button):
                    return False
                self._move(step.x, step.y)
                if step.button in self._held:  # never press a button that's already down
                    self.mouse.release(step.button)
                    self._held.discard(step.button)
                self.mouse.press(step.button, step.count)
                self._held.add(step.button)
                self._changed[step.button] = self._clock()
            elif step.button in self._held:
                if not self._let_settle(step.button):
                    return False
                if step.x is not None and step.y is not None:
                    self._move(step.x, step.y)  # let go where it was let go when recorded
                self.mouse.release(step.button)
                self._held.discard(step.button)
                self._changed[step.button] = self._clock()
            late = self._clock() - due  # when it was done, in case that took a while
            self._late.append(late)
            self._latest = max(self._latest, (late, step.time))
        return True

    def _let_settle(self, button: str) -> bool:
        """Leave a button as it is for MIN_HOLD, even when running late.

        Rushing to catch up would press and let go in the same instant, and
        some programs miss clicks like that.
        """
        return self._wait_until(self._changed.get(button, float("-inf")) + MIN_HOLD)

    def _move(self, x, y) -> None:
        now = self._clock()
        if not self._placed:  # the pointer may be reported where it was for a moment
            at = self._pointer()
            if at is not None:
                self._placed.append((now, at[0], at[1]))
        self.mouse.move_to(x, y)
        self._placed.append((now, x, y))
        self._forget_old_places()

    def _forget_old_places(self) -> None:
        """Keep where the pointer has been during the last POINTER_LAG seconds."""
        since = self._clock() - POINTER_LAG
        while len(self._placed) > 1 and self._placed[1][0] <= since:
            self._placed.popleft()

    def _pointer(self):
        try:
            return self.mouse.position()
        except Exception:
            return None

    def _user_moved_mouse(self) -> bool:
        if not self.stop_on_mouse_move or not self._placed:
            return False
        at = self._pointer()
        if at is None:
            return False
        # The report can be a moment old, so it's only you if the pointer is
        # somewhere we haven't had it during that moment.
        self._forget_old_places()
        return not any(abs(at[0] - x) <= self.tolerance and abs(at[1] - y) <= self.tolerance
                       for _, x, y in self._placed)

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
