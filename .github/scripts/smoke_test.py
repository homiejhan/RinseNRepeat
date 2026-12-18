"""Start a built RinseNRepeat app and check that it stays up.

    python .github/scripts/smoke_test.py PATH_TO_PROGRAM

Fails if the program quits on its own within WAIT seconds, or if its log
doesn't show it starting or shows an error. On Linux, run it under xvfb-run.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

WAIT = 25  # seconds; a one-file build unpacks itself before it starts


def stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if sys.platform == "win32":  # a one-file build runs the app in a child process
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        process.kill()
    process.wait(10)


def main() -> int:
    program = Path(sys.argv[1]).resolve()
    home = Path(tempfile.mkdtemp(prefix="rinsenrepeat-smoke-"))
    env = dict(os.environ, RINSENREPEAT_HOME=str(home))
    process = subprocess.Popen([str(program)], env=env)
    try:
        process.wait(WAIT)
        problem = "the app quit on its own (exit code %s)" % process.returncode
    except subprocess.TimeoutExpired:
        problem = None  # still running: good
    finally:
        stop(process)

    log_file = home / "rinsenrepeat.log"
    log = log_file.read_text(encoding="utf-8", errors="replace") if log_file.exists() else ""
    print("--- rinsenrepeat.log ---\n" + (log or "(empty)\n") + "---")
    if problem is None and "starting" not in log:
        problem = "the log doesn't show the app starting"
    if problem is None and (" ERROR " in log or "Traceback" in log):
        problem = "the log shows an error"
    if problem:
        print("FAILED: " + problem)
        return 1
    print("OK: %s was still running after %d seconds" % (program.name, WAIT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
