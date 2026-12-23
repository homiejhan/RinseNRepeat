"""Replay the test page's recordings with the real mouse and check where they land.

    python -m pip install playwright pynput
    python .github/scripts/replay_test.py [--runs 2]

Opens test-page/RinseNRepeat-test-page.html in Chrome, takes the recordings the
page makes for this screen, saves and loads them as the app would, and replays
them with the app's own player. It moves the mouse, so leave it alone meanwhile.
Set CHROME to use a browser that isn't Google Chrome. On Linux, run it under
xvfb-run -s "-screen 0 1440x900x24".
"""

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

from rinsenrepeat.player import Player, PynputMouse  # noqa: E402
from rinsenrepeat.storage import Recording, RecordingStore  # noqa: E402

PAGE = ROOT / "test-page" / "RinseNRepeat-test-page.html"
NAMES = ["Clicks", "Buttons", "Drags", "Paths", "Fast clicks"]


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


def mac_window():
    """Bring the biggest window forward. Returns its (left, top, width, height), or None."""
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
    if app is not None:
        app.activateWithOptions_(2)  # even if another app is active
    return best[1]


def main() -> int:
    options = argparse.ArgumentParser()
    options.add_argument("--runs", type=int, default=2)
    options.add_argument("--screenshot")
    options.add_argument("--webkit", action="store_true",
                         help="use Safari's engine (python -m playwright install webkit)")
    options.add_argument("--ignore-timing", action="store_true",
                         help="for machines whose timers run late, such as GitHub's Macs")
    options = options.parse_args()

    chrome = os.environ.get("CHROME")
    with sync_playwright() as p:
        if options.webkit:
            browser = p.webkit.launch(headless=False)
            page = browser.new_page(viewport={"width": 1000, "height": 600})
        else:
            browser = p.chromium.launch(
                headless=False, args=["--window-position=0,40", "--window-size=1400,820"],
                **({"executable_path": chrome} if chrome else {"channel": "chrome"}))
            page = browser.new_page(no_viewport=True)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(PAGE.as_uri())
        page.add_style_tag(content="#small{display:none!important}")  # the board fits; the text needn't
        page.wait_for_timeout(1500)

        mouse = PynputMouse()
        pointer_lag(mouse)
        left, top = 0, 0
        if options.webkit and sys.platform == "darwin":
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
                break
        print("focused:", page.evaluate("document.hasFocus()"))
        print("page says:", page.inner_text("#specs"), "|", page.evaluate("testPage.problem()") or "no problem")
        recordings = page.evaluate("testPage.recordings()")
        if not recordings:
            print("FAILED: the page never saw the mouse")
            return 1

        store = RecordingStore(Path(tempfile.mkdtemp(prefix="rinsenrepeat-replay-")))
        name = store.save(Recording.from_dict(json.loads(json.dumps(recordings[0]))), recordings[0]["name"])
        ended = []
        player = Player(store.load(name), mouse, repeats=options.runs, pause=1.0,
                        on_done=lambda reason, runs: ended.append((reason, runs)))
        player.start()
        while player.running:
            page.wait_for_timeout(200)
        page.wait_for_timeout(1000)
        runs = page.evaluate("testPage.runs()")
        if options.screenshot:
            page.screenshot(path=options.screenshot)
        browser.close()

    problems = ["page error: " + e for e in errors]
    if ended != [("finished", options.runs)]:
        problems.append("playback ended with %s %s" % (ended, player.error or ""))
    if len(runs) != options.runs * len(NAMES):
        problems.append("%d of %d tests were seen" % (len(runs), options.runs * len(NAMES)))
    for run in runs:
        wrong = [w for w in run["wrong"] if not (options.ignore_timing and "timing was off" in w)]
        print("%-12s miss %4.1f px   timing %3d ms   %s"
              % (NAMES[run["test"]], run["miss"], run["late"], "; ".join(run["wrong"]) or "pass"))
        problems += ["%s: %s" % (NAMES[run["test"]], w) for w in wrong]
        if wrong:  # when each click came, and how long it was held, in ms
            print("  clicks:", " ".join("%d+%s" % (c["t"] * 1000, round(c["hold"] * 1000) if "hold" in c else "?")
                                        for c in run["raw"]["clicks"]))
    print("\n".join("FAILED: " + p for p in problems) or "OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
