**Pitwall** — Building a local-first observability platform for AI coding agents that reconstructs execution timelines and analyzes token consumption, context caching, and tool latency across sessions.

[Architecture](DESIGN.md) · [Trace analysis](FINDINGS.md)

In one observed turn, 69 tool intervals added up to nearly 69 minutes
even though the turn lasted just over 30 minutes. The trace analysis
explains the overlap and examines how incomplete telemetry affects cache statistics.

## Try Pitwall with synthetic data

From the checkout, run `uv run --locked pitwall demo` and open
`pitwall-demo.html`. The first run may download Python and dependencies.
After setup, `uv run --offline --locked pitwall demo` works offline.
The demo builds a temporary index from five synthetic sessions, independently
of your local Codex history.

- Expand **Profile parallel tests → Turn 1**. Two commands overlap for ten
  seconds. The 35-second turn contains 40 tool-seconds and five seconds
  outside the recorded intervals.
- Select **Review a cached module** to inspect the cache rate. Compare it
  with the legacy session, whose model attribution is unknown.
- Open **Import health** to find the unknown event and rejected measurement
  planted in **Investigate missing counters**.

On pull requests and pushes to main, GitHub Actions builds the Python wheel,
installs it alongside locked dependencies, runs pytest and generates the demo.

## Interactive report

Run these commands after installing uv or upgrading the index format.

```sh
uv run pitwall reindex
uv run pitwall report
```

Open `pitwall-report.html` in a browser. Plotly and the snapshot are embedded
so it works offline. Use `--output name.html` to choose a different file.
Keep the HTML private. It contains the entire measurement history even
when the screen shows one week. Git ignores the default filename.

For a named report, run `uv run pitwall report --show-names`. This writes
`pitwall-report-private.html` and leaves the default report unchanged.
Titles come from the latest valid entries in `session_index.jsonl`. Project
labels use only the directory name from each session header. Missing names
fall back to aliases. Rerun the command after a rename without reindexing.

**The private HTML embeds names for all indexed measurements.** Titles can
include sensitive text. Neither lookup writes names to DuckDB. Git ignores
both default filenames. Keep custom output files out of version control.

1. Start with the seven UTC calendar days ending on the index date.
   Choose **All history** to compare totals with `pitwall usage`.
2. Filter by project or model. A project alias represents the initial
   working directory recorded for a session. Subdirectories and separate
   checkouts may therefore have different aliases.
3. Choose a metric above the chart to rank sessions and turns. Expand a
   session, then a turn to inspect source line numbers, recorded or inferred
   models, and response or counter measurements.

Turn numbers count turns with usage in source order. Measurements without
a turn ID are grouped under **Unknown turn**. Undated measurements appear
in All history and are omitted from the daily chart. Partial sessions
contribute only their usable measurements. Run both commands again to refresh.

## Import health

Expand **Import health** to inspect the latest committed snapshot. Reindex
once after upgrading to index v4. The panel covers all files regardless of
dashboard filters. It counts unknown top-level and event message types,
malformed lines, pending writes and rejected primary usage records per
physical file. Archived copies contribute to these counts. Unfamiliar extra
fields are ignored. Only counts are stored for unknown events.

Accounting diagnostics count distinct sessions per issue. A session can
have several issues, including disagreement between valid counters.
Rerun `pitwall reindex` after a pending write finishes. If a file prevents
a refresh, use `pitwall inventory` to inspect the live inputs.

## Turn timeline

Expand a session and a turn. Select a tool row to inspect its source line,
start and end offsets, and duration. Zoom to inspect short calls. Filters
select the token measurements shown below the timeline. Timing always
covers the entire selected turn, including activity outside the filter.

- **Elapsed** uses the recorded turn duration. The start event anchors the axis.
- **Summed tool time** adds each recorded interval. A duration alone can
  contribute to this sum when one endpoint is missing.
- **Tool coverage** merges overlapping intervals. **Peak concurrency**
  counts the maximum simultaneous recorded tools. Calls touching at a
  single endpoint count as sequential.
- **Unaccounted** is elapsed minus coverage. Its cause remains unknown.

The timeline uses completed tool items with explicit timestamps. Shell command
rows can include scheduling overhead. Tool wrappers can contain multiple
operations. Missing results, conflicting items and open turns can leave
metrics unknown. A tool outside the recorded turn window or missing an
endpoint makes coverage unavailable. The usage report lists turns with
indexed token measurements only.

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

## Token usage

Build a local snapshot, then query it as often as needed.

```sh
uv run pitwall reindex
uv run pitwall usage
```

Both commands accept the same `--home` as inventory. Use the same home
for both. Each home has its own DuckDB file under `~/.cache/pitwall`.
Set `PITWALL_INDEX_DIR` to choose another private cache directory.

**Refresh is explicit.** The report shows the index timestamp. Run
`reindex` again after sessions change or if the index is missing or
incompatible. Only inventory and reindex read the source files. If another
process has locked the database, retry after it exits.

The report covers all discovered history. It counts processed tokens,
including repeatedly supplied context. It cannot measure subscription cost
or the amount of novel text.

For example, a response with 1,000 input, 800 cached and 100 output
produces the following totals even when repeated in a cumulative snapshot.

```text
Input: 1000
Cached input: 800
Uncached input: 200
Output: 100
Total processed: 1100
Cache rate: 80.00%
```

- **Response records.** Each response ID contributes once per logical
  session. Conflicting measurements for one ID are excluded. Cumulative
  snapshots and running totals serve as cross-checks. When both formats
  occur, counter-only intervals may be missing from the report because
  overlap with the response history cannot be ruled out.
- **Legacy counters.** Use successive differences. Count the first nonzero
  snapshot from zero only if its reported last increment agrees. Skip
  intervals that cross a known gap, a reset or an inconsistent increment.
  A delta represents an interval and carries no invented response ID.
- **Coverage.** Partial sessions contribute their usable rows. Issue counts
  overlap. Identical session observations count once. Conflicting copies
  and files without identity are excluded. A successful scan can report
  partial coverage. No usable rows yields unknown totals.
- **Cache rate.** Divide summed cached input by summed input. A zero
  denominator yields an unknown rate. Reasoning tokens are included in
  output and never added separately.

## Historical API cost estimates

Run `uv run --locked pitwall usage` or regenerate the offline report and
select **Est. API cost (USD)**. Pricing runs on the reconciled index at
read time. Updating rates requires regenerating HTML only.

Pitwall estimates the standard OpenAI text API equivalent of measured usage.
For the example above, GPT-5 at $1.25 per million uncached input, $0.125
per million cached input and $10 per million output would cost
`(200 × 1.25 + 800 × 0.125 + 100 × 10) / 1,000,000 = $0.00135`.
Each row is priced in integer nanodollars before aggregation.

- The [offline catalog](src/pitwall/pricing.py) matches exact model IDs
  and UTC measurement days. Dates come from the [API changelog](https://developers.openai.com/api/docs/changelog)
  and standard rates from [OpenAI pricing](https://developers.openai.com/api/docs/pricing)
  and individual [model cards](https://developers.openai.com/api/docs/models).
  Rates reviewed December 15, 2026 carry forward until superseded.
  We assume published rates applied from launch unless a change is known.
  For [GPT-5.6 Sol](https://community.openai.com/t/1391726), the estimate
  assumes promotional rates from August 21 through November 29, 2026
  inclusive, using whole UTC days.
- For eligible models, responses above 272,000 input tokens use twice
  the input and cached rates and 1.5 times the output rate on the whole
  response. This approximates session-wide tiers per request. Large
  counter deltas with ambiguous request boundaries remain unpriced.
- Unknown models, missing dates and dates before a model's first rate
  have no estimate. A dash means unpriced and an asterisk marks a partial
  subtotal. The coverage line counts priced tokens, including the subset
  attributed to inferred models. This is separate from import coverage.
- Actual Codex subscriptions, credits, cache-write premiums, service tiers,
  tool charges, discounts and taxes are outside this estimate.

## Index behavior

A full rebuild streams raw lines, retains normalized observations in memory
and replaces the derived tables in one transaction. Archive moves, rewrites
and deletions are reflected on refresh. An unreadable file or failed database
write aborts the rebuild and preserves the last committed snapshot. A malformed
or unfinished line can still produce a partial session. Codex can append
during a scan, so a snapshot may span multiple moments in the source logs.

The index stores counts, coverage, issue categories, timestamps, line numbers
and selected metadata. File paths and session, turn and response IDs are hashed.
Recognized model names and source versions remain readable. Other model labels
are hashed. Treat the database as private. Hashes allow correlation across scans.
