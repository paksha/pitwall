import subprocess
import sys
from pathlib import Path

from backports import zstd

SECRET = "fake-secret-739"
PROMPT = b'{"prompt":"fake-secret-739"}\n'


def inventory(home, expected_exit=0):
    result = subprocess.run(
        [Path(sys.executable).with_name("pitwall"), "inventory", "--home", home],
        capture_output=True, text=True,
    )
    assert SECRET not in result.stdout + result.stderr
    assert result.returncode == expected_exit, result.stderr
    return result.stdout


def test_inventory_and_retry(tmp_path):
    active = tmp_path / "sessions/2026/12/14"
    active.mkdir(parents=True)
    archive = tmp_path / "archived_sessions"
    archive.mkdir()
    plain = active / f"{SECRET}.jsonl"
    plain.write_bytes(PROMPT)
    (archive / "copy.jsonl").write_bytes(PROMPT)
    (active / "other.jsonl.zst").write_bytes(zstd.compress(PROMPT))
    (active / "ignored.txt").write_bytes(PROMPT)
    expected = """Files: 3
Active: 2
Archived: 1
Plain: 2
Compressed: 1
Unreadable: 0
Records: 3
Malformed: 0
Pending: 0
"""
    assert inventory(tmp_path) == expected
    partial = PROMPT + b'{"prompt":"fake-secret-739'
    plain.write_bytes(partial)
    assert inventory(tmp_path) == expected.replace("Pending: 0", "Pending: 1")
    assert plain.read_bytes() == partial
    with plain.open("ab") as stream:
        stream.write(b'"}\n')
    assert inventory(tmp_path) == expected.replace("Records: 3", "Records: 4")


def test_corrupt_file_does_not_hide_good_records(tmp_path):
    active = tmp_path / "sessions"
    active.mkdir()
    (active / f"{SECRET}.jsonl.zst").write_bytes(PROMPT)
    (active / "valid.jsonl").write_bytes(PROMPT)
    report = inventory(tmp_path, expected_exit=1)
    assert "Unreadable: 1" in report
    assert "Records: 1" in report


def test_missing_home_is_not_an_empty_inventory(tmp_path):
    inventory(tmp_path / SECRET, expected_exit=1)


def test_truncated_frame_is_unreadable(tmp_path):
    archive = tmp_path / "archived_sessions"
    archive.mkdir()
    (archive / "short.jsonl.zst").write_bytes(zstd.compress(PROMPT)[:-1])
    assert "Unreadable: 1" in inventory(tmp_path, expected_exit=1)


def test_malformed_lines_do_not_leak_or_stop_scan(tmp_path):
    active = tmp_path / "sessions"
    active.mkdir()
    (active / "broken.jsonl").write_bytes(
        b'fake-secret-739\n\xff\n{"x":NaN}\n' + PROMPT
    )
    report = inventory(tmp_path, expected_exit=1)
    assert "Malformed: 3" in report
    assert "Records: 1" in report
