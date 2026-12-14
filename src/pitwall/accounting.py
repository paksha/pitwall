"""Reconcile one logical session at a time, in file order."""

from dataclasses import replace

from .models import ZERO, Ledger, Observation, Session, Tokens


def _increments(events: list[Observation], issues: set[str]) -> list[Observation]:
    rows = []
    previous = None
    interrupted = False
    for event in events:
        if event.invalid_check:
            issues.add("incompatible secondary counts")
        if event.kind == "gap":
            issues.add("broken record stream")
            interrupted = True
            continue
        if event.kind != "counter":
            continue
        current = event.tokens
        if current == previous and not interrupted:
            continue  # Repeated snapshot.
        base, previous = previous, current
        if interrupted:
            interrupted = False
            continue  # Re-establish a baseline after missing data.
        try:
            delta = current.delta(base or ZERO)
        except ValueError:
            issues.add("counter reset or incompatible delta")
            continue
        # A first snapshot may include work inherited from another session.
        if base is None and current != ZERO and event.check is None:
            issues.add("unknown initial baseline")
            continue
        if event.check is not None and delta != event.check:
            issues.add("unexplained counter increment")
            continue
        if delta != ZERO:
            rows.append(replace(event, tokens=delta))
    return rows


def reconcile(session: Session) -> Ledger:
    ledger = Ledger(session.id, session.version)
    increments = _increments(session.events, ledger.issues)
    responses = [e for e in session.events if e.kind == "response"]
    if not responses:
        ledger.rows = increments
        return ledger

    # A counter may describe the same work as a response. Never fill
    # apparent holes with counter deltas without proof of disjoint ranges.
    seen: dict[str, Tokens] = {}
    conflicts = set()
    running = ZERO
    for event in responses:
        if not event.response:
            ledger.issues.add("missing response ID")
            continue
        if event.response in seen:
            if seen[event.response] != event.tokens:
                conflicts.add(event.response)
                ledger.issues.add("conflicting response")
            continue
        seen[event.response] = event.tokens
        running += event.tokens
        if event.check is not None and event.check != running:
            ledger.issues.add("response running total mismatch")
        ledger.rows.append(event)

    if conflicts:
        ledger.rows = [e for e in ledger.rows if e.response not in conflicts]
    if any(e.kind == "counter" for e in session.events):
        if [e.tokens for e in increments] != [e.tokens for e in ledger.rows]:
            ledger.issues.add("counter sequence mismatch")
    return ledger
