"""Small files that a power cut leaves either as they were or as they shall be, never half written."""

import fcntl
import os
from pathlib import Path


def write(path: Path, content: str | bytes, mode: int = 0o600) -> None:
    """In one step, and on the card when it returns. Raises OSError, for example on a full card; the old file stays.

    Whoever writes in the same folder, in this program or another one, waits: they share the name of the new file, so
    that power cuts leave one at most."""
    new = path.with_name(path.name + ".new")
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)  # ends when it is closed
        new.unlink(missing_ok=True)  # of a power cut, perhaps of another account
        try:
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as file:
                file.write(content.encode() if isinstance(content, str) else content)
                file.flush()
                os.fsync(file.fileno())
            rename(new, path)
        except OSError:
            new.unlink(missing_ok=True)
            raise
    finally:
        os.close(folder)


def rename(new: Path, path: Path) -> None:
    """A file whose content is on the card takes its name, or the place of another. Without the second step a power cut
    could bring the old one back for some seconds."""
    new.replace(path)
    sync_folder(path.parent)


def sync_folder(folder: Path) -> None:
    """Also after deleting a file, or it could come back."""
    file = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(file)
    finally:
        os.close(file)
