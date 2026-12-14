import json

from pitwall.index import reindex
from pitwall.report import _snapshot
from pitwall.timing import Span, Turn


def test_overlap_and_touching_boundaries():
    turn = Turn(start=0, duration=35000, status="complete")
    turn.spans = [Span("Command", 1, 0, 10000), Span("Edit", 2, 0, 30000)]
    assert turn.metrics() == (40000, 30000, 5000, 2)
    turn.spans.append(Span("Command", 3, 30000, 35000))
    assert turn.metrics() == (45000, 35000, 0, 2)


def test_incomplete_intervals():
    turn = Turn(start=0, duration=35000, status="complete")
    turn.spans = [Span("Command", 1, None, 10000, 8000)]
    assert turn.metrics() == (8000, None, None, None)
    turn.spans.append(Span("Command", 2, 30000, 20000))
    assert turn.metrics() == (None, None, None, None)


def test_timeline_survives_index_without_multiplying_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("PITWALL_INDEX_DIR", str(tmp_path / "cache"))
    directory = tmp_path / "sessions"
    directory.mkdir()
    def event(kind, **fields):
        return {"type": "event_msg", "timestamp": "1970-01-01T00:00:01Z",
                "payload": {"type": kind, "turn_id": "secret-turn", **fields}}

    tool = event("item_completed", started_at_ms=1000, completed_at_ms=11000,
                 item={"type": "CommandExecution", "id": "secret-call", "command": "secret"})
    records = [
        {"type": "session_meta", "payload": {"id": "secret-session"}},
        event("task_started"), tool, tool,
        event("item_completed", started_at_ms=1000, completed_at_ms=31000,
              item={"type": "FileChange", "id": "second"}),
        {"type": "token_usage_record", "payload": {"response_id": "r",
         "usage": {"input_tokens": 100, "cached_input_tokens": 10, "output_tokens": 5}}},
        event("task_complete", duration_ms=35000),
    ]
    (directory / "example.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    reindex(tmp_path)
    data = _snapshot(tmp_path)
    row, = data["rows"]
    timing = data["timings"][row["session"]][row["turn"]]
    assert timing["covered"] == 30000
    assert timing["spans"][0]["start"] == 0
    assert len(timing["spans"]) == 2
    assert "secret" not in json.dumps(data)


def test_inconsistent_or_missing_turn_window():
    turn = Turn(start=1000, duration=2000, status="complete")
    turn.add("a", Span("Command", 1, 2000, 4000))
    assert turn.metrics() == (2000, None, None, None)
    turn.start = None
    assert turn.metrics() == (2000, None, None, None)
    turn.add("a", Span("Command", 2, 2000, 3000))
    assert turn.metrics().summed is None


def test_aborted_turn_with_outstanding_call(tmp_path):
    from pitwall.codex import parse
    from pitwall.discovery import SessionFile

    path = tmp_path / "aborted.jsonl"
    path.write_text(
        '{"type":"event_msg","payload":{"type":"task_started","turn_id":"t"}}\n'
        '{"type":"response_item","payload":{"type":"function_call","call_id":"a"}}\n'
        '{"type":"event_msg","payload":{"type":"turn_aborted","duration_ms":150}}\n'
    )
    turn = parse(SessionFile(path, False)).turns["t"]
    assert turn.status == "aborted" and turn.duration == 150
    assert turn.metrics() == (None, None, None, None)
