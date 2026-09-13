"""Official SDK MCP transport for read-only market/research capabilities.

No account, ledger, file-path, arbitrary SQL or brokerage tools are registered.
HTTP listens only on loopback; use an authenticated private tunnel for Chat.
"""
from __future__ import annotations
import argparse
import asyncio
from contextlib import asynccontextmanager
from functools import partial
import json
import hashlib
import logging
import os
from pathlib import Path

from clausula.capabilities.registry import CapabilityRegistry, CapabilityError

PERMISSIONS = frozenset({'market:read', 'network:read', 'quant:read'})
VERSION = '0.1.0-quant-plugin.1'


def create_server(registry: CapabilityRegistry):
    import anyio
    import jsonschema
    from mcp.server.lowlevel import Server
    from mcp.types import Tool, ToolAnnotations, CallToolResult, TextContent

    specs = {entry['name']: entry for entry in registry.describe()
             if entry['mode'] == 'read' and set(entry['permissions']) <= PERMISSIONS
             and entry['side_effect'] in ('none', 'local_read', 'external_read')}
    server = Server('clausula-quant', version=VERSION,
        instructions='Read-only CN/HK public market queries and pinned daily research. '
        'Report source event time and freshness; public quotes can be stale or delayed. '
        'Factors are retrospective reference calculations, not trade recommendations.')
    # Existing routing state is synchronous; serial execution prevents circuit-state races.
    lock = asyncio.Lock()

    def output_schema(spec):
        schema = dict(spec['output_schema'])
        if schema.get('type') == 'array':
            return {'type': 'object', 'properties': {'items': schema}, 'required': ['items']}
        return schema

    @server.list_tools()
    async def list_tools():
        return [Tool(name=name, description=spec['description'], inputSchema=dict(spec['input_schema']),
                     outputSchema=output_schema(spec),
                     annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                         idempotentHint=True, openWorldHint=spec['side_effect'] == 'external_read'))
                for name, spec in sorted(specs.items())]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        if name not in specs:
            return CallToolResult(isError=True, content=[TextContent(type='text', text='Unknown or unavailable tool')])
        try:
            async with lock:
                output = await anyio.to_thread.run_sync(partial(registry.execute, name, arguments,
                                                               permissions=PERMISSIONS))
            if isinstance(output, list):
                output = {'items': output}
            jsonschema.validate(output, output_schema(specs[name]))
            encoded = json.dumps(output, ensure_ascii=False, allow_nan=False)
            if len(encoded.encode()) > 512_000:
                raise ValueError('result too large; use a smaller page')
            return CallToolResult(content=[TextContent(type='text', text=encoded)],
                                  structuredContent=output, isError=bool(output.get('error')))
        except FileNotFoundError:
            code = 'dataset_not_found'
        except (ValueError, TypeError, CapabilityError):
            code = 'invalid_query_or_dataset'
        except Exception:
            logging.exception('MCP capability failed: %s', name)
            code = 'service_error'
        return CallToolResult(isError=True, content=[TextContent(type='text', text=code)])

    return server


def build_registry(root: str | None = None):
    from clausula.adapters.market_sources.tencent import TencentQuoteProvider
    from clausula.application.live_market import MarketQueryService
    from clausula.capabilities.live_market import build_market_registry
    registry = build_market_registry(MarketQueryService((TencentQuoteProvider(),)))
    if root is not None:
        from clausula.adapters.quant_archive import QuantArchive
        from clausula.application.quant_query import QuantQueryService
        from clausula.capabilities.quant_query import register_quant_queries
        from clausula.analytics import reference_factors
        implementation = 'sha256:' + hashlib.sha256(Path(reference_factors.__file__).read_bytes()).hexdigest()
        register_quant_queries(registry, QuantQueryService(QuantArchive(root, max_read_bytes=32 * 1024 * 1024),
                                                         code_version=implementation))
    return registry


def create_http_app(server):
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.applications import Starlette
    from starlette.routing import Route
    manager = StreamableHTTPSessionManager(server, stateless=True, json_response=True,
        max_request_body_size=65536,
        security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=True,
            allowed_hosts=['127.0.0.1:*', 'localhost:*', '[::1]:*'],
            allowed_origins=['http://127.0.0.1:*', 'http://localhost:*']))

    @asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    class Endpoint:
        async def __call__(self, scope, receive, send):
            await manager.handle_request(scope, receive, send)

    return Starlette(routes=[Route('/mcp', Endpoint())], lifespan=lifespan)


async def run_stdio(server):
    from mcp.server.stdio import stdio_server
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main(argv=None):
    parser = argparse.ArgumentParser(prog='clausula-quant-mcp')
    parser.add_argument('--transport', choices=('stdio', 'streamable-http'), default='stdio')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--data-root', default=os.environ.get('CLAUSULA_QUANT_ROOT'))
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    if args.data_root is not None and not Path(args.data_root).is_dir():
        parser.error('data root must be an existing directory selected by the host')
    server = create_server(build_registry(args.data_root))
    if args.transport == 'stdio':
        asyncio.run(run_stdio(server))
    else:
        import uvicorn
        uvicorn.run(create_http_app(server), host='127.0.0.1', port=args.port, log_level='warning')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
