"""Read a committed snapshot without opening Codex logs."""

from pathlib import Path

import duckdb

from .index import INDEX_VERSION, index_path


def usage(home: Path) -> int:
    with duckdb.connect(str(index_path(home)), read_only=True) as con:
        metadata = con.execute("SELECT version, CAST(indexed_at AS VARCHAR) FROM index_metadata").fetchone()
        if not metadata or metadata[0] != INDEX_VERSION:
            raise duckdb.Error("Incompatible index")

        # Aggregate each grain independently. Joining files or issues to
        # measurements would multiply usage for sessions with several copies.
        totals = con.execute("""
            SELECT sum(input_tokens), sum(cached_tokens),
                   sum(input_tokens - cached_tokens), sum(output_tokens),
                   sum(input_tokens) + sum(output_tokens),
                   sum(cached_tokens) / nullif(sum(input_tokens), 0)
            FROM token_usage
        """).fetchone()
        sessions, measured, partial, missing = con.execute("""
            SELECT count(*), countif(coverage != 'missing'),
                   countif(coverage = 'partial'), countif(coverage = 'missing')
            FROM sessions
        """).fetchone()
        unmatched = con.execute(
            "SELECT count(*) FROM source_files WHERE session_id IS NULL"
        ).fetchone()[0]
        issues = con.execute("""
            SELECT reason, count(*) FROM accounting_issues GROUP BY reason ORDER BY reason
        """).fetchall()

    print("Indexed at:", metadata[1])
    labels = ("Input", "Cached input", "Uncached input", "Output", "Total processed")
    for label, value in zip(labels, totals[:5]):
        print(f"{label}:", value if value is not None else "unknown")
    print("Cache rate:", f"{totals[5]:.2%}" if totals[5] is not None else "unknown")
    print("Sessions:", sessions)
    print("With usage:", measured)
    print("Partial among measured:", partial)
    print("Without usable data:", missing)
    print("Unidentified files:", unmatched)
    for reason, count in issues:
        print(f"Sessions with {reason}: {count}")
    return 0
