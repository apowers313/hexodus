"""The dependency rule of section 5: who may know of whom. Without this test the rule would not last."""

import ast
import re
from pathlib import Path

import pytest

from rospider_os.paths import TREE

SOURCE = TREE / "src/rospider_os"
BASE = {"clock", "errors", "files", "messages", "meters", "paths", "robotfile", "settings", "tomlfile", "transport"}
# What each part may import of rospider_os besides itself.
ALLOWED: dict[str, set[str]] = {
    "clock": set(),
    "errors": set(),
    "files": set(),
    "paths": set(),
    "tomlfile": set(),
    "messages": {"errors", "paths"},  # the errors only for the files in contracts/
    "meters": {"clock", "messages"},
    "robotfile": {"paths", "tomlfile"},
    "settings": {"files", "messages", "paths", "robotfile", "tomlfile"},
    "transport": {"clock", "messages"},
    "compute": {"paths"},
    "motion": BASE,
    "selfcheck": BASE | {"motion"},  # where a foot is
    "web": BASE | {"selfcheck"},
    "mcp": BASE,
    "lidar": BASE,
    "recorder": BASE,
    "sim": BASE | {"motion", "selfcheck", "web", "lidar", "recorder", "mcp"},  # starts the whole robot
}
# What the Python library will take over: these files use nothing of ours but each other.
SHARED = {
    "clock",
    "errors",
    *(f"messages.{name}" for name in ("channels", "common", "guard", "live", "sensors")),
    *(f"transport.{name}" for name in ("lines", "sensors")),
}
# Libraries with one home.
HOMES = {"rclpy": set[str](), "fastapi": {"web"}, "uvicorn": {"web", "sim"}, "mujoco": {"sim"}, "mcp": {"mcp"}}
ROBOT_FACTS = re.compile(r"\b(lf|lm|lr|rf|rm|rr)_(hip|upper|lower)\b|1a86:55d4", re.IGNORECASE)


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {name.name for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path}: write imports in full"
            assert node.module
            found |= {node.module, *(f"{node.module}.{name.name}" for name in node.names)}
    return found


def _part(path: Path) -> str:
    return path.relative_to(SOURCE).parts[0].removesuffix(".py")


FILES = sorted(p for p in SOURCE.rglob("*.py") if p != SOURCE / "__init__.py")


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(SOURCE)))
def test_imports(path: Path) -> None:
    part, imports = _part(path), _imports(path)
    ours = {name.split(".")[1] for name in imports if name.startswith("rospider_os.")}
    assert ours <= ALLOWED[part] | {part, "__version__"}
    for library, homes in HOMES.items():
        if any(name.split(".")[0] == library for name in imports):
            assert part in homes, f"{library} does not belong in {part}"


LIBRARY = sorted((TREE / "client/src/rospider_client").rglob("*.py"))


@pytest.mark.parametrize(
    "path", [SOURCE / f"{name.replace('.', '/')}.py" for name in sorted(SHARED)] + LIBRARY, ids=lambda p: p.stem
)
def test_the_library_and_what_it_will_take_need_nothing_else_of_ours(path: Path) -> None:
    """Each import is written down to the file, because a package may load more than the library will have."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            assert "rospider_os" not in {n.name.split(".")[0] for n in node.names}, "write: from rospider_os... import"
        elif isinstance(node, ast.ImportFrom):
            assert node.module and not node.level, "write imports in full"
            if node.module.split(".")[0] != "rospider_os":
                continue
            module = node.module.removeprefix("rospider_os").removeprefix(".")
            found = {module} if module in SHARED else {f"{module}.{n.name}".removeprefix(".") for n in node.names}
            assert found <= SHARED


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(SOURCE)))
def test_no_fact_of_the_rospider_in_general_code(path: Path) -> None:
    assert not ROBOT_FACTS.findall(path.read_text(encoding="utf-8"))


def _cpp(*folders: str) -> list[Path]:
    return [p for f in folders for p in (TREE / f).rglob("*") if p.suffix in {".cpp", ".hpp", ".h", ".cu"}]


def test_includes() -> None:
    for path in _cpp("guard", "camera", "compute"):
        text, name = path.read_text(encoding="utf-8"), path.relative_to(TREE).as_posix()
        includes = re.findall(r'#include\s*[<"]([^>"]+)', text)
        for include in includes:
            assert not include.startswith(("rclcpp", "ros/")), f"{name}: ROS belongs in ros/"
            assert "cuda" not in include or name.startswith("compute/"), f"{name}: CUDA belongs in compute/"
        if name.startswith("guard/") and not name.startswith(("guard/drivers/", "guard/tests/")):
            assert not ROBOT_FACTS.findall(text), f"{name}: facts of one robot"
