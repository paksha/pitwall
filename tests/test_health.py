import json
import shutil
from pathlib import Path

import duckdb

from pitwall.cli import inventory
from pitwall.index import index_path, reindex
from pitwall.report import _snapshot, report
from pitwall.usage import usage


def test_versioned_import_recovery_and_privacy(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PITWALL_INDEX_DIR", str(tmp_path / "cache"))
    directory = tmp_path / "sessions"
    shutil.copytree(Path(__file__).parent / "fixtures", directory)
    reindex(tmp_path)
    baseline = _snapshot(tmp_path)
    assert sorted((r["method"], r["input"] + r["output"]) for r in baseline["rows"]) == [
        ("counter", 1100), ("response", 1100)
    ]
    path = directory / "0.177.4.jsonl"
    secret = "PITWALL_PRIVATE_CANARY_739"
    with path.open("a") as stream:
        stream.write(json.dumps({"type": "event_msg", "payload": {"type": secret}}) + "\n")
        stream.write(json.dumps({"type": "token_usage_record", "payload": {
            "response_id": secret, "usage": {"input_tokens": 100}}}) + "\n")
        stream.write("invalid-" + secret + "\n")
        stream.write('{"type":"token_usage_record","payload":{"response_id":"next",')
    inventory(tmp_path)
    reindex(tmp_path)
    usage(tmp_path)
    data = _snapshot(tmp_path)
    assert data["health"]["records"] == {"unknown": 1, "malformed": 1, "pending": 1, "rejected": 1}
    assert data["coverage"]["partial"] == 1
    assert len(data["rows"]) == 2
    output = tmp_path / "report.html"
    report(tmp_path, output)
    captured = capsys.readouterr()
    assert secret not in captured.out + captured.err + output.read_text()
    with duckdb.connect(str(index_path(tmp_path)), read_only=True) as db:
        for (table,) in db.execute("SHOW TABLES").fetchall():
            assert secret not in str(db.execute(f"SELECT to_json(t) FROM {table} t").fetchall())
    with path.open("a") as stream:
        stream.write('"usage":{"input_tokens":50,"cached_input_tokens":0,"output_tokens":5}}}\n')
    reindex(tmp_path)
    recovered = _snapshot(tmp_path)
    assert recovered["health"]["records"]["pending"] == 0
    assert sum(r["input"] + r["output"] for r in recovered["rows"]) == 2255
