"""Build a self-contained report from the local DuckDB snapshot."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from .codex import project_names, session_titles
from .index import INDEX_VERSION, index_path, metadata_key, snapshot_time
from .pricing import estimate_nusd

# Rank turns before filtering so a turn keeps its number across model/date views.
# A single sessions join preserves one row per reconciled measurement.
_ROWS = """
WITH observations AS (
    SELECT u.*, s.project_id, s.coverage,
           min(line_number) OVER (PARTITION BY u.session_id, turn_id) AS first_line
    FROM token_usage u JOIN sessions s USING (session_id)
)
SELECT project_id AS project, session_id AS session, turn_id,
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


def _aliases(rows: list[dict], field: str, prefix: str, width: int) -> dict[str, str]:
    # Short labels double as filter keys. Extend them on a prefix collision.
    keys = {row[field] for row in rows if row[field] and len(row[field]) == 64}
    while len({k[:width] for k in keys}) < len(keys):
        width += 1
    aliases = {k: prefix + k[:width].upper() for k in keys}
    for row in rows:
        value = row[field]
        if value in keys:
            row[field] = aliases[value]
        elif value is None:
            row[field] = f"Unknown {field}"
    return aliases


def _labels(pairs, aliases: dict[str, str]) -> dict[str, str]:
    # Match the full digest before substituting a report-local display alias.
    labels = {}
    for identity, label in pairs:
        alias = aliases.get(metadata_key(identity))
        if alias:
            labels[alias] = label
    return labels


def _timings(con, rows):
    # Read spans separately so multiple tools cannot multiply token rows.
    by_turn = {}
    for session, turn, duration, status, summed, covered, remaining, peak in con.execute("""
        SELECT session_id, turn_id, duration_ms, status, summed_ms, covered_ms,
               unaccounted_ms, peak FROM turns
    """).fetchall():
        by_turn[session, turn] = dict(duration=duration, status=status, summed=summed,
                                      covered=covered, remaining=remaining, peak=peak, spans=[])
    for session, turn, line, category, start, end, duration in con.execute("""
        SELECT session_id, turn_id, line_number, category,
               s.started_ms - t.started_ms, s.completed_ms - t.started_ms, s.duration_ms
        FROM tool_spans s JOIN turns t USING (session_id, turn_id)
        ORDER BY s.started_ms, line_number
    """).fetchall():
        by_turn[session, turn]["spans"].append(
            dict(line=line, category=category, start=start, end=end, duration=duration)
        )
    timings = {}
    for row in rows:
        key = row["session"], row.pop("turn_id")
        if key in by_turn:
            timings.setdefault(row["session"], {})[row["turn"]] = by_turn[key]
    return timings


def _health(con):
    # Count parser diagnostics per physical file, even for unidentified inputs.
    files, unidentified, unknown, malformed, pending, rejected = con.execute("""
        SELECT count(*), countif(session_id IS NULL), coalesce(sum(unknown_events), 0),
               coalesce(sum(malformed), 0), coalesce(sum(pending), 0), coalesce(sum(rejected), 0)
        FROM source_files
    """).fetchone()
    issues = con.execute("""
        SELECT reason, count(*) FROM accounting_issues GROUP BY reason ORDER BY reason
    """).fetchall()
    return {
        "files": files, "unidentified": unidentified, "version": INDEX_VERSION,
        "records": dict(unknown=unknown, malformed=malformed, pending=pending, rejected=rejected),
        "issues": issues,
    }


def _snapshot(home: Path, show_names: bool = False, *, database: Path | None = None) -> dict:
    with duckdb.connect(str(database or index_path(home)), read_only=True) as con:
        indexed = snapshot_time(con)
        health = _health(con)
        sessions, usable, partial = con.execute("""
            SELECT count(*), countif(coverage != 'missing'), countif(coverage = 'partial')
            FROM sessions
        """).fetchone()
        result = con.execute(_ROWS)
        columns = [c[0] for c in result.description]
        rows = [dict(zip(columns, row, strict=True)) for row in result.fetchall()]
        timings = _timings(con, rows)
    for row in rows:
        row["cost_nusd"] = estimate_nusd(
            row["model"], row["day"], row["method"], row["input"], row["cached"], row["output"]
        )
    projects = _aliases(rows, "project", "Project ", 6)
    titles = _aliases(rows, "session", "", 8)
    _aliases(rows, "model", "Model ", 6)
    data = {"indexed": indexed, "rows": rows, "health": health,
            "coverage": {"sessions": sessions, "usable": usable, "partial": partial}}
    data["timings"] = {titles[key]: value for key, value in timings.items()}
    if show_names:
        data["names"] = {
            "sessions": _labels(session_titles(home), titles),
            "projects": _labels(project_names(home), projects),
        }
    return data


def report(home: Path, output: Path, *, show_names: bool = False) -> int:
    return write_report(_snapshot(home, show_names), output)


def write_report(data: dict, output: Path) -> int:
    from plotly.offline import get_plotlyjs

    # HTML parses script end tags even inside application/json.
    payload = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    assets = Path(__file__).parent
    template = (assets / "report.html").read_text(encoding="utf-8")
    parts = {"plotly": get_plotlyjs(), "data": payload,
             "js": (assets / "report.js").read_text(encoding="utf-8")}
    html = re.sub(r"@@(plotly|data|js)@@", lambda m: parts[m[1]], template)
    if data.get("demo"):
        html = html.replace("<!-- Pitwall report -->", "<!-- Pitwall demo -->", 1)
    elif "names" in data:
        if output.name.lower() == "pitwall-report.html":
            raise OSError
        html = html.replace("<!-- Pitwall report -->", "<!-- Pitwall private report -->", 1)
        print("Private HTML embeds local names. Keep this file private.")
    if output.suffix.lower() != ".html" or output.is_symlink():
        raise OSError
    if output.exists():
        with output.open("rb") as existing:
            if existing.readline(100) != html[:100].partition("\n")[0].encode() + b"\n":
                raise OSError
    with TemporaryDirectory(dir=output.parent) as directory:
        temp = Path(directory) / "report.html"
        temp.touch(mode=0o600)
        temp.write_text(html, encoding="utf-8")
        temp.replace(output)
    print(f"Report generated from {data['indexed']}")
    return 0
