"""Read a committed snapshot without opening Codex logs."""

from decimal import Decimal
from pathlib import Path

import duckdb

from .index import index_path, snapshot_time
from .pricing import estimate_nusd


def usage(home: Path) -> int:
    with duckdb.connect(str(index_path(home)), read_only=True) as con:
        indexed_at = snapshot_time(con)

        # Aggregate each grain independently. Joining files or issues to
        # measurements would multiply usage for sessions with several copies.
        totals = con.execute("""
            SELECT sum(input_tokens), sum(cached_tokens),
                   sum(input_tokens - cached_tokens), sum(output_tokens),
                   sum(input_tokens) + sum(output_tokens),
                   sum(cached_tokens) / nullif(sum(input_tokens), 0)
            FROM token_usage
        """).fetchone()
        cost = priced = inferred = 0
        observations = con.execute("""
            SELECT model, strftime(event_time AT TIME ZONE 'UTC', '%Y-%m-%d'),
                   accounting_method, input_tokens, cached_tokens, output_tokens, attribution
            FROM token_usage
        """)
        while batch := observations.fetchmany(4096):
            for model, day, method, inputs, cached, output, attribution in batch:
                amount = estimate_nusd(model, day, method, inputs, cached, output)
                if amount is not None:
                    cost += amount
                    priced += inputs + output
                    if attribution == "inferred":
                        inferred += inputs + output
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

    print("Indexed at:", indexed_at)
    labels = ("Input", "Cached input", "Uncached input", "Output", "Total processed")
    for label, value in zip(labels, totals[:5]):
        print(f"{label}:", value if value is not None else "unknown")
    print("Cache rate:", f"{totals[5]:.2%}" if totals[5] is not None else "unknown")
    usd = Decimal(cost) / 1_000_000_000
    print("Estimated standard API subtotal (USD):", f"${usd:,.9f}" if priced else "unknown")
    print(f"Priced tokens: {priced} of {totals[4] or 0} ({inferred} with inferred model)")
    print("Excludes cache-write premiums, tool fees and subscription charges.")
    print("Sessions:", sessions)
    print("With usage:", measured)
    print("Partial among measured:", partial)
    print("Without usable data:", missing)
    print("Unidentified files:", unmatched)
    for reason, count in issues:
        print(f"Sessions with {reason}: {count}")
    return 0
