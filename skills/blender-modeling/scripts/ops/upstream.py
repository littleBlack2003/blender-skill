"""Trusted, offline access to the vendored Blender runtime's public catalog."""

import json
from pathlib import Path
import sys


SPECS = {
    'upstream_call': {
        'summary': 'Run a trusted upstream catalog operation in Blender (requires --allow-scripts).',
        'example': {'name': 'audit_mesh', 'params': {}},
        'mutates': True,
    },
}

_VENDOR = Path(__file__).resolve().parents[1] / 'vendor'


def catalog() -> list[dict]:
    """Read data only. Supported means routable, not tested or safe to execute."""
    families = json.loads((_VENDOR / 'catalog.json').read_text(encoding='utf-8'))['families']
    ops = json.loads((_VENDOR / 'ops.json').read_text(encoding='utf-8'))['ops']
    # full_name alone is not unique: contract and montage both declare 'help'.
    routes = {(r['address'], r['full_name']): r for r in ops if r['catalog']}
    aliases = {(r['address'], r['full_name']): r['target'] for r in ops if r['kind'] == 'alias-target'}
    result = []
    for family in families:
        address = family.get('addr')
        for key in family['opOrder']:
            full_name = family['prefix'] + key
            name = 'montage_help' if (family['f'], key) == ('montage', 'help') else full_name
            entry = {'name': name, 'family': family['f'], 'supported': False, 'requires_scripts': True}
            if name != full_name:
                entry['catalog_name'] = full_name
            result.append(entry)
            if key in family.get('hostOps', {}):
                entry['reason'] = 'Requires the upstream host, not available offline'
                continue
            target = family.get('aliases', {}).get(key, full_name)
            # render_status has an alias-target row, not a callable 'status' key.
            target = aliases.get((address, target), target)
            row = routes.get((address, target))
            if not row:
                entry['reason'] = 'No public Python route in ops.json'
                continue
            entry.update(supported=True, address=address, op=row['op'], kind=row['kind'],
                         signature=row['signature'])
            if full_name != target:
                entry['alias_of'] = target
    return result


def _boot(out: Path):
    """Install the offline kernel and point its path helpers at this job."""
    import bpy  # noqa: F401 - do not bootstrap in the host interpreter

    root = str(_VENDOR)
    if root not in sys.path:
        sys.path.insert(0, root)
    import dsh_blender_runtime
    if Path(dsh_blender_runtime.__file__).resolve().parent != _VENDOR / 'dsh_blender_runtime':
        raise RuntimeError('Another dsh_blender_runtime is loaded; start a fresh Blender process')
    from dsh_blender_runtime.kernel import dispatch, offline_bootstrap, paths

    kernel = offline_bootstrap.boot(runtime_dir=root)['K']
    host = {'win32': 'windows', 'darwin': 'macos'}.get(sys.platform, 'linux')
    paths.install(kernel, env={'os': host}, out_dir=str(out.resolve()), runtime_dir=root)
    return dispatch


def run(op: str, args: dict, out: Path) -> dict:
    """Dispatch exactly once. Keep upstream payloads, including negative verdicts."""
    if op != 'upstream_call':
        raise ValueError(f'Unknown operation: {op}')
    if not isinstance(args, dict) or args.keys() - {'name', 'params'}:
        raise ValueError('Expected an object with name and optional params')
    name = args.get('name')
    params = args.get('params', {})
    if not isinstance(name, str) or not name:
        raise ValueError('name must be a non-empty catalog operation name')
    if not isinstance(params, dict):
        raise ValueError('params must be a JSON object')
    row = next((item for item in catalog() if item['name'] == name), None)
    if row is None:
        raise ValueError(f'Unknown upstream catalog operation: {name}')
    if not row['supported']:
        raise ValueError(f"{name}: {row['reason']}")

    # The public lock API takes one args object rather than keyword arguments.
    if row['address'] == 'render.qc_render' and row['op'] == 'lock':
        params = {'args': params}
    # Some dispatch-only modules silently discard a dict. The kernel accepts
    # JSON text for both branches and unpacks it for direct API calls.
    payload = json.dumps(params, allow_nan=False)
    dispatch = _boot(out)
    result = dispatch.dispatch(row['address'], row['op'], payload)
    return json.loads(json.dumps(result, allow_nan=False, default=str))
