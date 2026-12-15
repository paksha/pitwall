# Pitwall architecture

Pitwall reconstructs token usage and tool intervals from local Codex logs.
The [trace analysis](FINDINGS.md) applies these calculations to observed data.

## Worked example

Imagine a completed turn with the following observations. These are
synthetic values, independent of the on-disk field names.

| Observation | Value |
| --- | --- |
| Turn duration | 35 seconds |
| Request A | 1,000 input, including 800 cached, and 100 output |
| Cumulative counter change over the same request | +1,000 input, +800 cached, +100 output |
| Tool X | Seconds 0–10 |
| Tool Y | Seconds 0–30 |

The report shows **200 uncached input**, **80% cache rate** and
**1,100 total tokens**. The counter change confirms the request. Adding it
again would double the total. Across requests, divide the sum of cached
input by the sum of input. Leave the rate undefined when input is zero.

The tools ran for **40 tool-seconds** combined. They covered **30 seconds**
of the turn because the shorter interval sits inside the longer one.
That leaves **5 seconds unaccounted for**. We cannot tell what occupied
those seconds. If we only knew the two tool durations, we could still
report 40 tool-seconds, but coverage and uncovered time would be unknown.

## How the pieces fit

One Python package, one command-line entry point, no background process.
Each step has a question it owns.

| Step | Question | Output |
| --- | --- | --- |
| Inventory and stream | Which files can we read? | File status and a stream of numbered JSON records from plain or Zstandard-compressed JSONL |
| Codex reader | What does this version of the log say? | Typed observations with source references and diagnostics |
| Accounting | Which observations describe the same work? | Reconciled usage, tool intervals, turn summaries and coverage flags |
| Local index | How do we query a week of sessions? | Rebuildable DuckDB tables |
| Report | What happened and how do we know? | Offline Plotly HTML with drill-down and import health |

Only the Codex reader knows the source field names. It uses strict Pydantic
validation for usage counters, ignores unfamiliar fields and translates
valid measurements into Python dataclasses. The accounting functions can
then be tested with a few observations in memory, without files, SQL or a
browser.

### Evidence and privacy

The reader streams active and archived sessions under a configurable Codex
home. Reindexing rebuilds the snapshot in one transaction. Identical copies
of a session contribute usage once. Conflicting copies leave usage unknown.

The ledger prefers distinct responses and uses cumulative counters for
reconciliation. For legacy sessions it checks differences between snapshots
and skips ambiguous increments. A model can be recorded, inferred from turn
settings, or unknown. Source line numbers refer to a particular file revision.

The index stores hashed identifiers, selected metadata, tool categories and
numeric measurements. Prompts, commands, full paths and tool outputs stay
out of the database. The optional private report resolves titles and folder
names from local files at generation time and embeds them in the HTML.

### DuckDB snapshot

Each logical session has one coverage row in `sessions`. Physical files
map to zero or one session through `source_files.session_id`. An unidentified
file contributes only to file health. Conflicting copies leave the session
without measurements. For a reconciled session, `token_usage` has one row
per contributing line, keyed by session and line number within this rebuild.
`accounting_issues` has one row per session and reason. Aggregate these
tables separately so a second file or issue cannot multiply usage.

The `turns` table stores recorded duration and derived timing metrics.
`tool_spans` preserves individual tool intervals and source lines. The report
loads these separately from token measurements to avoid duplicating tokens
when a turn has multiple tools.

`index_metadata` records the transaction start time and a compatibility
version shared by schema and accounting rules. Bump it when an existing
snapshot would be unsafe to query. Rebuild the entire snapshot to upgrade.

### Offline report

The report reads one row per ledger measurement and joins only session
metadata. DuckDB assigns turn numbers before filtering. The browser
recomputes totals, weighted cache rates and rankings from the same filtered
rows on every interaction. This keeps the HTML independent of a server,
at the cost of file size and browser memory proportional to the full ledger.
