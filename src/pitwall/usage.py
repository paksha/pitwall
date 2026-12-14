"""Build a metadata-only report without retaining raw records."""

from collections import Counter
from pathlib import Path

from .accounting import reconcile
from .codex import parse
from .discovery import discover
from .models import ZERO, Session


def usage(home: Path) -> int:
    sessions: dict[str, Session] = {}
    conflicts = set()
    unmatched = 0
    for source in discover(home):
        session = parse(source)
        if not session.id:
            unmatched += 1
        elif session.id not in sessions:
            sessions[session.id] = session
        elif sessions[session.id] != session:
            # Neither size nor modification time establishes which copy is authoritative.
            conflicts.add(session.id)

    total = ZERO
    issues = Counter()
    partial = missing = measured = 0
    for key, session in sessions.items():
        if key in conflicts:
            issues["conflicting session copies"] += 1
            missing += 1
            continue
        ledger = reconcile(session)
        issues.update(ledger.issues)
        if not ledger.rows:
            missing += 1
            continue
        measured += 1
        partial += bool(ledger.issues)
        for row in ledger.rows:
            total += row.tokens

    rate = f"{total.cached / total.input:.2%}" if total.input else "unknown"
    print("Input:", total.input if measured else "unknown")
    print("Cached input:", total.cached if measured else "unknown")
    print("Uncached input:", total.uncached if measured else "unknown")
    print("Output:", total.output if measured else "unknown")
    print("Total processed:", total.total if measured else "unknown")
    print("Cache rate:", rate)
    print("Sessions:", len(sessions))
    print("With usage:", measured)
    print("Partial among measured:", partial)
    print("Without usable data:", missing)
    print("Unidentified files:", unmatched)
    for reason, count in sorted(issues.items()):
        print(f"Sessions with {reason}: {count}")
    return 0
