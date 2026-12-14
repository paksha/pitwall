import json
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from pitwall.index import index_path, reindex


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PITWALL_INDEX_DIR", str(tmp_path / "cache"))
    root = tmp_path / "codex"
    (root / "sessions").mkdir(parents=True)
    return root


def session(home, name, rows, cwd="/private/secret"):
    meta = {"id": name, "cwd": cwd, "prompt": "secret"}
    records = [{"type": "session_meta", "payload": meta}]
    for n, (day, turn, model, amount) in enumerate(rows):
        records.append({
            "type": "token_usage_record",
            "timestamp": f"2026-12-{day:02}T12:00:00Z" if day else None,
            "payload": {"turn_id": turn, "response_id": f"secret-{n}", "model": model,
                        "usage": {"input_tokens": amount, "cached_input_tokens": 100,
                                  "output_tokens": 10}},
        })
    path = home / "sessions" / f"{name}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def generate(home, code=0):
    output = home.parent / "report.html"
    result = subprocess.run(
        [Path(sys.executable).with_name("pitwall"), "report", "--home", home,
         "--output", output], capture_output=True, text=True,
    )
    assert result.returncode == code, result.stderr
    if code:
        return result.stderr
    html = output.read_text()
    assert "<script src=" not in html
    data = html.split('<script id="snapshot" type="application/json">')[1].split("</script>")[0]
    assert "secret" not in data
    return json.loads(data)


def test_drilldown_preserves_grain_and_coverage(home):
    first = session(home, "secret-a", [(12, "a", "gpt-5", 500), (13, "b", None, 700)])
    with first.open("a") as log:
        log.write("broken\n")
    session(home, "secret-b", [(13, "c", "gpt-5", 300)])
    session(home, "secret-c", [(0, None, None, 400)], cwd=None)
    session(home, "secret-d", [])
    reindex(home)
    first.unlink()  # Report must use only the persisted snapshot.
    data = generate(home)
    assert data["coverage"] == {"sessions": 4, "usable": 3, "partial": 1}
    rows = data["rows"]
    assert len(rows) == 4
    known = [r for r in rows if r["project"] != "Unknown project"]
    assert len({r["project"] for r in known}) == 1
    assert sum(r["input"] - r["cached"] for r in known) == 1200
    assert len({r["turn"] for r in known if r["coverage"] == "partial"}) == 2
    assert any(r["model"] == "Unknown model" and r["day"] is None for r in rows)


def test_report_escapes_script_terminator(home):
    session(home, "demo", [(1, "a", "gpt-5", 100)])
    reindex(home)
    with duckdb.connect(str(index_path(home))) as con:
        con.execute("UPDATE token_usage SET model = '</script><script>alert(1)</script>'")
    assert len(generate(home)["rows"]) == 1


def test_missing_empty_and_stale_index(home):
    assert "reindex" in generate(home, 1)
    reindex(home)
    assert generate(home)["rows"] == []
    with duckdb.connect(str(index_path(home))) as con:
        con.execute("UPDATE index_metadata SET version = 1")
    assert "reindex" in generate(home, 1)


def test_distinct_project_aliases_and_private_model(home):
    session(home, "first", [(12, "a", "secret-model", 100)], cwd="/secret/a")
    session(home, "second", [(12, "b", "gpt-5", 200)], cwd="/secret/b")
    reindex(home)
    rows = generate(home)["rows"]
    assert len({r["project"] for r in rows}) == 2
    assert any(r["model"].startswith("Model ") for r in rows)


def test_refuse_unrelated_output(home):
    reindex(home)
    output = home.parent / "report.html"
    output.write_text("keep me")
    assert "output" in generate(home, 1)
    assert output.read_text() == "keep me"
