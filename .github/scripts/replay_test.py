"""Replay the test page's recordings with the real mouse and check where they land.

    python -m pip install playwright pynput
    python .github/scripts/replay_test.py [--runs 2] [--speed 2]
    python .github/scripts/replay_test.py --app

Opens test-page/RinseNRepeat-test-page.html in Chrome, takes the recordings the
page makes for this screen and replays them with the app's own player. With
--app it starts the app itself and works it with its hotkeys instead: it repeats
the page's recordings, then records some clicks, saves them and repeats those.
Either way it moves the mouse, so leave it alone meanwhile.

The player has to be typically within 5 ms of the recorded times. Of what the
page sees, one result may be late: now and then the system holds up a single
step, or passes a click on 0.1 s after it was sent.

Set CHROME to use a browser that isn't Google Chrome. On Linux, run it under
xvfb-run -s "-screen 0 1440x900x24".
"""

import argparse
import json
import math
import os
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from rinsenrepeat.player import Player, PynputMouse  # noqa: E402
from rinsenrepeat.storage import Recording, RecordingStore, save_settings  # noqa: E402

PAGE = ROOT / "test-page" / "RinseNRepeat-test-page.html"
TYPICAL = 5  # ms the player may typically be late
NAMES = ["Clicks", "Buttons", "Drags", "Paths", "Fast clicks", "Your own"]
OWN = NAMES.index("Your own")


def pointer_lag(mouse) -> None:
    """Print how long the system takes to report the pointer where it was just put."""
    lags = []
    for i in range(40):
        x, y = 300 + (i % 2) * 400, 300 + (i % 4) * 60
        started = time.perf_counter()
        mouse.move_to(x, y)
        while time.perf_counter() - started < 0.5:
            px, py = mouse.position()
            if abs(px - x) <= 1 and abs(py - y) <= 1:
                break
        lags.append((time.perf_counter() - started) * 1000)
        time.sleep(0.02)
    print("pointer lag: median %.2f ms, worst %.2f ms, at once %d of %d"
          % (statistics.median(lags), max(lags), sum(l < 0.3 for l in lags), len(lags)))


def mac_window(activate: bool = True):
    """List the windows, and bring the biggest one forward. Returns its (left, top, width, height)."""
    import Quartz
    from AppKit import NSRunningApplication

    best = None
    shown = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    for window in Quartz.CGWindowListCopyWindowInfo(shown, Quartz.kCGNullWindowID) or []:
        box = window["kCGWindowBounds"]
        rect = tuple(int(box[k]) for k in ("X", "Y", "Width", "Height"))
        print("window: %s, layer %s, %s"
              % (window.get("kCGWindowOwnerName"), window["kCGWindowLayer"], rect))
        if window["kCGWindowLayer"] == 0 and (best is None or rect[2] * rect[3] > best[0]):
            best = (rect[2] * rect[3], rect, window["kCGWindowOwnerPID"])
    if best is None:
        return None
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(best[2])
    if app is not None and activate:
        app.activateWithOptions_(2)  # even if another app is active
    return best[1]


def screenshot(path: str) -> None:
    command = ["screencapture", "-x", path] if sys.platform == "darwin" else ["import", "-window", "root", path]
    try:
        subprocess.run(command, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        pass


def open_page(p, webkit: bool):
    """Open the test page. Returns it once it has seen the mouse, or None, and any page errors."""
    if webkit:
        page = p.webkit.launch(headless=False).new_page(viewport={"width": 1000, "height": 600})
    else:
        chrome = os.environ.get("CHROME")
        page = p.chromium.launch(
            headless=False, args=["--window-position=0,40", "--window-size=1400,820"],
            **({"executable_path": chrome} if chrome else {"channel": "chrome"})
        ).new_page(no_viewport=True)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(PAGE.as_uri())
    page.add_style_tag(content="#small{display:none!important}")  # the board fits; the text needn't
    page.wait_for_timeout(1000)

    mouse = PynputMouse()
    left, top = 0, 0
    if webkit and sys.platform == "darwin":
        # Unlike Chrome, it opens where it likes, and behind other windows.
        left, top = (mac_window() or (0, 0))[:2]
        page.wait_for_timeout(500)
        mouse.move_to(left + 500, top + 120)  # an empty part of the page
        mouse.press("left")
        page.wait_for_timeout(80)
        mouse.release("left")
    for i in range(60):  # the page sees where it is once its window is up and the mouse moves
        mouse.move_to(left + (300, 700, 400)[i % 3], top + 400)
        page.wait_for_timeout(150)
        if i >= 2 and page.evaluate("testPage.recordings()"):
            print("page says:", page.inner_text("#specs"), "|",
                  page.evaluate("testPage.problem()") or "no problem")
            return page, errors
    return None, errors


def play(page, options) -> list:
    """Repeat "Test all" with the player alone. Returns what went wrong."""
    mouse = PynputMouse()
    pointer_lag(mouse)
    recording = Recording.from_dict(json.loads(json.dumps(page.evaluate("testPage.recordings()[0]"))))
    ended = []
    player = Player(recording, mouse, repeats=options.runs, pause=1.0, speed=options.speed,
                    on_done=lambda reason, runs: ended.append((reason, runs)))
    player.start()
    while player.running:
        page.wait_for_timeout(100)
    print("player: typically %.1f ms late, at worst %.1f ms" % player.lateness())
    if player.lateness()[0] > TYPICAL and not options.ignore_timing:
        return ["the player was typically %.1f ms late" % player.lateness()[0]]
    if ended != [("finished", options.runs)]:
        return ["playback ended with %s %s" % (ended, player.error or "")]
    return []


def use_app(page, options) -> list:
    """Work the real app with its hotkeys. Returns what went wrong."""
    from pynput.keyboard import Controller, Key

    home = Path(tempfile.mkdtemp(prefix="rinsenrepeat-app-"))
    store = RecordingStore(home / "recordings")
    recordings = page.evaluate("testPage.recordings()")
    for data in recordings:
        store.save(Recording.from_dict(json.loads(json.dumps(data))), data["name"])
    save_settings(home / "settings.json", {
        "last_recording": "Test all", "repeat_count": options.runs,
        "playback_speed": options.speed})
    log_file = home / "rinsenrepeat.log"
    keys, mouse = Controller(), PynputMouse()

    def log() -> str:
        return log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""

    def wait_for(text: str, seconds: float, times: int = 1) -> None:
        give_up = time.monotonic() + seconds
        while log().count(text) < times:
            if app.poll() is not None:
                raise RuntimeError("the app quit on its own (exit code %s)" % app.returncode)
            if time.monotonic() > give_up:
                raise RuntimeError("the app never logged %r" % text)
            page.wait_for_timeout(100)

    def tap(key) -> None:
        keys.press(key)
        page.wait_for_timeout(60)
        keys.release(key)
        page.wait_for_timeout(900)  # for a prompt to open or close

    def click(x: int, y: int, button: str = "left", to=None) -> None:
        mouse.move_to(x, y)
        page.wait_for_timeout(120)
        mouse.press(button)
        page.wait_for_timeout(200)
        for i in range(1, 101 if to else 0):  # a wavy path, with a point every 8 ms like a real mouse
            time.sleep(0.008)
            mouse.move_to(x + (to[0] - x) * i // 100,
                          y + (to[1] - y) * i // 100 + round(60 * math.sin(i / 100 * 4 * math.pi)))
        page.wait_for_timeout(60)
        mouse.release(button)
        page.wait_for_timeout(350)

    app = subprocess.Popen(options.app or [sys.executable, str(ROOT / "run.py")],
                           env=dict(os.environ, RINSENREPEAT_HOME=str(home), PYTHONFAULTHANDLER="1"))
    problems = []
    try:
        wait_for("ready for hotkeys", 60)
        page.wait_for_timeout(1000)
        if sys.platform == "darwin":
            mac_window(activate=False)
        tap(Key.f6)      # asks how often to repeat "Test all"
        tap(Key.enter)   # Start
        wait_for("repeating 'Test all'", 5)
        wait_for("repeat ended", 40 * options.runs / options.speed)
        page.wait_for_timeout(1000)

        # The page's own first click is on an empty part of the board, at 380, 20.
        first = recordings[0]["clicks"][0]
        left, top = first["x"] - 380, first["y"] - 20
        tap(Key.f5)
        wait_for("recording started", 5)
        click(left + 380, top + 20)
        click(left + 690, top + 396)  # the Your own button
        click(left + 120, top + 100)
        click(left + 380, top + 200, "right")
        click(left + 640, top + 100)
        click(left + 120, top + 300, to=(left + 640, top + 300))
        tap(Key.f5)
        wait_for("recording stopped: 6 clicks", 5)
        tap(Key.enter)   # saves it under the name the app suggests
        if "Recording 1" not in store.names():
            raise RuntimeError("the recording wasn't saved: %s" % store.names())
        tap(Key.f6)
        tap(Key.enter)
        wait_for("repeating 'Recording 1'", 5)
        wait_for("repeat ended", 40 * options.runs / options.speed, times=2)
        page.wait_for_timeout(2000)  # long enough for the page to see anything the app does afterwards
        if app.poll() is not None:
            problems.append("the app quit on its own (exit code %s)" % app.returncode)
    except RuntimeError as exc:
        problems.append(str(exc))
        if options.screenshot:
            screenshot(options.screenshot + ".screen.png")
        if app.poll() is None and sys.platform != "win32":
            app.send_signal(signal.SIGABRT)  # has Python print what each thread was doing
            page.wait_for_timeout(1000)
    finally:
        if app.poll() is None:
            app.kill()
        app.wait(10)
        page.wait_for_timeout(3000)
        print("after quitting, the page says:", page.inner_text("#say"))
        print("--- rinsenrepeat.log ---\n" + log() + "---")
    if " ERROR " in log() or log().count("finished after %d" % options.runs) != 2:
        problems.append("the log shows a repeat that didn't finish, or an error")
    typical = [float(ms) for ms in re.findall(r"timing: typically ([\d.]+) ms", log())]
    if max(typical, default=0) > TYPICAL and not options.ignore_timing:
        problems.append("the app was typically %.1f ms late" % max(typical))
    return problems


def main() -> int:
    options = argparse.ArgumentParser()
    options.add_argument("--app", nargs="*", metavar="COMMAND",
                         help="test the app itself: this command, or run.py if none is given")
    options.add_argument("--runs", type=int, default=2)
    options.add_argument("--speed", type=float, default=1.0, help="playback speed")
    options.add_argument("--screenshot")
    options.add_argument("--webkit", action="store_true",
                         help="use Safari's engine (python -m playwright install webkit)")
    options.add_argument("--ignore-timing", action="store_true",
                         help="for computers too busy to keep time")
    options = options.parse_args()

    with sync_playwright() as p:
        page, errors = open_page(p, options.webkit)
        if page is None:
            print("FAILED: the page never saw the mouse")
            return 1
        problems = play(page, options) if options.app is None else use_app(page, options)
        page.wait_for_timeout(1000)
        runs = page.evaluate("testPage.runs()")
        if options.screenshot:
            page.screenshot(path=options.screenshot)
        page.context.browser.close()

    problems += ["page error: " + e for e in errors]
    expected = [i for i in range(len(NAMES)) if i != OWN or options.app is not None]
    for i in expected:
        seen = sum(run["test"] == i for run in runs)
        if seen != options.runs:
            problems.append("%s was seen %d times, not %d" % (NAMES[i], seen, options.runs))
    late = sum("timing was off" in w for run in runs for w in run["wrong"])
    allow_late = options.ignore_timing or late == 1
    for run in runs:
        wrong = [w for w in run["wrong"] if not (allow_late and "timing was off" in w)]
        print("%-12s miss %4.1f px   path %4.1f px   timing %3d ms at %gx   %s"
              % (NAMES[run["test"]], run["miss"], run["stray"], run["late"], run["speed"],
                 "; ".join(run["wrong"]) or "pass"))
        problems += ["%s: %s" % (NAMES[run["test"]], w) for w in wrong]
        if run["wrong"]:  # where and when each click came, and how long it was held, in ms
            print("  path points:", [len(c["path"]) for c in run["raw"]["clicks"]])
            print("  clicks:", " ".join(
                "%d,%d@%d+%s" % (c["x"], c["y"], c["t"] * 1000,
                                 round(c["hold"] * 1000) if "hold" in c else "?")
                for c in run["raw"]["clicks"]))
    if late and allow_late:
        print("Allowed: %d late result%s" % (late, "s" * (late != 1)))
    print("\n".join("FAILED: " + p for p in problems) or "OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
