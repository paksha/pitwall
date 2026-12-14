"""Translate Codex field names into a small set of accounting observations."""

from .discovery import SessionFile
from .models import Observation, Session, Tokens
from .reader import UnreadableFile, read_lines


def _text(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _tokens(data) -> Tokens:
    if not isinstance(data, dict):
        raise ValueError
    fields = ("input_tokens", "cached_input_tokens", "output_tokens")
    if any(type(data.get(k)) is not int for k in fields):
        raise ValueError
    tokens = Tokens(*(data[k] for k in fields))
    total = data.get("total_tokens", tokens.total)
    reasoning = data.get("reasoning_output_tokens", 0)
    if (
            type(total) is not int or total != tokens.total
            or type(reasoning) is not int or not 0 <= reasoning <= tokens.output
            or data.get("cache_write_input_tokens", 0) != 0
    ):
        raise ValueError
    return tokens


def parse(source: SessionFile) -> Session:
    session = Session()
    turn = model = None
    try:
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
    except UnreadableFile:
        session.events.append(Observation("gap", 0))
    return session
