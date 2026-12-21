"""Write a file so that a crash leaves the old one or the new one, never half of either.

``Path.write_text`` truncates the file first and then writes, so a crash, a power cut or a
full disk in between leaves a truncated ``.perf`` where the board used to be. This writes
the new text to a temporary file beside the target, flushes it to disk and then renames it
over the target. The rename is atomic, so the target is always one complete version.

It lives in ``ui/`` with the other code that touches the filesystem; the engine does not.
The MCP session imports it from here, and it needs nothing but the standard library.

Where the rename cannot be used it falls back to writing in place, which is what every
save did before, rather than refusing to save:

- the target does not exist yet, so there is no older version to protect;
- a temporary file cannot be created beside it (a folder that only allows writing to
  existing files);
- the rename is refused, which Windows does while an antivirus scanner or an indexer has
  the target open.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path


def write_text_atomic(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` as UTF-8 with no newline translation.

    Raises ``OSError`` if it cannot be written. The file that was there is untouched in
    that case, except when the fallback to writing in place was the thing that failed.

    A symlink is written through, so the link survives. An existing file keeps its
    permission bits. A hard link to the target is not kept: the target becomes a new file.
    """
    data = text.encode("utf-8")
    target = path.resolve() if path.is_symlink() else path
    if not target.exists():
        target.write_bytes(data)
        return

    try:
        descriptor, name = tempfile.mkstemp(
            dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
        )
    except OSError:
        target.write_bytes(data)
        return

    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        with contextlib.suppress(OSError):
            # mkstemp makes the file private to its owner; the target may not be.
            temporary.chmod(target.stat().st_mode & 0o7777)
        try:
            os.replace(temporary, target)
        except PermissionError:
            target.write_bytes(data)
            temporary.unlink(missing_ok=True)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
