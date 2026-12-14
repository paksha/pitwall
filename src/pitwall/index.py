"""Rebuild the disposable DuckDB index from reconciled session measurements."""

import hashlib
import os
import re
from datetime import datetime
from itertools import batched
from pathlib import Path

import duckdb

from .accounting import reconcile
from .codex import parse
from .discovery import discover
from .models import Ledger, Session

# Bump when either the schema or the interpretation of a measurement changes.
INDEX_VERSION = 2

_SCHEMA = """
DROP TABLE IF EXISTS token_usage;
DROP TABLE IF EXISTS accounting_issues;
DROP TABLE IF EXISTS source_files;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS index_metadata;

CREATE TABLE index_metadata (version INTEGER, indexed_at TIMESTAMPTZ);
CREATE TABLE sessions (
    session_id VARCHAR PRIMARY KEY,
    source_version VARCHAR,
    project_id VARCHAR,
    coverage VARCHAR NOT NULL CHECK (coverage IN ('measured', 'partial', 'missing'))
);
CREATE TABLE source_files (
    file_id VARCHAR PRIMARY KEY,
    session_id VARCHAR REFERENCES sessions(session_id),
    archived BOOLEAN NOT NULL,
    compressed BOOLEAN NOT NULL,
    size_bytes BIGINT NOT NULL
);
CREATE TABLE token_usage (
    session_id VARCHAR REFERENCES sessions(session_id),
    line_number BIGINT,
    turn_id VARCHAR,
    response_id VARCHAR,
    model VARCHAR,
    attribution VARCHAR NOT NULL,
    event_time TIMESTAMPTZ,
    accounting_method VARCHAR NOT NULL,
    input_tokens BIGINT NOT NULL,
    cached_tokens BIGINT NOT NULL,
    output_tokens BIGINT NOT NULL,
    PRIMARY KEY (session_id, line_number)
);
CREATE TABLE accounting_issues (
    session_id VARCHAR REFERENCES sessions(session_id),
    reason VARCHAR,
    PRIMARY KEY (session_id, reason)
);
"""


def metadata_key(text: str | None) -> str | None:
    if text is None:
        return None
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest()


def index_path(home: Path) -> Path:
    directory = Path(os.getenv("PITWALL_INDEX_DIR") or "~/.cache/pitwall").expanduser()
    return directory / f"{metadata_key(str(home.resolve()))}.duckdb"


def _model(name: str | None) -> str | None:
    # Keep standard model names readable. Other labels may contain private text.
    if name and re.fullmatch(
        r"codex-auto-review|(?:gpt-\d+(?:\.\d+)?|o\d+)"
        r"(?:-(?:codex|mini|nano|pro|max|sol|luna|astra|terra|\d+))*", name
    ):
        return name
    return metadata_key(name)


def _time(value: str | None) -> str | None:
    if value:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo:
                return parsed.isoformat()
        except ValueError:
            pass
    return None


def snapshot_time(con: duckdb.DuckDBPyConnection) -> str:
    metadata = con.execute("""
        SELECT version, strftime(indexed_at AT TIME ZONE 'UTC', '%Y-%m-%d %H:%M UTC')
        FROM index_metadata
    """).fetchone()
    if not metadata or metadata[0] != INDEX_VERSION:
        raise duckdb.Error("Incompatible index")
    return metadata[1]


def _insert_session(con: duckdb.DuckDBPyConnection, ledger: Ledger, project: str | None) -> None:
    key = metadata_key(ledger.session)
    coverage = "partial" if ledger.issues else "measured"
    version = ledger.version or ""
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)(?:\.\d+)*)?", version):
        version = None
    con.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)",
                [key, version, project, coverage if ledger.rows else "missing"])
    for issue in ledger.issues:
        con.execute("INSERT INTO accounting_issues VALUES (?, ?)", [key, issue])
    # Bind values in bounded batches. A statement per row dominates rebuild time.
    for batch in batched(ledger.rows, 256):
        values = ", ".join(["(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"] * len(batch))
        parameters = []
        for row in batch:
            parameters.extend((
                key, row.line, metadata_key(row.turn), metadata_key(row.response), _model(row.model),
                row.attribution, _time(row.timestamp), row.kind,
                row.tokens.input, row.tokens.cached, row.tokens.output,
            ))
        con.execute(f"INSERT INTO token_usage VALUES {values}", parameters)


def _load(con: duckdb.DuckDBPyConnection, home: Path) -> None:
    sessions: dict[str, Session] = {}
    conflicts = set()
    files = []
    for source in discover(home):
        session = parse(source)
        files.append((metadata_key(str(source.path.relative_to(home))), metadata_key(session.id),
                      source.archived, source.compressed, source.path.stat().st_size))
        if session.id is None:
            continue
        if session.id not in sessions:
            sessions[session.id] = session
        elif sessions[session.id] != session:
            conflicts.add(session.id)

    for key, session in sessions.items():
        if key in conflicts:
            ledger = Ledger(key, None, issues={"conflicting session copies"})
        else:
            ledger = reconcile(session)
        _insert_session(con, ledger, None if key in conflicts else session.project_id)
    if files:
        con.executemany("INSERT INTO source_files VALUES (?, ?, ?, ?, ?)", files)


def reindex(home: Path) -> int:
    path = index_path(home)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as con:
        con.execute("BEGIN TRANSACTION")
        try:
            con.execute(_SCHEMA)
            _load(con, home)
            con.execute("INSERT INTO index_metadata VALUES (?, current_timestamp)", [INDEX_VERSION])
            counts = con.execute("""
                SELECT (SELECT count(*) FROM source_files),
                       (SELECT count(*) FROM sessions),
                       (SELECT count(*) FROM token_usage),
                       (SELECT count(*) FROM sessions WHERE coverage = 'partial')
            """).fetchone()
        except Exception:
            con.rollback()
            raise
        con.commit()
    print(f"Files: {counts[0]}\nSessions: {counts[1]}\nMeasurements: {counts[2]}")
    print(f"Partial among measured: {counts[3]}")
    return 0
