"""Probe catalog routes, help and fixed local examples in a disposable Blender process."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'


def probe(out):
    import bpy
    from ops import upstream

    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Expected a fresh background process with no input file')
    dispatch = upstream._boot(out)
    from dsh_blender_runtime.generated import registry

    rows = upstream.catalog()
    routes = [r for r in rows if r['supported']]
    addresses = sorted({r['address'] for r in routes})
    report = {
        'blender': bpy.app.version_string, 'entries': len(rows), 'addressable': len(routes),
        'host_only': [r['name'] for r in rows if not r['supported']],
        'imported': [], 'resolved': 0, 'help': {}, 'examples': {}, 'errors': {},
    }
    errors = report['errors']
    for address in addresses:
        try:
            table = dispatch.api_for(address)
        except Exception as exc:
            errors[address] = str(exc)
            continue
        report['imported'].append(address)
        for row in routes:
            if row['address'] != address:
                continue
            key = row['op']
            if row['kind'] == 'dispatch':
                resolved = key in registry.DISPATCH.get(address, {}) and callable(table.get('dispatch'))
            else:
                resolved = callable(table.get(key))
            if resolved:
                report['resolved'] += 1
            else:
                errors[row['name']] = f'Unresolved {address}:{key}'

    def call(name, /, **params):
        try:
            result = upstream.run('upstream_call', {'name': name, 'params': params}, out)
            if not result or result.get('ok') is False or result.get('error'):
                errors[name] = str(result)[:500]
                return {}
            return result
        except Exception as exc:
            errors[name] = f'{type(exc).__name__}: {exc}'
            return {}

    for row in routes:
        if row['op'] == 'help' and call(row['name']):
            report['help'][row['family']] = row['name']

    examples = report['examples']
    cube = call('audit_mesh')
    examples['audit_mesh'] = cube.get('totals')
    if not cube.get('clean') or cube.get('totals', {}).get('tris') != 12:
        errors.setdefault('audit_mesh', 'Expected a clean factory cube with 12 triangles')
    for name, key in [('uv_stats', 'objects'), ('sculpt_scan', 'objects'), ('material_scan', 'materials')]:
        records = call(name, objects=['Cube']).get(key, [])
        examples[name] = [item['name'] for item in records]
        if not records:
            errors.setdefault(name, 'No records for factory cube')
    examples['qc_render_catalog'] = call('qc_render_catalog').get('default_views')
    if not examples['qc_render_catalog']:
        errors.setdefault('qc_render_catalog', 'No default views returned')
    status = call('render_status')
    examples['render_status'] = status.get('action')
    if status and (status.get('action') != 'status' or Path(status.get('lock_dir', '')) != out):
        errors['render_status'] = 'Expected a lock status check in the temporary directory'

    # Exercise both direct and dispatch-only geometry with non-default arguments.
    call('shape_revolve', name='ProbeTurned', segments=16,
         profile=[[0, 0], [10, 0], [10, 25], [0, 25]])
    call('vehicle_loft', name='ProbeLoft', subsurf=0, section_pts=12,
         stations=[{'x_mm': x, 'z_top_mm': 20, 'z_bottom_mm': 0, 'half_w_mm': 10}
                   for x in (0, 20, 40, 60)])
    for op, name in [('shape_revolve', 'ProbeTurned'), ('vehicle_loft', 'ProbeLoft')]:
        obj = bpy.data.objects.get(name)
        if obj is None or obj.type != 'MESH' or not obj.data.polygons:
            errors.setdefault(op, f'Expected mesh {name}')
        else:
            examples[op] = {'vertices': len(obj.data.vertices), 'faces': len(obj.data.polygons)}
    audit = call('audit_mesh', objects=['ProbeTurned'], summary_only=True)
    examples['turned_audit'] = audit.get('totals')
    if not audit.get('clean') or [o['name'] for o in audit.get('objects', [])] != ['ProbeTurned']:
        errors.setdefault('turned_audit', 'Expected a clean audit of ProbeTurned')
    return report


def launch():
    from blender_cli import find_blender

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', help='Blender executable (defaults to BLENDER_BIN or discovery)')
    exe = find_blender(parser.parse_args().blender)
    with tempfile.TemporaryDirectory(prefix='upstream-probe-') as tmp:
        out = Path(tmp).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith(('DSH_', 'BLENDER_USER_'))}
        for key in ('TMP', 'TEMP', 'TMPDIR', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
                    'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'BLENDER_USER_RESOURCES'):
            env[key] = str(out)
        cmd = [exe, '--background', '--factory-startup', '--disable-autoexec', '--offline-mode',
               '--python-exit-code', '1', '--python', Path(__file__).resolve(), '--', out]
        child = subprocess.run(cmd, env=env, cwd=out, capture_output=True, timeout=120)
        path = out / 'report.json'
        if child.returncode or not path.is_file():
            sys.exit((child.stdout + child.stderr).decode('utf-8', errors='replace'))
        result = json.loads(path.read_text(encoding='utf-8'))
    print(json.dumps(result, indent=2))
    return int(bool(result['errors']))


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SCRIPTS))
    if 'bpy' in sys.modules:
        directory = Path(sys.argv[sys.argv.index('--') + 1])
        (directory / 'report.json').write_text(json.dumps(probe(directory)), encoding='utf-8')
    else:
        sys.exit(launch())
