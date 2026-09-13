import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import socket
import sys

import pytest

pytest.importorskip('mcp')
pytest.importorskip('pyarrow')
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from clausula.api.quant_mcp import create_server, create_http_app, build_registry, PERMISSIONS
from clausula.adapters.quant_archive import QuantArchive
from clausula.application.quant_query import QuantQueryService
from clausula.capabilities.registry import CapabilityPermissionError
from clausula.domain.live_market import Bar, InstrumentRef, Observation


@pytest.fixture
def archive(tmp_path):
    root = tmp_path / 'quant'
    raw = b'synthetic MCP fixture'
    digest = hashlib.sha256(raw).hexdigest()
    stamp = '2026-09-10T08:00:00Z'
    bars = tuple(Bar(InstrumentRef('563360.SH'), Observation('synthetic', 'sh563360', None,
        stamp, stamp, digest), f'2026-09-0{i}T01:30:00Z', f'2026-09-0{i}T07:00:00Z',
        '1d', 'unadjusted', *([Decimal(price)] * 4), complete=True)
        for i, price in enumerate(['1','2','4'], 1))
    data = QuantArchive(root)
    dataset_id = data.publish(bars, {digest: raw}, code_version='synthetic-v1')
    return root, dataset_id


def test_quant_service_limits_and_permissions(archive):
    root, dataset_id = archive
    registry = build_registry(str(root))
    with pytest.raises(CapabilityPermissionError):
        registry.execute('factor.snapshot', {'dataset_id': dataset_id, 'symbol': '563360.SH'})
    result = registry.execute('factor.snapshot', {'dataset_id': dataset_id, 'symbol': '563360.SH',
        'lookback': 2}, permissions=PERMISSIONS)
    assert Decimal(result['row']['momentum_2d']) == 3
    assert result['research_mode'] == 'retrospective'
    for args in [{'dataset_id': '../private', 'symbol': '563360.SH'},
                 {'dataset_id': dataset_id, 'symbol': '563360.SH', 'limit': 501}]:
        with pytest.raises(ValueError):
            registry.execute('factor.history', args, permissions=PERMISSIONS)
    with pytest.raises(ValueError, match='read budget'):
        QuantArchive(root, max_read_bytes=1).read(dataset_id)
    service = QuantQueryService(QuantArchive(root), code_version='test')
    assert service.list_datasets()['dataset_ids'] == [dataset_id]
    assert service.describe_dataset(dataset_id)['symbols'] == ['563360.SH']


def test_stdio_real_client_initialization_discovery_and_factor_call(archive):
    root, dataset_id = archive
    async def scenario():
        params = StdioServerParameters(command=sys.executable,
            args=['-m', 'clausula.api.quant_mcp', '--data-root', str(root)])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                info = await session.initialize()
                assert info.serverInfo.name == 'clausula-quant'
                tools = (await session.list_tools()).tools
                assert {t.name for t in tools} == {'market.quote', 'market.provider_health',
                    'dataset.list', 'dataset.describe', 'factor.list', 'factor.history', 'factor.snapshot'}
                assert all(t.annotations.readOnlyHint for t in tools)
                result = await session.call_tool('factor.snapshot', {'dataset_id': dataset_id,
                    'symbol': '563360.SH', 'lookback': 2})
                assert not result.isError
                assert Decimal(result.structuredContent['row']['momentum_2d']) == 3
                absent = await session.call_tool('ledger.export', {})
                assert absent.isError
                paths = await session.call_tool('dataset.list', {'root': '/tmp'})
                assert paths.isError
                invalid = await session.call_tool('factor.history', {'dataset_id': dataset_id,
                    'symbol': '563360.SH', 'limit': 501})
                assert invalid.isError
    asyncio.run(asyncio.wait_for(scenario(), timeout=20))


def test_streamable_http_real_client_and_host_checks(archive):
    import httpx
    import uvicorn
    root, dataset_id = archive
    async def scenario():
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        registry = build_registry(str(root))
        app = create_http_app(create_server(registry))
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', lifespan='on'))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                await asyncio.sleep(.01)
            url = f'http://127.0.0.1:{port}/mcp'
            async with httpx.AsyncClient(trust_env=False) as http_client, streamable_http_client(url, http_client=http_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert len((await session.list_tools()).tools) == 7
                    result = await session.call_tool('dataset.describe', {'dataset_id': dataset_id})
                    assert not result.isError
                    assert result.structuredContent['row_count'] == 3
                    health = await session.call_tool('market.provider_health', {})
                    assert not health.isError and health.structuredContent['items']
                    wrong = await session.call_tool('factor.history', {'dataset_id': '../private',
                                                                     'symbol': '563360.SH'})
                    assert wrong.isError
            async with httpx.AsyncClient(trust_env=False) as client:
                response = await client.post(url, headers={'Host': 'attacker.invalid'}, json={})
                assert response.status_code == 421
        finally:
            server.should_exit = True
            await task
            sock.close()
    asyncio.run(asyncio.wait_for(scenario(), timeout=20))


def test_market_only_server_has_no_dataset_access():
    names = {d['name'] for d in build_registry().describe()}
    assert names == {'market.quote', 'market.provider_health'}


def test_server_rejects_unbounded_quote_budget():
    registry = build_registry()
    with pytest.raises(ValueError, match='budget'):
        registry.execute('market.quote', {'symbol': '563360.SH', 'timeout_seconds': 1000000},
                         permissions=PERMISSIONS)
