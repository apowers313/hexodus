"""python -m rospider_os.mcp: started by systemd for each connection of the assistant."""

import os

from rospider_os import paths
from rospider_os.mcp.tools import make_server


def main() -> None:
    os.environ.setdefault("ROSPIDER_ADDRESS", str(paths.web_socket()))
    make_server().run()


if __name__ == "__main__":
    main()
