import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from backports import zstd

from pitwall.accounting import reconcile
from pitwall.codex import parse
from pitwall.discovery import SessionFile
from pitwall.models import Tokens


def event(kind, **fields):
    return {"type": kind, "payload": fields}


def message(kind, **fields):
    return event("event_msg", type=kind, **fields)


def counts(i=1000, c=800, o=100):
    return dict(input_tokens=i, cached_input_tokens=c, output_tokens=o,
                total_tokens=i + o, reasoning_output_tokens=10)


def snapshot(total, last=None):
    return message("token_count", info={"total_token_usage": total,
                                        "last_token_usage": last or total})


def response(usage, key="r1", **kwargs):
    return event("token_usage_record", response_id=key, usage=usage, **kwargs)


def write(home, *events, name="demo", session="secret-session"):
    path = home / "sessions" / f"{name}.jsonl"
    path.parent.mkdir(exist_ok=True)
    records = [event("session_meta", id=session, cli_version="test"),
               message("task_started", turn_id="turn"),
               event("turn_context", model="default", turn_id="turn"), *events]
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def ledger(home, *events):
    return reconcile(parse(SessionFile(write(home, *events), False)))


def test_two_formats_one_charge(tmp_path):
    r = response(counts(), model="actual")
    result = ledger(tmp_path, r, r, snapshot(counts()))
    assert not result.issues
    row, = result.rows
    assert row.tokens == Tokens(1000, 800, 100)
    assert row.tokens.uncached == 200
    assert row.tokens.total == 1100
    assert (row.turn, row.model, row.attribution) == ("turn", "actual", "recorded")
    assert (row.line, row.response) == (4, "r1")


def test_legacy_repeat_and_delta(tmp_path):
    first = snapshot(counts())
    result = ledger(tmp_path, message("token_count", info=None), first, first,
                    snapshot(counts(1500, 900, 140), counts(500, 100, 40)))
    assert not result.issues
    assert [r.tokens.total for r in result.rows] == [1100, 540]
    assert result.rows[1].attribution == "inferred"
    assert result.rows[1].response is None


def test_counter_mismatch_is_never_added(tmp_path):
    result = ledger(tmp_path, snapshot(counts()), response(counts(500, 0)))
    assert result.issues
    assert [r.tokens.total for r in result.rows] == [600]


@pytest.mark.parametrize("bad", [
    counts(50, 60), counts(-1, 0), counts() | {"total_tokens": 1111},
    {"input_tokens": 100}, counts() | {"cached_input_tokens": True},
])
def test_corrupt_usage_is_unknown(tmp_path, bad):
    result = ledger(tmp_path, response(bad))
    assert result.issues and not result.rows


def test_legacy_reset_and_gap(tmp_path):
    result = ledger(tmp_path, snapshot(counts()), snapshot(counts(500, 0)),
                    snapshot(counts(3000, 900, 500), counts()))
    assert result.issues
    assert len(result.rows) == 1


def test_unknown_initial_baseline(tmp_path):
    result = ledger(tmp_path, snapshot(counts(5000, 1800, 600), counts()))
    assert result.issues and not result.rows


def cli(home):
    for command in ("reindex", "usage"):
        result = subprocess.run(
            [Path(sys.executable).with_name("pitwall"), command, "--home", home],
            env={**os.environ, "PITWALL_INDEX_DIR": str(home / "cache")},
            capture_output=True, text=True, check=True,
        )
        assert "secret" not in result.stdout + result.stderr
    return result.stdout


def test_cli_archive_copy_weighted_rate_and_privacy(tmp_path):
    original = write(tmp_path, response(counts()), snapshot(counts()))
    archive = tmp_path / "archived_sessions"
    archive.mkdir()
    (archive / "secret.jsonl.zst").write_bytes(zstd.compress(original.read_bytes()))
    write(tmp_path, snapshot(counts(3000, 200, 300)), session="second", name="b")
    report = cli(tmp_path)
    assert "Total processed: 4400" in report
    assert "Cache rate: 25.00%" in report
    assert "Sessions: 2" in report


def test_no_usage(tmp_path):
    write(tmp_path, message("token_count", info=None))
    report = cli(tmp_path)
    assert "Total processed: unknown" in report
    assert "Cache rate: unknown" in report


def test_invalid_cross_check_preserves_primary_usage(tmp_path):
    inconsistent = counts(0, 0, 0) | {"total_tokens": 123, "reasoning_output_tokens": 0}
    result = ledger(tmp_path, response(counts(), thread_token_usage=inconsistent))
    assert result.issues == {"incompatible secondary counts"}
    assert result.rows[0].tokens.total == 1100


def test_conflicting_response_id_does_not_pick_a_winner(tmp_path):
    result = ledger(tmp_path, response(counts()), response(counts(2000)))
    assert result.issues and not result.rows


def test_inconsistent_copies_excluded(tmp_path):
    write(tmp_path, response(counts()))
    write(tmp_path, response(counts(2000)), name="copy")
    report = cli(tmp_path)
    assert "Total processed: unknown" in report
    assert "conflicting session copies: 1" in report


def test_gap_reestablishes_baseline(tmp_path):
    result = ledger(tmp_path, snapshot(counts()), snapshot({}),
                    snapshot(counts(2000, 1600, 200), counts()),
                    snapshot(counts(3000, 2400, 300), counts()))
    assert result.issues
    assert [r.line for r in result.rows] == [4, 7]


def test_zero_input_and_missing_model(tmp_path):
    events = [message("task_complete"), response(counts(0, 0))]
    result = ledger(tmp_path, *events)
    assert result.rows[0].attribution == "unknown"
    assert "Cache rate: unknown" in cli(tmp_path)


def test_preexisting_usage_cannot_be_assigned_to_first_turn(tmp_path):
    result = ledger(tmp_path, response(counts(), thread_token_usage=counts(2000)))
    assert result.issues == {"response running total mismatch"}
    assert result.rows[0].tokens.total == 1100


@pytest.mark.parametrize("field,value", [
    ("input_tokens", "1000"),
    ("output_tokens", 100.0),
    ("total_tokens", None),
    ("cache_write_input_tokens", False),
    ("cache_write_input_tokens", 0.0),
    ("reasoning_output_tokens", 101),
])
def test_strict_counter_types(tmp_path, field, value):
    result = ledger(tmp_path, response(counts() | {field: value}))
    assert result.issues and not result.rows


def test_optional_counts_and_new_fields(tmp_path):
    usage = {"input_tokens": 1000, "cached_input_tokens": 800,
             "output_tokens": 100, "new_field": "secret"}
    result = ledger(tmp_path, snapshot(usage))
    assert not result.issues
    assert result.rows[0].tokens == Tokens(1000, 800, 100)


def test_validation_errors_stay_private(tmp_path):
    write(tmp_path, response(counts() | {"input_tokens": "secret-token"}))
    assert "Total processed: unknown" in cli(tmp_path)
