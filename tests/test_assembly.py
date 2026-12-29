"""Host unittest; build fixtures from scratch inside real, disposable Blender sessions."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from blender_cli import find_blender
sys.path.pop(0)


SETUP = '''
import bpy, json, math, sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[-1])
from ops.assembly import run

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.scale_length = 0.001
results = []

def box(name, x=0, y=0, z=0, dims=(2, 2, 2)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z))
    obj = bpy.context.object
    obj.name = name
    obj.scale = dims
    return obj

def check(op='assembly_scan', **args):
    bpy.context.view_layer.update()
    results.append(run(op, args, Path.cwd()))
'''


class AssemblyTests(unittest.TestCase):
    def blender(self, case):
        with tempfile.TemporaryDirectory(prefix='assembly QA ') as tmp:
            script = Path(tmp) / 'fixture.py'
            script.write_text(SETUP + case + '''
Path('reports.json').write_text(json.dumps(results, allow_nan=False), encoding='utf-8')
''', encoding='utf-8')
            cmd = [find_blender(), '--background', '--factory-startup', '--disable-autoexec',
                   '--python-exit-code', '1', '--python', script, '--', SCRIPTS]
            result = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True,
                                    encoding='utf-8', errors='replace', timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads((Path(tmp) / 'reports.json').read_text(encoding='utf-8'))

    def test_gate_reachability_coverage_and_unexpected_overlap(self):
        good, incidental, wrong, clash = self.blender('''
box('A'); box('B', 2); c = box('C', 4); box('Outside')
scope = dict(root='C', objects=['A', 'B', 'C'])
ab, bc = dict(a='B', b='A'), dict(a='B', b='C')
gap = dict(a='A', b='C', kind='gap', min_mm=1.99, max_mm=2.01)
check('assembly_gate', **scope, expected=[ab, bc, gap], sizes_mm={'B': [2, 2, 2]})
check('assembly_gate', **scope, expected=[bc])
check('assembly_gate', **scope, expected=[ab, bc, dict(gap, min_mm=0, max_mm=1)])
c.location.x = 0
check('assembly_gate', **scope, expected=[ab, bc])
''')
        self.assertEqual(good['verdict'], 'pass')
        self.assertEqual(good['connectivity']['reachable'], ['A', 'B', 'C'])
        self.assertEqual(good['coverage']['met_expected'], 3)
        self.assertEqual(good['coverage']['resolved_pairs'], 3)
        self.assertEqual(good['counts'], {'contact': 2, 'gap': 1})
        self.assertEqual(incidental['connectivity']['unreachable'], ['A'])
        self.assertEqual(wrong['coverage']['met_expected'], 2)
        self.assertEqual(clash['counts']['clash'], 1)
        for report in (incidental, wrong, clash):
            self.assertEqual(report['verdict'], 'fail')

    def test_aligned_contacts_gaps_penetration_and_waiver(self):
        reports = self.blender('''
box('A'); b = box('B')
for x in (2, 2.02, 2.08, 1.98, 1, 0):
    b.location.x = x
    check()
check(expected=[dict(a='A', b='B', kind='allowed')])
b.scale = (1, 1, 1)
check()
b.location.x = 1.6
b.location.y = 1.6
check(tolerance_mm=0.12)
''')
        pairs = [r['pairs'][0] for r in reports]
        self.assertEqual([p['relation'] for p in pairs],
                         ['contact', 'contact', 'gap', 'clash', 'clash', 'clash', 'allowed', 'contained', 'gap'])
        self.assertAlmostEqual(pairs[4]['penetration_mm'], 1, places=5)
        self.assertAlmostEqual(pairs[-1]['distance_mm'], 0.1 * 2**0.5, places=5)
        self.assertEqual(pairs[6]['measured'], 'clash')
        self.assertEqual([r['verdict'] for r in reports[5:8]], ['fail', 'pass', 'fail'])

    def test_rotated_boxes_with_overlapping_aabbs_and_edge_distance(self):
        gap, touch, overlap, skew = self.blender('''
a = box('A', dims=(10, 1, 1)); b = box('B', dims=(10, 1, 1))
a.rotation_euler.z = b.rotation_euler.z = math.pi / 4
for offset in (1.3, 1, 0.9):
    b.location = (-offset / math.sqrt(2), offset / math.sqrt(2), 0)
    check()
b.rotation_euler.z = -math.pi / 4
b.location = (0, 0, 1.3)
check()
''')
        self.assertEqual([r['pairs'][0]['relation'] for r in (gap, touch, overlap, skew)],
                         ['gap', 'contact', 'clash', 'gap'])
        for r in (gap, skew):
            self.assertAlmostEqual(r['pairs'][0]['distance_mm'], 0.3, places=5)

    def test_audit_evaluated_size_scale_open_mesh_and_no_mutation(self):
        good, wrong, bad, invalid_pair = self.blender('''
scene.unit_settings.scale_length = 0.01
bpy.ops.mesh.primitive_plane_add(size=2)
p = bpy.context.object
p.name = 'Sheet'
mod = p.modifiers.new('Wall', 'SOLIDIFY')
mod.thickness = 0.3
check('mesh_audit', sizes_mm={'Sheet': [20, 20, 3]})
check('mesh_audit', sizes_mm={'Sheet': [20, 20, 4]})
assert list(scene.objects) == [p] and len(p.data.polygons) == 1 and len(p.modifiers) == 1
assert bpy.context.object == p and p.select_get()
p.modifiers.remove(mod)
check('mesh_audit')
box('Solid')
check(expected=[dict(a='Sheet', b='Solid', kind='allowed')])
''')
        self.assertEqual(good['verdict'], 'pass')
        self.assertTrue(good['components'][0]['size_ok'])
        self.assertEqual(wrong['verdict'], 'fail')
        self.assertEqual(bad['verdict'], 'fail')
        self.assertEqual(bad['components'][0]['mesh']['nonmanifold_edges'], 4)
        self.assertEqual(invalid_pair['counts'], {'unresolved': 1})
        self.assertEqual(invalid_pair['coverage']['checked_expected'], 0)

    def test_missing_empty_and_over_budget_never_pass(self):
        empty, one, missing, limited, far, bounded, concave = self.blender('''
check('mesh_audit')
box('A')
check()
check('assembly_gate', objects=['A', 'B'], root='A', expected=[dict(a='A', b='B')])
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=5)
bpy.context.object.name = 'B'
check(expected=[dict(a='A', b='B', kind='allowed')])
bpy.context.object.location.x = 10
check()
check(expected=[dict(a='A', b='B', kind='gap', min_mm=2)])
bpy.ops.mesh.primitive_torus_add(major_segments=12, minor_segments=6, major_radius=4, minor_radius=1)
bpy.context.object.name = 'Ring'
check(objects=['A', 'Ring'])
''')
        for r in (empty, one, missing, limited, bounded, concave):
            self.assertEqual(r['verdict'], 'degraded')
        self.assertEqual(missing['coverage']['checked_components'], 1)
        self.assertEqual(limited['pairs'][0]['relation'], 'unresolved')
        self.assertEqual(far['verdict'], 'pass')
        self.assertGreater(far['pairs'][0]['lower_bound_mm'], 7)
        self.assertEqual(concave['pairs'][0]['reason'], 'non-convex overlap')

    def test_literal_specs_and_invalid_args(self):
        tree = ast.parse((SCRIPTS / 'ops' / 'assembly.py').read_text(encoding='utf-8'))
        specs = ast.literal_eval(next(n.value for n in tree.body if isinstance(n, ast.Assign)
                                      and n.targets[0].id == 'SPECS'))
        self.assertEqual(set(specs), {'assembly_gate', 'assembly_scan', 'mesh_audit'})
        self.assertTrue(all(s['mutates'] is False for s in specs.values()))
        self.blender('''
box('A'); box('B')
ab = {'a':'A', 'b':'B'}
for args in [dict(path='file'), dict(objects=['A', 'A']), dict(tolerance_mm=True),
             dict(tolerance_mm=float('nan')), dict(tolerance_mm=-1), dict(root='C'),
             dict(sizes_mm={'A':[2, 2]}), dict(expected=[ab, dict(a='B', b='A')]),
             dict(expected=[dict(ab, kind='gap', min_mm=2, max_mm=1)]),
             dict(expected=[dict(ab, kind='ignore')]), dict(expected=[dict(ab, code='x')])]:
    try:
        check(**args)
    except ValueError:
        continue
    raise AssertionError(args)
''')


if __name__ == '__main__':
    unittest.main()
