"""Translate Codex field names into a small set of accounting observations."""

import hashlib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from .discovery import SessionFile, discover
from .models import Observation, Session, Tokens
from .reader import UnreadableFile, read_lines


def _text(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


class _CodexUsage(BaseModel):
    """Only validate the fields Pitwall uses. New metadata is harmless."""

    model_config = ConfigDict(strict=True, extra="ignore", hide_input_in_errors=True)

    input_tokens: NonNegativeInt
    cached_input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt
    reasoning_output_tokens: NonNegativeInt = 0
    cache_write_input_tokens: NonNegativeInt = Field(default=0, le=0)
    total_tokens: NonNegativeInt | None = None


def _tokens(data: object) -> Tokens:
    usage = _CodexUsage.model_validate(data)
    tokens = Tokens(usage.input_tokens, usage.cached_input_tokens, usage.output_tokens)
    # Older records can omit the total. An explicit null is not a valid count.
    if "total_tokens" in usage.model_fields_set and usage.total_tokens != tokens.total:
        raise ValueError("inconsistent total")
    if usage.reasoning_output_tokens > tokens.output:
        raise ValueError("reasoning exceeds output")
    return tokens


def parse(source: SessionFile) -> Session:
    session = Session()
    turn = model = None
    for line in read_lines(source):
        if line.record is None:
            session.events.append(Observation("gap", line.number))
            turn = model = None
            continue

        record = line.record
        kind = record.get("type")
        p = record.get("payload")
        if not isinstance(p, dict):
            if kind in ("token_usage_record", "event_msg", "session_meta"):
                session.events.append(Observation("gap", line.number))
            continue
        if kind == "event_msg":
            kind = p.get("type")

        if kind == "session_meta":
            identity = _text(p.get("id")) or _text(p.get("session_id"))
            if session.id and identity != session.id:
                return Session()
            session.id = identity
            cwd = _text(p.get("cwd"))
            if cwd:
                session.project_id = hashlib.sha256(cwd.encode(errors="surrogatepass")).hexdigest()
            session.version = _text(p.get("cli_version"))
        elif kind == "task_started":
            turn, model = _text(p.get("turn_id")), None
        elif kind == "turn_context":
            turn = _text(p.get("turn_id")) or turn
            model = _text(p.get("model"))
        elif kind in ("task_complete", "turn_aborted"):
            turn = model = None
        elif kind in ("token_usage_record", "token_count"):
            is_response = kind == "token_usage_record"
            info = p if is_response else p.get("info")
            if not is_response and "info" in p and info is None:
                continue  # Rate-limit notification without usage.
            try:
                if not isinstance(info, dict):
                    raise ValueError
                tokens = _tokens(info.get("usage" if is_response else "total_token_usage"))
                check = info.get("thread_token_usage" if is_response else "last_token_usage")
                if is_response and p.get("thread_id") and p["thread_id"] != session.id:
                    raise ValueError
            except ValueError:
                session.events.append(Observation("gap", line.number))
                continue
            invalid_check = False
            try:
                check = _tokens(check) if check is not None else None
            except ValueError:
                # Preserve the primary measurement if only its cross-check is bad.
                check = None
                invalid_check = True
            recorded = _text(p.get("model"))
            owner = _text(p.get("turn_id")) or turn
            inferred = model if owner and owner == turn else None
            session.events.append(Observation(
                kind="response" if is_response else "counter",
                line=line.number, tokens=tokens, turn=owner,
                model=recorded or inferred,
                attribution="recorded" if recorded else "inferred" if inferred else "unknown",
                response=_text(p.get("response_id")),
                invalid_check=invalid_check,
                timestamp=_text(record.get("timestamp")), check=check,
            ))
    return session


def session_titles(home: Path):
    """Yield title updates in file order so the last valid title wins."""
    path = home / "session_index.jsonl"
    if path.is_symlink() or not path.is_file():
        return
    try:
        for line in read_lines(SessionFile(path, archived=False)):
            record = line.record or {}
            identity = _text(record.get("id"))
            title = _text(record.get("thread_name"))
            if identity and title:
                yield identity, title
    except UnreadableFile:
        return


def project_names(home: Path):
    """Read only the metadata header, including for compressed archive files."""
    try:
        for source in discover(home):
            try:
                first = next(read_lines(source), None)
            except UnreadableFile:
                continue
            if not first or not first.record or first.record.get("type") != "session_meta":
                continue
            payload = first.record.get("payload")
            cwd = _text(payload.get("cwd")) if isinstance(payload, dict) else None
            if cwd and Path(cwd).name:
                yield cwd, Path(cwd).name
    except OSError:
        return  # A snapshot can outlive the source directory.
