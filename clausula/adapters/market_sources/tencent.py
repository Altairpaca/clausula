"""Experimental public-web Tencent quote parser; no entitlement/SLA claim.

Only last price is mapped for HK. CN best bid/ask are optional. Units and
unsupported fields are deliberately left unknown until independently verified.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from clausula.application.live_market import ProviderError
from clausula.domain.live_market import ErrorCode, InstrumentRef, Observation, QuoteSnapshot
from clausula.domain.common import now


class TencentQuoteProvider:
    name = 'tencent-public'
    upstream = 'qt.gtimg.cn'
    exchanges = frozenset({'SH', 'SZ', 'HK'})

    @staticmethod
    def provider_symbol(instrument: InstrumentRef):
        code, exchange = instrument.symbol.split('.')
        return exchange.lower() + code

    @classmethod
    def parse(cls, body: bytes, instrument: InstrumentRef, *, query_started: str,
              received_at: str) -> QuoteSnapshot:
        symbol = cls.provider_symbol(instrument)
        try:
            match = re.fullmatch(r'\s*v_' + re.escape(symbol) + r'="([^"\r\n]*)";?\s*',
                                 body.decode('gb18030'))
            if not match:
                raise ValueError('unexpected quote envelope')
            values = match[1].split('~')
            if len(values) < 31 or values[2] != instrument.symbol.split('.')[0]:
                raise ValueError('wrong instrument or truncated payload')
            def price(index):
                raw = values[index]
                if raw in ('', '-', '--', '0', '0.00'):
                    return None
                parsed = Decimal(raw)
                if not parsed.is_finite() or parsed <= 0:
                    raise ValueError('invalid price')
                return parsed
            event = None
            if values[30]:
                for fmt in ('%Y%m%d%H%M%S', '%Y/%m/%d %H:%M:%S', '%Y-%m-%d %H:%M:%S'):
                    try:
                        event = datetime.strptime(values[30], fmt).replace(
                            tzinfo=ZoneInfo('Asia/Shanghai')).isoformat()
                        break
                    except ValueError:
                        continue
                if event is None:
                    raise ValueError('unrecognized event timestamp')
            return QuoteSnapshot(instrument, Observation(cls.name, symbol, event, received_at,
                query_started, hashlib.sha256(body).hexdigest()), price(3),
                price(9) if instrument.exchange != 'HK' else None,
                price(19) if instrument.exchange != 'HK' else None)
        except (UnicodeError, ValueError, InvalidOperation, IndexError) as exc:
            raise ProviderError(ErrorCode.MALFORMED) from exc

    def quote(self, instrument, *, timeout_seconds, query_started):
        request = Request('https://qt.gtimg.cn/q=' + self.provider_symbol(instrument),
                          headers={'User-Agent': 'Clausula/0.1 research-client'})
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                body = response.read(65537)
                if len(body) > 65536:
                    raise ProviderError(ErrorCode.MALFORMED)
        except HTTPError as exc:
            raise ProviderError(ErrorCode.RATE_LIMITED if exc.code == 429
                                else ErrorCode.UNAVAILABLE) from exc
        except URLError as exc:
            raise ProviderError(ErrorCode.TIMEOUT if isinstance(exc.reason, TimeoutError)
                                else ErrorCode.UNAVAILABLE) from exc
        return self.parse(body, instrument, query_started=query_started, received_at=now())
