"""What others build on is compared with the last release (ARCHITECTURE.md, 15.3).

A name that is new, changed or gone must be named, in backticks, at the top of CHANGELOG.md. From 1.0 on, one that goes
must have stood in the change log of that release already, marked "to be removed". That the stored files agree with the
code is tested beside each part of the code.
"""

import ast
import json
import re
import subprocess
from collections.abc import Callable
from typing import Any, cast

import pytest

from hexodus_robot.paths import TREE

# What programs of others read and write; the other channels stay inside a release.
SCHEMAS = ("http", "live.in", "live.out", "sensors.in", "sensors.out", "ros.sock.in", "ros.sock.out", "about")
WORDS = ("title", "description", "summary", "$comment")


def _plain(value: Any) -> Any:
    """Without what only people read."""
    if isinstance(value, dict):
        fields = cast("dict[str, Any]", value)
        return {k: _plain(v) for k, v in fields.items() if not (k in WORDS and isinstance(v, str))}
    return [_plain(v) for v in cast("list[Any]", value)] if isinstance(value, list) else value


def _python(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.ClassDef):
            found[node.name] = " ".join(ast.unparse(part) for part in (*node.bases, *node.decorator_list))
            for part in node.body:
                if isinstance(part, ast.FunctionDef | ast.AsyncFunctionDef):
                    part.body = [ast.Expr(ast.Constant(...))]
                    found[f"{node.name}.{part.name}"] = ast.unparse(part)
                elif isinstance(part, ast.AnnAssign | ast.Assign):
                    name = part.target if isinstance(part, ast.AnnAssign) else part.targets[0]
                    found[f"{node.name}.{ast.unparse(name)}"] = ast.unparse(part)
        elif isinstance(node, ast.FunctionDef):
            node.body = [ast.Expr(ast.Constant(...))]
            found[node.name] = ast.unparse(node)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            found[ast.unparse(node).split(" =")[0].split(":")[0]] = ast.unparse(node)
    return found


def _schema(channel: str, schema: dict[str, Any]) -> dict[str, str]:
    """Each message and each of its fields; and what of it must be there."""
    found: dict[str, str] = {}
    whole = {channel: {k: v for k, v in schema.items() if k != "$defs"}}
    for name, one in (whole | schema.get("$defs", {})).items():
        rest = {k: v for k, v in one.items() if k != "properties"}
        found[f"{channel} {name}"] = json.dumps(_plain(rest), sort_keys=True)
        for field, value in one.get("properties", {}).items():
            found[f"{channel} {name}.{field}"] = json.dumps(_plain(value), sort_keys=True)
    return found


def public(read: Callable[[str], str]) -> dict[str, str]:
    """Every public name, and what is promised of it. read: the text of a file of that release."""
    # A code of the same name may stand in several tables, so the others carry their kind.
    codes = json.loads(read("contracts/errors.json"))
    found = dict.fromkeys(codes["errors"], "error code")
    for kind in ("reasons", "warnings", "events", "plan_checks"):
        found |= {f"{kind} {code}": "code" for code in codes[kind]}
    for channel in SCHEMAS:
        found |= _schema(channel, json.loads(read(f"contracts/schemas/{channel}.json")))
    recording = json.loads(read("contracts/recording.json"))
    found["recording"] = f"format {recording['format']}"
    for topic, schema in recording["topics"].items():
        found |= {name.replace(f"{topic} {topic}", topic): text for name, text in _schema(topic, schema).items()}
    for kind, file in (("robot file", "robotfile/model.py"), ("board file", "settings/model.py")):
        types = _python(read(f"src/hexodus_robot/{file}"))
        found |= {f"{kind} {name}": text for name, text in types.items() if not text.startswith(("def ", "@"))}
    web = json.loads(read("contracts/openapi.json"))
    for path, methods in web["paths"].items():
        for method, one in methods.items():
            if one.get("security") == [{"page": []}]:
                continue  # for a signed-in page only, which comes from the same release (15.3)
            found[f"{method.upper()} {path}"] = json.dumps(_plain(one), sort_keys=True)
    for package in ("hexodus", "hexodus_motion"):
        names = _python(read(f"docs/interfaces/{package}/__init__.pyi"))
        found |= {f"{package.replace('_motion', '_robot.motion')}.{name}": text for name, text in names.items()}
    found |= {f"hexodus.aio.{name}": text for name, text in _python(read("docs/interfaces/hexodus/aio.pyi")).items()}
    for kind, names in json.loads(read("contracts/ros.json")).items():
        found |= {name: f"{kind} {text}" for name, text in names.items()}
    for file in ("msg/ControlState.msg", "srv/TakeControl.srv", "action/Walk.action"):
        lines = [line.split("#")[0].split() for line in read(f"ros/hexodus_msgs/{file}").splitlines()]
        found |= {f"{file.split('/')[1].split('.')[0]}.{line[1]}": line[0] for line in lines if len(line) > 1}
    for name, schema in json.loads(read("contracts/tools.json")).items():
        found[name] = json.dumps(_plain(schema), sort_keys=True)
    for name, columns in re.findall(r"^\| `([\w.<>-]+)` \|(.*)\|[^|]*\|$", read("docs/reference/settings.md"), re.M):
        found[name] = columns.strip()
    header = re.sub(r"/\*.*?\*/", "", read("compute/hexodus_compute.h"), flags=re.S)
    for text in re.findall(r"^[\w ]+[ *]hexodus_compute_\w+\([^;]*;|^typedef [^;{]*\{[^}]*\}[^;]*;", header, re.M):
        name = re.search(r"(hexodus_compute_\w+)\(", text) or re.search(r"(hexodus_compute_\w+);", text)
        assert name, text
        found[name[1]] = " ".join(text.split())
    return found


def mistakes(old: dict[str, str], new: dict[str, str], version: str, before: str, now: str) -> list[str]:
    """version: of the last release. before: its change log. now: what the change log says since."""

    def named(name: str, text: str) -> bool:
        """The name itself, or what it belongs to."""
        said = re.findall(r"`([^`\n]+)`", text)
        return any(name == s or name.startswith((f"{s}.", f"{s} ")) or name.endswith((f" {s}", f".{s}")) for s in said)

    marked = "\n".join(line for line in before.splitlines() if "to be removed" in line.lower())
    found = [
        f"`{name}` is {'gone' if name not in new else 'changed' if name in old else 'new'}: not in CHANGELOG.md"
        for name in sorted(old.keys() | new.keys())
        if old.get(name) != new.get(name) and not named(name, now)
    ]
    if int(version.lstrip("v").split(".")[0]) >= 1:
        found += [
            f"`{name}` is gone, and {version} did not mark it as to be removed"
            for name in sorted(old.keys() - new.keys())
            if not named(name, marked)
        ]
    return found


def test_what_only_the_page_may_ask_for_is_not_promised() -> None:
    now = public(lambda path: (TREE / path).read_text(encoding="utf-8"))
    assert {"POST /api/v1/stop", "POST /api/v1/login", "GET /api/v1/state"} <= now.keys()
    assert not {"POST /api/v1/password", "POST /api/v1/wifi", "GET /api/v1/check"} & now.keys()


def _git(*arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=TREE, capture_output=True, text=True, check=True).stdout


def test_the_change_log_names_every_change_since_the_last_release() -> None:
    now = public(lambda path: (TREE / path).read_text(encoding="utf-8"))
    assert len(now) > 300
    log = (TREE / "CHANGELOG.md").read_text(encoding="utf-8")
    here = _git("tag", "--points-at", "HEAD").split()
    tags = [t for t in _git("tag", "--list", "v*", "--merged", "HEAD", "--sort=-v:refname").split() if t not in here]
    if not tags:
        pytest.skip("there is no release yet to compare with")
    last = tags[0]
    # A file may have had another name then: git finds it by its content.
    moved = {
        new: before
        for _, before, new in map(str.split, _git("diff", "-M", "--diff-filter=R", "--name-status", last).splitlines())
    }
    old = public(lambda path: _git("show", f"{last}:{moved.get(path, path)}"))
    since = log.split(f"\n## {last.lstrip('v')}")[0]
    assert mistakes(old, now, last, _git("show", f"{last}:CHANGELOG.md"), since) == []


def test_a_change_must_be_named() -> None:
    old = {"Robot": "", "Robot.stop": "def stop(self)", "GET /api/v1/robot": "{}", "limits.walk_speed": "m/s"}
    new = old | {"Robot.stop": "def stop(self, why)", "camera.mode": "auto, off"}
    del new["limits.walk_speed"]
    found = mistakes(old, new, "v0.1.0", "", "Nothing.")
    assert [text.split(":")[0] for text in found] == [
        "`Robot.stop` is changed",
        "`camera.mode` is new",
        "`limits.walk_speed` is gone",
    ]
    said = "`Robot.stop` takes a reason. New: `camera.mode`. Gone: `limits.walk_speed`."
    assert mistakes(old, new, "v0.1.0", "", said) == []
    assert len(mistakes(old, new, "v1.0.0", "", said)) == 1
    assert len(mistakes(old, new, "v1.0.0", "- `limits.walk_speed` is new.", said)) == 1
    assert mistakes(old, new, "v1.0.0", "- To be removed: `limits.walk_speed`.", said) == []


@pytest.mark.parametrize(
    ("file", "old", "new", "name"),
    [
        ("contracts/errors.json", '"stopped"', '"halted"', "stopped"),
        ("contracts/errors.json", '"idle"', '"bored"', "reasons idle"),
        ("contracts/errors.json", '"stood_up"', '"stands"', "events stood_up"),
        ("contracts/recording.json", '"measured"', '"angles"', "/state.measured"),
        ("contracts/recording.json", '"/scan"', '"/lidar"', "/scan"),
        ("src/hexodus_robot/robotfile/model.py", "keep_within:", "within:", "robot file Joint.keep_within"),
        ("src/hexodus_robot/settings/model.py", "    watchdog:", "    dog:", "board file BoardFile.watchdog"),
        ("contracts/schemas/live.in.json", '"seen"', '"known"', "live.in Arm.seen"),
        ("contracts/schemas/ros.sock.in.json", '"kind"', '"sort"', "ros.sock.in RosHello.kind"),
        ("contracts/schemas/about.json", '"sockets"', '"files"', "about about.sockets"),
        ("contracts/openapi.json", '"/api/v1/robot"', '"/api/v1/body"', "GET /api/v1/robot"),
        ("docs/interfaces/hexodus/__init__.pyi", "def stand(", "def rise(", "hexodus.Control.stand"),
        ("docs/interfaces/hexodus/aio.pyi", "def stand(", "def rise(", "hexodus.aio.Control.stand"),
        ("docs/interfaces/hexodus_motion/__init__.pyi", "    urdf:", "    form:",
         "hexodus_robot.motion.RobotDescription.urdf"),
        ("contracts/ros.json", '"cmd_vel"', '"velocity"', "cmd_vel"),
        ("ros/hexodus_msgs/msg/ControlState.msg", "string posture", "string stance", "ControlState.posture"),
        ("contracts/tools.json", '"seconds"', '"time"', "move"),
        ("docs/reference/settings.md", "`limits.walk_speed`", "`limits.speed`", "limits.walk_speed"),
        ("compute/hexodus_compute.h", "float threshold", "double threshold", "hexodus_compute_features_options"),
    ],
)  # fmt: skip
def test_every_kind_of_interface_is_seen(file: str, old: str, new: str, name: str) -> None:
    def changed(path: str) -> str:
        text = (TREE / path).read_text(encoding="utf-8")
        assert path != file or old in text
        return text.replace(old, new) if path == file else text

    was, now = public(lambda path: (TREE / path).read_text(encoding="utf-8")), public(changed)
    assert name in was and was[name] != now.get(name)
