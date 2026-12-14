"""Translate Codex field names into a small set of accounting observations."""

import hashlib
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from .discovery import SessionFile, discover
from .models import Observation, Session, Tokens
from .reader import Line, UnreadableFile, read_lines
from .timing import Span, Turn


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


_TOOLS = {
    "CommandExecution": "Command",
    "FileChange": "File edit",
    "McpToolCall": "MCP tool",
    "ImageView": "Image view",
    "WebSearch": "Web search",
    "Extension": "Extension",
}


def _milliseconds(value) -> int | None:
    return value if type(value) is int and 0 <= value < 2**53 else None


def _timestamp(record: dict) -> int | None:
    try:
        dt = datetime.fromisoformat(_text(record.get("timestamp")) or "")
        if dt.tzinfo:
            return round(dt.timestamp() * 1000)
    except (ValueError, OverflowError):
        pass
    return None


def _timing(session: Session, kind: str, line: Line, payload: dict, current: str | None):
    identity = _text(payload.get("turn_id"))
    if not identity and kind != "task_started":
        identity = current
    if not identity:
        return
    turn = session.turns.setdefault(identity, Turn())
    if kind == "task_started":
        turn.start = _timestamp(line.record)
    elif kind in ("task_complete", "turn_aborted"):
        turn.end = _timestamp(line.record)
        turn.status = "complete" if kind == "task_complete" else "aborted"
        turn.duration = _milliseconds(payload.get("duration_ms"))
    else:
        item = payload.get("item")
        if not isinstance(item, dict):
            turn.incomplete = True
            return
        category = _TOOLS.get(_text(item.get("type")))
        if not category:
            return
        if category == "Extension" and item.get("kind") == "web.search":
            category = "Web search"
        reported = None
        duration = item.get("duration")
        if isinstance(duration, dict):
            seconds = _milliseconds(duration.get("secs"))
            nanos = _milliseconds(duration.get("nanos"))
            if seconds is not None and nanos is not None and nanos < 10**9:
                reported = _milliseconds(seconds * 1000 + round(nanos / 10**6))
        turn.add(_text(item.get("id")), Span(
            category, line.number, _milliseconds(payload.get("started_at_ms")),
            _milliseconds(payload.get("completed_at_ms")), reported,
        ))


_KNOWN_EVENTS = {
    "session_meta", "turn_context", "token_count", "token_usage_record",
    "task_started", "task_complete", "turn_aborted", "item_completed",
    "response_item", "thread_settings_applied", "world_state", "realtime_item",
    "raw_response_completed", "compacted",
}


def parse(source: SessionFile) -> Session:
    session = Session()
    turn = model = None
    for line in read_lines(source):
        if line.record is None:
            if line.status == "pending":
                session.health.pending += 1
            else:
                session.health.malformed += 1
            if turn:
                session.turns.setdefault(turn, Turn()).incomplete = True
            session.events.append(Observation("gap", line.number))
            turn = model = None
            continue

        record = line.record
        kind = record.get("type")
        p = record.get("payload")
        effective = p.get("type") if kind == "event_msg" and isinstance(p, dict) else kind
        if _text(effective) not in _KNOWN_EVENTS:
            session.health.unknown += 1
        if not isinstance(p, dict):
            if kind == "token_usage_record":
                session.health.rejected += 1
            if kind in ("token_usage_record", "event_msg", "session_meta"):
                session.events.append(Observation("gap", line.number))
            continue
        if kind == "event_msg":
            kind = p.get("type")
            if kind in ("task_started", "task_complete", "turn_aborted", "item_completed"):
                _timing(session, kind, line, p, turn)

        if kind == "response_item" and turn:
            call_id = _text(p.get("call_id"))
            if p.get("type") in ("function_call", "custom_tool_call", "web_search_call", "tool_search_call"):
                timing = session.turns.setdefault(turn, Turn())
                timing.saw_call = True
                if call_id:
                    timing.pending.add(call_id)
            elif call_id and p.get("type") in ("function_call_output", "custom_tool_call_output", "tool_search_output"):
                session.turns.setdefault(turn, Turn()).pending.discard(call_id)
        if kind == "session_meta":
            identity = _text(p.get("id")) or _text(p.get("session_id"))
            if session.id and identity != session.id:
                session.id = None
                return session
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
                session.health.rejected += 1
                session.events.append(Observation("gap", line.number))
                continue
            if is_response and not _text(p.get("response_id")):
                session.health.rejected += 1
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
