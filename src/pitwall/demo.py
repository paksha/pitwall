"""Synthetic, offline examples that run through the normal ingestion pipeline."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from .index import reindex
from .report import _snapshot, write_report


def _records(identity, day, project, turns, *, legacy=False, partial=False):
    yield {"type": "session_meta", "payload": {
        "id": identity, "cwd": f"/demo/{project}",
        "cli_version": "0.126.0-alpha.8" if legacy else "0.177.4",
    }}
    for n, (inputs, cached, output) in enumerate(turns):
        start = day + timedelta(minutes=n)
        end = start + timedelta(seconds=35)
        turn = f"turn-{n}"

        def event(kind, at, **fields):
            return {"type": "event_msg", "timestamp": at.isoformat(),
                    "payload": {"type": kind, "turn_id": turn, **fields}}

        yield event("task_started", start)
        if identity == "tests" and n == 0:
            for seconds in (10, 30):
                finish = start + timedelta(seconds=seconds)
                yield event("item_completed", finish,
                            started_at_ms=int(start.timestamp() * 1000),
                            completed_at_ms=int(finish.timestamp() * 1000),
                            item={"type": "CommandExecution", "id": str(seconds)})
        usage = {"input_tokens": inputs, "cached_input_tokens": cached, "output_tokens": output}
        if legacy:
            yield event("token_count", end, info={"total_token_usage": usage, "last_token_usage": usage})
        else:
            yield {"type": "token_usage_record", "timestamp": end.isoformat(), "payload": {
                "turn_id": turn, "response_id": f"{identity}-{n}", "usage": usage,
                "model": "gpt-5-mini" if project == "atlas" else "gpt-5",
            }}
        if partial:
            yield event("future_event", end)
            yield event("token_count", end, info={})
        yield event("task_complete", end, duration_ms=35000)


def demo(output: Path) -> int:
    examples = [
        ("tests", "Profile parallel tests", "pitlane", [(52000, 6000, 850), (55000, 51000, 290)]),
        ("cache", "Review a cached module", "atlas", [(94000, 92000, 1200)]),
        ("partial", "Investigate missing counters", "atlas", [(18500, 2100, 540)]),
        ("edit", "Refactor the parser", "pitlane", [(11000, 6100, 410), (14500, 9000, 670)]),
        ("legacy", "Import a legacy run", "atlas", [(18000, 12000, 390)]),
    ]
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        sessions = root / "sessions"
        sessions.mkdir()
        titles = []
        for offset, (identity, title, project, turns) in enumerate(examples, 1):
            day = today - timedelta(days=offset)
            records = _records(identity, day, project, turns,
                               legacy=identity == "legacy", partial=identity == "partial")
            (sessions / f"{identity}.jsonl").write_text(
                "".join(json.dumps(record) + "\n" for record in records)
            )
            titles.append(json.dumps({"id": identity, "thread_name": title}))
        (root / "session_index.jsonl").write_text("\n".join(titles))
        database = root / "demo.duckdb"
        reindex(root, database=database)
        data = _snapshot(root, show_names=True, database=database)
    data["demo"] = True
    return write_report(data, output)
