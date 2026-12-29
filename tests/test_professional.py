"""Regression checks for the fixed Blender 5.0 offline workloads, not catalog discovery."""

from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'skills' / 'blender-modeling' / 'scripts')]
try:
    import probe_professional as probe
    from catalog_evidence import summarize
    from blender_cli import find_blender
    from ops import upstream
finally:
    del sys.path[:2]

# Deliberately independent of the probe. Losing a case, silently adding a risky
# route, or counting a dependency as another tested name must break this test.
EXPECTED = set('''
vehicle_spec vehicle_package vehicle_loft vehicle_panels vehicle_regions vehicle_fit vehicle_base
human_base human_measure human_head face_ratios face_compare
sculpt_scan sculpt_setup sculpt_apply sculpt_mask sculpt_remesh fix_repair fix_decimate
uv_stats uv_smart_project uv_unwrap uv_project uv_pack
surface_loft surface_sweep surface_patch surface_tessellate surface_validate
sweep_analyze sweep_build shape_revolve blockout_base
material_scan material_build material_apply
print_walls print_overhang print_report clear_check asm_scan asm_gate
audit_mesh audit_connectivity audit_gate audit_measure audit_overlap audit_interference
img_scan img_diff img_probe img_measure img_calib qc_compare_auto qc_mask_sweep qc_robustness_check
'''.split())


class ProfessionalTests(unittest.TestCase):
    def test_historical_evidence_matches_fixed_cases(self):
        path = ROOT / 'skills/blender-modeling/references/upstream-coverage.json'
        index = json.loads(path.read_bytes())
        self.assertEqual(set(index['measured_example']), EXPECTED)
        self.assertEqual(set(index['smoke_example']), {'qc_render_catalog', 'render_status'})
        self.assertEqual(set(index['help_response']), {r['name'] for r in upstream.catalog() if r.get('op') == 'help'})
        with self.assertRaises(ValueError):
            summarize({'errors': {'one': 'failed'}}, {})
        with self.assertRaises(ValueError):
            summarize({'errors': {}}, {'errors': {}, 'reopen': {'matched': False}})

    def test_reject_failures_and_bad_measurements(self):
        for value in (None, {}, {'result': 42}, {'ok': 1}, {'ok': False}, {'ok': True, 'error': 'bad'},
                      {'ok': True, 'verdict': 'degraded'}, {'ok': True, 'state': 'fail'},
                      {'ok': True, 'objects': [{'ok': False}]}, {'ok': True, 'errors': ['bad']}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                probe.accepted('surface_validate', value)
        for value in (True, float('nan'), float('inf'), None, 0.8):
            with self.subTest(value=value), self.assertRaises(ValueError):
                probe.near(value, 1)
        with self.assertRaises(ValueError):
            probe.vector([1], [1, 2])

    def test_incomplete_checks_and_reload_do_not_pass(self):
        adapter = Mock()
        adapter.catalog.return_value = upstream.catalog()
        adapter.run.return_value = {'ok': True}
        p = probe.Probe(ROOT, adapter)
        with patch.object(probe, 'bpy', create=True):
            p.case(lambda case: case.call('uv_pack', objects=['Test']))  # no evidence
            self.assertIn('uv_pack', p.errors)
            self.assertEqual(p.ops['uv_pack']['status'], 'failed')
            adapter.run.assert_called_once_with('upstream_call',
                                                {'name': 'uv_pack', 'params': {'objects': ['Test']}}, ROOT)
            p.call('uv_project', objects=['Test'])
            p.checked(loops=24)
            report = p.report(None)
            self.assertEqual(report['operations']['uv_project']['status'], 'unconfirmed')
            self.assertNotIn('tested', report['counts'])

    def test_local_environment(self):
        with patch.dict(os.environ, {'BLENDER_USER_CONFIG': 'private', 'BLENDER_SYSTEM_SCRIPTS': 'extra',
                                     'DSH_PROJECT': 'other', 'PYTHONPATH': 'extra'}):
            env = probe.environment(ROOT)
        for key in ('HOME', 'USERPROFILE', 'APPDATA', 'XDG_CONFIG_HOME', 'BLENDER_USER_CONFIG',
                    'BLENDER_USER_RESOURCES', 'BLENDER_USER_SCRIPTS', 'TEMP', 'TMPDIR'):
            self.assertEqual(env[key], str(ROOT))
        for key in ('DSH_PROJECT', 'BLENDER_SYSTEM_SCRIPTS', 'PYTHONPATH'):
            self.assertNotIn(key, env)

    def test_real_blender_50(self):
        try:
            exe = find_blender()
        except FileNotFoundError as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory(dir=ROOT, prefix='.professional-version-') as tmp:
            version = subprocess.run([exe, '--version'], cwd=tmp, env=probe.environment(Path(tmp)),
                                     capture_output=True, encoding='utf-8', errors='replace', timeout=30, check=True)
        series = re.search(r'^Blender (\d+\.\d+)\b', version.stdout, re.MULTILINE)
        self.assertIsNotNone(series, f'Unrecognized Blender version: {version.stdout[:200]}')
        if series.group(1) != '5.0':
            self.skipTest(f'Requires Blender 5.0; selected {series.group(0)}')
        process = subprocess.run([sys.executable, '-B', probe.__file__, '--blender', exe], cwd=ROOT,
                                 capture_output=True, encoding='utf-8', errors='replace', timeout=180)
        if not process.stdout:
            self.fail(process.stderr or 'No report')
        report = json.loads(process.stdout)
        self.assertEqual(process.returncode, 0, (report['errors'], process.stderr))
        self.assertEqual(report['errors'], {})
        self.assertTrue(report['blender'].startswith('5.0.'))
        self.assertTrue(report['limitations'])
        ops = report['operations']
        catalog = {r['name']: r for r in upstream.catalog()}
        self.assertEqual(set(ops), set(catalog))
        self.assertEqual(report['counts'], Counter(row['status'] for row in ops.values()))
        self.assertEqual(report['counts'], {'tested': 56, 'not_tested': 183})
        self.assertEqual({name for name, row in ops.items() if row['status'] == 'tested'}, EXPECTED)
        for name, row in ops.items():
            with self.subTest(name=name):
                self.assertEqual(row['family'], catalog[name]['family'])
                if name in EXPECTED:
                    self.assertTrue(catalog[name]['supported'])
                    self.assertTrue(row['params'])
                    self.assertTrue(row['evidence'])
                else:
                    self.assertTrue(row['reason'])
                    self.assertNotIn('evidence', row)
        saved = report['reopen']
        self.assertIs(saved['matched'], True)
        self.assertGreater(saved['bytes'], 1000)
        self.assertEqual(len(saved['meshes']), 34)
        self.assertGreaterEqual(saved['objects'], 34 + 19 + 6)
        self.assertTrue({'Coupe', 'Cabin', 'CabinCut', 'Dummy', 'Form', 'Clay', 'Fine', 'Coarse', 'Tile',
                         'Canopy', 'Baked', 'Islands', 'BoxMap', 'Seams', 'Knob'} <= set(saved['meshes']))

        evidence = {k: ops[k]['evidence'] for k in EXPECTED}
        self.assertAlmostEqual(evidence['vehicle_panels']['gap_mm'], 10, delta=0.01)
        self.assertEqual(len(evidence['vehicle_base']['wheel_centers_mm']), 4)
        self.assertEqual(evidence['vehicle_loft']['vertices'], 160)
        self.assertLess(evidence['vehicle_fit']['start'], evidence['vehicle_fit']['iou'])
        self.assertAlmostEqual(evidence['human_base']['size_mm'][2], 1720, delta=0.1)
        self.assertAlmostEqual(evidence['human_measure']['shoulder_mm'], 390, delta=5)
        self.assertGreater(evidence['sculpt_apply']['moved'], 20)
        self.assertLess(evidence['sculpt_apply']['masked_pole'], 1e-6)
        self.assertGreater(evidence['sculpt_setup']['after'], evidence['sculpt_remesh']['after'])
        self.assertEqual(evidence['surface_validate']['triangles'], 192)
        self.assertGreater(evidence['uv_pack']['min_area'], 0.01)
        self.assertEqual(evidence['uv_stats']['outside'], 18)
        self.assertEqual(evidence['asm_gate']['contacts'], 1)
        self.assertAlmostEqual(evidence['audit_interference']['volume_mm3'], 15000, delta=1500)
        self.assertAlmostEqual(evidence['qc_compare_auto']['iou'], 9200 / 10400, delta=0.01)


if __name__ == '__main__':
    unittest.main()
