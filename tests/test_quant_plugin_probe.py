import pytest

pytest.importorskip('mcp')
from scripts.probe_quant_plugin import host_environment


def test_probe_preserves_host_transport_without_forwarding_unrelated_secrets(monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.invalid:8080')
    monkeypatch.setenv('CLAUSULA_QUANT_ROOT', '/srv/quant')
    monkeypatch.setenv('UNRELATED_API_KEY', 'must-not-propagate')
    env = host_environment({})
    assert env['HTTPS_PROXY'] == 'http://proxy.invalid:8080'
    assert env['CLAUSULA_QUANT_ROOT'] == '/srv/quant'
    assert 'UNRELATED_API_KEY' not in env
    assert host_environment({'env': {'CLAUSULA_QUANT_ROOT': '/srv/other'}})['CLAUSULA_QUANT_ROOT'] == '/srv/other'
