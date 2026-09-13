from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D
import json
from pathlib import Path

import pytest

from clausula.domain.live_market import (
    Bar, BookLevel, CONTRACTS, InstrumentRef, Observation, OrderBookSnapshot,
    QuoteSnapshot, ErrorCode, json_schema, wire,
)
from clausula.application.live_market import MarketQueryService, ProviderError

NOW = datetime(2026, 9, 11, 7, tzinfo=timezone.utc)
STAMP = '2026-09-11T07:00:00Z'


def observation(event=STAMP, provider='test'):
    return Observation(provider, 'sh563360', event, STAMP, STAMP, 'a' * 64)


@pytest.mark.parametrize('source,expected', [('sh563360','563360.SH'), ('sz159905','159905.SZ'),
    ('2800.hk','02800.HK'), ('hk700','00700.HK'), (' 515450.SH ','515450.SH')])
def test_normalization(source, expected):
    assert InstrumentRef(source).symbol == expected


@pytest.mark.parametrize('source', ['563360', '02800', 'AAPL', '563360.HK', '1.SH', 'sh1234567', 'sh１２３４５６'])
def test_ambiguous_symbols_fail(source):
    with pytest.raises(ValueError):
        InstrumentRef(source)


def test_exactness_and_temporal_validation():
    quote = QuoteSnapshot(InstrumentRef('563360.SH'), observation(None), D('1.321'))
    assert wire(quote)['last_px'] == '1.321'
    assert wire(quote)['observation']['ts_event'] is None
    for bad in [1.321, D('NaN'), D('Infinity'), D('-1')]:
        with pytest.raises(ValueError):
            replace(quote, last_px=bad)
    with pytest.raises(ValueError):
        replace(observation(), ts_recv='2026-09-11T07:00:00')
    with pytest.raises(ValueError):
        replace(observation(), ts_recv='2026-09-10T07:00:00Z')


def test_book_and_bar_reject_invalid_market_facts():
    instrument = InstrumentRef('563360.SH')
    with pytest.raises(ValueError):
        OrderBookSnapshot(instrument, observation(), (BookLevel(D('1'), D('2')),
                          BookLevel(D('2'), D('3'))), ())
    with pytest.raises(ValueError):
        Bar(instrument, observation(), '2026-09-11T01:30:00Z', STAMP, '1d',
            'unadjusted', D('2'), D('1'), D('1'), D('2'))


class Provider:
    upstream = 'test-origin'
    exchanges = frozenset({'SH', 'SZ'})
    def __init__(self, name='test', error=None, event=STAMP):
        self.name, self.error, self.event = name, error, event
        self.calls = []
    def quote(self, instrument, *, timeout_seconds, query_started):
        self.calls.append(timeout_seconds)
        if self.error:
            raise ProviderError(self.error)
        return QuoteSnapshot(instrument, replace(observation(self.event, self.name),
                             ts_query=query_started), D('1.321'))


def test_fallback_provenance_and_circuit():
    broken = Provider('broken', ErrorCode.UNAVAILABLE)
    good = Provider()
    service = MarketQueryService((broken, good), utcnow=lambda: NOW, failure_threshold=1)
    result = service.quote('563360.SH')
    assert [a.outcome for a in result.metadata.attempts] == ['unavailable', 'success']
    assert result.metadata.provider == 'test'
    assert result.metadata.freshness == 'fresh'
    service.quote('563360.SH')
    assert len(broken.calls) == 1
    assert service.provider_health()[0].circuit_open


def test_unknown_stale_and_unsupported_are_honest():
    for event, expected in [(None, 'unknown'), ('2026-09-10T07:00:00Z', 'stale')]:
        service = MarketQueryService((Provider(event=event),), utcnow=lambda: NOW)
        assert service.quote('563360.SH').metadata.freshness == expected
        unsupported = service.quote('02800.HK')
        assert unsupported.error == 'unsupported' and unsupported.data is None


def test_remaining_budget_and_late_result():
    ticks = [0.0]
    class Slow(Provider):
        def quote(self, *args, **kwargs):
            ticks[0] += 2
            return super().quote(*args, **kwargs)
    service = MarketQueryService((Slow(),), clock=lambda: ticks[0], utcnow=lambda: NOW)
    assert service.quote('563360.SH', timeout_seconds=1).error == 'timeout'


def test_wrong_identity_rejected():
    class Wrong(Provider):
        def quote(self, *args, **kwargs):
            return replace(super().quote(*args, **kwargs), instrument=InstrumentRef('510300.SH'))
    result = MarketQueryService((Wrong(),), utcnow=lambda: NOW).quote('563360.SH')
    assert result.error == 'malformed'


def test_schema_snapshot_matches_shared_types():
    snapshot = json.loads(Path('schemas/live-market-v1.json').read_text())
    assert snapshot == json_schema(QuoteSnapshot)
    assert set(snapshot['$defs']) == {cls.__name__ for cls in CONTRACTS}


def payload(code='563360', hk=False):
    values = [''] * 31
    values[2], values[3], values[9], values[19] = code, '1.321', '1.320', '1.322'
    values[30] = '2026/09/11 15:00:00' if hk else '20260911150000'
    return ('v_' + ('hk' if hk else 'sh') + code + '="' + '~'.join(values) + '";').encode()


def test_tencent_parser_validates_identity_and_retains_missing_units():
    from clausula.adapters.market_sources.tencent import TencentQuoteProvider as T
    quote = T.parse(payload(), InstrumentRef('563360.SH'), query_started=STAMP, received_at=STAMP)
    assert quote.last_px == D('1.321') and quote.bid_px == D('1.320')
    assert quote.observation.ts_event == STAMP
    assert quote.volume is None and quote.volume_unit == 'unknown'
    hk = T.parse(payload('02800', True), InstrumentRef('02800.HK'), query_started=STAMP, received_at=STAMP)
    assert hk.bid_px is None
    with pytest.raises(ProviderError):
        T.parse(payload('510300'), InstrumentRef('563360.SH'), query_started=STAMP, received_at=STAMP)
    with pytest.raises(ProviderError):
        T.parse(b'v_pv_none_match="1";', InstrumentRef('563360.SH'), query_started=STAMP, received_at=STAMP)


def test_capability_permission_and_cli_do_not_open_store(monkeypatch, capsys):
    from clausula.capabilities.live_market import build_market_registry
    from clausula.capabilities.registry import CapabilityPermissionError
    from clausula import cli
    registry = build_market_registry(MarketQueryService((Provider(),), utcnow=lambda: NOW))
    with pytest.raises(CapabilityPermissionError):
        registry.execute('market.quote', {'symbol': '563360.SH'}, permissions={'market:read'})
    expected = registry.execute('market.quote', {'symbol': '563360.SH'},
                                permissions={'market:read', 'network:read'})
    assert expected['data']['last_px'] == '1.321'
    def forbidden():
        pytest.fail('ephemeral query opened canonical Store')
    monkeypatch.setattr(cli, 'Store', forbidden)
    assert cli.main(['market', 'provider-health']) == 0
    assert json.loads(capsys.readouterr().out)[0]['provider'] == 'tencent-public'


def test_actual_schema_validates_wire_payload():
    # Optional validator is not a runtime dependency; structural snapshot runs in CI.
    jsonschema = pytest.importorskip('jsonschema')
    quote = QuoteSnapshot(InstrumentRef('563360.SH'), observation(), D('1.321'))
    jsonschema.Draft202012Validator.check_schema(json_schema(QuoteSnapshot))
    jsonschema.validate(wire(quote), json_schema(QuoteSnapshot))


def test_wrapped_transport_timeout_is_classified(monkeypatch):
    from urllib.error import URLError
    from clausula.adapters.market_sources import tencent
    def fail(*args, **kwargs):
        raise URLError(TimeoutError('synthetic timeout'))
    monkeypatch.setattr(tencent, 'urlopen', fail)
    service = MarketQueryService((tencent.TencentQuoteProvider(),), utcnow=lambda: NOW)
    assert service.quote('563360.SH').error == 'timeout'
