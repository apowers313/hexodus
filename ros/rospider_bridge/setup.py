"""Install rules for colcon: the program, its launch files and the example settings."""

from pathlib import Path

from setuptools import setup

NAME = "rospider_bridge"
CONFIG = sorted({path.parent for path in Path("config").rglob("*") if path.is_file()})

setup(
    name=NAME,
    version="0.1.0",
    packages=[NAME],
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{NAME}"]),
        (f"share/{NAME}", ["package.xml"]),
        (f"share/{NAME}/launch", [str(p) for p in sorted(Path("launch").glob("*.py"))]),
        *((f"share/{NAME}/{folder}", [str(p) for p in sorted(folder.iterdir()) if p.is_file()]) for folder in CONFIG),
    ],
    zip_safe=True,
    description="Presents a robot that runs rospider-os as ordinary ROS 2 topics, services and actions",
    license="Apache-2.0",
    extras_require={"test": ["pytest"]},  # colcon looks here to choose how to run the tests
    entry_points={"console_scripts": [f"bridge = {NAME}.node:main"]},
)
