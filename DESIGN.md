# Pitwall design proposal

Pitwall is a local profiler for Codex. A developer should be able to ask
“Why did this turn take so long?” and trace the answer back to the log
records that support it. The first milestone is narrower. Can we explain
the token counts for one turn by hand and get the same answer from Pitwall?

## A small example to design against

Imagine a completed turn with the following observations. These are
synthetic values, independent of the on-disk field names.

| Observation | Value |
| --- | --- |
| Turn duration | 35 seconds |
| Request A | 1,000 input, including 800 cached, and 100 output |
| Cumulative counter change over the same request | +1,000 input, +800 cached, +100 output |
| Tool X | Seconds 0–10 |
| Tool Y | Seconds 0–30 |

The report should show **200 uncached input**, **80% cache rate** and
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
| Local index | How do we query a week of sessions? | Rebuildable DuckDB tables and SQL views |
| Report | What happened and how do we know? | Offline Plotly HTML with drill-down and import health |

Only the Codex reader knows the source field names. It uses strict Pydantic
validation for usage counters, ignores unfamiliar fields and translates
valid measurements into Python dataclasses. The accounting functions can
then be tested with a few observations in memory, without files, SQL or a
browser. Introduce a shared adapter interface when a second source exists.

### What counts as evidence

- A file is a container. A session can appear in multiple files. A turn
  can contain multiple requests and overlapping tool calls. Link tools to
  requests only when the log supports the link.
- Keep source and parser versions, an opaque file reference and logical
  line number, plus timestamp and session, turn, request or event IDs where
  available. A line number locates evidence within one file revision. It
  cannot identify duplicate work across copies.
- Prefer distinct request records. Compare their totals with cumulative
  counters over matching ranges. For legacy logs, subtract consecutive
  snapshots only when the sequence is continuous. On resets, gaps or
  ambiguous overlap, flag incomplete coverage. Keep aggregate usage at
  the level actually observed.
- Label model attribution as recorded, inferred from turn settings, or
  unknown. Show tool output size as a clue. Bytes alone cannot establish
  how many tokens the next request retained.

### Storage and privacy

Read active and archived session directories under a configurable Codex
home. Never modify source logs. Start with a full rebuild on explicit
refresh so moving a file or changing a parser does not leave stale rows.
Check for duplicate sessions within each rebuild. Measure refresh time
before designing incremental indexing.

Keep raw JSON transient. Store only selected metadata and metrics locally.
Use project aliases and tool categories. Exclude prompts, commands, outputs,
full paths and secrets from diagnostics, reports and exports. Escape all
displayed log values. A source reference should let the developer locate
the original event locally without embedding the transcript in the report.

## What the developer sees

1. **Weekly overview** filters by project, date and model. Show usage
   alongside the fraction of sessions with usable data.
2. **Session detail** ranks turns by uncached input and shows request
   counts, cache usage, compaction markers and tool output sizes.
3. **Turn detail** places requests and tools on separate timeline lanes.
   Selecting a measurement shows its calculation and source references.
4. **Import health** explains missing data with file and session counts,
   parser versions, rejected records, unknown events and discrepancies.

### DuckDB snapshot

Each logical session has one coverage row in `sessions`. Physical files
map to zero or one session through `source_files.session_id`. An unidentified
file contributes only to file health. Conflicting copies leave the session
without measurements. For a reconciled session, `token_usage` has one row
per contributing line, keyed by session and line number within this rebuild.
`accounting_issues` has one row per session and reason. Aggregate these
tables separately so a second file or issue cannot multiply usage.

`index_metadata` records the transaction start time and a compatibility
version shared by schema and accounting rules. Bump it when an existing
snapshot would be unsafe to query. Rebuild the entire snapshot to upgrade.

### Offline report

The report reads one row per ledger measurement and joins only session
metadata. DuckDB assigns turn numbers before filtering. The browser
recomputes totals, weighted cache rates and rankings from the same filtered
rows on every interaction. This keeps the HTML independent of a server,
at the cost of file size and browser memory proportional to the full ledger.

## Implementation

Use uv to run the package and pytest for synthetic fixtures. Introduce
`backports.zstd` with the streaming reader, DuckDB with indexing and Plotly with
reporting. Live monitoring, billing and other agent formats are out of scope
for this release.

See the [implementation roadmap](ROADMAP.md) for milestones, acceptance
criteria and the first test fixture.
