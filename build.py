"""Build a standalone RinseNRepeat app that runs without Python installed.

    python -m pip install pyinstaller
    python build.py

The result is in dist/: RinseNRepeat.exe on Windows, RinseNRepeat.app on macOS,
and a RinseNRepeat program on Linux. Build on the system you want to run it on.
"""

import subprocess
import sys

args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", "RinseNRepeat"]
if sys.platform != "darwin":  # macOS gets an .app bundle instead of a single file
    args.append("--onefile")

# pynput picks its mouse/keyboard backend at run time, so PyInstaller can't
# always see it. Name this platform's backend explicitly.
if sys.platform == "win32":
    backend, extra = "_win32", ["pynput._util.win32", "pynput._util.win32_vks"]
elif sys.platform == "darwin":
    backend, extra = "_darwin", ["pynput._util.darwin", "pynput._util.darwin_vks"]
else:
    backend, extra = "_xorg", ["pynput._util.xorg", "pynput._util.xorg_keysyms"]
for module in ["pynput.keyboard." + backend, "pynput.mouse." + backend] + extra:
    args += ["--hidden-import", module]
args.append("run.py")
raise SystemExit(subprocess.call(args))
