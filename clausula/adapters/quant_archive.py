"""Immutable daily bar archive, separate from canonical financial SQLite.

Optional PyArrow is imported only when publishing/reading a dataset. Atomic
publication uses a same-filesystem directory rename; readers verify every hash.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from uuid import UUID, uuid5, NAMESPACE_URL

from clausula.domain.live_market import Bar, InstrumentRef, Observation, wire


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def arrow_schema():
    import pyarrow as pa
    # Reject values requiring rounding; ledger serialization remains untouched.
    return pa.schema([
        ('symbol', pa.string()), ('start', pa.string()), ('end', pa.string()),
        ('open', pa.decimal128(38, 12)), ('high', pa.decimal128(38, 12)),
        ('low', pa.decimal128(38, 12)), ('close', pa.decimal128(38, 12)),
        ('volume', pa.decimal128(38, 12)),
    ])


def column_decimal(value):
    if value is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 50
        scaled = value.quantize(Decimal('0.000000000001'))
        if scaled != value or abs(scaled) >= Decimal('1e26'):
            raise ValueError('value does not fit exact decimal128(38,12) column contract')
        return scaled


def bars_from_wire(rows) -> tuple[Bar, ...]:
    result = []
    for source in rows:
        row = dict(source)
        row['instrument'] = InstrumentRef(**row['instrument'])
        row['observation'] = Observation(**row['observation'])
        for name in ('open', 'high', 'low', 'close', 'volume'):
            value = row.get(name)
            if value is not None and not isinstance(value, str):
                raise ValueError('wire market decimals must be strings')
            row[name] = None if value is None else Decimal(value)
        result.append(Bar(**row))
    return tuple(result)


@dataclass(frozen=True)
class ArchivedDataset:
    dataset_id: str
    content_sha256: str
    bars: tuple[Bar, ...]
    code_version: str


class QuantArchive:
    def __init__(self, root: str | Path, *, max_read_bytes: int | None = None):
        self.root = Path(root)
        self.max_read_bytes = max_read_bytes

    def publish(self, bars: tuple[Bar, ...], raw_payloads: dict[str, bytes], *,
                code_version: str) -> str:
        import pyarrow as pa
        import pyarrow.parquet as pq
        if not bars or not code_version.strip():
            raise ValueError('nonempty bars and code version required')
        bars = tuple(sorted(bars, key=lambda b: (b.instrument.symbol, datetime.fromisoformat(b.start))))
        keys = [(b.instrument.symbol, b.start) for b in bars]
        if len(keys) != len(set(keys)):
            raise ValueError('duplicate bars require explicit revision selection')
        if any(b.interval != '1d' or not b.complete for b in bars):
            raise ValueError('initial archive accepts complete daily bars only')
        if len({(b.adjustment, b.volume_unit, b.observation.provider) for b in bars}) != 1:
            raise ValueError('one dataset must have homogeneous provider/adjustment/units')
        hashes = {b.observation.raw_sha256 for b in bars}
        if set(raw_payloads) != hashes or any(digest(raw_payloads[h]) != h for h in hashes):
            raise ValueError('every bar requires its verified exact raw payload')
        # Reject overlapping intervals within an instrument.
        for a, b in zip(bars, bars[1:]):
            if a.instrument == b.instrument and datetime.fromisoformat(a.end) > datetime.fromisoformat(b.start):
                raise ValueError('overlapping bar intervals')
        payload = {'schema_version': '1', 'code_version': code_version,
                   'bars': wire(bars), 'research_mode': 'retrospective'}
        content = encode(payload)
        content_hash = digest(content)
        dataset_id = str(uuid5(NAMESPACE_URL, 'clausula:daily:' + content_hash))
        destination = self.root / dataset_id
        if destination.exists():
            self.read(dataset_id)
            return dataset_id
        self.root.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix='.staging-', dir=self.root))
        try:
            (staging / 'raw').mkdir()
            for hash_value, body in raw_payloads.items():
                (staging / 'raw' / hash_value).write_bytes(body)
            (staging / 'bars.json').write_bytes(content)
            rows = [{
                'symbol': b.instrument.symbol, 'start': b.start, 'end': b.end,
                **{name: column_decimal(getattr(b, name)) for name in
                   ('open', 'high', 'low', 'close', 'volume')},
            } for b in bars]
            pq.write_table(pa.Table.from_pylist(rows, schema=arrow_schema()), staging / 'bars.parquet')
            parquet_hash = digest((staging / 'bars.parquet').read_bytes())
            manifest = {'dataset_id': dataset_id, 'content_sha256': content_hash,
                        'parquet_sha256': parquet_hash, 'row_count': len(bars),
                        'raw_sha256': sorted(hashes)}
            (staging / 'manifest.json').write_bytes(encode(manifest))
            for path in staging.rglob('*'):
                if path.is_file():
                    with path.open('rb') as handle:
                        os.fsync(handle.fileno())
            for directory in (staging / 'raw', staging):
                self._sync_dir(directory)
            try:
                staging.rename(destination)
            except OSError:
                if not destination.exists():
                    raise
                self.read(dataset_id)
            self._sync_dir(self.root)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        self.read(dataset_id)
        return dataset_id

    @staticmethod
    def _sync_dir(directory):
        if os.name == 'posix':
            fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def read(self, dataset_id: str) -> ArchivedDataset:
        import pyarrow.parquet as pq
        if str(UUID(dataset_id)) != dataset_id:
            raise ValueError('canonical dataset UUID required')
        directory = self.root / dataset_id
        if self.max_read_bytes is not None:
            total = sum(p.stat().st_size for p in directory.rglob('*') if p.is_file())
            if total > self.max_read_bytes:
                raise ValueError('dataset exceeds this server read budget')
        manifest = json.loads((directory / 'manifest.json').read_bytes())
        content = (directory / 'bars.json').read_bytes()
        content_hash = digest(content)
        if (manifest['dataset_id'] != dataset_id or manifest['content_sha256'] != content_hash
                or str(uuid5(NAMESPACE_URL, 'clausula:daily:' + content_hash)) != dataset_id):
            raise ValueError('dataset content identity mismatch')
        if digest((directory / 'bars.parquet').read_bytes()) != manifest['parquet_sha256']:
            raise ValueError('columnar artifact hash mismatch')
        payload = json.loads(content)
        if payload['schema_version'] != '1':
            raise ValueError('unsupported archive schema')
        bars = bars_from_wire(payload['bars'])
        expected_hashes = {b.observation.raw_sha256 for b in bars}
        if sorted(expected_hashes) != manifest['raw_sha256']:
            raise ValueError('raw manifest mismatch')
        for hash_value in expected_hashes:
            if digest((directory / 'raw' / hash_value).read_bytes()) != hash_value:
                raise ValueError('raw artifact hash mismatch')
        table = pq.read_table(directory / 'bars.parquet')
        if table.schema != arrow_schema() or table.num_rows != len(bars) or len(bars) != manifest['row_count']:
            raise ValueError('columnar schema/count mismatch')
        expected = [{'symbol': b.instrument.symbol, 'start': b.start, 'end': b.end,
                     **{name: getattr(b, name) for name in ('open', 'high', 'low', 'close', 'volume')}}
                    for b in bars]
        if table.to_pylist() != expected:
            raise ValueError('columnar content differs from canonical exact rows')
        return ArchivedDataset(dataset_id, content_hash, tuple(bars), payload['code_version'])

    def list_datasets(self):
        if not self.root.exists():
            return []
        return sorted(p.name for p in self.root.iterdir()
                      if p.is_dir() and not p.name.startswith('.') and (p / 'manifest.json').is_file())
