"""Host-side catalog and input checks shared by CLI and MCP. No Blender imports."""

import ast
from functools import lru_cache
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FAMILIES = ('geometry', 'vision', 'assembly', 'animation', 'team', 'upstream')
MAX_PLAN = 512 * 1024

# Top-level JSON contracts; Blender validates ranges, nested rows and scene constraints.
REQUIRED = {
    'geo_box': 'name size_mm', 'geo_cylinder': 'name radius_mm depth_mm',
    'geo_sphere': 'name radius_mm', 'geo_loft': 'name sections_mm',
    'geo_sweep': 'name path_mm radius_mm', 'geo_array': 'target count offset_mm',
    'geo_boolean': 'target cutter', 'geo_bevel': 'target width_mm',
    'geo_material': 'target name color', 'geo_export': 'format',
    'image_calibrate': 'image a b known_mm', 'image_measure': 'image a',
    'image_crop': 'image box', 'image_profile': 'image', 'image_compare': 'image reference',
    'assembly_scan': '', 'assembly_gate': 'root expected', 'mesh_audit': '',
    'animate_turntable': 'object start end', 'animate_keyframes': 'object keyframes',
    'animate_report': 'object frames', 'animate_render': 'frames',
    'team_publish': 'module_id spec revision objects', 'team_merge': 'spec revision sources manifests pins',
    'upstream_call': 'name',
}
_SIZES = dict(sizes_mm='object', size_tolerance_mm='number')
_INTERFACES = dict(_SIZES, expected='array', root='string', tolerance_mm='number')
OPTIONAL = {
    'image_measure': dict(mm_per_px='number'), 'image_profile': dict(threshold='integer'),
    'image_compare': dict(threshold='integer', reference_mode='string', reference_threshold='integer', min_iou='number'),
    'assembly_scan': _INTERFACES, 'assembly_gate': _INTERFACES, 'mesh_audit': _SIZES,
    'animate_keyframes': dict(interpolation='string'),
    'animate_render': dict(object='string', mp4='boolean', fps='integer'), 'team_publish': dict(asset='object'),
}
TYPES = {'boolean': (bool,), 'integer': (int,), 'number': (float, int),
         'array': (list,), 'object': (dict,), 'string': (str,)}


def schema(name, example):
    fields = {key: next(t for t, types in TYPES.items() if type(value) in types)
              for key, value in example.items()}
    for key in ('radius_mm', 'depth_mm', 'width_mm', 'known_mm', 'degrees'):
        if key in fields:
            fields[key] = 'number'
    fields.update(OPTIONAL.get(name, {}))
    return dict(type='object', additionalProperties=False, required=REQUIRED[name].split(),
                properties={k: dict(type=v) for k, v in fields.items()})


@lru_cache(maxsize=1)
def registry():
    # Extract only literal tool descriptions. Host Python never imports bpy or runs an op.
    tools = {}
    for family in FAMILIES:
        path = ROOT / 'ops' / (family + '.py')
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        assignments = [n.value for n in tree.body if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == 'SPECS' for t in n.targets)]
        if len(assignments) != 1:
            raise ValueError(f'Expected one literal SPECS in {family}')
        for name, spec in ast.literal_eval(assignments[0]).items():
            if name in tools or not name.isidentifier() or not {'summary', 'example', 'mutates'} <= spec.keys():
                raise ValueError(f'Invalid or duplicate operation {name}')
            tools[name] = dict(spec, family=family, requires_scripts=family == 'upstream',
                               schema=schema(name, spec['example']))
    return tools


def catalog(args, allow_scripts=False):
    unknown = args.keys() - {'family', 'name', 'offset', 'limit', 'upstream'}
    if unknown:
        raise ValueError(f'Unknown catalog fields: {sorted(unknown)}')
    family, name = args.get('family'), args.get('name')
    offset, limit = args.get('offset', 0), args.get('limit', 50)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError('Use offset >= 0 and limit 1..50')
    upstream = args.get('upstream', False)
    if type(upstream) is not bool or any(x is not None and not isinstance(x, str) for x in (family, name)):
        raise ValueError('Use boolean upstream and string family/name')
    if upstream:
        from ops.upstream import catalog as upstream_catalog
        entries = upstream_catalog()
        # This is reference evidence, never a claim about the user's installed Blender.
        history = json.loads((ROOT.parent / 'references/upstream-coverage.json').read_bytes())
        levels = {op: label for label in ('measured_example', 'smoke_example', 'help_response')
                  for op in history[label]}
        for entry in entries:
            entry['evidence'] = levels.get(entry['name'], 'route_only') if entry['supported'] else 'host_only'
    else:
        entries = [dict(name=k, **v) for k, v in registry().items()]
    filtered = [v for v in entries if (not family or v['family'] == family) and (not name or v['name'] == name)]
    if not filtered:
        raise ValueError('No matching operation; check family/name and upstream flag')
    page = filtered[offset:offset + limit]
    if not (family or name):
        fields = ('name', 'family', 'summary', 'requires_scripts', 'supported', 'evidence')
        page = [{k: v[k] for k in fields if k in v} for v in page]
    result = dict(upstream=upstream, allow_scripts=allow_scripts, total=len(filtered),
                  families=sorted({e['family'] for e in entries}), operations=page,
                  next_offset=offset + limit if offset + limit < len(filtered) else None)
    if upstream:
        result['reference_blender'] = history['blender']
    return result


def resolve_input(root, value, extensions):
    if not isinstance(value, str) or not value or Path(value).anchor or ':' in value or '..' in Path(value).parts:
        raise ValueError('Expected workspace-relative file name')
    path = (root / value).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in extensions:
        raise ValueError(f'Expected file within workspace with suffix in {extensions}')
    return str(path)


def prepare(root, name, args, allow_scripts=False):
    """Resolve all external inputs before launching Blender. No nested plans or arbitrary imports."""
    if not isinstance(args, dict):
        raise ValueError('args must be an object')
    if name == 'pipeline':
        if set(args) != {'steps'}:
            raise ValueError('pipeline expects only steps')
        steps = args['steps']
    else:
        steps = [{'op': name, 'args': args}]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 32:
        raise ValueError('Use 1..32 steps per pipeline')
    checked = []
    for step in steps:
        if not isinstance(step, dict) or set(step) - {'op', 'args'} or not isinstance(step.get('op'), str):
            raise ValueError('Each step must contain op and optional args')
        op, params = step['op'], step.get('args', {})
        spec = registry().get(op)
        if spec is None or not isinstance(params, dict):
            raise ValueError(f'Unknown op or invalid args for {op}; query catalog')
        if spec['requires_scripts'] and not allow_scripts:
            raise PermissionError('The upstream adapter requires explicit --allow-scripts; use native ops by default')
        contract = spec['schema']
        fields = contract['properties']
        missing = set(contract['required']) - params.keys()
        unexpected = params.keys() - fields.keys()
        if missing or unexpected:
            raise ValueError(f'{op}: missing {sorted(missing)}, unexpected {sorted(unexpected)}')
        for field, value in params.items():
            kind = fields[field]['type']
            if type(value) not in TYPES[kind]:
                raise ValueError(f'{op}.{field} must be {kind}')
        resolved = params.copy()
        for key, suffixes in spec.get('inputs', {}).items():
            item = params.get(key)
            if isinstance(item, list):
                if not 1 <= len(item) <= 64:
                    raise ValueError('Specify 1..64 input files')
                resolved[key] = [resolve_input(root, v, suffixes) for v in item]
            else:
                resolved[key] = resolve_input(root, item, suffixes)
        checked.append({'op': op, 'args': resolved})
    if len(json.dumps(checked, allow_nan=False).encode()) > MAX_PLAN:
        raise ValueError('Plan exceeds 512 KiB')
    return checked


def plan(root, name, args, source=None, allow_scripts=False):
    """Return (optional .blend path, steps) pairs. Each item is a different Blender process."""
    if not isinstance(args, dict) or len(json.dumps(args, allow_nan=False).encode()) > MAX_PLAN:
        raise ValueError('Expected an arguments object of at most 512 KiB')
    if name == 'batch':
        if source is not None or set(args) != {'items'} or not isinstance(args['items'], list):
            raise ValueError('batch takes only args.items; put source inside each item')
        items = args['items']
        if not 1 <= len(items) <= 16:
            raise ValueError('Use 1..16 items per batch')
        plans = []
        for item in items:
            if not isinstance(item, dict) or set(item) - {'steps', 'source'}:
                raise ValueError('Each batch item takes steps and an optional source')
            path = resolve_input(root, item['source'], ['.blend']) if 'source' in item else None
            plans.append((path, prepare(root, 'pipeline', {'steps': item.get('steps')}, allow_scripts)))
        return plans
    return [(source, prepare(root, name, args, allow_scripts))]


def save_request(out, steps):
    # Bind the process to the exact preflighted bytes, not just a mutable filename.
    data = json.dumps(steps, allow_nan=False, ensure_ascii=False, indent=2).encode()
    with (out / 'request.json').open('xb') as f:
        f.write(data)
    return hashlib.sha256(data).hexdigest()


def read_summary(out):
    path = out / 'operations.json'
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError('Report exceeds 32 MiB; read operations.json locally')
    record = json.loads(path.read_text(encoding='utf-8'))
    if len(json.dumps(record, ensure_ascii=False).encode()) > 12000:
        for step in record['steps']:
            step.pop('result', None)
        record['truncated'] = True
        record['full_report'] = 'operations.json'
    return record


def quality(values):
    # A successful operation is not evidence of model quality.
    return next((v for v in ('fail', 'degraded', 'pass') if v in values), 'not_evaluated')


def finish(out, summary):
    """Combine independent checks and inventory the artifacts; do not hash symlinks or the log."""
    checks = [summary['verdict']]
    if summary['model']:
        inspection = json.loads((out / 'inspection.json').read_text(encoding='utf-8'))
        summary['mesh_verdict'] = inspection['verdict']
        checks.append(inspection['verdict'])
    summary['overall'] = quality(checks)
    files = []
    for path in sorted(out.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix == '.log':
            continue
        digest = hashlib.sha256()
        with path.open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                digest.update(chunk)
        files.append(dict(file=path.name, bytes=path.stat().st_size, sha256=digest.hexdigest()))
    with (out / 'artifacts.json').open('x', encoding='utf-8') as f:
        json.dump(dict(overall=summary['overall'], files=files), f, ensure_ascii=False, indent=2)
    return summary


def batch_report(out, summaries, count):
    entries = [dict(directory=f'item-{i:02d}', overall=s['overall'], model=s['model'])
               for i, s in enumerate(summaries, 1)]
    verdicts = [s['overall'] for s in summaries]
    overall = quality(verdicts)
    if overall == 'pass' and 'not_evaluated' in verdicts:
        overall = 'not_evaluated'
    report = dict(overall=overall, items=entries, skipped=count - len(summaries))
    (out / 'batch.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def exit_code(verdict):
    return {'pass': 0, 'not_evaluated': 0, 'fail': 2, 'degraded': 3}[verdict]
