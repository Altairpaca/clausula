# Quant infrastructure implementation evidence

## Starting state

Baseline main: 149645a6a5ef97dea99458bf036d1b92e223907c.
Branch: feat/quant-data-foundation. #68 and #75 remain separate PRs; neither is
implicitly merged by this work. The implementation starts with additive #70/#71
contracts, preserving the existing financial kernel. See ADR 0008.

## Initial implemented slice

- Twelve shared schema definitions, explicit symbols, Decimal and time contracts.
- Read-only quote port, routing attempt trace, remaining timeout budget and circuit state.
- Experimental Tencent CN/HK quote parser, bounded response size and raw digest.
- Independent Capability Registry and CLI quote/provider-health paths without Store creation.
- Deterministic tests for malformed input, identity mismatch, fallback, late results,
  missing timestamps/units, stale results, permissions and absence of Store effects.

## Local baseline evidence

Before changes: 230 passed, 3 failed. All three failures are pre-existing
`tests/test_plugin_runner.py` host tests: bubblewrap reports
`Creating new namespace failed: Operation not permitted`. This host cannot provide
#23 OS-sandbox execution acceptance. No isolation checks were weakened.

## Real source observations

During this session, a direct HTTPS request for Tencent sh563360 timed out with an
8-second socket timeout. A separate hk02800 request returned HTTP 200, instrument
02800, last price 25.420, source time `2026/09/11 16:09:02`. These are spot
observations, not complete #74 acceptance and not evidence of live tradable prices.
Raw market bodies are not committed. CI fixtures are synthetic.

## Outstanding programme scope

#70 is NOT closed: source/license matrix, columnar mapping and extended semantic
validation still require work. #71 is NOT closed: only one concrete upstream;
independent-source fallback, cache, rate limits, hard cancellation, comparison and
staleness-aware fallback remain. #72 is partial (quote/health only). #73/#74 remain
open. Data lake, factor engine/evaluation, MCP transport, Skill and native kernels
are not yet implemented. Existing #23/#34 release blockers remain.

Next: freeze validated daily bars outside SQLite with raw/manifest hashes and
atomic version publication, then reference factors. Native code is gated on
measured bottlenecks; do not add it merely to fill the roadmap.

## Daily archive / factor slice added in this branch

`quant freeze` now accepts validated canonical daily Bar JSON plus exact raw
response files named by hash. It publishes immutable content-derived UUID versions
outside SQLite, exact decimal128(38,12) Parquet columns, full wire rows and a
manifest. Reads verify raw, row and columnar hashes and cross-check column values.
Same input publication is idempotent; incomplete/duplicate/mixed-semantic bars
are rejected. Failed writes are not listed as datasets.

`quant factors` computes return_1d, observation-window momentum and unannualized
sample return volatility with a pinned Decimal context. Outputs carry dataset
identity/hash, formula version, code version, parameters and content-derived run
identity. Warmup is null. Local receive-time cutoffs are enforced. This is explicitly
retrospective research, NOT a historical point-in-time entitlement/publication feed.

Examples (after `pip install -e '.[quant]'`):

```bash
clausula market quote 02800.HK --timeout-seconds 8 --json
clausula market provider-health
clausula quant freeze --root /path/to/quant --input bars.json --raw-dir raw --code-version COMMIT
clausula quant datasets --root /path/to/quant
clausula quant factors --root /path/to/quant --dataset DATASET_UUID --code-version COMMIT --lookback 20
```

The source-to-canonical daily adapter is not yet wired to this new archive; the
freeze command consumes supplied canonical bars. Current end-to-end tests use
synthetic fixtures. These commands do not establish a fully live ETF research loop.
The earlier outstanding-scope list is superseded only for this minimal daily
archive/reference-factor slice. Incremental repair, minute datasets, exchange
calendars, large-universe query, full factor registry/evaluation and MCP deployment
remain outstanding. No native acceleration or performance claim is made.

Transport observation: a subsequent CLI hk02800 call returned structured timeout;
the earlier successful direct call does not imply stable availability. Socket
operation timeout and strict end-to-end cancellation remain distinct.

## Review and regression

Full local regression on the initial submitted slice: 258 passed, with exactly
the three baseline namespace-dependent tests deselected. Review then corrected
fractional-second interval comparison and urllib-wrapped timeout classification,
added explicit trade quantity units and tightened generated schema patterns.
Focused regression after review includes tests for those two fixes. Packaging is
checked separately from source checkout tests. GitHub PR #76 contains this work;
main and the existing release blockers remain unchanged.

## Plugin integration iteration (#77)

Branch `feat/quant-plugin-mcp` builds on #76 without modifying the ledger Store.
The official MCP SDK now projects a shared read-only registry over stdio and
loopback Streamable HTTP. A host-selected archive enables seven tools: quote,
provider health, dataset list/describe, factor list/history/snapshot. Model-callable
schemas do not accept filesystem paths, roots, permission profiles, SQL or orders.
Reference factor outputs pin the actual implementation source SHA256, not only a
release label. Reads/results/pages and quote budgets are bounded.

Actual SDK-client tests cover separate stdio processes and TCP HTTP initialization,
discovery/calls, reference factor values, unavailable tools, unexpected inputs,
invalid dataset IDs and Host-header rejection. Synthetic fixtures are explicitly
not live source acceptance. Plugin and Skill validators pass. A deterministic ZIP
builder supports local executable wiring and a supplied real Chat registration ID;
synthetic registration IDs are used only in packaging tests.

See `PLUGIN_DELIVERY.md` for the product acceptance ladder, installation commands,
Linux service recipe, secure tunnel requirements and ordinary Chat evaluation set.
No target persistent host, tunnel identity/runtime credential, or actual registered
Chat app is available in this session. Hence no ordinary Chat installation or live
all-A-share coverage is claimed. Work continues in the active workspace against
#77. The mistakenly created daily schedule was disabled at the owner's direction;
it does not replace implementation or ordinary Chat acceptance.

Live environment check on 2026-09-13: the plugin-configured stdio SDK client
initially failed immediately because its filtered child environment omitted the
host proxy/certificate settings. The probe now explicitly forwards only transport,
certificate and selected archive variables; it never prints their values. After
that change, all four requested quotes (563360.SH, 159905.SZ, 600519.SH, 000001.SZ)
were returned with source hashes and event/receive/query times. All were correctly
marked stale against the 60-second threshold. This is weekend source receipt,
not trading-hours latency or entitlement acceptance. Both reports are retained in
`docs/evidence/plugin-20260913/`; they identify the foundation commit plus a dirty
working tree because they were captured before this PR's first commit.

Local regression: 268 passed, with the three previously failing host bubblewrap
namespace tests deselected; the later environment-forwarding regression passed
separately. Real stdio and TCP HTTP SDK calls and plugin/Skill validation passed.
Browser inspection reached ChatGPT Plugins but showed an unauthenticated session;
ordinary Chat registration still needs secure user authentication and a reachable
authenticated service connection. No registered app ID has been invented.
