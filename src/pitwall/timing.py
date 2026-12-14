"""Turn timing in integer milliseconds. Intervals are half-open [start, end)."""

from collections import Counter
from dataclasses import dataclass, field
from typing import NamedTuple


class Metrics(NamedTuple):
    summed: int | None
    covered: int | None
    unaccounted: int | None
    peak: int | None


@dataclass(frozen=True)
class Span:
    category: str
    line: int
    start: int | None
    end: int | None
    reported: int | None = None

    @property
    def duration(self) -> int | None:
        if self.start is None or self.end is None:
            return self.reported
        if self.end < self.start:
            return None
        return self.end - self.start


@dataclass
class Turn:
    start: int | None = None
    end: int | None = None
    duration: int | None = None
    status: str = "open"
    spans: list[Span] = field(default_factory=list)
    incomplete: bool = False
    saw_call: bool = False
    pending: set[str] = field(default_factory=set, repr=False)
    _seen: dict[str, Span] = field(default_factory=dict, repr=False)

    def add(self, identifier: str | None, span: Span) -> None:
        if identifier:
            self.pending.discard(identifier)
            previous = self._seen.get(identifier)
            if previous:
                if (previous.start, previous.end, previous.category, previous.reported) != (
                    span.start, span.end, span.category, span.reported
                ):
                    self.incomplete = True
                return
            self._seen[identifier] = span
        self.spans.append(span)

    def metrics(self) -> Metrics:
        if self.incomplete or self.pending or self.status == "open":
            return Metrics(None, None, None, None)
        if not self.spans and self.saw_call:
            return Metrics(None, None, None, None)
        total = 0
        changes = Counter()
        placed = True
        for span in self.spans:
            duration = span.duration
            if duration is None:
                return Metrics(None, None, None, None)
            total += duration
            if span.start is None or span.end is None:
                placed = False
                continue
            changes[span.start] += 1
            changes[span.end] -= 1

        if self.start is None:
            return Metrics(total if self.spans else None, None, None, None)
        if changes and self.duration is not None:
            if min(changes) < self.start or max(changes) > self.start + self.duration:
                return Metrics(total, None, None, None)
        if not placed:
            return Metrics(total, None, None, None)
        # Combine endpoints at the same instant before measuring concurrency.
        active = peak = covered = 0
        previous = None
        for instant, change in sorted(changes.items()):
            if active:
                covered += instant - previous
            active += change
            peak = max(peak, active)
            previous = instant
        remaining = None
        if self.duration is not None and covered <= self.duration:
            remaining = self.duration - covered
        return Metrics(total, covered, remaining, peak)
