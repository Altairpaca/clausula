from dataclasses import replace
from decimal import Decimal as D, localcontext
import hashlib
from pathlib import Path

import pytest

pytest.importorskip('pyarrow')
from clausula.adapters.quant_archive import QuantArchive, column_decimal
from clausula.analytics.reference_factors import daily_factors
from clausula.domain.live_market import Bar, InstrumentRef, Observation

RAW = b'synthetic daily fixture, not market data'
HASH = hashlib.sha256(RAW).hexdigest()


def bars():
    return tuple(Bar(InstrumentRef('563360.SH'), Observation('synthetic', 'sh563360', None,
        '2026-09-10T09:00:00Z', '2026-09-10T08:59:00Z', HASH),
        f'2026-09-0{i}T01:30:00Z', f'2026-09-0{i}T07:00:00Z', '1d', 'unadjusted',
        D(price), D(price), D(price), D(price), complete=True)
        for i, price in enumerate(['1', '2', '4', '8'], 1))


def test_archive_roundtrip_idempotence_and_revision(tmp_path):
    archive = QuantArchive(tmp_path / 'market')
    dataset_id = archive.publish(bars(), {HASH: RAW}, code_version='test-sha')
    assert archive.publish(bars(), {HASH: RAW}, code_version='test-sha') == dataset_id
    assert archive.read(dataset_id).bars == bars()
    revision = archive.publish(bars(), {HASH: RAW}, code_version='new-sha')
    assert revision != dataset_id and len(archive.list_datasets()) == 2
    assert not list(tmp_path.rglob('*.db'))


def test_raw_and_columnar_corruption_fail_closed(tmp_path):
    archive = QuantArchive(tmp_path)
    dataset_id = archive.publish(bars(), {HASH: RAW}, code_version='test-sha')
    raw_path = tmp_path / dataset_id / 'raw' / HASH
    raw_path.write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='raw artifact'):
        archive.read(dataset_id)
    raw_path.write_bytes(RAW)
    (tmp_path / dataset_id / 'bars.parquet').write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='columnar artifact'):
        archive.read(dataset_id)


def test_reject_bad_publish_and_exact_scale(tmp_path):
    archive = QuantArchive(tmp_path)
    for candidates in [bars() + bars()[:1], (replace(bars()[0], complete=False),)]:
        with pytest.raises(ValueError):
            archive.publish(candidates, {HASH: RAW}, code_version='test-sha')
    with pytest.raises(ValueError):
        archive.publish(bars(), {HASH: b'wrong'}, code_version='test-sha')
    with pytest.raises(ValueError):
        column_decimal(D('1.0000000000001'))
    assert column_decimal(D('1.321')) == D('1.321')
    with pytest.raises(ValueError):
        archive.read('../outside')


def test_failed_publish_is_invisible(tmp_path, monkeypatch):
    import pyarrow.parquet as pq
    archive = QuantArchive(tmp_path)
    def fail(*args, **kwargs):
        raise OSError('simulated write failure')
    monkeypatch.setattr(pq, 'write_table', fail)
    with pytest.raises(OSError):
        archive.publish(bars(), {HASH: RAW}, code_version='test-sha')
    assert archive.list_datasets() == []
    assert list(tmp_path.iterdir()) == []


def test_reference_factors_window_knowledge_and_reproduction(tmp_path):
    archive = QuantArchive(tmp_path)
    dataset = archive.read(archive.publish(bars(), {HASH: RAW}, code_version='test-sha'))
    def run(**kwargs):
        return daily_factors(dataset.bars, dataset_id=dataset.dataset_id,
                             dataset_sha256=dataset.content_sha256, code_version='test-sha',
                             lookback=2, **kwargs)
    result = run()
    assert result['rows'][0]['return_1d'] is None
    assert result['rows'][1]['momentum_2d'] is None
    assert D(result['rows'][2]['momentum_2d']) == 3
    assert D(result['rows'][2]['volatility_2d']) == 0
    assert result['rows'][2]['available_at'] == '2026-09-10T09:00:00Z'
    assert run(known_as_of='2026-09-09T00:00:00Z')['rows'] == []
    with localcontext() as context:
        context.prec = 5
        assert run() == result
    assert run() == result


def test_cli_freeze_and_factors_without_financial_store(tmp_path, monkeypatch, capsys):
    import json
    from clausula import cli
    from clausula.domain.live_market import wire
    raw_dir = tmp_path / 'raw'
    raw_dir.mkdir()
    (raw_dir / HASH).write_bytes(RAW)
    input_path = tmp_path / 'input.json'
    input_path.write_text(json.dumps(wire(bars())))
    def forbidden():
        pytest.fail('quant operation touched financial Store')
    monkeypatch.setattr(cli, 'Store', forbidden)
    root = str(tmp_path / 'archive')
    assert cli.main(['quant', 'freeze', '--root', root, '--input', str(input_path),
                     '--raw-dir', str(raw_dir), '--code-version', 'test-sha']) == 0
    dataset_id = json.loads(capsys.readouterr().out)['dataset_id']
    assert cli.main(['quant', 'factors', '--root', root, '--dataset', dataset_id,
                     '--code-version', 'test-sha', '--lookback', '2']) == 0
    result = json.loads(capsys.readouterr().out)
    assert D(result['rows'][2]['momentum_2d']) == 3


def test_overlap_uses_instants_including_fractional_seconds(tmp_path):
    first = replace(bars()[0], end='2026-09-01T07:00:00.100000Z')
    second = replace(bars()[1], start='2026-09-01T07:00:00Z')
    with pytest.raises(ValueError, match='overlapping'):
        QuantArchive(tmp_path).publish((first, second), {HASH: RAW}, code_version='test-sha')


def test_factor_reference_ignores_ambient_rounding():
    from decimal import ROUND_FLOOR
    inputs = tuple(replace(b, open=D(p), high=D(p), low=D(p), close=D(p))
                   for b, p in zip(bars(), ['1', '3', '7', '11']))
    def run():
        return daily_factors(inputs, dataset_id='synthetic', dataset_sha256=HASH,
                             code_version='test-sha', lookback=2)
    expected = run()
    with localcontext() as context:
        context.rounding = ROUND_FLOOR
        context.prec = 5
        assert run() == expected
