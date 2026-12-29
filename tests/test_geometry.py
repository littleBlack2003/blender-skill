"""Native geometry regression tests. Run with python -B tests/test_geometry.py."""

import ast
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'
MODULE = SCRIPTS / 'ops' / 'geometry.py'


class GeometryTests(unittest.TestCase):
    def test_literal_catalog(self):
        tree = ast.parse(MODULE.read_text(encoding='utf-8'))
        specs, = [n.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == 'SPECS']
        catalog = ast.literal_eval(specs)
        self.assertEqual(len(catalog), len(specs.keys))
        self.assertEqual(len(catalog), 10)
        for name, spec in catalog.items():
            self.assertRegex(name, r'^geo_[a-z]+$')
            self.assertIs(spec['mutates'], name != 'geo_export')
            self.assertIsInstance(spec['example'], dict)
            self.assertTrue(spec['summary'])
        self.assertEqual(json.loads(json.dumps(catalog, allow_nan=False)), catalog)

    def test_factory_blender(self):
        exe = runpy.run_path(str(SCRIPTS / 'blender_cli.py'))['find_blender']()
        with tempfile.TemporaryDirectory(prefix='geometry 测试 ') as tmp:
            cmd = [exe, '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1',
                   '--python', Path(__file__).resolve(), '--', 'inside-blender']
            result = subprocess.run(cmd, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=150, text=True, encoding='utf-8', errors='replace')
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn('Geometry tests complete', result.stdout)


def inside_blender():
    import bmesh
    import bpy

    geometry = runpy.run_path(str(MODULE))
    specs = geometry['SPECS']
    out = Path.cwd().resolve()

    def run(op, **args):
        result = geometry['run'](op, args, out)
        json.dumps(result, allow_nan=False)
        return result

    class NativeTests(unittest.TestCase):
        def setUp(self):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            self.scene = bpy.context.scene
            self.scene.unit_settings.system = 'METRIC'
            self.scene.unit_settings.scale_length = 1

        def volume(self, name):
            bm = bmesh.new()
            try:
                obj = self.scene.objects[name]
                bm.from_mesh(obj.data)
                self.assertTrue(all(e.is_contiguous for e in bm.edges), name)
                self.assertTrue(all(v.is_manifold for v in bm.verts), name)
                volume = bm.calc_volume(signed=True) * (1000*self.scene.unit_settings.scale_length)**3
                self.assertGreater(volume, 0, name)
                return volume
            finally:
                bm.free()

        def test_examples(self):
            for op, spec in specs.items():
                if op == 'geo_export':
                    continue
                result = run(op, **spec['example'])
                self.assertGreater(result['faces'], 0)
                self.volume(result['name'])
                if op == 'geo_array':
                    self.assertEqual(result['vertices'], 3 * 2 * 48)
                if op == 'geo_boolean':
                    self.assertTrue(self.scene.objects['Drill'].hide_get())
                    self.assertAlmostEqual(self.volume('Plate'), 80*40*8 - 3*3.14159*4**2*8, delta=5)
                    self.assertFalse(self.scene.objects['Plate'].modifiers)
                if op == 'geo_bevel':
                    self.assertGreater(result['vertices'], 500)
            plate = self.scene.objects['Plate']
            self.assertEqual(plate.active_material.name, 'Aluminum')
            shader = next(n for n in plate.active_material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
            self.assertTrue(shader.outputs['BSDF'].is_linked)
            for actual, expected in zip(shader.inputs['Base Color'].default_value, (0.8, 0.81, 0.83, 1), strict=True):
                self.assertAlmostEqual(actual, expected)
            self.assertAlmostEqual(shader.inputs['Metallic'].default_value, 0.9)
            self.assertAlmostEqual(shader.inputs['Roughness'].default_value, 0.32)
            for x in (-20, 0, 20):
                self.assertFalse(plate.ray_cast((x*0.001, 0, 1), (0, 0, -1))[0])
            self.assertTrue(plate.ray_cast((0.01, 0, 1), (0, 0, -1))[0])

        def test_scene_units_and_boolean_modes(self):
            self.scene.unit_settings.scale_length = 0.001
            for name, x in [('A', 0), ('B', 5)]:
                run('geo_box', name=name, size_mm=[10]*3, center_mm=[x, 0, 0])
            self.assertAlmostEqual(self.scene.objects['B'].location.x, 5, places=5)
            run('geo_boolean', target='A', cutter='B', operation='union', hide_cutter=False)
            self.assertAlmostEqual(self.volume('A'), 1500, places=2)
            self.assertTrue(self.scene.objects['B'].visible_get())
            run('geo_boolean', target='A', cutter='B', operation='INTERSECT')
            self.assertAlmostEqual(self.volume('A'), 1000, places=2)

        def test_rejections_do_not_replace_geometry(self):
            run('geo_box', name='A', size_mm=[10]*3)
            run('geo_sphere', name='B', radius_mm=2, center_mm=[30, 0, 0])
            original = self.scene.objects['A'].data
            for op, args in [
                ('unknown', {}), ('geo_box', {'name': 'A', 'size_mm': [1]*3}),
                ('geo_box', {'name': 'N', 'size_mm': [True, 1, 1]}),
                ('geo_box', {'name': 'N', 'size_mm': [1, 1, float('nan')]}),
                ('geo_cylinder', {'name': 'N', 'radius_mm': -1, 'depth_mm': 1}),
                ('geo_sphere', {'name': 'N', 'radius_mm': 1, 'segments': 257}),
                ('geo_loft', {'name': 'N', 'sections_mm': [[1, 4], [1, 2]]}),
                ('geo_sweep', {'name': 'N', 'radius_mm': 2, 'path_mm': [[0, 0, 0], [1, 0, 0], [1, 1, 0]]}),
                ('geo_array', {'target': 'A', 'count': 99999, 'offset_mm': [10, 0, 0]}),
                ('geo_array', {'target': 'A', 'count': 2, 'offset_mm': [0]*3}),
                ('geo_bevel', {'target': 'A', 'width_mm': float('inf')}),
                ('geo_boolean', {'target': 'A', 'cutter': 'A'}),
                ('geo_boolean', {'target': 'A', 'cutter': 'B', 'operation': 'INTERSECT'}),
                ('geo_material', {'target': 'A', 'name': 'M', 'color': [0, 0, 2]}),
                ('geo_export', {'format': '../model.obj'}),
                ('geo_export', {'format': 'OBJ', 'filepath': 'override.obj'}),
            ]:
                with self.subTest(op=op, args=args), self.assertRaises(ValueError):
                    run(op, **args)
            self.assertEqual(self.scene.objects['A'].data, original)
            self.assertFalse(self.scene.objects['A'].modifiers)
            self.assertTrue(self.scene.objects['B'].visible_get())
            self.assertEqual(len(self.scene.objects), 2)
            self.assertNotIn('M', bpy.data.materials)

        def test_existing_scene_guards(self):
            run('geo_box', name='A', size_mm=[10]*3)
            obj = self.scene.objects['A']
            obj.scale.x = 2
            with self.assertRaises(ValueError):
                run('geo_bevel', target='A', width_mm=1)
            obj.scale.x = 1
            modifier = obj.modifiers.new('Keep', 'BEVEL')
            with self.assertRaises(ValueError):
                run('geo_array', target='A', count=2, offset_mm=[11, 0, 0])
            self.assertEqual(obj.modifiers[0], modifier)
            self.scene.collection.objects.link(obj.copy())
            with self.assertRaises(ValueError):
                run('geo_material', target='A', name='Shared', color=[0, 1, 0])
            self.assertFalse(obj.material_slots)

        def test_export_guards(self):
            with tempfile.TemporaryDirectory(dir=out) as directory:
                folder = Path(directory)
                with self.assertRaises(ValueError):
                    geometry['run']('geo_export', {'format': 'GLB'}, folder)  # empty scene
                self.assertEqual(len(bpy.data.scenes), 1)
                run('geo_box', name='A', size_mm=[10]*3)
                with self.assertRaises(ValueError):
                    geometry['run']('geo_export', {'format': 'OBJ'}, Path('.'))
                target = folder / 'model.obj'
                target.write_bytes(b'keep')
                with self.assertRaises(FileExistsError):
                    geometry['run']('geo_export', {'format': 'OBJ'}, folder)
                self.assertEqual(target.read_bytes(), b'keep')
                self.assertEqual(list(folder.iterdir()), [target])

        def test_static_exports(self):
            self.scene.unit_settings.scale_length = 0.001
            bpy.context.window.view_layer = self.scene.view_layers.new('Export layer')
            run('geo_box', name='Visible', size_mm=[40, 10, 10], center_mm=[30, 0, 0])
            run('geo_box', name='Hidden', size_mm=[100]*3)
            self.scene.objects['Hidden'].hide_set(True)
            run('geo_material', target='Visible', name='Test', color=[1, 0, 1])
            bpy.context.view_layer.objects.active = self.scene.objects['Visible']
            for fmt, header in [('glb', b'glTF'), ('obj', b'# Blender'), ('fbx', b'Kaydara FBX Binary')]:
                result = run('geo_export', format=fmt.upper())
                path = out / f'model.{fmt}'
                data = path.read_bytes()
                self.assertTrue(data.startswith(header))
                self.assertEqual(result['bytes'], len(data))
                with self.assertRaises(FileExistsError):
                    run('geo_export', format=fmt)
                self.assertEqual(path.read_bytes(), data)
                self.assertEqual(bpy.context.scene, self.scene)
                self.assertEqual(bpy.context.view_layer.name, 'Export layer')
                self.assertEqual(bpy.context.active_object.name, 'Visible')
                self.assertEqual(len(bpy.data.objects), 2)
                self.assertEqual(len(bpy.data.meshes), 2)
                self.assertEqual(len(bpy.data.scenes), 1)
            xs = [float(line.split()[1]) for line in (out / 'model.obj').read_text().splitlines()
                  if line.startswith('v ')]
            self.assertEqual(len(xs), 8)
            self.assertEqual((min(xs), max(xs)), (0.01, 0.05))
            self.assertEqual({p.name for p in out.iterdir()}, {'model.glb', 'model.obj', 'model.fbx'})

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(NativeTests)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise RuntimeError('Geometry tests failed')
    print('Geometry tests complete')


if __name__ == '__main__':
    if sys.argv[-1] == 'inside-blender':
        inside_blender()
    else:
        unittest.main()
