# How 69 tool intervals fit into a 31-minute turn

A Codex turn lasted **30 minutes and 33 seconds**. Adding its 69 recorded
tool intervals gave **68 minutes and 43 seconds**. Both numbers describe
the same trace. At the busiest point, six intervals overlapped.

This case study uses one local Pitwall snapshot from December 14, 2026.
It covers 107 sessions across 16 recorded Codex versions. The analysis
uses timing offsets, token counts and accounting diagnostics. All examples
omit identifiers, names, prompts, commands and outputs.

## How much of a turn did tools occupy?

Consider a shorter turn with just two tool intervals. All offsets are
seconds from the start of the turn.

| Interval | Start | End | Duration |
|---|---:|---:|---:|
| A | 6.046 | 8.100 | 2.054 |
| B | 6.209 | 7.064 | 0.855 |
| Whole turn | 0.000 | 17.018 | 17.018 |

B falls entirely inside A. The two tools accumulated 2.909 seconds of work,
but their union covered only 2.054 seconds of the turn. Subtracting the
union leaves 14.964 seconds unaccounted for. The timestamps alone cannot
tell us whether shortening B would change when the turn finished.

Pitwall sorts interval endpoints and tracks how many tools are active.
Each segment with at least one active tool counts once toward coverage.
Combining starts and ends at the same instant avoids counting back-to-back
calls as concurrent. The sweep takes O(n log n) time for n intervals.
[Timing implementation](src/pitwall/timing.py) · [Overlap tests](tests/test_timing.py)

Applying that calculation to the opening trace gives the following breakdown.

| Measurement | Seconds |
|---|---:|
| Recorded turn duration | 1,832.888 |
| Sum of tool intervals | 4,123.301 |
| Wall time covered by at least one tool | 1,735.818 |
| Overlap counted more than once in the sum | 2,387.483 |
| Time outside recorded intervals | 97.070 |

The tools covered 94.7% of this turn. The 2,387 seconds of overlap measure
how much extra time a naive sum would count. Measuring the speedup from
parallel execution would require a comparable sequential run.

### How representative was that turn?

Of 982 completed turns, 427 had at least one recorded tool span. Pitwall
could compute coverage for 408 of those. The analysis below excludes the
19 with uncertain coverage, along with aborted and open turns.

| Completed turns with usable intervals | Turns | Median elapsed | Median share covered by tools |
|---|---:|---:|---:|
| No overlap observed | 347 | 16.84 s | 4.24% |
| Overlap observed | 61 | 155.67 s | 27.96% |
| All eligible turns | 408 | 22.62 s | 6.60% |

Across the 408 turns, adding tool intervals overstated wall coverage by
**38.8%**. The opening trace alone contributed **67.4% of the excess**.
Removing that one turn reduced the overstatement to **15.6%**.

The median turn spent 6.60% of its elapsed time inside recorded intervals,
while the ratio of total coverage to total elapsed time was 30.74%.
Long turns carry more weight in the second measure. The longer median
among turns with overlap could reflect task complexity. These observations
cannot establish the effect of launching another worker.

## How much input came from cache?

Pitwall recovered usable token measurements from 88 of the 107 sessions.
It counted 3,804 distinct response records across 83 sessions and 41
counter increments across five legacy sessions. The other 19 sessions
had no usable measurements and contribute no estimated usage.

| Input accounting | Tokens |
|---|---:|
| Recorded input | 525,644,301 |
| Cached input, included in recorded input | 507,579,876 |
| Uncached input | 18,064,425 |
| Output | 1,354,448 |

Dividing cached input by input across the ledger gives **96.56%**. Computing
the same fraction within each session and taking the median gives **81.63%**.
One session contributed 42.68% of all recorded input. A question about the
typical session and a question about total token volume therefore have
quite different answers.

### How sensitive is the result to accounting gaps?

All 107 files parsed without malformed lines, pending writes, unknown events
or rejected primary measurements. Even so, 19 of the 88 sessions with usage
had accounting discrepancies. The most common issue was a mismatch between
the response sequence and cumulative counter increments, affecting 15 sessions.

When both sources appear, Pitwall counts distinct responses and checks them
against the counters. Adding an unexplained counter difference risks counting
the same work twice. This conservative rule can omit genuine usage from
periods with missing response records. [Reconciliation rules](src/pitwall/accounting.py)

| Sessions with usage | Sessions | Input tokens | Weighted cache rate |
|---|---:|---:|---:|
| No detected discrepancies | 69 | 106,635,177 | 93.19% |
| Partial coverage | 19 | 419,009,124 | 97.42% |
| Combined | 88 | 525,644,301 | 96.56% |

The partial sessions contributed **79.71% of recorded input**. Excluding
them lowers the weighted cache rate by 3.37 percentage points and removes
most of the observed workload. Both calculations show extensive cache reuse.
Neither reveals why the serving system reused a prefix, how much compute it
saved, or whether a change to the agent would improve task outcomes.

## Reproduce the analysis on another history

Run `uv run pitwall reindex` and `uv run pitwall usage` for the current
local totals. The commands below query the snapshot read-only. The original
corpus is private, so a different history will produce different results.
The timing query uses a semi join to count each turn once regardless of
the number of tool spans.

```sh
uv run python - <<'PY'
import os
from pathlib import Path
import duckdb
from pitwall.index import index_path

home = Path(os.getenv("CODEX_HOME") or "~/.codex").expanduser()
with duckdb.connect(str(index_path(home)), read_only=True) as db:
    db.sql("""
        WITH eligible AS (
            SELECT *, summed_ms - covered_ms AS excess
            FROM turns SEMI JOIN tool_spans USING (session_id, turn_id)
            WHERE status = 'complete' AND duration_ms > 0 AND unaccounted_ms IS NOT NULL
        ), ranked AS (
            SELECT *, row_number() OVER (ORDER BY excess DESC) AS position
            FROM eligible
        )
        SELECT peak > 1 AS overlapping, count(*) AS turns,
               median(duration_ms) / 1000 AS median_seconds,
               median(covered_ms / duration_ms) AS median_share,
               sum(covered_ms) / sum(duration_ms) AS weighted_share,
               sum(excess) / sum(covered_ms) AS overstatement,
               max(excess) / nullif(sum(excess), 0) AS largest_share,
               sum(excess) FILTER (position > 1) /
                   nullif(sum(covered_ms) FILTER (position > 1), 0) AS excluding_largest
        FROM ranked GROUP BY ROLLUP (peak > 1)
    """).show(max_width=180)
    db.sql("""
        WITH per_session AS (
            SELECT session_id, coverage, sum(input_tokens) AS inputs,
                   sum(cached_tokens) AS cached
            FROM token_usage JOIN sessions USING (session_id)
            GROUP BY session_id, coverage
        )
        SELECT coverage, count(*) AS sessions, sum(inputs) AS inputs,
               sum(cached) / nullif(sum(inputs), 0) AS weighted_rate,
               median(cached / nullif(inputs, 0)) AS median_rate
        FROM per_session GROUP BY ROLLUP (coverage)
    """).show(max_width=180)
PY
```
