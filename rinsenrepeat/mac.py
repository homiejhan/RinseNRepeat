"""How RinseNRepeat listens to the mouse and keys, and moves the mouse, on a Mac.

Only import this on macOS. It builds on pynput and puts right what goes wrong there.
"""

from __future__ import annotations

import ctypes
import time

import Foundation
import Quartz
from pynput import keyboard, mouse

from .player import POINTER_LAG

_libc = ctypes.CDLL(None)


class _Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


_timebase = _Timebase()
_libc.mach_timebase_info(ctypes.byref(_timebase))
_TICK = _timebase.numer / _timebase.denom / 1e9   # seconds


# -- listening --------------------------------------------------------------

class KeyboardListener(keyboard.Listener):
    """Leaves out pynput's keyboard layout lookup.

    pynput looks the layout up on the listener's own thread, and then never
    uses it. macOS only allows that on the main thread, and can end the whole
    app over it.
    """

    def _run(self):
        super(keyboard.Listener, self)._run()  # past keyboard.Listener's own _run


class MouseListener(mouse.Listener):
    """Knows when things happened, not just when we got to hear of them."""

    when = 0.0  # the current event's time, on time.perf_counter()'s clock

    def _handle_message(self, proxy, kind, event, *rest):
        self.when = _event_time(event)
        super()._handle_message(proxy, kind, event, *rest)


def _event_time(event) -> float:
    now = time.perf_counter()
    uptime = time.clock_gettime(time.CLOCK_UPTIME_RAW)
    stamp = Quartz.CGEventGetTimestamp(event)
    # It's documented as nanoseconds, but some events carry the processor's ticks.
    for age in (uptime - stamp / 1e9, uptime - stamp * _TICK):
        if 0 <= age < 1:
            return now - age
    return now


# -- moving and clicking ----------------------------------------------------

class MouseController(mouse.Controller):
    """pynput's mouse, but with its clicks in the right place and its drags complete."""

    _placed = None  # (x, y, time) of our latest move

    def _position_set(self, pos):
        was = self._position_get()
        if self._drag_button is None:
            kind, number = Quartz.kCGEventMouseMoved, 0
        else:
            (_, _, kind), number = self._drag_button.value
        event = Quartz.CGEventCreateMouseEvent(None, kind, pos, number)
        # Some programs drag things by how far each event says the mouse moved.
        for field, distance in ((Quartz.kCGMouseEventDeltaX, pos[0] - was[0]),
                                (Quartz.kCGMouseEventDeltaY, pos[1] - was[1])):
            Quartz.CGEventSetIntegerValueField(event, field, int(round(distance)))
        if self._drag_button is not None and self._click:
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, self._click)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        self._placed = (pos[0], pos[1], time.perf_counter())

    def _position_get(self):
        # pynput presses and lets go wherever macOS says the pointer is. macOS
        # can say so tens of milliseconds late, which would click the previous spot.
        if self._placed and time.perf_counter() - self._placed[2] < POINTER_LAG:
            return self._placed[:2]
        return self.reported()

    def reported(self):
        return super()._position_get()


# -- timing -----------------------------------------------------------------

def wake_on_time() -> None:
    """Have macOS wake the current thread when it asks to be woken.

    To save power, macOS lets an ordinary thread oversleep: typically by 20 ms,
    and by 75 ms or more at times. It doesn't do that to real-time threads,
    which are meant for short bursts of work at set times, such as playing sound.
    """
    def ticks(seconds):
        return int(seconds / _TICK)

    _libc.mach_thread_self.restype = ctypes.c_uint32
    policy = (ctypes.c_uint32 * 4)(ticks(0.010), ticks(0.001), ticks(0.005), 1)
    thread = _libc.mach_thread_self()
    try:
        error = _libc.thread_policy_set(thread, 2, policy, 4)  # THREAD_TIME_CONSTRAINT_POLICY
    finally:
        _libc.mach_port_deallocate(ctypes.c_uint32.in_dll(_libc, "mach_task_self_"), thread)
    if error:
        raise OSError("macOS refused to wake the thread on time (error %d)" % error)


def begin_activity(reason: str):
    """Ask macOS not to slow the app down while another app is in front. Returns what ends it."""
    info = Foundation.NSProcessInfo.processInfo()
    token = info.beginActivityWithOptions_reason_(
        Foundation.NSActivityUserInitiatedAllowingIdleSystemSleep
        | Foundation.NSActivityLatencyCritical, reason)
    return lambda: info.endActivity_(token)
