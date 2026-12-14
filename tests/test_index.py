import json
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from pitwall import index


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PITWALL_INDEX_DIR", str(tmp_path / "cache"))
    root = tmp_path / "codex"
    (root / "sessions").mkdir(parents=True)
    return root


def write(home, output=100):
    path = home / "sessions/secret-file.jsonl"
    events = [
        {"type": "session_meta", "payload": {"id": "secret-session",
         "cli_version": "0.177.4", "cwd": "/secret/path"}},
        {"type": "response_item", "payload": {"prompt": "secret-prompt"}},
        {"type": "token_usage_record", "timestamp": "2026-01-02T12:00:00Z",
         "payload": {"response_id": "secret-response", "turn_id": "secret-turn",
                     "model": "gpt-5", "usage": {"input_tokens": 1000,
                     "cached_input_tokens": 800, "output_tokens": output}}},
    ]
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


def run(home, command, code=0):
    result = subprocess.run(
        [Path(sys.executable).with_name("pitwall"), command, "--home", home],
        text=True, capture_output=True,
    )
    assert result.returncode == code, result.stderr
    assert "secret" not in result.stdout + result.stderr
    return result.stdout + result.stderr


def test_rebuild_and_move(home):
    path = write(home)
    original = path.read_bytes()
    for _ in range(2):
        run(home, "reindex")
        assert "Total processed: 1100" in run(home, "usage")
    archive = home / "archived_sessions"
    archive.mkdir()
    moved = path.rename(archive / path.name)
    run(home, "reindex")
    assert moved.read_bytes() == original
    assert "Total processed: 1100" in run(home, "usage")
    db = index.index_path(home)
    with duckdb.connect(str(db), read_only=True) as con:
        assert con.execute("SELECT archived FROM source_files").fetchall() == [(True,)]
        assert con.execute("SELECT model, line_number FROM token_usage").fetchall() == [
            ("gpt-5", 3)
        ]
        for table in ("sessions", "source_files", "token_usage", "accounting_issues"):
            assert "secret" not in str(con.execute(f"SELECT to_json(t) FROM {table} t").fetchall())
    assert b"secret" not in db.read_bytes()


def test_explicit_refresh_and_deletion(home):
    path = write(home)
    assert "reindex" in run(home, "usage", 1)
    assert not index.index_path(home).exists()
    run(home, "reindex")
    write(home, 300)
    assert "Total processed: 1100" in run(home, "usage")
    run(home, "reindex")
    path.unlink()
    assert "Total processed: 1300" in run(home, "usage")
    run(home, "reindex")
    assert "Total processed: unknown" in run(home, "usage")


def test_rollback_after_writes(home, monkeypatch):
    write(home)
    index.reindex(home)
    before = run(home, "usage")
    write(home, 900)
    load = index._load

    def fail(con, home):
        load(con, home)
        assert con.execute("SELECT output_tokens FROM token_usage").fetchone() == (900,)
        raise RuntimeError("simulated interruption")

    monkeypatch.setattr(index, "_load", fail)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        index.reindex(home)
    assert run(home, "usage") == before


def test_unreadable_file_preserves_snapshot(home):
    write(home)
    run(home, "reindex")
    before = run(home, "usage")
    (home / "sessions/secret.jsonl.zst").write_bytes(b"secret")
    run(home, "reindex", 1)
    assert run(home, "usage") == before


def test_session_coverage_and_version_guard(home):
    path = write(home)
    with path.open("ab") as log:
        log.write(b'{"partial":')
    (path.parent / "unknown.jsonl").write_text("{}\n")
    run(home, "reindex")
    report = run(home, "usage")
    assert "Sessions: 1" in report
    assert "Unidentified files: 1" in report
    assert "Partial among measured: 1" in report
    assert "Total processed: 1100" in report
    with duckdb.connect(str(index.index_path(home))) as con:
        con.execute("UPDATE index_metadata SET version = 0")
    assert "reindex" in run(home, "usage", 1)


def test_sql_matches_python_ledger_across_batches(home):
    from pitwall.accounting import reconcile
    from pitwall.codex import parse
    from pitwall.discovery import SessionFile
    from pitwall.models import ZERO

    path = write(home)
    with path.open("a") as log:
        for i in range(256):
            usage = {"input_tokens": i, "cached_input_tokens": i // 2, "output_tokens": 5}
            log.write(json.dumps({"type": "token_usage_record", "payload": {
                "response_id": str(i), "usage": usage,
            }}) + "\n")
    ledger = reconcile(parse(SessionFile(path, archived=False)))
    expected = sum((row.tokens for row in ledger.rows), ZERO)
    index.reindex(home)
    report = run(home, "usage").splitlines()
    assert f"Input: {expected.input}" in report
    assert f"Cached input: {expected.cached}" in report
    assert f"Output: {expected.output}" in report
    assert f"Total processed: {expected.total}" in report
