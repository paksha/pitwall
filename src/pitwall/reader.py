import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from backports import zstd

from .discovery import SessionFile


@dataclass(frozen=True)
class Line:
    number: int
    status: Literal["valid", "malformed", "pending"]
    record: dict | None = field(default=None, repr=False)


class UnreadableFile(Exception):
    """Opening, reading or decompressing a session file failed."""


def _reject_constant(token: str) -> None:
    # Python otherwise accepts NaN and Infinity, which are invalid JSON.
    raise ValueError


_decoder = json.JSONDecoder(parse_constant=_reject_constant)


def _parse(number: int, raw: bytes) -> Line:
    try:
        value = _decoder.decode(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        # A writer may still be appending the final line. Retry on next scan.
        return Line(number, "malformed" if raw.endswith(b"\n") else "pending")
    if not isinstance(value, dict):
        return Line(number, "malformed")
    return Line(number, "valid", value)


def read_lines(source: SessionFile) -> Iterator[Line]:
    try:
        stream = zstd.open(source.path, "rb") if source.compressed else source.path.open("rb")
        with stream:
            for number, raw in enumerate(stream, start=1):
                yield _parse(number, raw)
    except (OSError, EOFError, zstd.ZstdError):
        raise UnreadableFile from None
