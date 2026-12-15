import argparse
import os
import sys
from collections import Counter
from pathlib import Path

import duckdb

from .demo import demo
from .discovery import discover
from .index import reindex
from .reader import UnreadableFile, read_lines
from .report import report
from .usage import usage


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
    example = commands.add_parser("demo", help="Build an offline report from synthetic sessions")
    example.add_argument("--output", type=Path, default=Path("pitwall-demo.html"))
    example.set_defaults(action=demo)
    for action, help_text in (
        (inventory, "Scan local Codex files read-only"),
        (reindex, "Rebuild the local DuckDB index from Codex files"),
        (report, "Write a standalone HTML report from the committed index"),
        (usage, "Read token usage from the last committed index"),
    ):
        command = commands.add_parser(action.__name__, help=help_text)
        command.set_defaults(action=action)
        if action is report:
            command.add_argument("--show-names", action="store_true",
                                 help="Embed local session titles and project folder names")
            command.add_argument("--output", type=Path,
                                 help="HTML file (default: pitwall-report[-private].html)")
        command.add_argument(
            "--home", type=Path, default=os.getenv("CODEX_HOME") or "~/.codex",
            help="Codex home directory (default: CODEX_HOME or ~/.codex)",
        )
    args = parser.parse_args()
    if args.action is demo:
        try:
            return demo(args.output)
        except (duckdb.Error, OSError, UnreadableFile):
            print("Cannot build demo. Check temporary storage and --output.", file=sys.stderr)
            return 1
    try:
        home = args.home.expanduser()
    except RuntimeError:
        parser.error("Cannot expand the supplied home directory.")
    try:
        if args.action is report:
            default = "pitwall-report-private.html" if args.show_names else "pitwall-report.html"
            return report(home, args.output or Path(default), show_names=args.show_names)
        return args.action(home)
    except duckdb.Error:
        if args.action in (usage, report):
            print("Cannot read index. Check access and run pitwall reindex.", file=sys.stderr)
        else:
            print("Cannot rebuild index. Check database access and input data.", file=sys.stderr)
        return 1
    except UnreadableFile:
        print("Rebuild aborted. Run pitwall inventory to check unreadable files.", file=sys.stderr)
        return 1
    except OSError:
        if args.action is report:
            print("Cannot write report. Choose a writable HTML file with --output.", file=sys.stderr)
            return 1
        print("Cannot scan session directories. Check --home and permissions.", file=sys.stderr)
        return 1
