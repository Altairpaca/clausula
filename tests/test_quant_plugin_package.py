import importlib.util
import json
from pathlib import Path
import zipfile

import pytest

spec = importlib.util.spec_from_file_location('package_quant_plugin', 'scripts/package_quant_plugin.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_packaged_local_configuration_and_registered_app_mapping(tmp_path):
    local = module.package(tmp_path / 'local.zip', python_command='/opt/clausula/.venv/bin/python')
    with zipfile.ZipFile(local) as archive:
        server = json.loads(archive.read('.mcp.json'))['mcpServers']['clausula-quant']
        assert server['command'] == '/opt/clausula/.venv/bin/python'
        assert server['args'] == ['-m', 'clausula.api.quant_mcp']
        assert 'skills/market-research/SKILL.md' in archive.namelist()
    # Synthetic ID tests packaging only, not registration.
    chat = module.package(tmp_path / 'chat.zip', app_id='plugin_asdk_app_synthetic_test')
    with zipfile.ZipFile(chat) as archive:
        manifest = json.loads(archive.read('.codex-plugin/plugin.json'))
        assert manifest['apps'] == './.app.json'
        assert 'mcpServers' not in manifest and '.mcp.json' not in archive.namelist()
        assert json.loads(archive.read('.app.json'))['apps']['clausula-quant']['required']
    with pytest.raises(ValueError):
        module.package(tmp_path / 'invalid.zip', app_id='not-a-registered-id')
    with pytest.raises(FileExistsError):
        module.package(tmp_path / 'local.zip')


def test_package_is_reproducible(tmp_path):
    a = module.package(tmp_path / 'a.zip')
    b = module.package(tmp_path / 'b.zip')
    assert a.read_bytes() == b.read_bytes()
