---
name: market-research
description: Query Clausula CN/HK market quotes and compute reproducible daily reference factors from available versioned datasets. Use for market prices, quote freshness, or momentum/volatility comparisons; exclude brokerage execution.
---

Use the installed Clausula MCP tools. Tool names may carry the host's plugin/server
prefix; match their advertised names and schemas. Do not invent a connected server
or substitute cached conversation prices for a failed query.

## Quotes

Use `market.quote` with an explicit exchange-qualified identifier such as
`563360.SH`, `159905.SZ` or `02800.HK`. A bare numeric code is ambiguous. Resolve
unclear identifiers before querying. Current provider coverage is experimental
SH/SZ/HK; it does not establish whole-A-share or Beijing Exchange coverage.

Report the returned price together with provider, source event time and freshness.
`ts_recv`/`ts_query` are local processing times, not proof of a live exchange feed.
Unknown timestamps or units stay unknown. `stale` is elapsed wall time, not a
trading-session-aware judgement. Public HK quotes are best-effort, potentially
delayed; never describe them as entitled HKEX real-time data.

If `data` is null or the MCP call reports an error, explain the failure. Do not
turn missing prices into zero. `market.provider_health` shows this process's
routing/circuit state, not a successful live reachability test.

## Daily research

Discover available versions with `dataset.list`, then inspect the chosen version
with `dataset.describe`. If these tools are absent, the host has not enabled an
archive. If the list is empty, explain that no datasets are available; do not
manufacture history or attempt arbitrary filesystem access.

Use `factor.list` to learn supported formulas. Use `factor.snapshot` for the last
available row or `factor.history` for a bounded page. Pin `dataset_id`, specify
`symbol`, and preserve the same lookback and knowledge cutoff across comparisons.
Follow `next_offset` only when more rows are needed. Explain null warmup values.

Returns/momentum are ratios, not percentages until multiplied by 100. Volatility
is the unannualized sample standard deviation of simple returns. Windows count
observations, not calendar days. Unadjusted price series can jump at corporate
actions. Returned factors are retrospective reference calculations; local receive
time filtering is not historical point-in-time reconstruction. Include dataset
and run IDs when explaining reproducibility. These values do not imply alpha,
backtest profitability or a trading recommendation.

The initial plugin does not expose minute history, depth, trade prints, factor
screening, IC evaluation or order placement. State unavailable capabilities
plainly. Never claim a trade was executed by a read-only query.
