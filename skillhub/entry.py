"""Frozen executables and an absolute Python entry point for MCP subprocesses."""
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skillhub.launcher import main

if __name__ == "__main__":
    raise SystemExit(main())
