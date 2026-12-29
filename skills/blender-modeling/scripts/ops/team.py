"""Offline handoff of evaluated, geometry-only modules between trusted Blender jobs."""

from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

import bpy


SPECS = {
    'team_publish': {
        'summary': 'Freeze named meshes as an editable module and publish a hashed handoff.',
        'example': {'module_id': 'base', 'spec': 'fixture', 'revision': 'r2', 'objects': ['Cube'],
                    'transform': {'translation': [2, 0, 0]}},
        'mutates': False, 'inputs': {},
    },
    'team_merge': {
        'summary': 'Verify pinned module handoffs and assemble owned mesh collections atomically.',
        'example': {'spec': 'fixture', 'revision': 'r2', 'sources': ['base/part.blend'],
                    'manifests': ['base/manifest.json'],
                    'pins': {'base': '0000000000000000000000000000000000000000000000000000000000000000'}},
        'mutates': True, 'inputs': {'sources': ['.blend'], 'manifests': ['.json']},
    },
}

_FORMAT = 'team-v1'
_LEDGER = 'team_ledger'


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _token(value, label):
    _require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,31}', value),
             f'Invalid {label}: expected a short identifier')
    return value


def _spec(args):
    return {'format': _FORMAT, 'spec': _token(args.get('spec'), 'spec'),
            'revision': _token(args.get('revision'), 'revision'),
            'unit_scale': bpy.context.scene.unit_settings.scale_length}


def _number(x):
    return type(x) in (float, int) and -1e12 <= x <= 1e12


def _contract(args):
    module = _token(args.get('module_id'), 'module_id')
    names = args.get('objects')
    _require(isinstance(names, list) and names, 'Expected a nonempty objects list')
    for name in names:
        _require(isinstance(name, str) and re.fullmatch(r'[\w .-]+', name) and name.strip(' .')
                 and len(f'TEAM::{module}::{name}'.encode()) <= 63, f'{module}: invalid or long object name')
    _require(len(set(names)) == len(names), f'{module}: duplicate object')
    t = args.get('transform', {})
    _require(isinstance(t, dict) and t.keys() <= {'translation', 'rotation_deg', 'scale'}, 'Invalid transform')
    transform = {'translation': [0, 0, 0], 'rotation_deg': [0, 0, 0], 'scale': 1, **t}
    for key in ('translation', 'rotation_deg'):
        v = transform[key]
        _require(isinstance(v, list) and len(v) == 3 and all(map(_number, v)), f'Invalid {key}')
    _require(_number(transform['scale']) and transform['scale'] > 0, 'Expected positive uniform scale')
    asset = args.get('asset', {})
    _require(isinstance(asset, dict), 'Expected asset metadata map')
    for key, value in asset.items():
        _token(key, 'asset key')
        _token(value, 'asset value')
    return dict(_spec(args), module_id=module, objects=names, transform=transform, asset=asset)


def _names(contract):
    return [f"TEAM::{contract['module_id']}::{name}" for name in contract['objects']]


def _remove_new(before):
    # No global orphan purge: even unused IDs may belong to the caller.
    added = bpy.data.user_map().keys() - before
    if added:
        bpy.data.batch_remove(ids=list(added))


def _freeze(obj, name, graph, binding):
    evaluated = obj.evaluated_get(graph)
    source = evaluated.data
    _require(source.polygons, f'{obj.name}: no evaluated faces')
    # Rebuild rather than copy: do not carry drivers, materials, ID pointers or custom properties.
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([v.co[:] for v in source.vertices], [e.vertices[:] for e in source.edges],
                     [p.vertices[:] for p in source.polygons])
    mesh.transform(evaluated.matrix_world)
    if evaluated.matrix_world.to_3x3().determinant() < 0:
        mesh.flip_normals()
    _require(all(math.isfinite(x) for v in mesh.vertices for x in v.co) and not mesh.validate(),
             f'{obj.name}: invalid geometry')
    mesh['team_contract'] = binding
    frozen = bpy.data.objects.new(name, mesh)
    _require(frozen.name == mesh.name == name, f'Publish name collision: {name}')
    return frozen


@contextmanager
def _new_file(path):
    # Acquire exclusively; remove only our own file on a failed write/close.
    stream = path.open('xb')
    try:
        with stream:
            yield stream
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _write_new(path, data):
    with _new_file(path) as stream:
        stream.write(_json(data).encode())


def _publish(args, out):
    _require(args.keys() <= {'module_id', 'spec', 'revision', 'objects', 'transform', 'asset'},
             'Unknown team_publish arguments')
    contract = _contract(args)
    objects = []
    for name in contract['objects']:
        obj = bpy.context.view_layer.objects.get(name)
        _require(obj and obj.type == 'MESH', f'{name}: expected active view layer mesh')
        objects.append(obj)
    graph = bpy.context.evaluated_depsgraph_get()
    before = set(bpy.data.user_map())
    part = out / 'part.blend'
    try:
        scene = bpy.data.scenes.new('TEAM::' + contract['module_id'])
        scene.unit_settings.scale_length = contract['unit_scale']
        binding = _digest(contract)
        for obj, name in zip(objects, _names(contract)):
            scene.collection.objects.link(_freeze(obj, name, graph, binding))
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            staged = Path(tmp) / 'part.blend'
            bpy.data.libraries.write(str(staged), {scene})
            manifest = dict(contract, sha256=_sha256(staged))
            with _new_file(part) as dst, staged.open('rb') as src:
                shutil.copyfileobj(src, dst)
            try:
                _write_new(out / 'manifest.json', manifest)
            except Exception:
                part.unlink()
                raise
    finally:
        _remove_new(before)
    return {'manifest': manifest, 'manifest_sha256': _digest(manifest),
            'source': 'part.blend', 'declaration': 'manifest.json'}


def _paths(args, key, suffix):
    items = args.get(key)
    _require(isinstance(items, list) and items, f'Expected nonempty {key} list')
    paths = []
    for item in items:
        _require(isinstance(item, str), f'Invalid {key} path')
        path = Path(item)
        _require(path.is_absolute() and path.suffix.lower() == suffix and path.is_file(),
                 f'Expected resolved {suffix} input')
        paths.append(path)
    _require(len(set(paths)) == len(paths), f'Duplicate {key}')
    return paths


def _plan(args, ledger):
    sources = _paths(args, 'sources', '.blend')
    manifests = _paths(args, 'manifests', '.json')
    pins = args.get('pins')
    _require(isinstance(pins, dict) and len(sources) == len(manifests) == len(pins),
             'Incomplete batch: need one source, manifest and pin per module')
    reserved = {item.name for group in (bpy.data.objects, bpy.data.meshes, bpy.data.collections)
                for item in group}
    plan = {}
    for index, (source, path) in enumerate(zip(sources, manifests)):
        raw = path.read_bytes()
        manifest = json.loads(raw)
        _require(isinstance(manifest, dict), f'Invalid manifest {index}')
        module = _token(manifest.get('module_id'), 'module_id')
        pin = hashlib.sha256(raw).hexdigest()
        _require(pins.get(module) == pin, f'{module}: manifest pin mismatch')
        _require(module not in ledger['modules'], f'{module}: duplicate ownership')
        contract = _contract(manifest)
        _require(_json(contract) == _json({k: v for k, v in manifest.items() if k != 'sha256'}),
                 f'{module}: incompatible format, units or metadata')
        _require(all(contract[k] == v for k, v in _spec(args).items()), f'{module}: spec/revision mismatch')
        _require(_sha256(source) == manifest.get('sha256'), f'{module}: part SHA-256 mismatch')
        prefix = 'TEAM::' + module
        _require(not any(n == prefix or n.startswith(prefix + '::') for n in reserved),
                 f'{module}: namespace collision')
        plan[module] = (source, contract)
        ledger['modules'][module] = dict(manifest, manifest_sha256=pin, collection=prefix,
                                         owned_objects=_names(contract))
    return plan


def _append(source, contract):
    module = contract['module_id']
    names = _names(contract)
    before = set(bpy.data.user_map())
    with bpy.data.libraries.load(str(source), link=False) as (src, dst):
        unexpected = [k for k in dir(src) if k not in ('version', 'objects', 'meshes', 'scenes')
                      and getattr(src, k)]
        _require(not unexpected and len(src.scenes) == 1 and sorted(src.objects) == sorted(names)
                 and sorted(src.meshes) == sorted(names), f'{module}: unexpected library contents')
        dst.meshes = names.copy()  # Never request objects, scenes, texts or other IDs.
    meshes = dst.meshes
    added = bpy.data.user_map().keys() - before
    _require(all(isinstance(item, bpy.types.Library) for item in added - set(meshes)),
             f'{module}: unexpected mesh dependencies')
    binding = _digest(contract)
    local = []
    for mesh, name in zip(meshes, names, strict=True):
        _require(mesh in added and mesh.name == name and mesh.library is None and mesh.polygons
                 and not mesh.materials and not mesh.animation_data and not mesh.shape_keys
                 and list(mesh.keys()) == ['team_contract'] and mesh['team_contract'] == binding,
                 f'{module}: invalid mesh or contract binding')
        # An appended mesh retains the absolute source as a Blender weak reference.
        local.append(mesh.copy())
    bpy.data.batch_remove(ids=list(added))
    for mesh, name in zip(local, names):
        mesh.name = name
        _require(mesh.name == name, f'Mesh collision: {name}')
    return local


def _assemble(scene, record, meshes):
    collection = bpy.data.collections.new(record['collection'])
    _require(collection.name == record['collection'], 'Collection collision')
    scene.collection.children.link(collection)
    collection['team_module'] = record['module_id']
    transform = record['transform']
    for mesh in meshes:
        obj = bpy.data.objects.new(mesh.name, mesh)
        _require(obj.name == mesh.name, 'Object collision')
        obj['team_module'] = record['module_id']
        obj.location = transform['translation']
        obj.rotation_euler = tuple(map(math.radians, transform['rotation_deg']))
        obj.scale = (transform['scale'],) * 3
        collection.objects.link(obj)


def _merge(args, out):
    _require(args.keys() <= {'spec', 'revision', 'sources', 'manifests', 'pins'}, 'Unknown team_merge arguments')
    scene = bpy.context.scene
    spec = _spec(args)
    old = scene.get(_LEDGER)
    ledger = json.loads(old) if old is not None else dict(spec, modules={})
    _require(isinstance(ledger, dict) and isinstance(ledger.get('modules'), dict)
             and all(ledger.get(k) == v for k, v in spec.items()), 'Scene ledger or spec/revision mismatch')
    plan = _plan(args, ledger)
    before = set(bpy.data.user_map())
    try:
        staged = {key: _append(*pair) for key, pair in plan.items()}
        for key, meshes in staged.items():
            _assemble(scene, ledger['modules'][key], meshes)
        bpy.context.view_layer.update()
        scene[_LEDGER] = _json(ledger)
        _write_new(out / 'merge.json', ledger)
    except Exception:
        if old is not None:
            scene[_LEDGER] = old
        elif _LEDGER in scene:
            del scene[_LEDGER]
        _remove_new(before)
        raise
    return {'added': list(plan), 'ledger': ledger}


def run(op: str, args: dict, out: Path) -> dict:
    _require(bpy.app.background and bpy.context.mode == 'OBJECT', 'Requires background Object Mode')
    if op == 'team_publish':
        return _publish(args, out)
    if op == 'team_merge':
        return _merge(args, out)
    raise ValueError(f'Unknown team operation: {op}')
