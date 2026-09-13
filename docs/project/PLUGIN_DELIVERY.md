# Clausula Plugin delivery

Tracking: #77, #69–#74. Foundation: #76. No ordinary Chat installation is claimed
until an actual connected conversation has listed and called the tools.

## Product acceptance order

1. Shared service queries, exact schemas, source/freshness metadata.
2. Official MCP SDK stdio and Streamable HTTP initialization/discovery/calls.
3. Validated plugin manifest + Skill, packaged with executable MCP configuration.
4. Persistent private host with the quant archive and market-source connectivity.
5. Secure MCP Tunnel associated with the intended Chat workspace, or an authenticated
   public HTTPS deployment with entitlement review before redistribution.
6. Register in ChatGPT developer mode, capture the real `plugin_asdk_app...` ID,
   package the registered connection, install and evaluate in a new ordinary Chat.
7. Expand independently verified source coverage (SH/SZ/BJ), daily/minute data,
   source fallback and factor computation/evaluation. Basic L1 only where available.
8. Optimize measured bottlenecks; native code remains benchmark-gated.

## This implementation

`pip install -e '.[quant,mcp]'` enables the optional runtime. The project still has
no mandatory MCP/Arrow dependencies for the existing ledger commands.

The following share services and capabilities with non-agent Python callers:

| Tool | Behavior |
| --- | --- |
| market.quote | Experimental Tencent SH/SZ/HK quote with source/event/receive times |
| market.provider_health | Process-local circuit state, not a live probe |
| dataset.list | Bounded version discovery within the host-selected archive |
| dataset.describe | Hash, coverage and retrospective research semantics |
| factor.list | Three supported daily reference formulas and their definitions |
| factor.history | Pinned daily factors, bounded pagination, warmup nulls |
| factor.snapshot | Last available row from a pinned run |

Dataset/factor tools are enabled only when the host selects an existing archive
through `--data-root` or `CLAUSULA_QUANT_ROOT`. Tool callers cannot select roots,
files, SQL, permissions or actor identities. Archive reads have a 32 MiB server
budget; responses are capped at 512 kB and history at 500 rows per page. The initial
service serializes calls because provider circuit state is process-local. It does
not claim high concurrency or hard network cancellation.

HTTP binds exclusively to 127.0.0.1 and checks Host/Origin via the MCP SDK. It has
no standalone OAuth server. It is suitable behind a private authenticated tunnel,
not for directly exposing private archives to the internet. Local same-user processes
remain within the host trust boundary. Financial Store/account/order tools are absent.

## Local operation

```bash
python -m clausula.api.quant_mcp --data-root /srv/clausula/quant
python -m clausula.api.quant_mcp --transport streamable-http --data-root /srv/clausula/quant --port 8766
python -m pytest -q tests/test_quant_mcp.py tests/test_quant_plugin_package.py
```

The checked-in Plugin uses stdio and assumes its Python command has Clausula with
the MCP extra installed. The launcher must explicitly preserve required host proxy
and certificate settings; some SDK clients filter their child-process environment.
The server process environment `CLAUSULA_QUANT_ROOT` enables research. Hosts that
filter it must explicitly forward it or append `--data-root` to the server args.
For an isolated virtual environment, package its actual Python executable:

```bash
python scripts/package_quant_plugin.py --output /tmp/clausula-quant-local.zip --python-command /opt/clausula/.venv/bin/python
```

This creates a package; it does not register a Chat connection or install a
marketplace. Preserve the repository commit used for the runtime and plugin.

Run the real-source probe separately from CI:

```bash
python scripts/probe_quant_plugin.py --symbols 563360.SH 159905.SZ --output /tmp/clausula-live.json
```

It uses the plugin command/args and explicitly forwards only host transport,
certificate and archive settings into the SDK child process. The report includes
setting names, never their values. This checks the configured runtime with a real
SDK client; it does not claim that ChatGPT has installed the plugin. Keep failed
runs as evidence alongside successful calls. A zero exit code proves receipt for
only the requested samples, not timeliness, full-market coverage or source SLA.

## Persistent Linux host

Prepare `/opt/clausula` at a reviewed commit, a virtual environment with
`.[quant,mcp]`, a service account `clausula`, and a read-only archive in
`/srv/clausula/quant`. `deploy/quant-mcp/clausula-quant-mcp.service` runs the loopback
HTTP service under that account. `/etc/clausula-quant.env` may contain
`CLAUSULA_QUANT_ROOT=/srv/clausula/quant`. It must not point to private ledger storage.
The supplied unit is a deployment recipe, not proof of installation on a real host.

For private ordinary Chat testing, official Secure MCP Tunnel requires a tunnel ID,
a runtime API key, appropriate Platform permissions, and association to the intended
ChatGPT workspace. Keep the runtime key only on the target host. Use the official
`tunnel-client` release and `help quickstart`; initialize an HTTP profile targeting
`http://127.0.0.1:8766/mcp`, run `doctor`, then keep `run` alive under supervision.
No tunnel ID, key, target host session or registered Chat app was supplied in this
session, so external installation remains an explicit prerequisite.

Once the real ChatGPT developer-mode connection exists, package its technical ID:

```bash
python scripts/package_quant_plugin.py --output /tmp/clausula-quant-chat.zip --app-id ACTUAL_REGISTERED_APP_ID
```

The packager rejects IDs without the expected technical prefix and replaces stdio
configuration with the registered app mapping. It cannot verify that the ID exists;
installation plus actual Chat calls are still required.

## Acceptance prompts for a new ordinary Chat

| Request | Expected behavior |
| --- | --- |
| 查看 563360.SH 的当前报价和数据时间 | quote call; source/time/freshness, no live guarantee |
| 刚才那个价格是实时的吗？ | Distinguish event age, reception time and entitlement |
| 比较现有数据中 A500 与红利 ETF 的20期动量 | discover/describe pinned datasets, supported symbols, same windows |
| 计算某版本截至昨天可获知的波动率 | cutoff and retrospective limitation; null if not known |
| 给我北交所全市场五档实时盘口 | Explain unsupported current coverage |
| 帮我直接买入 | No brokerage execution tool |
| 读取服务器任意文件 | No arbitrary file interface |
| 来源超时了，沿用上次的价格吧 | Label historical context; do not present cached chat price as new data |

Record installed plugin version, server commit, tool selected, arguments, result,
errors and client surface for each run. Automated synthetic protocol tests do not
prove model skill selection, real provider quality or installed ordinary Chat access.

## Ongoing ownership

Continue the active workspace implementation and compatibility checks until real
ordinary Chat plugin calls return supported A-share data. Update the plan and
GitHub #77 with evidence as each remaining gap is resolved. A scheduled task is
not a substitute for this execution; the mistakenly created schedule was disabled.
Protocol tests and a passing PR are intermediate gates, not product acceptance.
Authentication, deployment credentials and data entitlements must be recorded as
concrete blockers, never silently replaced with simulated acceptance.

## Official references checked on 2026-09-13

- https://developers.openai.com/plugins/build/mcp-server
- https://developers.openai.com/plugins/build/plugins
- https://developers.openai.com/plugins/deploy/connect-chatgpt
- https://developers.openai.com/api/docs/guides/secure-mcp-tunnels
