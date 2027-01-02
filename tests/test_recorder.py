from rinsenrepeat.recorder import Recorder


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_records_position_time_button_and_hold():
    clock = Clock()
    rec = Recorder(clock)
    rec.start()
    clock.now += 1.25
    rec.on_click(10, 20, "left", True)
    clock.now += 0.1
    rec.on_click(10, 20, "left", False)
    clock.now += 2.0
    rec.on_click(300, 400, "right", True)
    clock.now += 0.05
    rec.on_click(300, 400, "right", False)
    clock.now += 1.0
    result = rec.stop(screen=(1280, 800))
    assert [(c.time, c.x, c.y, c.button) for c in result.clicks] == [
        (1.25, 10, 20, "left"), (3.35, 300, 400, "right")]
    assert [c.hold for c in result.clicks] == [0.1, 0.05]
    assert result.duration == 4.4
    assert result.screen == (1280, 800)


def test_ignores_clicks_on_own_window_and_other_buttons():
    clock = Clock()
    rec = Recorder(clock)
    rec.set_ignore_regions([(0, 0, 100, 50)])
    rec.start()
    rec.on_click(50, 25, "left", True)     # on the app's window
    rec.on_click(500, 25, "left", False)   # its release, wherever it lands
    rec.on_click(500, 500, "middle", True)
    rec.on_click(500, 500, "left", True)
    rec.on_click(500, 500, "left", False)
    assert [(c.x, c.y) for c in rec.stop().clicks] == [(500, 500)]


def test_nothing_recorded_when_not_started():
    rec = Recorder(Clock())
    rec.on_click(1, 1, "left", True)
    assert rec.stop().clicks == []


def test_records_where_the_button_was_let_go():
    clock = Clock()
    rec = Recorder(clock)
    rec.start()
    rec.on_click(100, 100, "left", True)
    clock.now += 0.3
    rec.on_click(200.4, 149.6, "left", False)   # dragged, then let go here
    click = rec.stop().clicks[0]
    assert (click.x, click.y) == (100, 100)
    assert (click.release_x, click.release_y) == (200, 150)


def test_button_held_at_stop_gets_hold_until_stop():
    clock = Clock()
    rec = Recorder(clock)
    rec.start()
    rec.on_click(1, 1, "left", True)
    clock.now += 0.7
    click = rec.stop().clicks[0]
    assert click.hold == 0.7
    assert click.release_x is None and click.release_y is None   # never let go


def test_moves_are_throttled_and_trimmed_after_last_click():
    clock = Clock()
    rec = Recorder(clock)
    rec.start(record_moves=True, move_interval=0.05)
    for i in range(10):            # 10 moves 10 ms apart -> 2 kept, and where it came to rest
        clock.now += 0.01
        rec.on_move(i, i)
    rec.on_click(9, 9, "left", True)
    clock.now += 0.05
    rec.on_click(9, 9, "left", False)
    clock.now += 0.5
    rec.on_move(700, 700)          # heading for the Stop button
    result = rec.stop()
    assert [(m.time, m.x) for m in result.moves] == [(0.01, 0), (0.06, 5), (0.1, 9)]


def test_keeps_the_places_where_the_pointer_rested():
    clock = Clock()
    rec = Recorder(clock)
    rec.start(record_moves=True, move_interval=0.05)
    for gap, x in ((0.1, 1), (0.01, 2), (0.01, 3), (1.0, 4), (0.5, 5)):   # rests at 3 for a second
        clock.now += gap
        rec.on_move(x, 0)
    rec.on_click(5, 0, "left", True)
    rec.on_click(5, 0, "left", False)
    assert [(m.time, m.x) for m in rec.stop().moves] == [(0.1, 1), (0.12, 3), (1.12, 4), (1.62, 5)]


def test_a_drag_keeps_its_path_even_without_movement_recording():
    clock = Clock()
    rec = Recorder(clock)
    rec.set_ignore_regions([(0, 0, 50, 50)])
    rec.start()
    rec.on_move(90, 90)                        # on the way there: not recorded
    clock.now += 1.0
    rec.on_click(100, 100, "left", True)
    path = [(101, 100), (150, 180), (40, 40), (300, 120)]   # across our own window, too
    for x, y in path:
        clock.now += 0.01
        rec.on_move(x, y)
    clock.now += 0.001
    rec.on_move(302, 121)                      # too soon after the last, but it's where it ends
    clock.now += 0.2
    rec.on_click(302, 121, "left", False)
    clock.now += 1.0
    rec.on_move(500, 500)
    rec.on_click(500, 500, "left", True)
    rec.on_click(500, 500, "left", False)
    result = rec.stop()
    assert [(m.x, m.y) for m in result.moves] == path + [(302, 121)]
    assert [m.time for m in result.moves] == [1.01, 1.02, 1.03, 1.04, 1.041]


def test_goes_by_when_things_happened_if_the_system_says():
    clock = Clock()
    rec = Recorder(clock)
    rec.start()
    clock.now += 2.0                           # we only hear of it all now
    rec.on_click(10, 10, "left", True, 101.0)
    rec.on_move(60, 10, 101.2)
    rec.on_click(90, 10, "left", False, 101.5)
    result = rec.stop()
    assert (result.clicks[0].time, result.clicks[0].hold) == (1.0, 0.5)
    assert result.moves[0].time == 1.2


def test_moves_off_by_default():
    clock = Clock()
    rec = Recorder(clock)
    rec.start()
    rec.on_move(5, 5)
    rec.on_click(5, 5, "left", True)
    assert rec.stop().moves == []
