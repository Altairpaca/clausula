"""Small deterministic daily factor reference; no performance claims.

Decimal reference remains deliberately separate from future f64/Polars kernels.
Signals become available only after the completed bar end and local reception.
"""
from collections import defaultdict
from datetime import datetime
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
import hashlib
import json
from uuid import uuid5, NAMESPACE_URL

from clausula.domain.live_market import Bar, timestamp


FACTOR_VERSION = '1'


def daily_factors(bars: tuple[Bar, ...], *, dataset_id: str, dataset_sha256: str,
                  code_version: str, lookback: int = 20, known_as_of: str | None = None) -> dict:
    if type(lookback) is not int or lookback < 2:
        raise ValueError('lookback must be an integer >= 2')
    if not code_version.strip():
        raise ValueError('code version required')
    cutoff = None if known_as_of is None else datetime.fromisoformat(timestamp(known_as_of))
    groups = defaultdict(list)
    for bar in bars:
        if bar.interval != '1d' or not bar.complete:
            raise ValueError('reference factors require complete daily bars')
        available = max(datetime.fromisoformat(bar.end), datetime.fromisoformat(bar.observation.ts_recv))
        if cutoff is None or available <= cutoff:
            groups[bar.instrument.symbol].append(bar)
    rows = []
    with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
        for symbol, group in sorted(groups.items()):
            group.sort(key=lambda bar: bar.start)
            if len({b.start for b in group}) != len(group):
                raise ValueError('duplicate daily observations')
            if len({(b.adjustment, b.observation.provider) for b in group}) != 1:
                raise ValueError('mixed provider/adjustment series')
            returns = []
            for index, bar in enumerate(group):
                ret = None if index == 0 else bar.close / group[index - 1].close - 1
                if ret is not None:
                    returns.append(ret)
                momentum = None if index < lookback else bar.close / group[index - lookback].close - 1
                volatility = None
                if len(returns) >= lookback:
                    window = returns[-lookback:]
                    mean = sum(window) / Decimal(lookback)
                    volatility = (sum((value - mean) ** 2 for value in window) / Decimal(lookback - 1)).sqrt()
                # Window lineage includes every input's reception time.
                used = group[max(0, index - lookback):index + 1]
                available = max([datetime.fromisoformat(bar.end)] +
                                [datetime.fromisoformat(b.observation.ts_recv) for b in used])
                rows.append({'symbol': symbol, 'end': bar.end,
                    'available_at': timestamp(available.isoformat()),
                    'return_1d': None if ret is None else str(ret),
                    f'momentum_{lookback}d': None if momentum is None else str(momentum),
                    f'volatility_{lookback}d': None if volatility is None else str(volatility)})
    result = {'dataset_id': dataset_id, 'dataset_sha256': dataset_sha256,
              'factor_version': FACTOR_VERSION, 'code_version': code_version,
              'lookback': lookback, 'known_as_of': None if cutoff is None else timestamp(cutoff.isoformat()),
              'research_mode': 'retrospective', 'volatility': 'sample_std_unannualized',
              'window': 'observations_not_calendar_days', 'rows': rows}
    content_hash = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {'run_id': str(uuid5(NAMESPACE_URL, 'clausula:factor:' + content_hash)),
            'content_sha256': content_hash, **result}
