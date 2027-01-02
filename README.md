# RinseNRepeat

Record your mouse clicks once, then let your computer replay them as many times as you like. RinseNRepeat is a small window that stays on top of everything else, with two buttons and two hotkeys:

| Default key | Button | What it does |
| --- | --- | --- |
| **F5** | Record / Stop recording | Starts recording your clicks. Press again to stop and save. |
| **F6** | Repeat / Stop repeating | Asks how many times to repeat and how long to wait between repetitions, then replays the recording. Press again to stop. |

You can change both keys, and the defaults for repeating, under **⚙ Settings**.

## Install and open

RinseNRepeat runs on Windows, macOS and Linux.

### Download the app

Open the [Releases page](https://github.com/homiejhan/RinseNRepeat/releases) and, under the latest release, download the file for your computer. It doesn't need Python.

| Computer | File |
| --- | --- |
| Windows | `RinseNRepeat-…-windows-x64.exe` |
| Mac with Apple silicon (M1 or newer) | `RinseNRepeat-…-macos-arm64.zip` |
| Linux with X11 and glibc 2.35 or newer (Ubuntu 22.04, Debian 12, Fedora 36 or newer) | `RinseNRepeat-…-linux-x64.tar.gz` |

The apps aren't signed, so your computer warns you the first time you open one:

- **Windows** says "Windows protected your PC". Click **More info**, then **Run anyway**.
- **macOS** says it can't check the app for malware. Unzip it and move **RinseNRepeat** to Applications. Open it once and close the warning. Then go to **System Settings → Privacy & Security**, click **Open Anyway** next to RinseNRepeat, and confirm. In the same settings page, turn on **RinseNRepeat** under both **Accessibility** and **Input Monitoring**, then quit and reopen it. After updating to a new version, turn those two off and on again.
- **Linux**: unpack it and run `./RinseNRepeat`.

### Or run it with Python

On an Intel Mac, or if you'd rather not run an unsigned app, run RinseNRepeat with [Python 3.9 or newer](https://www.python.org/downloads/) instead.

#### Windows

1. Install Python from [python.org](https://www.python.org/downloads/). In the installer, tick **Add python.exe to PATH**.
2. Download this repository (**Code → Download ZIP** on GitHub) and unzip it.
3. Double-click **`RinseNRepeat.bat`**. The first time, it takes a minute to set itself up. After that it opens straight away.

#### macOS

1. Install Python from [python.org](https://www.python.org/downloads/). (Homebrew's Python works too after `brew install python-tk`.)
2. Download this repository (**Code → Download ZIP**) and unzip it.
3. Double-click **`RinseNRepeat.command`**. If macOS won't open it, go to **System Settings → Privacy & Security** and click **Open Anyway**, or open Terminal, type `bash ` (with a space), drag the file into the window and press Return. Leave the Terminal window running while you use RinseNRepeat.
4. Give it permission: open **System Settings → Privacy & Security**, and turn on **Terminal** under both **Accessibility** and **Input Monitoring**. Then quit RinseNRepeat and open it again. Without this, macOS hides your clicks and keys from it.
5. On Mac keyboards F5 and F6 do other things by default, such as dictation or Do Not Disturb. Hold **fn** while pressing them, or pick other keys in Settings.

#### Linux

You need an X11 desktop session. Wayland doesn't let apps watch the mouse and keyboard system-wide.

```bash
sudo apt install python3-tk python3-venv
```

```bash
./RinseNRepeat.command
```

#### Build the app yourself

To make your own copy of the downloadable app, for example for an Intel Mac, build it on the computer you'll use it on:

```bash
python -m pip install pyinstaller pynput
```

```bash
python build.py
```

The app is in `dist/`: `RinseNRepeat.exe` on Windows, `RinseNRepeat.app` on macOS and `RinseNRepeat` on Linux. On macOS, give the app itself the permissions in step 4 above.

## Using it

### Recording

1. Press **F5** (or click **Record**). The dot turns red.
2. Do your task: click wherever you need to, at your own pace.
3. Press **F5** again (or click **Stop recording**).
4. Name the recording, or click an existing one in the list to overwrite it. RinseNRepeat asks before replacing a recording. **Discard** throws it away.

For every click, RinseNRepeat records:

- where on the screen you pressed the button (x and y, in pixels from the top left corner),
- when, in seconds after you pressed F5,
- whether it was a left or right click,
- how long the button was held down,
- where you let go of it, and for a drag, the way the pointer went.

So drags replay the way you made them. In recordings made before version 1.2.0, a drag has a path only if you recorded mouse movement. Otherwise the pointer glides from where you pressed to where you let go in a straight line.

Between clicks, the pointer jumps to the next spot just before it clicks there. To have it follow the way you went, turn on **Also record mouse movement between clicks** in Settings.

Clicks on RinseNRepeat's own window aren't recorded, so you can use its buttons without them ending up in your routine.

### Repeating

1. Pick a recording in the **Recording** list.
2. Press **F6** (or click **Repeat**).
3. Choose how many times to repeat it, or **Until I stop it**, and how many seconds to wait between repetitions. Press **Start**.
4. To stop early, press **F6**, click **Stop repeating**, or move the mouse.

Each repetition replays your clicks with the same timing you recorded them, including the wait between pressing F5 and your first click. The wait you choose is added after the last click of each repetition.

## Settings

Click **⚙ Settings** in the RinseNRepeat window.

- **Hotkeys**: click **Change**, then press the key or combination you want, such as F9 or Ctrl+Alt+R. Esc cancels. Plain letters and the space bar aren't allowed, because you need those for typing.
- **Also record mouse movement between clicks**: turn it on for routines that need hovering, such as menus that open when you point at them, or if you want the pointer to go the way you went. It's off by default. Drags are always recorded with their path.
- **Repeat ___ times / until I stop it**, and **Wait between repetitions**: what the Start prompt fills in for you.
- **Playback speed**: 1x replays at the speed you recorded. 2x is twice as fast, 0.5x half as fast. Double and triple clicks keep their own pace in slow motion, so they still work. Sped up, separate clicks on one spot can come so close together that Windows and Linux take them for a double click. On a Mac they stay separate. Sped-up drags still take at least 0.4 seconds (unless yours was quicker), so that other programs can keep up.
- **Skip the wait before the first click of each repetition**: starts each repetition with its first click, instead of waiting as long as you did after pressing F5.
- **Stop repeating when I move the mouse**: on by default, so you can take back control at any moment.
- **Keep RinseNRepeat on top of other windows** and **Opacity**: how the window floats over your work.
- **Add recordings…**: copies in recordings from another computer, or from the [test page](#test-it-on-your-computer). Pick their `.json` files, or a `.zip` of them.
- **Open folder**: shows where your recordings are saved.

## Where things are saved

| System | Folder |
| --- | --- |
| Windows | `%APPDATA%\RinseNRepeat` |
| macOS | `~/Library/Application Support/RinseNRepeat` |
| Linux | `~/.local/share/RinseNRepeat` |

Each recording is a JSON file in the `recordings` folder, named after the recording:

```json
{
  "format": 1,
  "name": "Daily report",
  "created": "2026-12-18T10:31:05",
  "duration": 8.42,
  "screen": [1920, 1080],
  "clicks": [
    { "time": 1.532, "x": 640, "y": 412, "button": "left", "hold": 0.084, "release_x": 640, "release_y": 412 },
    { "time": 3.016, "x": 1210, "y": 96, "button": "left", "hold": 0.731, "release_x": 980, "release_y": 310 }
  ],
  "moves": []
}
```

`time` is in seconds from the start of the recording, `x` and `y` are screen pixels, and `hold` is how many seconds the button stayed down. `release_x` and `release_y` are where the button was let go: the second click above is a drag. Recordings made before RinseNRepeat saved that don't have them, and replay lets go wherever the pointer is. `moves` is the pointer's path: during drags, and everywhere if you turned on recording mouse movement between clicks.

The same folder holds `settings.json` and a log file, `rinsenrepeat.log`. Set the `RINSENREPEAT_HOME` environment variable to keep everything somewhere else.

## Test it on your computer

`test-page/RinseNRepeat-test-page.html` is a page with targets to click and drag. It reads your screen's size and where its window is, makes recordings that fit, and checks where every replayed click lands, and when. It works offline and is laid out for a Mac.

1. Download the page and open it in Chrome or Safari. Make the window big, on your main display, at 100% zoom. Keep the RinseNRepeat window in the dashed box at the top right.
2. Click **Download test recordings**. Don't move the browser window after this.
3. In RinseNRepeat, open **⚙ Settings**, click **Add recordings…** and pick the zip you downloaded. Click **Cancel** to close Settings.
4. Press **F6**, choose **Test all** and click **Start**. Take your hand off the mouse.

The Results table fills in as each test ends. A miss of up to 3 pixels and timing within 60 milliseconds pass. At other playback speeds, the page works out which speed you used. To test recording as well, use **Your own**, explained at the bottom of the page. It also compares the path of your drags.

## Good to know

- **RinseNRepeat replays positions, not what's on your screen.** Keep the windows you click in the same place, at the same size, with the same display resolution and scaling as when you recorded. If your screen size has changed since, the Start prompt warns you.
- **Keep RinseNRepeat's window away from the spots your routine clicks.** It stays on top, so a replayed click that lands on it hits RinseNRepeat instead of what's underneath. Drag it to a corner.
- **Typing and scrolling aren't recorded**, only left and right clicks and drags (and the movement in between, if you turn it on).
- **On Windows, the hotkeys are used up by RinseNRepeat**, so pressing F5 to stop recording won't also reload your browser. On macOS and Linux the key still reaches the app you're in. If that gets in the way, pick a combination your apps don't use, like Ctrl+Alt+R.

## Development

```bash
python -m pip install -e ".[test]"
```

```bash
python -m pytest
```

| File | What it holds |
| --- | --- |
| `rinsenrepeat/app.py` | The floating window and what its buttons and hotkeys do |
| `rinsenrepeat/dialogs.py` | The save, repeat and settings windows |
| `rinsenrepeat/recorder.py` | Turns mouse events into a recording |
| `rinsenrepeat/player.py` | Replays a recording on a background thread |
| `rinsenrepeat/hotkeys.py` | Key names, hotkey parsing and matching |
| `rinsenrepeat/storage.py` | Settings, recordings and where they live |

Mouse and keyboard access goes through [pynput](https://pypi.org/project/pynput/). The window is Tkinter, which comes with Python.

The **Replay test** workflow (`.github/workflows/replay.yml`) opens the test page in Chrome on a Mac and on Linux, and replays its recordings with the real mouse. It runs when the app or the page changes, and also starts the app itself and works it with its hotkeys. To run it on your own computer, which takes over your mouse for a minute:

```bash
python -m pip install playwright pynput
```

```bash
python .github/scripts/replay_test.py --app
```

### Publishing a release

The **Build apps** workflow (`.github/workflows/build.yml`) builds the app on Windows, macOS and Linux, checks that each one starts and that the Mac app records and repeats, and attaches them to a GitHub Release.

1. Set the new version in both `pyproject.toml` and `rinsenrepeat/__init__.py`, and merge that into `main`.
2. On GitHub, open the **Actions** tab, pick **Build apps**, click **Run workflow**, tick **Publish a release** and click **Run workflow**. Pushing a tag named after the version, such as `v1.2.0`, does the same.

The release is named after the version, such as `v1.2.0`. Running the workflow without ticking **Publish a release** builds the apps without publishing them: you can download them from the run's page. Pull requests that change how the app is built run the builds too.
