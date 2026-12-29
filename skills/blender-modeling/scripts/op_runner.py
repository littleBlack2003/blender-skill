"""Run a validated operation plan in a disposable Blender process, never a live session."""

import hashlib
import importlib
import json
from pathlib import Path
import sys
from time import perf_counter

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from operations import quality, registry


def verdict(result):
    state = result.get('verdict', result.get('state'))
    if state in ('fail', 'error'):
        return 'fail'
    if state in ('degraded', 'unresolved', 'skipped'):
        return 'degraded'
    if result.get('ok') is False:
        return 'fail'
    return 'pass' if state == 'pass' else 'not_evaluated'


def run(out, expected):
    if not bpy.app.background:
        raise RuntimeError('Operation plans require a background process')
    data = (out / 'request.json').read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Operation plan changed after preflight')
    steps = json.loads(data)
    tools = registry()
    new = not bpy.data.filepath
    if new:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.unit_settings.system = 'METRIC'
        bpy.context.scene.unit_settings.scale_length = 1.0
    report = dict(version=1, blender=bpy.app.version_string, requested=len(steps), steps=[], model=None)
    changed = False
    try:
        for i, step in enumerate(steps):
            name = step['op']
            spec = tools[name]
            row = {'op': name, 'index': i}
            report['steps'].append(row)
            start = perf_counter()
            try:
                module = importlib.import_module('ops.' + spec['family'])
                result = module.run(name, step['args'], out)
                if not isinstance(result, dict):
                    raise TypeError(f'{name} returned a non-object')
                json.dumps(result, allow_nan=False)
                row.update(result=result, verdict=verdict(result))
                bpy.context.view_layer.update()
                changed |= spec['mutates']
            except Exception as exc:
                row.update(verdict='fail', error=f'{type(exc).__name__}: {exc}'[:2000])
                raise
            finally:
                row['elapsed_ms'] = round((perf_counter() - start) * 1000, 2)
            if row['verdict'] in ('fail', 'degraded'):
                break  # Incomplete evidence never authorizes a downstream export or merge.
        if changed and all(s['verdict'] not in ('fail', 'degraded') for s in report['steps']):
            path = out / 'model.blend'
            if path.exists() or 'FINISHED' not in bpy.ops.wm.save_as_mainfile(
                    filepath=str(path), check_existing=False, copy=True, relative_remap=True):
                raise RuntimeError('Cannot create a new model.blend')
            report['model'] = path.name
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'[:2000]
        raise
    finally:
        report['skipped'] = len(steps) - len(report['steps'])
        report['verdict'] = 'fail' if 'error' in report else quality([s['verdict'] for s in report['steps']])
        with (out / 'operations.json').open('x', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)


if __name__ == '__main__':
    directory, digest = sys.argv[sys.argv.index('--') + 1:]
    run(Path(directory).resolve(), digest)
