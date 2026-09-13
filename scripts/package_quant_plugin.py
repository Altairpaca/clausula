"""Build a portable plugin ZIP for a local runtime or a registered Chat connection.

No credentials are included. A supplied app ID is a mapping, not registration.
"""
import argparse
import json
from pathlib import Path
import re
import zipfile


def package(output: Path, *, app_id: str | None = None, python_command: str = 'python'):
    root = Path(__file__).resolve().parents[1] / 'plugins' / 'clausula-quant'
    if app_id is not None and not re.fullmatch(r'plugin_asdk_app[_a-zA-Z0-9]+', app_id):
        raise ValueError('use the actual plugin_asdk_app technical ID from ChatGPT registration')
    files = {str(path.relative_to(root)): path.read_bytes() for path in root.rglob('*') if path.is_file()}
    manifest_path = '.codex-plugin/plugin.json'
    manifest = json.loads(files[manifest_path])
    if app_id:
        manifest.pop('mcpServers', None)
        manifest['apps'] = './.app.json'
        files.pop('.mcp.json', None)
        files['.app.json'] = json.dumps({'apps': {'clausula-quant': {'id': app_id, 'required': True}}}, indent=2).encode()
    else:
        files['.mcp.json'] = json.dumps({'mcpServers': {'clausula-quant': {
            'command': python_command, 'args': ['-m', 'clausula.api.quant_mcp']}}}, indent=2).encode()
    files[manifest_path] = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--app-id')
    parser.add_argument('--python-command', default='python')
    args = parser.parse_args()
    print(package(args.output, app_id=args.app_id, python_command=args.python_command))


if __name__ == '__main__':
    main()
