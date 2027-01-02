"""python -m hexodus_robot.mcp: started by systemd for each connection of the assistant."""

import os

from hexodus_robot import paths
from hexodus_robot.mcp.tools import make_server


def main() -> None:
    os.environ.setdefault("HEXODUS_ADDRESS", str(paths.web_socket()))
    make_server().run()


if __name__ == "__main__":
    main()
