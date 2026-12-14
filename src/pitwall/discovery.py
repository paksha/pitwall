from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISDIR, S_ISREG


@dataclass(frozen=True)
class SessionFile:
    path: Path
    archived: bool

    @property
    def compressed(self) -> bool:
        return self.path.name.endswith(".jsonl.zst")


def _raise_scan_error(error: OSError) -> None:
    raise error


def discover(home: Path) -> Iterator[SessionFile]:
    found_root = False
    for name in ("sessions", "archived_sessions"):
        root = home / name
        try:
            mode = root.lstat().st_mode
        except FileNotFoundError:
            continue
        if not S_ISDIR(mode):
            raise NotADirectoryError
        found_root = True
        for directory, _, files in root.walk(on_error=_raise_scan_error):
            for filename in files:
                if filename.endswith((".jsonl", ".jsonl.zst")):
                    path = directory / filename
                    if S_ISREG(path.lstat().st_mode):
                        yield SessionFile(path, archived=name == "archived_sessions")
    if not found_root:
        raise FileNotFoundError
