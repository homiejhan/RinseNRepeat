"""Fail if the Linux app needs a newer glibc than the release notes promise.

    python .github/scripts/glibc_check.py 2.35

A Linux program only runs where glibc is at least as new as every GLIBC_x.y
symbol version it, or a library bundled with it, asks for. This reads the list
of files PyInstaller packed into the app (build/*/PKG-00.toc) and checks each
shared library with objdump. Run it after build.py.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path


def version_key(text):
    return tuple(int(part) for part in text.split("."))


def bundled_libraries(toc):
    """Source paths of the shared libraries listed in a PyInstaller TOC file."""
    found = set()

    def walk(item):
        if isinstance(item, (list, tuple)):
            if (len(item) == 3 and all(isinstance(x, str) for x in item)
                    and item[2] in ("BINARY", "EXTENSION")):
                found.add(item[1])
            else:
                for child in item:
                    walk(child)

    walk(ast.literal_eval(toc.read_text(encoding="utf-8")))
    return sorted(found)


def glibc_needed(path):
    out = subprocess.run(["objdump", "-T", path], capture_output=True, text=True).stdout
    versions = re.findall(r"\bGLIBC_(\d+(?:\.\d+)+)\b", out)
    return max(versions, key=version_key) if versions else None


def main():
    limit = sys.argv[1]
    tocs = list(Path("build").glob("*/PKG-00.toc"))
    if not tocs:
        sys.exit("No build/*/PKG-00.toc: run build.py first.")
    libraries = bundled_libraries(tocs[0])
    if Path("dist/RinseNRepeat").is_file():  # the launcher that unpacks the rest
        libraries.append("dist/RinseNRepeat")
    needs = {path: glibc_needed(path) for path in libraries}
    needs = {path: v for path, v in needs.items() if v}
    if not needs:
        sys.exit("Found no glibc requirements, so the check isn't working.")
    newest = max(needs.values(), key=version_key)
    print("%d bundled libraries; the newest glibc any of them needs is %s (limit %s)"
          % (len(libraries), newest, limit))
    too_new = sorted(p for p, v in needs.items() if version_key(v) > version_key(limit))
    for path in too_new:
        print("  needs glibc %s: %s" % (needs[path], path))
    if too_new:
        sys.exit("The Linux app would not run on systems with glibc %s. Build it on an "
                 "older Ubuntu, or update the requirement in README.md and "
                 ".github/release-notes.md." % limit)


if __name__ == "__main__":
    main()
