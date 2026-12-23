import json
import zipfile

import pytest

from rinsenrepeat.storage import (Click, DEFAULT_SETTINGS, Move, Recording, RecordingStore,
                                  check_name, clean_settings, load_settings, read_files,
                                  save_settings)


def sample(name=""):
    return Recording(
        name=name,
        clicks=[Click(1.5, 100, 200, "left", 0.08), Click(3.25, 640, 480, "right", 0.1)],
        moves=[Move(1.0, 90, 190)],
        duration=4.0,
        created="2026-12-18T10:00:00",
        screen=(1920, 1080),
    )


def test_settings_defaults_when_missing_or_corrupt(tmp_path):
    assert load_settings(tmp_path / "nope.json") == DEFAULT_SETTINGS
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert load_settings(bad) == DEFAULT_SETTINGS


def test_settings_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    settings = dict(DEFAULT_SETTINGS, repeat_count=12, repeat_pause=2.5, repeat_forever=True,
                    hotkeys={"record": "ctrl+alt+r", "repeat": "f6"}, window_position=[10, 20])
    save_settings(path, settings)
    loaded = load_settings(path)
    assert loaded["repeat_count"] == 12
    assert loaded["repeat_pause"] == 2.5
    assert loaded["repeat_forever"] is True
    assert loaded["hotkeys"] == {"record": "ctrl+alt+r", "repeat": "f6"}
    assert loaded["window_position"] == [10, 20]


def test_settings_reject_bad_values():
    cleaned = clean_settings({
        "repeat_count": 0, "repeat_pause": -1, "playback_speed": "fast", "opacity": 7,
        "always_on_top": "yes", "repeat_forever": 1,
        "hotkeys": {"record": "ctrl", "repeat": "nonsense+keys+here"},
    })
    for key in ("repeat_count", "repeat_pause", "playback_speed", "opacity",
                "always_on_top", "repeat_forever", "hotkeys"):
        assert cleaned[key] == DEFAULT_SETTINGS[key], key


def test_settings_refuse_two_actions_on_one_key():
    cleaned = clean_settings({"hotkeys": {"record": "f6", "repeat": "f6"}})
    assert cleaned["hotkeys"] == DEFAULT_SETTINGS["hotkeys"]


def test_recording_json_format(tmp_path):
    store = RecordingStore(tmp_path)
    store.save(sample(), "Daily report")
    data = json.loads((tmp_path / "Daily report.json").read_text())
    assert data["format"] == 1
    assert data["name"] == "Daily report"
    assert data["clicks"][0] == {"time": 1.5, "x": 100, "y": 200, "button": "left", "hold": 0.08}
    assert data["clicks"][1]["button"] == "right"
    assert data["moves"] == [{"time": 1.0, "x": 90, "y": 190}]
    assert data["screen"] == [1920, 1080]


def test_recording_round_trip(tmp_path):
    store = RecordingStore(tmp_path)
    store.save(sample(), "Routine")
    loaded = store.load("Routine")
    assert loaded.clicks == sample().clicks
    assert loaded.moves == sample().moves
    assert loaded.screen == (1920, 1080)
    assert loaded.length == pytest.approx(3.35)


def test_names_newest_first_and_find_ignores_case(tmp_path):
    import os
    import time

    store = RecordingStore(tmp_path)
    store.save(sample(), "First")
    store.save(sample(), "Second")
    old = time.time() - 100
    os.utime(tmp_path / "First.json", (old, old))
    assert store.names() == ["Second", "First"]
    assert store.find("second") == "Second"
    assert store.find("third") is None


def test_overwrite_replaces_existing(tmp_path):
    store = RecordingStore(tmp_path)
    store.save(sample(), "Routine")
    newer = Recording(clicks=[Click(0.5, 1, 2, "left", 0.05)])
    store.save(newer, "routine")   # same name, different case
    assert len(store.names()) == 1
    assert len(store.load(store.names()[0]).clicks) == 1


def test_check_name():
    assert check_name("  my   routine ") == "my routine"
    for bad in ["", "   ", "a/b", "what?", "con", "LPT1.txt", ".hidden", "trailing.", "x" * 81]:
        with pytest.raises(ValueError):
            check_name(bad)


def test_from_dict_rejects_bad_buttons():
    with pytest.raises(ValueError):
        Recording.from_dict({"clicks": [{"time": 1, "x": 1, "y": 1, "button": "middle"}]})


def click(**changes):
    return dict({"time": 1, "x": 1, "y": 1, "button": "left"}, **changes)


@pytest.mark.parametrize("data", [
    [1, 2],                                     # not an object at all
    {"clicks": "oops"},                         # a string, not a list
    {"clicks": {"time": 1}},                    # one click, not a list of them
    {"clicks": [1]},                            # a number where a click should be
    {"clicks": [click(x=float("inf"))]},
    {"clicks": [click(time=float("nan"))]},
    {"clicks": [click(y=10 ** 400)]},           # too big to be a float
    {"clicks": [click(hold=None)]},
    {"clicks": [click()], "moves": ["here"]},
    {"clicks": [click(release_x=5)]},           # only half a release position
    {"clicks": [click(release_x=float("inf"), release_y=5)]},
])
def test_from_dict_reports_damaged_files_as_value_errors(data):
    # The app shows "can't be read" for ValueError; anything else stopped it from opening.
    with pytest.raises(ValueError):
        Recording.from_dict(data)


def test_release_position_round_trip(tmp_path):
    store = RecordingStore(tmp_path)
    store.save(Recording(clicks=[Click(1.0, 10, 20, "left", 0.3, release_x=90, release_y=25)]), "Drag")
    saved = json.loads((tmp_path / "Drag.json").read_text())["clicks"][0]
    assert (saved["release_x"], saved["release_y"]) == (90, 25)
    loaded = store.load("Drag").clicks[0]
    assert (loaded.release_x, loaded.release_y) == (90, 25)


def test_older_recordings_have_no_release_position():
    loaded = Recording.from_dict({"clicks": [click()]})
    assert loaded.clicks[0].release_x is None and loaded.clicks[0].release_y is None
    assert "release_x" not in loaded.to_dict()["clicks"][0]   # and saving doesn't add one


def test_from_dict_tolerates_odd_optional_fields():
    loaded = Recording.from_dict({"clicks": [click()], "moves": None,
                                  "duration": float("inf"), "screen": "big"})
    assert len(loaded.clicks) == 1 and loaded.moves == []
    assert loaded.duration == 0.0 and loaded.screen is None


def recording_json(x=5):
    return json.dumps(Recording(clicks=[Click(0.1, x, 6, "left")]).to_dict())


def test_adds_recordings_from_files_and_zips(tmp_path):
    one = tmp_path / "One.json"
    one.write_text(recording_json(1), encoding="utf-8")
    pack = tmp_path / "pack.zip"
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("folder/Two.json", recording_json(2))
        z.writestr("__MACOSX/folder/._Two.json", "junk")
        z.writestr("folder/readme.txt", "hello")
    recordings, problems = read_files([str(one), str(pack)])
    assert problems == []
    store = RecordingStore(tmp_path / "recordings")
    assert store.add(recordings) == ["One", "Two"]
    assert sorted(store.names()) == ["One", "Two"]
    assert store.load("Two").clicks[0].x == 2


def test_adding_reports_files_it_cannot_use(tmp_path):
    good, bad = tmp_path / "Good.json", tmp_path / "Bad.json"
    good.write_text(recording_json(), encoding="utf-8")
    bad.write_text('{"clicks": 3}', encoding="utf-8")
    (tmp_path / "empty.zip").write_bytes(b"PK\x05\x06" + bytes(18))
    (tmp_path / "broken.zip").write_bytes(b"not a zip")
    (tmp_path / "Binary.json").write_bytes(b"\xff\xfe\x00")
    recordings, problems = read_files(
        [good, bad, tmp_path / "empty.zip", tmp_path / "broken.zip",
         tmp_path / "Binary.json", tmp_path / "Missing.json"])
    assert [r.name for r in recordings] == ["Good"]
    assert [p.split(":")[0] for p in problems] == [
        "Bad.json", "empty.zip", "broken.zip", "Binary.json", "Missing.json"]


def test_a_zip_cannot_put_files_outside_the_folder(tmp_path):
    pack = tmp_path / "pack.zip"
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("../../Outside.json", recording_json())
        z.writestr("/etc/..\\Sneaky.json", recording_json())
    recordings, problems = read_files([pack])
    assert problems == []
    folder = tmp_path / "in" / "recordings"
    assert RecordingStore(folder).add(recordings) == ["Outside", "Sneaky"]
    # Both are in the recordings folder, and nothing was written anywhere else.
    assert sorted(p.name for p in folder.iterdir()) == ["Outside.json", "Sneaky.json"]
    assert len(list(tmp_path.rglob("*.json"))) == 2
