"""Read-only, bounded research queries over a host-selected dataset port."""
from typing import Protocol, Any
from uuid import UUID

from clausula.analytics.reference_factors import daily_factors, FACTOR_VERSION
from clausula.domain.live_market import InstrumentRef


class DatasetReader(Protocol):
    def list_datasets(self) -> list[str]: ...
    def read(self, dataset_id: str) -> Any: ...


class QuantQueryService:
    def __init__(self, datasets: DatasetReader, *, code_version: str):
        if not code_version.strip():
            raise ValueError('implementation version is required')
        self.datasets = datasets
        self.code_version = code_version

    def list_datasets(self, offset: int = 0, limit: int = 100):
        self._page(offset, limit)
        ids = self.datasets.list_datasets()
        return {'dataset_ids': ids[offset:offset + limit], 'total': len(ids),
                'next_offset': offset + limit if offset + limit < len(ids) else None}

    def _dataset(self, dataset_id):
        if str(UUID(dataset_id)) != dataset_id:
            raise ValueError('canonical dataset UUID required')
        return self.datasets.read(dataset_id)

    def describe_dataset(self, dataset_id: str):
        dataset = self._dataset(dataset_id)
        bars = dataset.bars
        symbols = sorted({b.instrument.symbol for b in bars})
        return {'dataset_id': dataset.dataset_id, 'content_sha256': dataset.content_sha256,
                'code_version': dataset.code_version, 'row_count': len(bars),
                'symbol_count': len(symbols), 'symbols': symbols[:500],
                'symbols_truncated': len(symbols) > 500,
                'frequency': '1d', 'research_mode': 'retrospective',
                'adjustments': sorted({b.adjustment for b in bars}),
                'providers': sorted({b.observation.provider for b in bars}),
                'start': min((b.start for b in bars), default=None),
                'end': max((b.end for b in bars), default=None)}

    @staticmethod
    def list_factors():
        return {'version': FACTOR_VERSION, 'factors': [
            {'name': 'return_1d', 'formula': 'close[t] / close[t-1] - 1'},
            {'name': 'momentum', 'formula': 'close[t] / close[t-lookback] - 1'},
            {'name': 'volatility', 'formula': 'sample standard deviation of lookback simple returns',
             'annualized': False}], 'frequency': '1d', 'windows': 'observations, not calendar days',
            'lookback_min': 2, 'lookback_max': 252, 'warmup': 'null',
            'research_mode': 'retrospective; local receive-time cutoff, not historical publication PIT'}

    def history(self, dataset_id: str, symbol: str, lookback: int = 20,
                known_as_of: str | None = None, offset: int = 0, limit: int = 100):
        self._page(offset, limit)
        if type(lookback) is not int or not 2 <= lookback <= 252:
            raise ValueError('lookback must be between 2 and 252')
        instrument = InstrumentRef(symbol)
        dataset = self._dataset(dataset_id)
        bars = tuple(b for b in dataset.bars if b.instrument == instrument)
        if not bars:
            raise ValueError('symbol is absent from the selected dataset')
        result = daily_factors(bars, dataset_id=dataset.dataset_id,
            dataset_sha256=dataset.content_sha256, code_version=self.code_version,
            lookback=lookback, known_as_of=known_as_of)
        rows = result.pop('rows')
        return {**result, 'symbol': instrument.symbol, 'rows': rows[offset:offset + limit],
                'total_rows': len(rows), 'next_offset': offset + limit if offset + limit < len(rows) else None}

    def snapshot(self, dataset_id: str, symbol: str, lookback: int = 20,
                 known_as_of: str | None = None):
        # Compute one consistent run, then project its last available row.
        result = self.history(dataset_id, symbol, lookback, known_as_of, limit=500)
        if result['total_rows'] > 500:
            result = self.history(dataset_id, symbol, lookback, known_as_of,
                                  offset=result['total_rows'] - 1, limit=1)
        rows = result.pop('rows')
        result.pop('next_offset')
        return {**result, 'row': rows[-1] if rows else None}

    @staticmethod
    def _page(offset, limit):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError('offset >= 0 and 1 <= limit <= 500 required')
