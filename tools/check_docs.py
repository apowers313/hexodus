"""Every link between files leads somewhere, and every text file is plain ASCII. Prints what is wrong."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
FOREIGN = "third_party/"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)|!\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
CODE = re.compile(r"`[^`\n]*`")


def anchors(text: str) -> set[str]:
    """Names of the headings, as GitHub makes them."""
    found: set[str] = set()
    for heading in re.findall(r"^#+ +(.+?) *$", FENCE.sub("", text), re.MULTILINE):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        name = re.sub(r"[^\w\- ]", "", plain.lower()).replace(" ", "-")
        new, count = name, 0
        while new in found:
            count += 1
            new = f"{name}-{count}"
        found.add(new)
    return found


def check(path: Path) -> list[str]:
    data = path.read_bytes()
    if b"\0" in data:
        return []  # a picture or the like
    if path.name.endswith(".sigstore.json"):
        return []  # a signature of GitHub, kept byte for byte
    shown = path.relative_to(ROOT)
    wrong: list[str] = []
    for number, line in enumerate(data.split(b"\n"), 1):
        if not line.isascii():
            wrong.append(f"{shown}:{number}: not ASCII")
    if path.suffix != ".md":
        return wrong
    text = data.decode("utf-8", "replace")
    for match in LINK.finditer(CODE.sub("", FENCE.sub("", text))):
        target = match[1] or match[2]
        if re.match(r"[a-z]+:", target):
            continue
        name, _, anchor = target.partition("#")
        file = (path.parent / name).resolve() if name else path
        if not file.exists():
            wrong.append(f"{shown}: link to {target}, which does not exist")
        elif anchor and file.suffix == ".md" and anchor not in anchors(file.read_text(encoding="utf-8")):
            wrong.append(f"{shown}: link to {target}: no such heading")
    return wrong


def main() -> int:
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    names = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout.split("\0")
    files = [ROOT / name for name in names if name and not name.startswith(FOREIGN)]
    wrong = [message for file in files if file.is_file() for message in check(file)]
    print(*wrong, sep="\n", end="\n" if wrong else "")
    print(f"{len(files)} files, {len(wrong)} mistakes")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
