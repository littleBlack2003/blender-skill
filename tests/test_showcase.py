"""End-to-end V1.0 native modeling benchmarks, including saved-file feature probes."""

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / 'examples' / 'showcase'
# Minimum visible face counts, expected shell multiplicities of repeated details.
CASES = {
    'tideway': (3000, {'Piers': 6, 'Upper piers': 11, 'Archivolts': 10, 'Copings': 2}),
    'cove': (5000, {'Return frames': 2, 'Glides': 4, 'Bolsters': 5, 'Back pins': 5}),
    'orbit': (6000, {'Isolators': 4, 'Transport keys': 4}),
}


class ShowcaseTests(unittest.TestCase):
    def test_plans_and_gallery(self):
        for name in CASES:
            with self.subTest(model=name):
                steps = json.loads((PLANS / f'{name}.json').read_bytes())['steps']
                self.assertLessEqual(len(steps), 32)
                self.assertTrue(all(s['op'].startswith('geo_') for s in steps[:-3]))
                self.assertEqual([s['op'] for s in steps[-3:]],
                                 ['mesh_audit', 'assembly_gate', 'animate_render'])
                gate = steps[-2]['args']
                self.assertEqual(set(gate['objects']), set(gate['sizes_mm']))
                kinds = {rule.get('kind', 'contact') for rule in gate['expected']}
                self.assertEqual(kinds, {'contact', 'gap'})
                preview = (ROOT / 'docs' / 'showcase' / f'{name}.jpg').read_bytes()
                self.assertLess(len(preview), 100_000)
                self.assertTrue(preview.startswith(b'\xff\xd8') and preview.endswith(b'\xff\xd9'))
                for marker in (b'Exif\x00', b'http://ns.adobe.com/', b'Photoshop 3.0', b'\xff\xfe'):
                    self.assertNotIn(marker, preview)

    def test_native_showcase(self):
        with tempfile.TemporaryDirectory(prefix='showcase ') as tmp:
            root = Path(tmp) / 'models'
            result = subprocess.run([sys.executable, '-B', ROOT / 'tools' / 'showcase.py', '--out', root],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout.decode(errors='replace'))
            self.assertIn(b'Saved-scene probes passed', result.stdout)
            for name, (minimum, repeats) in CASES.items():
                with self.subTest(model=name):
                    out = root / name
                    self.check_evidence(out)
                    self.check_saved_geometry(out, minimum, repeats)

    def check_evidence(self, out):
        manifest = json.loads((out / 'artifacts.json').read_bytes())
        self.assertEqual(manifest['overall'], 'pass')
        files = {f['file']: f for f in manifest['files']}
        for name in ('model.blend', 'frame_0001.png', 'operations.json', 'inspection.json'):
            data = (out / name).read_bytes()
            self.assertEqual(len(data), files[name]['bytes'])
            self.assertEqual(hashlib.sha256(data).hexdigest(), files[name]['sha256'])

        report = json.loads((out / 'operations.json').read_bytes())
        self.assertEqual(report['model'], 'model.blend')
        audit, gate, render = [s['result'] for s in report['steps'][-3:]]
        for result in (audit, gate):
            c = result['coverage']
            self.assertEqual(c['checked_components'], c['components'])
            self.assertGreater(c['checked_sizes'], 0)
            self.assertEqual(c['checked_sizes'], c['sizes'])
            self.assertTrue(all(row['volume_mm3'] > 0 for row in result['components']))
        self.assertEqual(gate['connectivity']['unreachable'], [])
        c = gate['coverage']
        self.assertEqual(c['met_expected'], c['expected'])
        self.assertGreaterEqual(c['met_expected'], 3)
        self.assertEqual(c['resolved_pairs'], c['components'] * (c['components'] - 1) // 2)

        png = (out / 'frame_0001.png').read_bytes()
        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
        w, h = struct.unpack('>II', png[16:24])
        self.assertEqual((w, h), (render['width'], render['height']))
        pixels, = render['measurements']['visible_pixels']
        self.assertTrue(0.3 < pixels / (w*h) < 0.5, pixels)

    def check_saved_geometry(self, out, minimum, repeats):
        report = json.loads((out / 'inspection.json').read_bytes())
        self.assertEqual(report['verdict'], 'pass')
        self.assertEqual(report['scale_length'], 1)
        meshes = {obj['name']: obj['mesh'] for obj in report['objects']}
        faces = sum(m['faces'] for name, m in meshes.items() if not name.endswith(' tool'))
        self.assertGreaterEqual(faces, minimum)
        for name, mesh in meshes.items():
            for key in ('loose_vertices', 'wire_edges', 'boundary_edges', 'nonmanifold_edges',
                        'nonmanifold_vertices', 'inconsistent_winding_edges', 'zero_length_edges',
                        'zero_area_faces'):
                self.assertEqual(mesh[key], 0, (name, key))
        # For closed genus-zero copies, Euler characteristic is two per shell.
        for name, count in repeats.items():
            mesh = meshes[name]
            self.assertEqual(mesh['vertices'] - mesh['edges'] + mesh['faces'], 2*count, name)


if __name__ == '__main__':
    unittest.main()
