"""Small files that a power cut must not leave half written."""

import os
from pathlib import Path


def write(path: Path, text: str, mode: int = 0o600) -> None:
    """In one step. Raises OSError, for example on a full card, and then leaves the old file."""
    new = path.with_name(path.name + ".new")
    try:
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        new.replace(path)
    except OSError:
        new.unlink(missing_ok=True)
        raise
