"""Opt-in live acceptance through the plugin's actual stdio MCP configuration.

Runs separately from deterministic CI. Never substitutes fixtures on failure.
The report records transport/source evidence, not ordinary Chat installation.
"""
import argparse
import asyncio
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path
import subprocess

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


HOST_SETTINGS = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
                 'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
                 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'REQUESTS_CA_BUNDLE',
                 'CLAUSULA_QUANT_ROOT')


def host_environment(config):
    # The SDK deliberately inherits very few variables. Preserve the host's
    # network route, trust roots and selected archive, without forwarding keys
    # for unrelated integrations. Never serialize these values in evidence.
    env = {key: os.environ[key] for key in HOST_SETTINGS if key in os.environ}
    env.update(config.get('env', {}))
    return env


async def probe(plugin: Path, symbols: list[str], timeout_seconds: int):
    config_bytes = (plugin / '.mcp.json').read_bytes()
    config = json.loads(config_bytes)['mcpServers']['clausula-quant']
    if 'command' not in config:
        raise ValueError('This probe requires the local stdio plugin configuration')
    env = host_environment(config)
    params = StdioServerParameters(command=config['command'], args=config.get('args', []), env=env)
    report = {'started_at': datetime.now(timezone.utc).isoformat(),
              'scope': 'live provider through plugin-configured SDK client; not ordinary Chat',
              'plugin_config_sha256': hashlib.sha256(config_bytes).hexdigest(),
              'forwarded_host_setting_names': sorted(env),
              'server_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
              'working_tree_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], text=True)),
              'calls': []}
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=timeout_seconds + 15)) as session:
            initialized = await session.initialize()
            report['server_info'] = initialized.serverInfo.model_dump(mode='json')
            report['tools'] = [t.name for t in (await session.list_tools()).tools]
            for symbol in symbols:
                result = await session.call_tool('market.quote', {'symbol': symbol,
                    'timeout_seconds': timeout_seconds, 'max_age_seconds': 60})
                data = result.structuredContent
                report['calls'].append({'symbol': symbol, 'is_error': result.isError,
                    'result': data, 'messages': [c.text for c in result.content if c.type == 'text']
                    if data is None else [],
                    'quote_received': bool(not result.isError and data and data.get('data')
                                           and data['data'].get('last_px'))})
            report['provider_health'] = (await session.call_tool('market.provider_health', {})).structuredContent
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    report['all_requested_quotes_received'] = all(c['quote_received'] for c in report['calls'])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plugin', type=Path, default=Path('plugins/clausula-quant'))
    parser.add_argument('--symbols', nargs='+', default=['563360.SH', '159905.SZ'])
    parser.add_argument('--timeout-seconds', type=int, choices=range(1, 31), default=20)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    # Reserve the report before launching network work; never overwrite evidence.
    with args.output.open('x') as handle:
        report = asyncio.run(probe(args.plugin, args.symbols, args.timeout_seconds))
        json.dump(report, handle, indent=2, ensure_ascii=False, allow_nan=False)
        handle.write('\n')
    print(json.dumps({'report': str(args.output), 'all_requested_quotes_received':
                      report['all_requested_quotes_received']}))
    return 0 if report['all_requested_quotes_received'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
