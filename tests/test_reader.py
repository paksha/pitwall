from pathlib import Path

import pytest
from backports import zstd

from pitwall.discovery import SessionFile
from pitwall.reader import Line, UnreadableFile, read_lines


@pytest.mark.parametrize("compressed", [False, True])
def test_line_numbers_and_final_object_without_newline(tmp_path, compressed):
    path = tmp_path / ("data.jsonl.zst" if compressed else "data.jsonl")
    first = b'{"n":1}\n[]\n'
    second = b'{"n":2}'
    path.write_bytes(
        zstd.compress(first) + zstd.compress(second) if compressed else first + second
    )
    assert list(read_lines(SessionFile(path, archived=False))) == [
        Line(1, "valid", {"n": 1}),
        Line(2, "malformed"),
        Line(3, "valid", {"n": 2}),
    ]


def test_permission_error_is_sanitized(monkeypatch, tmp_path):
    def deny(*args, **kwargs):
        raise PermissionError("fake-secret")

    monkeypatch.setattr(Path, "open", deny)
    with pytest.raises(UnreadableFile) as error:
        list(read_lines(SessionFile(tmp_path / "secret.jsonl", archived=False)))
    assert "fake-secret" not in str(error.value)
