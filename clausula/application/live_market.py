"""Read-only market routing over injected provider ports, independent of Store."""
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import time
from typing import Callable, Protocol

from clausula.domain.live_market import (
    ErrorCode, InstrumentRef, ProviderAttempt, ProviderHealth,
    QueryMetadata, QuoteSnapshot, timestamp, wire,
)


class ProviderError(Exception):
    def __init__(self, code: ErrorCode):
        self.code = code
        super().__init__(code.value)


class QuoteProvider(Protocol):
    name: str
    upstream: str
    exchanges: frozenset[str]

    def quote(self, instrument: InstrumentRef, *, timeout_seconds: float,
              query_started: str) -> QuoteSnapshot:
        """Enforce the supplied transport budget and return validated provenance."""
        ...


@dataclass(frozen=True)
class QuoteResult:
    data: QuoteSnapshot | None
    metadata: QueryMetadata
    error: str | None

    def as_dict(self):
        return wire(self)


class MarketQueryService:
    def __init__(self, providers: tuple[QuoteProvider, ...], *,
                 clock: Callable[[], float] = time.monotonic,
                 utcnow: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 failure_threshold: int = 3, cooldown_seconds: float = 30):
        if len({p.name for p in providers}) != len(providers):
            raise ValueError('provider names must be unique')
        if failure_threshold < 1 or not math.isfinite(cooldown_seconds) or cooldown_seconds <= 0:
            raise ValueError('invalid circuit settings')
        self.providers = tuple(providers)
        self.clock, self.utcnow = clock, utcnow
        self.failure_threshold, self.cooldown_seconds = failure_threshold, cooldown_seconds
        self.failures = {p.name: 0 for p in providers}
        self.open_until = {p.name: 0.0 for p in providers}

    def provider_health(self):
        return tuple(ProviderHealth(p.name, p.upstream, ('quote',), self.failures[p.name],
                                    self.open_until[p.name] > self.clock()) for p in self.providers)

    def quote(self, symbol: str, *, timeout_seconds: float = 10,
              max_age_seconds: int = 60, provider: str | None = None) -> QuoteResult:
        instrument = InstrumentRef(symbol)
        if (not math.isfinite(timeout_seconds) or not 0 < timeout_seconds <= 30
                or type(max_age_seconds) is not int or not 0 <= max_age_seconds <= 86400):
            raise ValueError('invalid query budget')
        if provider is not None and provider not in self.failures:
            raise ValueError('unknown provider')
        start, attempts = self.clock(), []
        query_started = timestamp(self.utcnow().isoformat())
        for source in self.providers:
            if provider is not None and source.name != provider:
                continue
            if instrument.exchange not in source.exchanges:
                attempts.append(ProviderAttempt(source.name, 'unsupported', 0))
                continue
            if self.open_until[source.name] > self.clock():
                attempts.append(ProviderAttempt(source.name, 'unavailable', 0))
                continue
            remaining = timeout_seconds - (self.clock() - start)
            if remaining <= 0:
                attempts.append(ProviderAttempt(source.name, 'timeout', 0))
                break
            attempt_start = self.clock()
            try:
                quote = source.quote(instrument, timeout_seconds=remaining, query_started=query_started)
                if self.clock() - start > timeout_seconds:
                    raise ProviderError(ErrorCode.TIMEOUT)
                if (not isinstance(quote, QuoteSnapshot) or quote.instrument != instrument
                        or quote.observation.provider != source.name
                        or quote.observation.ts_query != query_started):
                    raise ProviderError(ErrorCode.MALFORMED)
                freshness = 'unknown'
                if quote.observation.ts_event is not None:
                    age = (self.utcnow() - datetime.fromisoformat(quote.observation.ts_event)).total_seconds()
                    if age < -5:
                        raise ProviderError(ErrorCode.MALFORMED)
                    freshness = 'fresh' if age <= max_age_seconds else 'stale'
                self.failures[source.name] = 0
                attempts.append(ProviderAttempt(source.name, 'success',
                                                int((self.clock() - attempt_start) * 1000)))
                return QuoteResult(quote, QueryMetadata('1', tuple(attempts), source.name, freshness), None)
            except ProviderError as exc:
                code = exc.code
            except (ValueError, TypeError, IndexError, KeyError):
                code = ErrorCode.MALFORMED
            except TimeoutError:
                code = ErrorCode.TIMEOUT
            except OSError:
                code = ErrorCode.UNAVAILABLE
            attempts.append(ProviderAttempt(source.name, code.value,
                                            int((self.clock() - attempt_start) * 1000)))
            if code is not ErrorCode.UNSUPPORTED:
                self.failures[source.name] += 1
                if self.failures[source.name] >= self.failure_threshold:
                    self.open_until[source.name] = self.clock() + self.cooldown_seconds
        error = attempts[-1].outcome if attempts else 'unsupported'
        return QuoteResult(None, QueryMetadata('1', tuple(attempts), None, 'unknown'), error)
