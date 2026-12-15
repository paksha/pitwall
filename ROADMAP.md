# Pitwall implementation roadmap

**Milestone 2 is complete.** Both parts of milestone 3’s release preparation are ready for review.

The goal is to explain where a Codex turn spent time and tokens, with
evidence for each measurement. See [the design](DESIGN.md) for the data
model and accounting rules.

## Timeline

The numbers below give the planned merge order. Track actual PR links and
completion dates in the status column as work lands.

### Milestone 1 · Verify token accounting

| PR | Deliverable | Acceptance test | Status |
| --- | --- | --- | --- |
| 1 | Offline inventory and streaming reader | Stream plain and compressed JSONL. Count archived and unreadable files independently. Keep transcript text out of stdout and stderr. | [Merged](https://github.com/paksha/pitwall/pull/1) |
| 2 | Token ledger for legacy and current formats | A request with 1,000 input, 800 cached and 100 output yields 200 uncached and 1,100 total even when both usage formats appear. | [Merged](https://github.com/paksha/pitwall/pull/2) |

**Manual reconciliation completed.** For a legacy turn (0.126.0-alpha.8),
the initial cumulative snapshot matched the last increment. For a current
turn (0.177.4), the response and cumulative snapshot agreed. Both ledger
rows matched hand calculations for uncached input and total tokens.
Other sessions showed inherited or unexplained counter offsets and
secondary totals with missing components. Their origin remains uncertain.
See [usage coverage](README.md#token-usage) for the conservative counting rules.

### Milestone 2 · Explain a slow turn

| PR | Deliverable | Acceptance test | Status |
| --- | --- | --- | --- |
| 3 | DuckDB index and reindex command | Import twice, move a fixture to the archive, then rebuild. Totals stay consistent and source contents stay unchanged. | [Merged](https://github.com/paksha/pitwall/pull/3) |
| 4 | Session and model report | Trace a weekly project total to contributing turns. Show unknown models and partial coverage. | [Merged](https://github.com/paksha/pitwall/pull/4) |
| 5 | Turn timeline | Two tools starting together for 10 and 30 seconds followed by 5 seconds of work yield 35 seconds elapsed and 40 tool-seconds. Without overlap timestamps, coverage is unknown. | [Merged](https://github.com/paksha/pitwall/pull/5) |

### Milestone 3 · Demonstrate and evaluate Pitwall

| PR | Deliverable | Acceptance test | Status |
| --- | --- | --- | --- |
| 6a | Compatibility and privacy | Inject an unknown event, a missing counter, a partial final line and a fake secret. Flag gaps, recover after append and keep the secret out of reports and exports. | [PR 6](https://github.com/paksha/pitwall/pull/6) |
| 6b | Offline demo and CI | Build a wheel and generate a synthetic report without real logs. | Ready for review |
| 7 | Controlled study of test output | Compare full logs with failure summaries across repeated paired runs. Publish reproduction steps, raw counts, uncached input, cache rate, elapsed time, tool calls, task success and caveats. | Planned |

## PR 1 scope

- [x] Set up the Python package with uv and pytest.
- [x] Discover files under active and archived directories in a configurable Codex home.
- [x] Stream plain and Zstandard-compressed records and distinguish malformed records from pending writes.
- [x] Verify the synthetic cases below, then compare `uv run pitwall inventory` with a read-only filesystem count.

Defer session identity and token accounting to PR 2. File counts alone
cannot establish how many unique sessions exist.

### First fixture

Design a synthetic Codex home containing one active plain file, one active
compressed file and one archived plain file. Make the archived file a copy
of the active plain file. Put a fake secret in a prompt.

Expected inventory is **3 files**, **2 plain**, **1 compressed**, **1 archived**
and **0 unreadable**. Archive status and encoding are independent dimensions.
Do not claim a unique session count yet. Check both standard output and
standard error for the fake secret.

Then append half a JSON record to the active plain file. The reader should
preserve the complete records, flag the pending line and recover on the next
scan after the line is completed. Test an unreadable file separately.

## Review each PR

Review the fixture and expected result before reading the implementation.
Include one command to reproduce the result, a failing edge case, a small
sanitized output sample and any assumptions that affect the measurement.
Update this tracker when work starts or merges.
