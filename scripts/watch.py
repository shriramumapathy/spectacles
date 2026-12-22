#!/usr/bin/env python3
"""Entry point. See watcher/cli.py."""

import sys

sys.dont_write_bytecode = True

from watcher.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
