**Pitwall** — Building a local-first observability platform for AI coding agents that reconstructs execution timelines and analyzes token consumption, context caching, and tool latency across sessions.

[Design](DESIGN.md) · [Implementation roadmap](ROADMAP.md)

## Inventory

With uv installed, run these commands from the repository root. The first
run sets up Python 3.13 and installs the locked dependencies.

```sh
uv run pitwall inventory
uv run pytest -q
```

Use `uv run pitwall inventory --home /path/to/codex-home` to select a
different directory. The default is `CODEX_HOME` or `~/.codex`. Pitwall
scans regular `.jsonl` and `.jsonl.zst` files recursively under `sessions`
and `archived_sessions`. At least one of those directories must exist.

Example output for a synthetic three-file inventory with an archived copy:

```text
Files: 3
Active: 2
Archived: 1
Plain: 2
Compressed: 1
Unreadable: 0
Records: 3
Malformed: 0
Pending: 0
```

Each scan reads all files line by line and prints aggregate counts only.
Archived copies contribute to both file and record counts. A record is a
UTF-8 JSON object, including a valid final object without a newline.

- **Pending** counts undecodable final lines without a newline. Rerun the
  command after a write completes. A permanently damaged tail can also
  appear pending.
- **Malformed** counts invalid complete lines and non-object JSON values.
- **Unreadable** counts files that failed to open, read or decompress.
  Records already yielded before the failure remain in the totals.

Malformed or unreadable input returns exit code 1 after printing the report.
Directory scan failures return 1 without a partial report. Pending writes
alone do not cause a failure.
