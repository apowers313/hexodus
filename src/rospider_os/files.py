"""Small files that a power cut leaves either as they were or as they shall be, never half written."""

import os
from pathlib import Path


def write(path: Path, content: str | bytes, mode: int = 0o600) -> None:
    """In one step, and on the card when it returns. Raises OSError, for example on a full card; the old file stays."""
    new = path.with_name(path.name + ".new")
    try:
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "wb") as file:
            file.write(content.encode() if isinstance(content, str) else content)
            file.flush()
            os.fsync(file.fileno())
        rename(new, path)
    except OSError:
        new.unlink(missing_ok=True)
        raise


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
