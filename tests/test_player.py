import threading
import time

from rinsenrepeat.player import MIN_HOLD, Player, build_timeline
from rinsenrepeat.storage import Click, Move, Recording


def recording():
    return Recording(clicks=[Click(1.0, 10, 20, "left", 0.1), Click(2.0, 30, 40, "right", 0.0)],
                     moves=[Move(0.5, 5, 5), Move(1.5, 25, 35)])


def kinds(steps):
    return [(round(s.time, 3), s.kind) for s in steps]


def test_timeline_orders_moves_presses_and_releases():
    assert kinds(build_timeline(recording())) == [
        (0.5, "move"), (1.0, "press"), (1.1, "release"), (1.5, "move"),
        (2.0, "press"), (round(2.0 + MIN_HOLD, 3), "release")]


def test_timeline_speed_and_skip_initial_wait():
    steps = build_timeline(recording(), speed=2.0, skip_initial_wait=True)
    # starts at the first click (the move before it is dropped), twice as fast
    assert kinds(steps) == [(0.0, "press"), (0.05, "release"), (0.25, "move"),
                            (0.5, "press"), (round(0.5 + MIN_HOLD, 3), "release")]


class FakeMouse:
    def __init__(self):
        self.pos = (0, 0)
        self.log = []
        self.lock = threading.Lock()

    def position(self):
        return self.pos

    def move_to(self, x, y):
        self.pos = (x, y)
        self.log.append(("move", x, y))

    def press(self, button, count=1):
        self.log.append(("press", button, self.pos))

    def release(self, button):
        self.log.append(("release", button, self.pos))


def quick(clicks, **kw):
    return Recording(clicks=[Click(t, x, y, b, 0.01) for t, x, y, b in clicks], **kw)


def run_player(rec, **options):
    mouse = FakeMouse()
    done = []
    player = Player(rec, mouse, on_done=lambda reason, runs: done.append((reason, runs)), **options)
    player.start()
    return player, mouse, done


def test_plays_clicks_in_place_the_right_number_of_times():
    rec = quick([(0.0, 10, 20, "left"), (0.02, 30, 40, "right")])
    player, mouse, done = run_player(rec, repeats=3, pause=0.01)
    player.join(5)
    presses = [entry for entry in mouse.log if entry[0] == "press"]
    assert presses == [("press", "left", (10, 20)), ("press", "right", (30, 40))] * 3
    assert sum(1 for e in mouse.log if e[0] == "release") == 6
    assert done == [("finished", 3)]


def test_lets_go_where_the_button_was_let_go():
    drag = Click(0.0, 10, 20, "left", 0.05, release_x=80, release_y=90)
    plain = Click(0.1, 30, 40, "left", 0.01)   # an older recording: no release position
    timeline = build_timeline(Recording(clicks=[drag, plain]))
    assert [(s.kind, s.x, s.y) for s in timeline] == [
        ("press", 10, 20), ("release", 80, 90), ("press", 30, 40), ("release", None, None)]
    player, mouse, done = run_player(Recording(clicks=[drag, plain]), repeats=1)
    player.join(5)
    assert [e for e in mouse.log if e[0] != "move"] == [
        ("press", "left", (10, 20)), ("release", "left", (80, 90)),
        ("press", "left", (30, 40)), ("release", "left", (30, 40))]
    assert done == [("finished", 1)]


# The player never acts early, but a timed wait can end late when the computer
# is busy: on GitHub's macOS runners a 30 ms wait ends up to 85 ms late. So the
# timing tests are strict about early and allow this much for late.
LATE = 0.15


def test_keeps_recorded_timing():
    rec = quick([(0.0, 1, 1, "left"), (0.3, 2, 2, "left")])
    times = []
    mouse = FakeMouse()
    original = mouse.press
    mouse.press = lambda b, count=1: (times.append(time.perf_counter()), original(b, count))
    player = Player(rec, mouse, repeats=1)
    player.start()
    player.join(5)
    assert 0.29 <= times[1] - times[0] <= 0.3 + LATE


def test_pause_between_repetitions():
    rec = quick([(0.0, 1, 1, "left")])
    stamps = []
    mouse = FakeMouse()
    mouse.press = lambda b, count=1: stamps.append(time.perf_counter())
    player = Player(rec, mouse, repeats=2, pause=0.4)
    player.start()
    player.join(5)
    # The first run ends when its click is let go, MIN_HOLD after the press; then
    # the pause. Each of those two waits may end late.
    assert 0.4 + MIN_HOLD <= stamps[1] - stamps[0] <= 0.4 + MIN_HOLD + 2 * LATE


def test_runs_until_stopped_when_forever():
    rec = quick([(0.0, 1, 1, "left")])
    player, mouse, done = run_player(rec, repeats=None, pause=0.01)
    give_up = time.monotonic() + 5
    while player.runs_done < 3 and time.monotonic() < give_up:
        time.sleep(0.01)
    assert player.running
    player.stop()
    player.join(2)
    assert not player.running
    reason, runs = done[0]
    assert reason == "stopped" and runs >= 3
    # nothing is left held down
    presses = sum(1 for e in mouse.log if e[0] == "press")
    releases = sum(1 for e in mouse.log if e[0] == "release")
    assert presses == releases


def test_stops_when_the_user_moves_the_mouse():
    rec = quick([(0.0, 100, 100, "left"), (1.0, 200, 200, "left")])
    player, mouse, done = run_player(rec, repeats=1)
    time.sleep(0.2)
    mouse.pos = (400, 400)   # the person grabs the mouse
    player.join(2)
    assert done == [("mouse", 0)]
    assert ("press", "left", (200, 200)) not in mouse.log


def test_mouse_move_check_can_be_turned_off():
    rec = quick([(0.0, 100, 100, "left"), (0.3, 200, 200, "left")])
    player, mouse, done = run_player(rec, repeats=1, stop_on_mouse_move=False)
    time.sleep(0.1)
    mouse.pos = (400, 400)
    player.join(2)
    assert done == [("finished", 1)]


def test_errors_are_reported_not_raised():
    rec = quick([(0.0, 1, 1, "left")])
    mouse = FakeMouse()

    def broken(button, count=1):
        raise RuntimeError("no mouse")

    mouse.press = broken
    done = []
    player = Player(rec, mouse, repeats=1, on_done=lambda r, n: done.append(r))
    player.start()
    player.join(2)
    assert done == ["error"]
    assert isinstance(player.error, RuntimeError)
