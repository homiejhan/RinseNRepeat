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

    def warm_up(self):
        pass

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
    assert [(s.kind, s.x, s.y) for s in timeline if s.kind != "move"] == [
        ("press", 10, 20), ("release", 80, 90), ("press", 30, 40), ("release", None, None)]
    player, mouse, done = run_player(Recording(clicks=[drag, plain]), repeats=1)
    player.join(5)
    assert [e for e in mouse.log if e[0] != "move"] == [
        ("press", "left", (10, 20)), ("release", "left", (80, 90)),
        ("press", "left", (30, 40)), ("release", "left", (30, 40))]
    assert done == [("finished", 1)]


def drag_moves(timeline):
    return [(s.time, s.x, s.y) for s in timeline if s.kind == "move"]


def test_a_drag_without_a_recorded_path_glides_to_where_it_ends():
    drag = Click(1.0, 100, 200, "left", 0.5, release_x=300, release_y=100)
    timeline = build_timeline(Recording(clicks=[drag]))
    assert timeline[1].kind == "press" and timeline[-1].kind == "release"
    moves = drag_moves(timeline[1:])   # the one before it takes the pointer to where the drag starts
    assert len(moves) >= 20
    assert moves[-1][1:] == (300, 100) and moves[-1][0] < 1.5   # there before letting go
    assert all(1.0 < t for t, x, y in moves)
    assert [x for t, x, y in moves] == sorted(x for t, x, y in moves)
    assert all(abs((x - 100) / 200 - (200 - y) / 100) < 0.02 for t, x, y in moves)


def test_even_a_very_short_drag_moves_on_the_way():
    drag = Click(0.0, 0, 0, "left", 0.0, release_x=100, release_y=0)
    assert len(drag_moves(build_timeline(Recording(clicks=[drag])))) >= 3


def test_no_path_is_made_up_for_clicks_or_for_drags_that_have_one():
    click = Click(0.0, 10, 10, "left", 0.1, release_x=12, release_y=10)
    assert drag_moves(build_timeline(Recording(clicks=[click]))) == []
    old = Click(0.0, 10, 10, "left", 0.1)
    assert drag_moves(build_timeline(Recording(clicks=[old]))) == []
    drag = Click(0.0, 10, 10, "left", 1.0, release_x=90, release_y=10)
    path = [Move(0.5, 50, 80)]
    assert drag_moves(build_timeline(Recording(clicks=[drag], moves=path))) == [(0.5, 50, 80)]


def test_arrives_before_it_clicks():
    clicks = [Click(1.0, 10, 20, "left", 0.1), Click(1.3, 30, 40, "left", 0.1),
              Click(1.44, 30, 40, "left", 0.1), Click(3.0, 50, 60, "left", 0.1)]
    steps = build_timeline(Recording(clicks=clicks))
    moves = [(round(s.time, 2), s.x, s.y) for s in steps if s.kind == "move"]
    # 0.1 s early, or halfway from the click before if that's sooner; a double click stays put
    assert moves == [(0.9, 10, 20), (1.2, 30, 40), (2.9, 50, 60)]
    # A recorded way there is left as it is.
    steps = build_timeline(Recording(clicks=clicks[:1], moves=[Move(0.5, 5, 5)]))
    assert [(s.time, s.x) for s in steps if s.kind == "move"] == [(0.5, 5)]


# The player never acts early, but on a busy computer a wait can end late. So
# the timing tests are strict about early and allow this much for late.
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


def test_is_usually_right_on_time():
    rec = quick([(i * 0.037, 1, 1, "left") for i in range(30)])
    times = []
    mouse = FakeMouse()
    mouse.press = lambda b, count=1: times.append(time.perf_counter())
    player = Player(rec, mouse)
    player.start()
    player.join(10)
    late = sorted(t - times[0] - i * 0.037 for i, t in enumerate(times))
    assert late[-1] - late[0] < LATE
    # Without on_time, a Mac is typically 20 ms late and Windows 8 ms.
    assert late[len(late) * 3 // 4] - late[0] < 0.005
    typical, worst = player.lateness()
    assert 0 <= typical < 5 and typical <= worst


def presses(rec, **options):
    return [(round(s.time, 3), s.count) for s in build_timeline(rec, **options) if s.kind == "press"]


def test_double_clicks_stay_double_clicks_at_any_speed():
    # A click, a double click on the same spot 0.8 s later, and a click after that.
    rec = quick([(0.0, 5, 5, "left"), (0.8, 5, 5, "left"), (1.0, 5, 6, "left"), (2.0, 5, 5, "left")])
    assert [count for _, count in presses(rec)] == [1, 1, 2, 1]
    # Faster, everything comes closer together but means the same.
    assert presses(rec, speed=4) == [(0.0, 1), (0.2, 1), (0.25, 2), (0.5, 1)]
    # Slower, the double click keeps its pace: from 0.8 to 1.01 s takes 0.21 s.
    assert presses(rec, speed=0.25) == [(0.0, 1), (3.2, 1), (3.4, 2), (round(3.41 + 0.99 * 4, 3), 1)]


def test_a_click_elsewhere_or_with_the_other_button_is_not_a_double_click():
    rec = quick([(0.0, 5, 5, "left"), (0.2, 50, 5, "left"), (0.4, 50, 5, "right"), (0.6, 50, 5, "left")])
    assert [count for _, count in presses(rec)] == [1, 1, 1, 1]


def test_sped_up_drags_leave_other_programs_time():
    drag = Click(2.0, 0, 0, "left", 0.8, release_x=400, release_y=0)
    quick_drag = Click(4.0, 0, 0, "left", 0.2, release_x=400, release_y=0)
    rec = Recording(clicks=[drag, quick_drag, Click(6.0, 9, 9, "left", 0.1)],
                    moves=[Move(2.4, 123, 77)])

    def times(speed):
        return [(s.kind, round(s.time, 3)) for s in build_timeline(rec, speed)
                if s.kind != "move" or s.y == 77]
    # at 4x: 0.4 s for the first and its own 0.2 s for the second; all else is 4 times as fast
    assert times(4) == [("press", 0.5), ("move", 0.7), ("release", 0.9),
                        ("press", 1.2), ("release", 1.4), ("press", 1.85), ("release", 1.875)]
    assert times(1)[0] == ("press", 2.0) and times(1)[2] == ("release", 2.8)
    assert times(0.5)[0] == ("press", 4.0) and times(0.5)[2] == ("release", 5.6)


def test_does_not_rush_after_a_hiccup():
    path = [Move(0.1 + i * 0.01, i, 0) for i in range(30)]
    rec = Recording(clicks=[Click(0.05, 0, 0, "left", 0.5, 29, 0)], moves=path)
    mouse, times = FakeMouse(), []

    def move_to(x, y):
        times.append(time.perf_counter())
        if x == 10:
            time.sleep(0.15)   # the computer is busy for a moment
    mouse.move_to = move_to
    player = Player(rec, mouse, stop_on_mouse_move=False)
    player.start()
    player.join(5)
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert sum(gap < 0.003 for gap in gaps) <= 3    # rushing would make 14 of them
    assert player.lateness()[1] > 100


def test_late_waits_do_not_stretch_a_drag():
    path = [Move(0.1 + i * 0.008, i, 0) for i in range(100)]
    rec = Recording(clicks=[Click(0.05, 0, 0, "left", 0.9, 99, 0)], moves=path)
    player = Player(rec, FakeMouse(), stop_on_mouse_move=False)
    wait = player._wait_until

    def late_wait(deadline):
        early = time.perf_counter() < deadline
        result = wait(deadline)
        if early:
            time.sleep(0.05)
        return result
    player._wait_until = late_wait
    began = time.perf_counter()
    player.start()
    player.join(10)
    assert time.perf_counter() - began < 0.95 + 0.3 + LATE


def test_fast_clicking_on_one_spot_does_slow_down():
    rec = quick([(i * 0.2, 5, 5, "left") for i in range(5)])
    assert presses(rec) == [(round(i * 0.2, 3), i + 1) for i in range(5)]
    assert presses(rec, speed=0.25) == [(round(i * 0.8, 3), 1) for i in range(5)]


def test_slow_motion_keeps_everything_in_order():
    # A double click of one button while the other is held, with movement throughout.
    rec = Recording(clicks=[Click(0.5, 9, 9, "right", 1.5), Click(1.0, 9, 9, "left", 0.05),
                            Click(1.2, 9, 9, "left", 0.9), Click(1.9, 9, 9, "right", 0.05),
                            Click(2.05, 9, 9, "right", 0.1)],
                    moves=[Move(i / 10, i, i) for i in range(22)])
    for speed in (0.25, 0.5, 0.75):
        steps = build_timeline(rec, speed=speed)
        moves = [s.x for s in steps if s.kind == "move"]
        assert moves == sorted(moves) and len(moves) == 22
        times = [s.time for s in steps if s.kind == "press"]
        assert times == sorted(times) and times[0] == 0.5 / speed


def test_a_late_press_is_still_held_and_let_go_between_clicks():
    # A busy computer runs the player late. If it then rushed to catch up, a button
    # would be down, or up, for no time at all, and programs miss clicks like that.
    class SlowMouse(FakeMouse):
        def __init__(self):
            super().__init__()
            self.stamps = []

        def move_to(self, x, y):
            super().move_to(x, y)
            time.sleep(0.05)

        def press(self, button, count=1):
            self.stamps.append(("press", time.perf_counter()))

        def release(self, button):
            self.stamps.append(("release", time.perf_counter()))

    mouse = SlowMouse()
    player = Player(quick([(i * 0.03, 1, 1, "left") for i in range(5)]), mouse, repeats=2)
    player.start()
    player.join(10)
    assert [kind for kind, _ in mouse.stamps] == ["press", "release"] * 10
    times = [when for _, when in mouse.stamps]
    assert min(b - a for a, b in zip(times, times[1:])) >= MIN_HOLD * 0.95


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


class LateMouse(FakeMouse):
    """Reports where the pointer was a moment ago, as macOS can."""

    def __init__(self, lag):
        super().__init__()
        self.lag = lag
        self.trail = [(0.0, (900, 900))]

    def move_to(self, x, y):
        super().move_to(x, y)
        self.trail.append((time.perf_counter(), (x, y)))

    def grab(self, x, y):   # the person takes the mouse
        self.trail.append((time.perf_counter(), (x, y)))

    def position(self):
        since = time.perf_counter() - self.lag
        return [at for when, at in self.trail if when <= since][-1]


def play_with(mouse, rec, **options):
    done = []
    player = Player(rec, mouse, on_done=lambda reason, runs: done.append((reason, runs)), **options)
    player.start()
    return player, done


def test_a_late_position_report_is_not_taken_for_the_user():
    drag = Click(0.5, 100, 100, "left", 0.3, release_x=700, release_y=300)
    rec = Recording(clicks=[Click(0.0, 10, 10, "left", 0.02), Click(0.2, 500, 500, "left", 0.02), drag])
    player, done = play_with(LateMouse(0.07), rec, repeats=2)
    player.join(5)
    assert done == [("finished", 2)]


def test_grabbing_the_mouse_still_stops_it_when_reports_are_late():
    # During a drag, when the pointer is always on the move, and while waiting.
    drag = Click(0.0, 100, 100, "left", 3.0, release_x=700, release_y=100)
    for rec in (Recording(clicks=[drag]), quick([(0.0, 100, 100, "left"), (3.0, 1, 1, "left")])):
        mouse = LateMouse(0.07)
        player, done = play_with(mouse, rec, repeats=1)
        time.sleep(0.4)
        mouse.move_to = lambda x, y: None   # the pointer stays where the person holds it
        mouse.grab(400, 600)
        player.join(1)
        assert done == [("mouse", 0)]


def test_mouse_move_check_can_be_turned_off():
    rec = quick([(0.0, 100, 100, "left"), (0.3, 200, 200, "left")])
    player, mouse, done = run_player(rec, repeats=1, stop_on_mouse_move=False)
    time.sleep(0.1)
    mouse.pos = (400, 400)
    player.join(2)
    assert done == [("finished", 1)]


def test_an_endless_replay_does_not_pile_up_positions():
    path = [Move(i / 200, i, i) for i in range(100)]
    rec = Recording(clicks=[Click(0.0, 1, 1, "left", 0.01)], moves=path)
    player, mouse, done = run_player(rec, repeats=3, stop_on_mouse_move=False)
    player.join(5)
    assert done == [("finished", 3)]
    assert len(player._placed) < 100   # of 300 moves, only the last quarter second's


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
