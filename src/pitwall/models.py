"""Accounting observations retain metadata and line numbers, never transcripts."""

from dataclasses import dataclass, field
from typing import Literal

from .timing import Turn


@dataclass(frozen=True)
class Tokens:
    input: int
    cached: int
    output: int

    def __post_init__(self):
        if not (0 <= self.cached <= self.input and self.output >= 0):
            raise ValueError("incompatible token counts")

    @property
    def total(self) -> int:
        return self.input + self.output

    @property
    def uncached(self) -> int:
        return self.input - self.cached

    def __add__(self, other: "Tokens") -> "Tokens":
        return Tokens(self.input + other.input, self.cached + other.cached,
                      self.output + other.output)

    def delta(self, previous: "Tokens") -> "Tokens":
        return Tokens(self.input - previous.input, self.cached - previous.cached,
                      self.output - previous.output)


ZERO = Tokens(0, 0, 0)


@dataclass(frozen=True)
class Observation:
    kind: Literal["response", "counter", "gap"]
    line: int
    tokens: Tokens | None = None
    turn: str | None = None
    model: str | None = None
    attribution: Literal["recorded", "inferred", "unknown"] = "unknown"
    response: str | None = None
    timestamp: str | None = None
    # Independent check: last increment for a counter, running sum for a response.
    check: Tokens | None = None
    invalid_check: bool = False


@dataclass
class ImportHealth:
    unknown: int = 0
    malformed: int = 0
    pending: int = 0
    rejected: int = 0


@dataclass
class Session:
    health: ImportHealth = field(default_factory=ImportHealth, compare=False, kw_only=True)
    id: str | None = None
    version: str | None = None
    project_id: str | None = None
    turns: dict[str, Turn] = field(default_factory=dict, compare=False)
    events: list[Observation] = field(default_factory=list)


@dataclass
class Ledger:
    session: str | None
    version: str | None
    rows: list[Observation] = field(default_factory=list)
    issues: set[str] = field(default_factory=set)
