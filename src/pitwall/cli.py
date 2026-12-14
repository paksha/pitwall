import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from .discovery import discover
from .reader import UnreadableFile, read_lines


def inventory(home: Path) -> int:
    counts = Counter()
    for source in discover(home):
        counts["archived" if source.archived else "active"] += 1
        counts["compressed" if source.compressed else "plain"] += 1
        try:
            for line in read_lines(source):
                counts[line.status] += 1
        except UnreadableFile:
            counts["unreadable"] += 1

    print(f"Files: {counts['active'] + counts['archived']}")
    for key in ("active", "archived", "plain", "compressed", "unreadable"):
        print(f"{key.title()}: {counts[key]}")
    print(f"Records: {counts['valid']}")
    print(f"Malformed: {counts['malformed']}")
    print(f"Pending: {counts['pending']}")
    return 1 if counts["unreadable"] or counts["malformed"] else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="pitwall")
    commands = parser.add_subparsers(required=True)
    scan = commands.add_parser("inventory", help="Scan local Codex files read-only")
    scan.add_argument(
        "--home", type=Path, default=os.getenv("CODEX_HOME") or "~/.codex",
        help="Codex home directory (default: CODEX_HOME or ~/.codex)",
    )
    args = parser.parse_args()
    try:
        home = args.home.expanduser()
    except RuntimeError:
        parser.error("Cannot expand the supplied home directory.")
    try:
        return inventory(home)
    except OSError:
        print("Cannot scan session directories. Check --home and permissions.", file=sys.stderr)
        return 1
