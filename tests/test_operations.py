"""Cross-family contracts and real CLI workflows, including rejected evidence."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills/blender-modeling/scripts'
sys.path.insert(0, str(SCRIPTS))
import operations


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


class OperationsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='op jobs ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def cli(self, directory, op, args, expected=0):
        path = self.root / (directory + '.json')
        path.write_text(json.dumps(args), encoding='utf-8')
        result = subprocess.run([sys.executable, SCRIPTS / 'blender_cli.py', 'op', op, '--args-file', path,
                                 '--out', directory], cwd=self.root, capture_output=True, timeout=150)
        self.assertEqual(result.returncode, expected, (result.stdout[-1000:], result.stderr[-1000:]))
        return self.root / directory

    def test_contracts_and_preflight(self):
        registry = operations.registry()
        self.assertEqual(len(registry), 25)
        self.assertEqual(registry.keys(), operations.REQUIRED.keys())
        for name, spec in registry.items():
            for field in spec.get('inputs', {}):
                values = spec['example'][field]
                for value in values if isinstance(values, list) else [values]:
                    path = self.root / value
                    path.parent.mkdir(exist_ok=True)
                    path.touch()
            plan = operations.plan(self.root, name, spec['example'], allow_scripts=True)
            self.assertEqual(plan[0][1][0]['op'], name)
        self.assertEqual(operations.catalog({'limit': 3})['next_offset'], 3)
        self.assertEqual(operations.catalog({'upstream': True})['total'], 239)
        for op, args in [('catalog', {'upstream': 'false'}), ('catalog', {'limit': True}),
                         ('geo_box', {'size_mm': [1, 2, 3], 'name': 'X', 'extra': 1}),
                         ('geo_sphere', {'name': 'X', 'radius_mm': True}),
                         ('image_profile', {'image': '../front.png'}),
                         ('team_merge', dict(registry['team_merge']['example'], sources=['../part.blend'])),
                         ('batch', {'items': [{'steps': [{'op': 'mesh_audit'}]}] * 17}),
                         ('pipeline', {'steps': [{'op': 'mesh_audit'}] * 33}),
                         ('pipeline', {'steps': [{'op': 'upstream_call'}]}),
                         ('pipeline', {'steps': [{'op': 'batch'}]}),
                         ('geo_box', {'name': 'X' * operations.MAX_PLAN})]:
            with self.subTest(op=op), self.assertRaises((ValueError, PermissionError)):
                if op == 'catalog':
                    operations.catalog(args)
                else:
                    operations.plan(self.root, op, args)

    def test_upstream_evidence_does_not_imply_permission(self):
        rows = {}
        offset = 0
        while offset is not None:
            page = operations.catalog({'upstream': True, 'offset': offset})
            self.assertFalse(page['allow_scripts'])
            self.assertEqual(page['reference_blender'], '5.0.0')
            rows.update({r['name']: r['evidence'] for r in page['operations']})
            offset = page['next_offset']
        self.assertEqual(len(rows), 239)
        self.assertEqual(rows['vehicle_loft'], 'measured_example')
        self.assertEqual(rows['audit_help'], 'help_response')
        self.assertEqual(rows['gui_open'], 'route_only')
        self.assertEqual(rows['render_status'], 'smoke_example')
        self.assertEqual(rows['shape_search'], 'host_only')
        with self.assertRaises(PermissionError):
            operations.prepare(self.root, 'upstream_call', {'name': 'vehicle_loft'})

    def test_failed_gate_and_degraded_stop_before_export(self):
        recipe = read(ROOT / 'examples/fixture.json')
        for code, scoped in ((2, 'Base'), (3, 'Absent')):
            audit = {'op': 'mesh_audit', 'args': {'objects': [scoped], 'sizes_mm': {scoped: [1, 1, 1]}}}
            out = self.cli('bad' + str(code), 'pipeline', {'steps': [recipe['steps'][0], audit, recipe['steps'][-1]]}, code)
            self.assertEqual(read(out / 'operations.json')['skipped'], 1)
            self.assertFalse((out / 'model.glb').exists())
            self.assertFalse((out / 'model.blend').exists())
            self.assertEqual(read(out / 'artifacts.json')['overall'], 'fail' if code == 2 else 'degraded')

    def test_module_handoff_then_contact(self):
        batch = self.cli('parts', 'batch', read(ROOT / 'examples/modules.json'))
        self.assertEqual(read(batch / 'batch.json')['overall'], 'pass')
        merge = dict(spec='example', revision='r1', sources=[], manifests=[], pins={})
        for directory in ('item-01', 'item-02'):
            out = batch / directory
            manifest = out / 'manifest.json'
            merge['sources'].append((out / 'part.blend').relative_to(self.root).as_posix())
            merge['manifests'].append(manifest.relative_to(self.root).as_posix())
            digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
            self.assertEqual(read(out / 'operations.json')['steps'][-1]['result']['manifest_sha256'], digest)
            merge['pins'][read(manifest)['module_id']] = digest
        a, b = 'TEAM::base::Foot', 'TEAM::cap::Top'
        gate = dict(objects=[a, b], root=a, expected=[dict(a=a, b=b, kind='contact')])
        result = self.cli('merged', 'pipeline', {'steps': [{'op': 'team_merge', 'args': merge},
                                                         {'op': 'assembly_gate', 'args': gate}]})
        self.assertEqual(read(result / 'operations.json')['verdict'], 'pass')
        self.assertEqual(read(result / 'inspection.json')['verdict'], 'pass')
        for entry in read(result / 'artifacts.json')['files']:
            self.assertEqual(hashlib.sha256((result / entry['file']).read_bytes()).hexdigest(), entry['sha256'])


if __name__ == '__main__':
    unittest.main()
