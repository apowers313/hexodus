# 26. The project is called Hexodus

Status: accepted, 2026-12-31.

## Situation

The software was called `rospider-os`, and ROSpider OS on its page. ROSpider is also the name of the robot that Hiwonder makes.

## Decision

The owner chose the name Hexodus on 2026-12-31. "rospider" stays only where it means that robot: its folder in `robots/`, the driver of its control board, its specification, and texts about it. Past entries of the change log stay as they are. Everything that names this software becomes `hexodus`.

The Python library that programs import takes the plain name: `hexodus`, before `rospider_client`. The package of the robot's own programs, `rospider_os`, is not made for others to import; it becomes `hexodus_robot`.

Names that the system on the robot shares with a release, `rospider_os` among them, keep the old word until the next system image.

## Consequences

An unrelated project on GitHub, for Android themes, is called hexodus too. On 2026-12-31 the name was free on PyPI and npm.
