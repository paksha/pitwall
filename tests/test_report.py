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


def test_private_names_are_late_bound_and_separate(home):
    session(home, "secret-id", [(12, "a", "gpt-5", 200)], cwd="/private/secret-project")
    reindex(home)
    db = index_path(home).read_bytes()
    generate(home)
    ordinary = home.parent / "report.html"
    original = ordinary.read_bytes()
    titles = home / "session_index.jsonl"
    title = "secret-title </script><script>alert(1)</script>"
    titles.write_text('{"id":"secret-id","thread_name":"old title"}\n'
                      '{"id":"unrelated","thread_name":"not included"}\n'
                      + json.dumps({"id": "secret-id", "thread_name": title}) + "\nbroken")

    def private():
        result = subprocess.run(
            [Path(sys.executable).with_name("pitwall"), "report", "--home", home,
             "--show-names"], cwd=home.parent, capture_output=True, text=True, check=True,
        )
        assert "secret" not in result.stdout + result.stderr
        html = (home.parent / "pitwall-report-private.html").read_text()
        assert title not in html
        data = html.split('<script id="snapshot" type="application/json">')[1].split("</script>")[0]
        assert "not included" not in data and "/private/" not in data and "secret-id" not in data
        return json.loads(data)["names"]

    names = private()
    assert list(names["sessions"].values()) == [title]
    assert list(names["projects"].values()) == ["secret-project"]
    titles.write_text('{"id":"secret-id","thread_name":"renamed"}\n')
    assert list(private()["sessions"].values()) == ["renamed"]
    titles.unlink()
    assert private()["sessions"] == {}
    assert original == ordinary.read_bytes()
    assert index_path(home).read_bytes() == db
    assert b"secret" not in db
    assert "names" not in generate(home)


def test_same_folder_names_do_not_merge_projects(home):
    from backports import zstd

    from pitwall.report import _snapshot

    first = session(home, "one", [(12, "a", None, 500)], cwd="/work/demo")
    archive = home / "archived_sessions"
    archive.mkdir()
    (archive / "one.jsonl.zst").write_bytes(zstd.compress(first.read_bytes()))
    first.unlink()
    session(home, "two", [(12, "b", None, 700)], cwd="/other/demo")
    reindex(home)
    data = _snapshot(home, show_names=True)
    assert list(data["names"]["projects"].values()) == ["demo", "demo"]
    assert len({row["project"] for row in data["rows"]}) == 2


def test_report_and_cli_price_the_same_snapshot(home, capsys):
    from pitwall.usage import usage

    session(home, "secret-a", [(12, "a", "gpt-5", 500), (0, "b", "gpt-5", 700)])
    reindex(home)
    rows = generate(home)["rows"]
    assert [r["cost_nusd"] for r in rows] == [612_500, None]
    usage(home)
    output = capsys.readouterr().out
    assert "$0.000612500" in output
    assert "Priced tokens: 510 of 1220" in output
