"""The dependency rule of section 5: who may know of whom. Without this test the rule would not last."""

import ast
import re
from pathlib import Path

import pytest

from hexodus_robot.paths import TREE

SOURCE = TREE / "src/hexodus_robot"
BASE = {"files", "messages", "meters", "paths", "robotfile", "settings", "tomlfile", "transport"}
# What each part may import of hexodus_robot besides itself. Every one may use the library.
ALLOWED: dict[str, set[str]] = {
    "files": set(),
    "paths": set(),
    "tomlfile": set(),
    "messages": {"paths"},
    "meters": {"messages"},
    "robotfile": {"paths", "tomlfile"},
    "settings": {"files", "messages", "paths", "robotfile", "tomlfile"},
    "transport": set(),
    "compute": {"paths"},
    "motion": BASE,
    "selfcheck": BASE | {"motion"},  # where a foot is
    "web": BASE | {"selfcheck"},
    "mcp": BASE,
    "lidar": BASE,
    "recorder": BASE,
    "replay": BASE | {"recorder", "web"},  # the web program before a recording
    "sim": BASE | {"motion", "selfcheck", "web", "lidar", "recorder", "mcp"},  # starts the whole robot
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
    ours = {name.split(".")[1] for name in imports if name.startswith("hexodus_robot.")}
    assert ours <= ALLOWED[part] | {part, "__version__"}
    for library, homes in HOMES.items():
        if any(name.split(".")[0] == library for name in imports):
            assert part in homes, f"{library} does not belong in {part}"


LIBRARY = sorted((TREE / "client/src/hexodus").rglob("*.py"))


@pytest.mark.parametrize("path", LIBRARY, ids=lambda p: str(p.relative_to(TREE / "client/src")))
def test_the_library_knows_nothing_of_our_programs(path: Path) -> None:
    assert not {name for name in _imports(path) if name.split(".")[0] == "hexodus_robot"}


@pytest.mark.parametrize("path", FILES + LIBRARY, ids=lambda p: str(p.relative_to(TREE)))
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


# Our programs that open a Unix socket by themselves, and whose. None but the two with a loop of their own may open one
# of the safety program: what a client must keep to stands once, in the library's Connection.
OPENS = {
    "src/hexodus_robot/motion/__main__.py": "safety program: it must not wait for an event loop",
    "src/hexodus_robot/sim/run.py": "safety program: the judge of the simulator, which is no client to be protected",
    "src/hexodus_robot/recorder/media.py": "its own",
    "src/hexodus_robot/replay/player.py": "its own, in place of the safety program",
    "src/hexodus_robot/sim/camera.py": "its own",
    "src/hexodus_robot/sim/host.py": "safety program: in place of the host's update service",
    "src/hexodus_robot/sim/pictures.py": "simulator",
    "src/hexodus_robot/transport/notify.py": "systemd",
    "src/hexodus_robot/transport/servers.py": "its own",
    "src/hexodus_robot/web/door.py": "its own",
    "src/hexodus_robot/web/first_setup.py": "network service of the host",
    "src/hexodus_robot/web/media.py": "recorder",
    "src/hexodus_robot/web/updates.py": "update service of the host",
}
OPENING = re.compile(
    r"\bAF_UNIX\b|\b(open|create)_unix_connection\b|\bBlockingLines\b|\bLines\b|\bwire import .*\blines\b"
)


def _opens(text: str) -> bool:
    return bool(OPENING.search(text))


def test_only_the_library_speaks_with_the_safety_program() -> None:
    bridge = (TREE / "ros/hexodus_bridge/hexodus_bridge").glob("*.py")
    found = {p.relative_to(TREE).as_posix() for p in [*FILES, *bridge] if _opens(p.read_text(encoding="utf-8"))}
    assert found == OPENS.keys(), "use hexodus.wire.connection.Connection, or say here whose socket it is"


@pytest.mark.parametrize(
    "line",
    [
        'await asyncio.open_unix_connection(paths.guard_socket("watch"))',
        "from hexodus.wire import clock, lines",
        "from hexodus.wire.lines import Lines",
        "socket.socket(socket.AF_UNIX)",
    ],
)
def test_a_socket_opened_in_any_way_is_noticed(line: str) -> None:
    assert _opens(line) and not _opens("from hexodus.wire.lines import Rate")
