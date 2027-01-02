"""Makes the ROSpider with parts missing, as robots of their own: what people build is seldom complete."""

import re
import tomllib
from pathlib import Path
from xml.etree import ElementTree as ET

from hexodus_robot.paths import TREE

FULL = TREE / "robots/rospider"


def without(folder: Path, *parts: str) -> Path:
    """The robot.toml of a new folder. parts: groups of joints (`limb`, `gripper`) and sensors (`scan`, `camera`).

    What hangs on a missing joint goes with it."""
    text = (FULL / "robot.toml").read_text(encoding="utf-8")
    data = tomllib.loads(text)
    gone = {j["name"] for j in data["joint"] if j["group"] in parts}
    drawing = ET.parse(FULL / "robot.urdf")
    robot = drawing.getroot()
    links = {s["frame"] for s in data["sensor"] if s["name"] in parts}
    while True:  # joints whose link is gone, and links that hang on such a joint
        lost = [
            j
            for j in robot.iter("joint")
            if j.get("name") in gone
            or {_link(j, "parent"), _link(j, "child")} & links
            or getattr(j.find("mimic"), "attrib", {}).get("joint") in gone
        ]
        if not lost:
            break
        for joint in lost:
            links.add(_link(joint, "child"))
            robot.remove(joint)
    for link in [x for x in robot.iter("link") if x.get("name") in links]:
        robot.remove(link)
    left = {link.get("name") for link in robot.iter("link")}
    blocks = re.split(r"(?m)^(?=\[)", text)
    kept: list[str] = []
    for block in blocks:
        name = re.search(r'(?m)^name = "(\w+)"', block)
        if block.startswith("[[joint]]") and name and name[1] in gone:
            continue
        frame = re.search(r'(?m)^frame = "(\w+)"', block)
        if block.startswith("[[sensor]]") and frame and frame[1] not in left:
            continue
        for joint in gone:
            block = re.sub(rf"(, *)?\b{joint} = [-\d.]+", "", block)
        block = re.sub(r"\{ *, *", "{ ", block)
        if (
            block.startswith(
                ("[[pose_list.rest_limb]]", "[[pose_list.raise_limb]]", "[limb_pose]", "[limb_pose_title]")
            )
            and "limb" in parts
        ):
            continue
        kept.append(block)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "robot.toml").write_text("".join(kept).replace('name = "rospider"', 'name = "partial"', 1), "utf-8")
    drawing.write(folder / "robot.urdf", encoding="unicode")
    return folder / "robot.toml"


def _link(joint: ET.Element, end: str) -> str:
    found = joint.find(end)
    return "" if found is None else found.get("link", "")
