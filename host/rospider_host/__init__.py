"""The part of rospider-os that belongs to the computer, not to a release: setup file, releases, updates.

It runs as administrator with nothing but Python's standard library and the host's own tools, and stays when a release
is exchanged, so that a bad release cannot break the way back.
"""

HOST = 2  # what a release may expect of the host: accounts, device rules, files, messages (ARCHITECTURE.md, 15.1)
