"""python3 deploy/make_list.py BOARD FILE [REPOSITORY [NAME]]: prints the list of a release (ARCHITECTURE.md, 15.1).

GitHub signs it when it builds the release. REPOSITORY, such as owner/name, is where: a hint for the robot's check.
NAME: what the file is, when it is no release: hexodus-system for a packed system."""

import hashlib
import json
import os
import re
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]


def notes(version: str) -> str:
    """The part of the change log about this version."""
    log = TREE / "CHANGELOG.md"
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    found = re.search(rf"^## \[?{re.escape(version)}\]?[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return found[1].strip()[:4000] if found else ""


def main(board: str, file: Path, repository: str = "", name: str = "") -> None:
    project = tomllib.loads((TREE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    host = re.search(r"^HOST = (\d+)", (TREE / "host/rospider_host/__init__.py").read_text(), re.M)
    assert host
    with file.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    made = datetime.fromtimestamp(int(os.environ["SOURCE_DATE_EPOCH"]), UTC)
    found = {
        "name": name or project["name"],
        "version": project["version"],
        "board": board,
        "host": int(host[1]),
        "size": file.stat().st_size,
        "sha256": digest,
        "made": f"{made:%Y-%m-%d}",
        **({"repository": repository} if repository else {}),
        "notes": notes(project["version"]),
    }
    print(json.dumps(found, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), *sys.argv[3:])
