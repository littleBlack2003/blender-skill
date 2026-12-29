"""Offline cooperation in separate real Blender processes, including saved-file verification."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from blender_cli import find_blender
from operations import prepare, save_request


class TeamTests(unittest.TestCase):
    @classmethod
    def blender(cls, code, source=None):
        cmd = [cls.exe, '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1']
        if source:
            cmd.append(source)
        setup = f'''
import sys, json, hashlib, unittest, bpy
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, {str(SCRIPTS)!r})
from ops.team import run
root = Path.cwd()
spec = dict(spec='fixture', revision='r2')
check = unittest.TestCase()
'''
        result = subprocess.run(cmd + ['--python-expr', setup + code], cwd=cls.root,
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    @classmethod
    def setUpClass(cls):
        cls.exe = find_blender()
        tmp = tempfile.TemporaryDirectory(prefix='team 空间 ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        pins = {}
        for module in ('base', 'cap'):
            cls.blender(f'module = {module!r}\n' + '''
out = root / module
out.mkdir()
body = bpy.data.objects['Cube']
body.name = 'Body'
body.location.x = 3
body.data['private'] = str(root)
body.data.materials.append(bpy.data.materials.new('private'))
body.modifiers.new('Round', 'BEVEL').width = 0.1
names = ['Body']
if module == 'base':
    bpy.ops.mesh.primitive_cube_add(location=(0, 5, 0))
    bpy.context.object.name = 'Tab'
    names.append('Tab')
args = dict(spec, module_id=module, objects=names, asset={'owner': module})
if module == 'cap':
    args['transform'] = dict(translation=[2, 1, 0], rotation_deg=[0, 0, 90], scale=2)
before = set(bpy.data.user_map())
result = run('team_publish', args, out)
check.assertEqual(before, set(bpy.data.user_map()))
check.assertEqual(body.data['private'], str(root))
raw = (out / 'manifest.json').read_bytes()
check.assertEqual(result['manifest_sha256'], hashlib.sha256(raw).hexdigest())
check.assertEqual(result['manifest'], json.loads(raw))
check.assertEqual(result['manifest']['sha256'], hashlib.sha256((out / 'part.blend').read_bytes()).hexdigest())
with check.assertRaises(FileExistsError):
    run('team_publish', args, out)
check.assertEqual(raw, (out / 'manifest.json').read_bytes())
''')
            folder = cls.root / module
            raw = (folder / 'manifest.json').read_bytes()
            if any(marker in raw for marker in (b'/', b'\\', b'private', cls.root.name.encode())):
                raise AssertionError('Manifest leaked private metadata')
            pins[module] = hashlib.sha256(raw).hexdigest()
        args = dict(spec='fixture', revision='r2', sources=[f'{m}/part.blend' for m in pins],
                    manifests=[f'{m}/manifest.json' for m in pins], pins=pins)
        cls.digest = save_request(cls.root, prepare(cls.root, 'team_merge', args))

    def test_merge_reopens_with_editable_owned_geometry(self):
        self.blender(f'''
import op_runner
with check.assertRaisesRegex(ValueError, 'changed after preflight'):
    op_runner.run(root, '0' * 64)
check.assertFalse((root / 'model.blend').exists())
op_runner.run(root, {self.digest!r})
''')
        report = json.loads((self.root / 'operations.json').read_text(encoding='utf-8'))
        self.assertEqual(report['steps'][0]['result']['added'], ['base', 'cap'])
        self.blender('''
scene = bpy.context.scene
ledger = json.loads(scene['team_ledger'])
check.assertEqual(ledger, json.loads((root / 'merge.json').read_bytes()))
check.assertEqual(len(scene.objects), 3)
for module, record in ledger['modules'].items():
    group = scene.collection.children['TEAM::' + module]
    check.assertEqual(set(group.objects.keys()), set(record['owned_objects']))
    check.assertEqual(record['asset']['owner'], module)
    for obj in group.objects:
        check.assertEqual(obj['team_module'], module)
        check.assertEqual(obj.type, 'MESH')
        check.assertFalse(obj.modifiers or obj.data.materials or obj.data.library or obj.data.library_weak_reference)
        check.assertNotIn('private', obj.data)
cap = scene.objects['TEAM::cap::Body']
check.assertGreater(len(cap.data.vertices), 8)
points = [cap.matrix_world @ v.co for v in cap.data.vertices]
for axis, target in enumerate((2, 7, 0)):
    check.assertAlmostEqual(sum(v[axis] for v in points) / len(points), target, places=4)
cap.data.vertices[0].co.x += 1
args = json.loads((root / 'request.json').read_bytes())[0]['args']
with check.assertRaisesRegex(ValueError, 'duplicate ownership'):
    run('team_merge', args, root)
with check.assertRaisesRegex(ValueError, 'Scene ledger'):
    run('team_merge', dict(args, revision='r3'), root)
''', self.root / 'model.blend')

    def test_invalid_partial_tampered_and_rollback(self):
        self.blender('''
args = json.loads((root / 'request.json').read_bytes())[0]['args']
out = root / 'rejected'
out.mkdir()
scene = bpy.context.scene

def reject(pattern, **changes):
    before = set(bpy.data.user_map())
    old = scene.get('team_ledger')
    with check.assertRaisesRegex((ValueError, FileExistsError), pattern):
        run('team_merge', dict(args, **changes), out)
    bpy.context.view_layer.update()
    check.assertEqual(set(bpy.data.user_map()), before)
    check.assertEqual(scene.get('team_ledger'), old)

reject('Incomplete batch', sources=args['sources'][:1])
reject('spec/revision', revision='r1')
reject('manifest pin', pins=dict(args['pins'], cap='0'*64))
reject('part SHA-256', sources=args['sources'][::-1])
reject('Duplicate sources', sources=args['sources'][:1]*2)
scene.unit_settings.scale_length = 0.001
reject('units')
scene.unit_settings.scale_length = 1
obj = scene.objects['Cube']
obj.name = 'TEAM::cap::Unrelated'
reject('namespace collision')
obj.name = 'Cube'
# Even if the altered second manifest is independently re-pinned, the embedded
# binding must fail *after* the first library was appended and leave no new IDs.
changed = json.loads(Path(args['manifests'][1]).read_bytes())
changed['transform']['scale'] = 4
bad = out / 'changed.json'
bad.write_text(json.dumps(changed), encoding='utf-8')
reject('contract binding', manifests=[args['manifests'][0], str(bad)],
       pins=dict(args['pins'], cap=hashlib.sha256(bad.read_bytes()).hexdigest()))
# Matching hashes do not authorize an arbitrary scene with cameras, lights, etc.
foreign = out / 'foreign.blend'
bpy.data.libraries.write(str(foreign), {scene})
changed['sha256'] = hashlib.sha256(foreign.read_bytes()).hexdigest()
bad.write_text(json.dumps(changed), encoding='utf-8')
reject('library contents', sources=[args['sources'][0], str(foreign)],
       manifests=[args['manifests'][0], str(bad)],
       pins=dict(args['pins'], cap=hashlib.sha256(bad.read_bytes()).hexdigest()))
check.assertFalse((out / 'merge.json').exists())

def single(i, module):
    return dict(spec, sources=[args['sources'][i]], manifests=[args['manifests'][i]],
                pins={module: args['pins'][module]})

# Append to an earlier assembly; force failure after linking and setting its new ledger.
first = out / 'first'
first.mkdir()
run('team_merge', single(0, 'base'), first)
ledger = out / 'merge.json'
ledger.write_text('keep')
reject('merge.json', **single(1, 'cap'))
check.assertEqual(ledger.read_text(), 'keep')
ledger.unlink()
result = run('team_merge', single(1, 'cap'), out)
check.assertEqual(result['added'], ['cap'])
check.assertEqual(set(result['ledger']['modules']), {'base', 'cap'})
check.assertEqual(scene.objects['Cube'], obj)
''')

    def test_invalid_publish_never_leaves_a_part(self):
        self.blender('''
out = root / 'invalid'
out.mkdir()
args = dict(spec, module_id='new', objects=['Cube'])
for changes in (dict(objects=['Camera']), dict(objects=['Cube', 'Cube']), dict(objects=['Absent']),
                dict(module_id='../bad'), dict(asset={'path': str(root)}), dict(transform={'scale': 0})):
    with check.assertRaises(ValueError):
        run('team_publish', dict(args, **changes), out)
check.assertFalse(list(out.iterdir()))
(out / 'manifest.json').write_text('existing')
with check.assertRaises(FileExistsError):
    run('team_publish', args, out)
check.assertFalse((out / 'part.blend').exists())
check.assertEqual((out / 'manifest.json').read_text(), 'existing')
''')


if __name__ == '__main__':
    unittest.main()
