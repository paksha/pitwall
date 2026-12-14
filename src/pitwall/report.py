"""Build a self-contained report from the local DuckDB snapshot."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .index import index_path, snapshot_time

# Rank turns before filtering so a turn keeps its number across model/date views.
# A single sessions join preserves one row per reconciled measurement.
_ROWS = """
WITH observations AS (
    SELECT u.*, s.project_id, s.coverage,
           min(line_number) OVER (PARTITION BY u.session_id, turn_id) AS first_line
    FROM token_usage u JOIN sessions s USING (session_id)
)
SELECT project_id AS project, session_id AS session,
       CASE WHEN turn_id IS NOT NULL THEN
           dense_rank() OVER (PARTITION BY session_id ORDER BY turn_id IS NULL, first_line)
       END AS turn,
       strftime(event_time AT TIME ZONE 'UTC', '%Y-%m-%d') AS day,
       strftime(event_time AT TIME ZONE 'UTC', '%H:%M:%S') AS clock,
       coalesce(model, 'Unknown model') AS model,
       attribution, coverage, accounting_method AS method, line_number AS line,
       input_tokens AS input, cached_tokens AS cached, output_tokens AS output
FROM observations ORDER BY session_id, line_number
"""


def _aliases(rows: list[dict], field: str, prefix: str, width: int) -> None:
    # Short labels double as filter keys. Extend them on a prefix collision.
    keys = {row[field] for row in rows if row[field] and len(row[field]) == 64}
    while len({k[:width] for k in keys}) < len(keys):
        width += 1
    for row in rows:
        value = row[field]
        if value in keys:
            row[field] = prefix + value[:width].upper()
        elif value is None:
            row[field] = f"Unknown {field}"


def _snapshot(home: Path) -> dict:
    with duckdb.connect(str(index_path(home)), read_only=True) as con:
        indexed = snapshot_time(con)
        sessions, usable, partial = con.execute("""
            SELECT count(*), countif(coverage != 'missing'), countif(coverage = 'partial')
            FROM sessions
        """).fetchone()
        result = con.execute(_ROWS)
        columns = [c[0] for c in result.description]
        rows = [dict(zip(columns, row, strict=True)) for row in result.fetchall()]
    _aliases(rows, "project", "Project ", 6)
    _aliases(rows, "session", "", 8)
    _aliases(rows, "model", "Model ", 6)
    return {"indexed": indexed, "rows": rows,
            "coverage": {"sessions": sessions, "usable": usable, "partial": partial}}


def report(home: Path, output: Path) -> int:
    from plotly.offline import get_plotlyjs

    data = _snapshot(home)
    # HTML parses script end tags even inside application/json.
    payload = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    assets = Path(__file__).parent
    template = (assets / "report.html").read_text(encoding="utf-8")
    parts = {"plotly": get_plotlyjs(), "data": payload,
             "js": (assets / "report.js").read_text(encoding="utf-8")}
    html = re.sub(r"@@(plotly|data|js)@@", lambda m: parts[m[1]], template)
    if output.suffix.lower() != ".html" or output.is_symlink():
        raise OSError
    if output.exists():
        with output.open("rb") as existing:
            if existing.readline(100) != b"<!doctype html><!-- Pitwall report -->\n":
                raise OSError
    with TemporaryDirectory(dir=output.parent) as directory:
        temp = Path(directory) / "report.html"
        temp.touch(mode=0o600)
        temp.write_text(html, encoding="utf-8")
        temp.replace(output)
    print(f"Report generated from {data['indexed']}")
    return 0
