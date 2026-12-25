"""``perfboard-studio-mcp`` and ``python -m perfboard_studio.mcp`` — run the MCP server over
stdio.

The command is installed with or without the optional part it needs, so what to install is
said here, as ``perfboard-studio --mcp`` says it, and not as a traceback."""

from __future__ import annotations

import sys


def main() -> int:
    try:
        from perfboard_studio.mcp.server import main as serve
    except ImportError as missing:
        # Only the optional package; a broken import of our own keeps its traceback.
        if (missing.name or "").split(".")[0] != "mcp":
            raise
        print(
            'The MCP server is an optional part: pip install "perfboard-studio[mcp]"',
            file=sys.stderr,
        )
        return 1
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
