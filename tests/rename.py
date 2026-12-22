#!/usr/bin/env python3
"""Rename the whole plugin: python3 tests/rename.py "New Name" [command-name]"""

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from watcher import NAME, SLUG  # noqa: E402


def main():
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    name = sys.argv[1].strip()
    slug = re.sub(r"[^a-z0-9]+", "-", sys.argv[-1].lower()).strip("-")
    if not slug or not re.fullmatch(r"[A-Za-z0-9 .'-]+", name):
        sys.exit("Use letters, digits, spaces, dots, hyphens or apostrophes.")
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, check=True,
                            capture_output=True, text=True).stdout.split("\n")
    for file in filter(None, listed):
        path = ROOT / file
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        new = text.replace(NAME, name).replace(SLUG, slug)
        if new != text:
            path.write_text(new, encoding="utf-8")
            print("updated", file)
    print(f"Now {name}: /{slug}:on. Rename the repository folder too.")


main()
