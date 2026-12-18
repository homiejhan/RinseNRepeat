"""Print RinseNRepeat's version as "version=X.Y.Z", for $GITHUB_OUTPUT.

Fails if pyproject.toml and rinsenrepeat/__init__.py disagree, or if the
workflow runs for a tag other than vX.Y.Z.
"""

import os
import re
import sys
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
init = (root / "rinsenrepeat" / "__init__.py").read_text(encoding="utf-8")
match = re.search(r'^__version__ = "([^"]+)"', init, re.M)
problems = []
if not match or match.group(1) != version:
    problems.append("pyproject.toml says %s but rinsenrepeat/__init__.py says %s"
                    % (version, match.group(1) if match else "nothing"))
if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ.get("GITHUB_REF_NAME") != "v" + version:
    problems.append("the tag is %s but the version is %s, so the tag should be v%s"
                    % (os.environ.get("GITHUB_REF_NAME"), version, version))
if problems:
    sys.exit("Version mismatch: " + "; ".join(problems))
print("version=" + version)
