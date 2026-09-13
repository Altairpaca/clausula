"""Ephemeral market contracts: no storage, provider, or client dependencies.

Prices and quantities are exact decimal strings on the wire. Event time is
optional: reception of an undated response does not establish its freshness.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
import re
from typing import Literal, get_args, get_origin, get_type_hints
from types import UnionType


class ErrorCode(str, Enum):
    UNSUPPORTED = 'unsupported'
    TIMEOUT = 'timeout'
    RATE_LIMITED = 'rate_limited'
    UNAVAILABLE = 'unavailable'
    MALFORMED = 'malformed'
    STALE = 'stale'


def timestamp(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timestamp must include a timezone')
    return parsed.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def exact(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError('finite Decimal required; floats are not accepted')
    return format(value, 'f')


def wire(value):
    if is_dataclass(value):
        return {f.name: wire(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Decimal):
        return exact(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (list, tuple)):
        return [wire(item) for item in value]
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    if isinstance(value, float):
        raise ValueError('binary floats cannot be serialized as market facts')
    return value


@dataclass(frozen=True)
class InstrumentRef:
    symbol: str

    def __post_init__(self):
        value = self.symbol.strip().upper()
        prefix = re.fullmatch(r'(SH|SZ)([0-9]{6})|HK([0-9]{1,5})', value)
        if prefix:
            value = (f'{prefix[2]}.{prefix[1]}' if prefix[1]
                     else f'{prefix[3].zfill(5)}.HK')
        hk = re.fullmatch(r'([0-9]{1,5})\.HK', value)
        if hk:
            value = f'{hk[1].zfill(5)}.HK'
        if not re.fullmatch(r'[0-9]{6}\.(SH|SZ)|[0-9]{5}\.HK', value):
            raise ValueError('explicit SH/SZ/HK exchange required; ambiguous symbols rejected')
        object.__setattr__(self, 'symbol', value)

    @property
    def exchange(self) -> str:
        return self.symbol.split('.')[1]

    @property
    def currency(self) -> str:
        return 'HKD' if self.exchange == 'HK' else 'CNY'


@dataclass(frozen=True)
class Observation:
    provider: str
    provider_symbol: str
    ts_event: str | None
    ts_recv: str
    ts_query: str
    raw_sha256: str

    def __post_init__(self):
        if not self.provider.strip() or not self.provider_symbol.strip():
            raise ValueError('provider provenance is required')
        for name in ('ts_event', 'ts_recv', 'ts_query'):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, timestamp(value))
        if datetime.fromisoformat(self.ts_recv) < datetime.fromisoformat(self.ts_query):
            raise ValueError('receive time cannot precede query start')
        if not re.fullmatch('[0-9a-f]{64}', self.raw_sha256):
            raise ValueError('raw_sha256 must identify the exact response body')


@dataclass(frozen=True)
class QuoteSnapshot:
    instrument: InstrumentRef
    observation: Observation
    last_px: Decimal | None
    bid_px: Decimal | None = None
    ask_px: Decimal | None = None
    volume: Decimal | None = None
    turnover: Decimal | None = None
    volume_unit: Literal['shares', 'contracts', 'unknown'] = 'unknown'

    def __post_init__(self):
        for name in ('last_px', 'bid_px', 'ask_px', 'volume', 'turnover'):
            value = getattr(self, name)
            if value is not None:
                exact(value)
                if value < 0:
                    raise ValueError(f'{name} must be nonnegative')
        if self.volume_unit not in ('shares', 'contracts', 'unknown'):
            raise ValueError('invalid volume unit')


@dataclass(frozen=True)
class BookLevel:
    price: Decimal
    quantity: Decimal

    def __post_init__(self):
        exact(self.price)
        exact(self.quantity)
        if self.price <= 0 or self.quantity < 0:
            raise ValueError('book price must be positive and quantity nonnegative')


@dataclass(frozen=True)
class OrderBookSnapshot:
    instrument: InstrumentRef
    observation: Observation
    bids: tuple[BookLevel, ...]
    asks: tuple[BookLevel, ...]
    quantity_unit: Literal['shares', 'contracts', 'unknown'] = 'unknown'

    def __post_init__(self):
        object.__setattr__(self, 'bids', tuple(self.bids))
        object.__setattr__(self, 'asks', tuple(self.asks))
        for levels, reverse in ((self.bids, True), (self.asks, False)):
            prices = [level.price for level in levels]
            if prices != sorted(set(prices), reverse=reverse):
                raise ValueError('book levels must be unique and best-first')
        if self.quantity_unit not in ('shares', 'contracts', 'unknown'):
            raise ValueError('invalid quantity unit')


@dataclass(frozen=True)
class TradePrint:
    instrument: InstrumentRef
    observation: Observation
    price: Decimal
    quantity: Decimal
    side: Literal['buy', 'sell', 'unknown'] = 'unknown'
    quantity_unit: Literal['shares', 'contracts', 'unknown'] = 'unknown'

    def __post_init__(self):
        BookLevel(self.price, self.quantity)
        if self.side not in ('buy', 'sell', 'unknown'):
            raise ValueError('invalid trade side')
        if self.quantity_unit not in ('shares', 'contracts', 'unknown'):
            raise ValueError('invalid quantity unit')


@dataclass(frozen=True)
class Bar:
    instrument: InstrumentRef
    observation: Observation
    start: str
    end: str
    interval: Literal['1d', '1m']
    adjustment: Literal['unadjusted', 'qfq', 'hfq']
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None = None
    volume_unit: Literal['shares', 'contracts', 'unknown'] = 'unknown'
    complete: bool = False

    def __post_init__(self):
        for name in ('start', 'end'):
            object.__setattr__(self, name, timestamp(getattr(self, name)))
        if datetime.fromisoformat(self.start) >= datetime.fromisoformat(self.end):
            raise ValueError('bar start must precede end')
        if self.interval not in ('1d', '1m') or self.adjustment not in ('unadjusted', 'qfq', 'hfq'):
            raise ValueError('unsupported bar semantics')
        for name in ('open', 'high', 'low', 'close'):
            value = getattr(self, name)
            exact(value)
            if value <= 0:
                raise ValueError('OHLC prices must be positive')
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError('inconsistent OHLC bounds')
        if self.volume is not None:
            exact(self.volume)
            if self.volume < 0:
                raise ValueError('negative volume')
        if self.volume_unit not in ('shares', 'contracts', 'unknown'):
            raise ValueError('invalid volume unit')
        if type(self.complete) is not bool:
            raise ValueError('complete must be boolean')


@dataclass(frozen=True)
class ETFSnapshot:
    quote: QuoteSnapshot
    nav: Decimal | None = None
    nav_as_of: str | None = None

    def __post_init__(self):
        if self.nav is not None:
            exact(self.nav)
            if self.nav <= 0 or self.nav_as_of is None:
                raise ValueError('NAV requires positive value and separate timestamp')
        if self.nav_as_of is not None:
            object.__setattr__(self, 'nav_as_of', timestamp(self.nav_as_of))


@dataclass(frozen=True)
class ProviderAttempt:
    provider: str
    outcome: Literal['success', 'unsupported', 'timeout', 'rate_limited', 'unavailable', 'malformed', 'stale']
    elapsed_ms: int


@dataclass(frozen=True)
class ProviderHealth:
    provider: str
    upstream: str
    capabilities: tuple[str, ...]
    consecutive_failures: int
    circuit_open: bool


@dataclass(frozen=True)
class QueryMetadata:
    schema_version: str
    attempts: tuple[ProviderAttempt, ...]
    provider: str | None
    freshness: Literal['fresh', 'stale', 'unknown']


@dataclass(frozen=True)
class ProviderConsensus:
    quotes: tuple[QuoteSnapshot, ...]
    comparable: bool
    reason: str
    # Quotes remain independent; no synthesized consensus price.


CONTRACTS = (InstrumentRef, Observation, QuoteSnapshot, BookLevel, OrderBookSnapshot,
             TradePrint, Bar, ETFSnapshot, ProviderAttempt, ProviderHealth,
             QueryMetadata, ProviderConsensus)


def json_schema(model: type) -> dict:
    """Project field types into JSON Schema; semantic invariants remain in models."""
    def project(kind):
        origin, args = get_origin(kind), get_args(kind)
        if origin is UnionType:
            return {'anyOf': [project(arg) for arg in args]}
        if origin is Literal:
            return {'enum': list(args)}
        if origin is tuple:
            return {'type': 'array', 'items': project(args[0])}
        if kind is Decimal:
            return {'type': 'string', 'pattern': r'^-?[0-9]+(\.[0-9]+)?$'}
        if is_dataclass(kind):
            return {'$ref': f'#/$defs/{kind.__name__}'}
        return {'type': {str: 'string', int: 'integer', bool: 'boolean', type(None): 'null'}[kind]}
    definitions = {}
    for cls in CONTRACTS:
        definitions[cls.__name__] = {
            'type': 'object', 'additionalProperties': False,
            'properties': {name: project(kind) for name, kind in get_type_hints(cls).items()},
            'required': [f.name for f in fields(cls)],
        }
    definitions['InstrumentRef']['properties']['symbol']['pattern'] = r'^([0-9]{6}\.(SH|SZ)|[0-9]{5}\.HK)$'
    for definition in definitions.values():
        for name, prop in definition['properties'].items():
            if name in ('ts_event', 'ts_recv', 'ts_query', 'start', 'end', 'nav_as_of'):
                target = prop['anyOf'][0] if 'anyOf' in prop else prop
                target['format'] = 'date-time'
            if name == 'raw_sha256':
                prop['pattern'] = '^[0-9a-f]{64}$'
    return {'$schema': 'https://json-schema.org/draft/2020-12/schema',
            '$ref': f'#/$defs/{model.__name__}', '$defs': definitions}
