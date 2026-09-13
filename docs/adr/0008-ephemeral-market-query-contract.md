# ADR 0008: Ephemeral market query contracts

Status: implemented initial slice; broader #70 acceptance remains open.

The personal quant infrastructure direction preserves the existing financial
truth store. New live observations use `domain.live_market`, provider ports in
`application.live_market`, and concrete network parsers in `adapters.market_sources`.
They do not create instruments, market history, ledger facts, or audit rows in
SQLite merely by querying a public source. Explicit persistence is separate.

## Contract

- Explicit exchange-qualified external identifiers; bare numeric symbols fail.
  Normalization does not prove instrument existence or classify an ETF.
- Exact finite Decimal prices/quantities, decimal strings on the wire.
- Event time is source-reported, receive/query times are local UTC timestamps.
  Unknown event time stays null and freshness stays unknown. Historical source
  publication/knowledge time cannot be reconstructed from receive time.
- Unknown quantity units remain unknown; no conversion of unverified lots to shares.
- JSON Schema is generated from dataclass field types. Cross-field semantic rules
  are enforced by the Python contracts, not claimed as JSON Schema constraints.
- Raw response hash is returned. Live mode does not retain the raw body: durable
  reproducibility requires a future explicit archive operation.
- Bar types exist; no bar retrieval/data-lake capability is implied by their presence.

## Routing

The initial service is synchronous and process-local, with compatible exchange
selection, remaining timeout budget, late-result rejection, structured attempts,
provider pinning, and circuit cooldown. Providers must honor the transport timeout.
A blocking provider cannot be forcibly cancelled by this synchronous service;
DNS/slow-stream hard deadline enforcement remains a separate acceptance item.
Stale successful results are labelled and returned; freshness-aware fallback,
rate scheduling, cache and independent-source comparison remain unimplemented.
No retry is automatic inside one source call.

## Access

The independent market Capability Registry requires both market:read and
network:read for quote calls. The CLI composes adapters and services before the
legacy Store bootstrap. MCP/Skill transport deployment is still pending; having
a capability does not mean an MCP server was deployed.

## Source boundary

The Tencent quote adapter is original code against a public web response format;
no third-party implementation was copied or vendored. It is experimental, without
exchange entitlement, redistribution permission, latency or availability guarantees.
Only last price is mapped for HK; CN best bid/ask are mapped but units are left
unknown. A source being public does not grant downstream redistribution rights.
The exact repository/license/ToS matrix for other #70 candidates is outstanding.
