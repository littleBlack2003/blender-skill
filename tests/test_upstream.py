"""Offline catalog, dispatch boundary, and a real factory Blender smoke probe."""

import ast
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'blender-modeling' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
try:
    from blender_cli import find_blender
    from ops import upstream
finally:
    sys.path.pop(0)


class UpstreamTests(unittest.TestCase):
    def test_literal_spec_and_host_catalog(self):
        tree = ast.parse(Path(upstream.__file__).read_text(encoding='utf-8'))
        specs, = [ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == 'SPECS' for t in node.targets)]
        self.assertEqual(set(specs), {'upstream_call'})
        self.assertIs(specs['upstream_call']['mutates'], True)
        self.assertEqual(specs['upstream_call']['example'], {'name': 'audit_mesh', 'params': {}})
        before = list(sys.path)
        with patch.dict(sys.modules, {'bpy': None, 'dsh_blender_runtime': None}):
            rows = upstream.catalog()
        self.assertEqual(sys.path, before)
        self.assertEqual(len(rows), 239)
        self.assertEqual(len({r['name'] for r in rows}), 239)
        self.assertEqual(len({r['family'] for r in rows}), 36)
        self.assertEqual(Counter(r.get('kind') for r in rows), {'api': 206, 'dispatch': 17, None: 16})
        self.assertEqual(Counter(r['family'] for r in rows if not r['supported']),
                         {'shape': 1, 'ext': 2, 'render_guard': 5, 'vision': 8})
        self.assertTrue(all(type(r['supported']) is bool for r in rows))
        json.dumps(rows, allow_nan=False)

    def test_public_routes_only(self):
        rows = {r['name']: r for r in upstream.catalog() if r['supported']}
        declared = json.loads((SCRIPTS / 'vendor' / 'ops.json').read_text(encoding='utf-8'))['ops']
        self.assertEqual({(r['address'], r['op']) for r in rows.values()},
                         {(r['address'], r['op']) for r in declared if r['catalog']})
        for name, address, key in [
            ('audit_mesh', 'workflow.audit', 'mesh'), ('fix_help', 'geometry.mesh_fix', 'help'),
            ('vehicle_loft', 'assembly.vehicle', 'loft'), ('gui_frame', 'render.view', 'frame'),
            ('help', 'workflow.contract', 'help'), ('montage_help', 'render.montage', 'help'),
            ('qc_render_help', 'render.qc_render', 'help'), ('render_status', 'render.qc_render', 'lock'),
        ]:
            self.assertEqual((rows[name]['address'], rows[name]['op']), (address, key))

    def test_invalid_requests_do_not_boot(self):
        requests = [None, {}, {'name': 7}, {'name': 'audit_mesh', 'params': []},
                    {'name': 'audit_mesh', 'address': 'workflow.audit'},
                    {'name': 'audit_mesh', 'params': {'bad': float('nan')}},
                    {'name': 'workflow.audit.mesh'}, {'name': 'render_device_info'},
                    {'name': 'vision_help'}, {'name': 'shape_search'}, {'name': 'gltf_validate'}]
        with patch.object(upstream, '_boot') as boot:
            for args in requests:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    upstream.run('upstream_call', args, Path('.'))
            with self.assertRaises(ValueError):
                upstream.run('audit_mesh', {}, Path('.'))
            boot.assert_not_called()

    def test_dispatch_json_and_failure_passthrough(self):
        failure = {'ok': False, 'code': 'invalid_params', 'root_cause': 'missing input'}
        with patch.object(upstream, '_boot') as boot:
            dispatch = boot.return_value.dispatch
            dispatch.return_value = failure
            params = {'name': 'Part', 'stations': [{'x_mm': 25}]}
            result = upstream.run('upstream_call', {'name': 'vehicle_loft', 'params': params}, Path('.'))
            self.assertEqual(result, failure)
            dispatch.assert_called_once_with('assembly.vehicle', 'loft', json.dumps(params))
            upstream.run('upstream_call', {'name': 'render_lock', 'params': {'action': 'status'}}, Path('.'))
            dispatch.assert_called_with('render.qc_render', 'lock', json.dumps({'args': {'action': 'status'}}))

    def test_factory_probe(self):
        try:
            exe = find_blender()
        except FileNotFoundError as exc:
            self.skipTest(str(exc))
        process = subprocess.run([sys.executable, '-B', ROOT / 'tools' / 'probe_upstream.py', '--blender', exe],
                                 capture_output=True, encoding='utf-8', errors='replace', timeout=150)
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        report = json.loads(process.stdout)
        self.assertEqual(report['errors'], {})
        self.assertEqual(len(report['imported']), 32)
        self.assertEqual(report['resolved'], 223)
        self.assertEqual(len(report['help']), 33)
        examples = report['examples']
        self.assertEqual(examples['audit_mesh']['tris'], 12)
        self.assertEqual(examples['shape_revolve']['vertices'], 34)
        self.assertEqual(examples['vehicle_loft']['vertices'], 48)
        self.assertEqual(examples['turned_audit']['tris'], 64)
        self.assertEqual(examples['turned_audit']['nonmanifold_edges'], 0)


if __name__ == '__main__':
    unittest.main()
