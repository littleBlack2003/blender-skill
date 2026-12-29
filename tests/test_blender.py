"""End-to-end tests against a real local Blender, without agent credentials."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling'
CLI = SKILL / 'scripts' / 'blender_cli.py'


def report(out):
    return json.loads((out / 'inspection.json').read_text(encoding='utf-8'))


class BlenderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='model 空间 ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, CLI, *args], cwd=self.root, capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=180)
        if result.returncode != expected:
            logs = [p.read_text(encoding='utf-8', errors='replace')[-1500:] for p in self.root.rglob('*.log')]
            self.fail(f'Exit {result.returncode} (expected {expected})\n{result.stdout}{result.stderr}\n' + '\n'.join(logs))

    def test_demo_reopens_and_rejects_wrong_spec(self):
        part = self.root / 'first' / 'part.blend'
        self.cli('demo', '--out', 'first', '--length-mm', '120')
        data = report(part.parent)
        self.assertEqual(data['verdict'], 'pass')
        self.assertAlmostEqual(data['objects'][0]['dimensions_mm'][0], 120, places=3)
        self.assertTrue(data['checks']['bore_radius'])
        for view in ('front', 'isometric', 'top'):
            self.assertGreater((part.parent / f'{view}.png').stat().st_size, 1024)
        before = hashlib.sha256(part.read_bytes()).digest()
        self.cli('inspect', part, '--out', 'wrong', '--plate-length-mm', '100', expected=2)
        wrong = report(self.root / 'wrong')
        self.assertEqual(wrong['verdict'], 'fail')
        self.assertFalse(wrong['checks']['dimensions'])
        self.assertFalse(wrong['checks']['clear_bores'])
        self.cli('demo', '--out', 'first', expected=1)
        self.assertEqual(before, hashlib.sha256(part.read_bytes()).digest())

    def test_custom_script_inspection_and_profile(self):
        script = self.root / 'custom job.py'
        script.write_text('''
import bpy, runpy, sys
from pathlib import Path
out, helper = sys.argv[sys.argv.index('--') + 1:]
assert bpy.data.filepath == ''
obj = bpy.context.scene.objects['Cube']
obj.scale.x = 1.5
bpy.context.view_layer.update()
measure = runpy.run_path(helper)['side_profile']
assert abs(measure('Cube')['axialExtentMM'] - 2000) < 0.01
bpy.ops.wm.save_as_mainfile(filepath=str(Path(out) / 'scene.blend'))
''', encoding='utf-8')
        helper = SKILL / 'references' / 'upstream' / 'side_profile.py'
        self.cli('run', script, '--out', 'build', '--', helper)
        source = self.root / 'build' / 'scene.blend'
        before = hashlib.sha256(source.read_bytes()).digest()
        self.cli('preview', source, '--out', 'clay')
        for view in ('front', 'isometric', 'top'):
            self.assertGreater((self.root / 'clay' / f'{view}.png').stat().st_size, 1024)
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), before)
        self.cli('inspect', source, '--out', 'audit')
        data = report(self.root / 'audit')
        self.assertEqual(data['verdict'], 'pass')
        cube = next(row for row in data['objects'] if row['name'] == 'Cube')
        self.assertEqual(cube['dimensions_mm'], [3000, 2000, 2000])
        script.write_text('''
import bpy, sys
from pathlib import Path
assert Path(bpy.data.filepath).name == 'scene.blend'
bpy.ops.wm.read_factory_settings(use_empty=True)
out = Path(sys.argv[sys.argv.index('--') + 1])
bpy.ops.wm.save_as_mainfile(filepath=str(out / 'empty.blend'))
''', encoding='utf-8')
        self.cli('run', script, '--input', source, '--out', 'edit')
        self.cli('inspect', 'edit/empty.blend', '--out', 'incomplete', expected=3)
        self.assertEqual(report(self.root / 'incomplete')['verdict'], 'degraded')
        self.cli('preview', 'edit/empty.blend', '--out', 'empty-preview', expected=1)
        self.assertFalse((self.root / 'empty-preview' / 'isometric.png').exists())

    def test_script_failure(self):
        script = self.root / 'fail.py'
        script.write_text("raise RuntimeError('intentional')\n", encoding='utf-8')
        self.cli('run', script, '--out', 'failure', expected=1)
        self.assertIn(b'intentional', (self.root / 'failure' / 'fail.log').read_bytes())


if __name__ == '__main__':
    unittest.main()
