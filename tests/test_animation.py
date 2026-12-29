"""Standalone host unittest; the tested operations run in factory Blender."""

import ast
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'
MODULE = SCRIPTS / 'ops' / 'animation.py'
sys.path.insert(0, str(SCRIPTS))
from blender_cli import find_blender


BOOT = '''
import bpy, json, math, runpy, sys
from pathlib import Path
out = Path.cwd()
module = runpy.run_path(sys.argv[-1])
scene = bpy.context.scene

def run(op, **args):
    result = module['run']('animate_' + op, args, out)
    json.dumps(result, allow_nan=False)
    return result

def reject(op, error=ValueError, **args):
    try:
        run(op, **args)
    except error:
        return
    raise AssertionError((op, args))
'''


class AnimationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='animation 空间 ')
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def blender(self, body, source=None):
        cmd = [find_blender(), '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1']
        if source:
            cmd.append(source)
        result = subprocess.run(cmd + ['--python-expr', BOOT + body, '--', MODULE], cwd=self.out,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding='utf-8', errors='replace', timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout[-4000:])

    def test_catalog(self):
        tree = ast.parse(MODULE.read_text(encoding='utf-8'))
        value, = [n.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == 'SPECS']
        specs = ast.literal_eval(value)
        self.assertEqual(len(value.keys), len(specs))
        self.assertEqual(set(specs), {'animate_turntable', 'animate_keyframes', 'animate_report', 'animate_render'})
        for name, spec in specs.items():
            self.assertIs(spec['mutates'], name in ('animate_turntable', 'animate_keyframes'))
            self.assertTrue(spec['summary'].isascii())
            self.assertIsInstance(spec['example'], dict)
            json.dumps(spec, allow_nan=False)

    def test_motion_restores_subframe_and_survives_reopen(self):
        self.blender('''
scene.frame_set(3, subframe=0.25)
obj = scene.objects['Cube']
args = dict(object='Cube', frames=[1, 6, 11])
assert run('report', **args)['verdict'] == 'fail'
assert run('report', **args, expect_motion=False)['verdict'] == 'pass'
obj.rotation_euler.x = 0.25
run('turntable', object='Cube', start=1, end=11, axis='Z', degrees=-360)
r = run('report', **args)
assert r['verdict'] == 'pass' and r['measurements']['path_length'] == 0
assert abs(r['samples'][1]['matrix_world'][0][0] + 1) < 1e-6
assert abs(obj.rotation_euler.x - 0.25) < 1e-6
assert scene.frame_current == 3 and scene.frame_subframe == 0.25
run('keyframes', object='Cube', keyframes=[
    {'frame': 1, 'location': [0, 0, 0], 'scale': [1, 1, 1]},
    {'frame': 11, 'location': [3, 4, 0], 'scale': [2, 1, 1]}])
r = run('report', **args)
assert r['measurements']['path_length'] == 5 and r['samples'][1]['world_location'] == [1.5, 2, 0]
assert abs(r['samples'][1]['matrix_world'][0][0] + 1.5) < 1e-5
assert scene.frame_current == 3 and scene.frame_subframe == 0.25
bpy.ops.wm.save_as_mainfile(filepath=str(out / 'motion.blend'))
''')
        self.blender('''
scene.frame_set(6)
obj = scene.objects['Cube']
assert abs(obj.rotation_euler.z + math.pi) < 1e-5
assert tuple(obj.location) == (1.5, 2, 0)
run('keyframes', object='Cube', interpolation='CONSTANT', keyframes=[
    {'frame': 1, 'rotation_degrees': [45, 0, 0]}, {'frame': 11, 'rotation_degrees': [90, 0, 0]}])
assert abs(obj.rotation_euler.x - math.pi / 4) < 1e-5
assert abs(obj.rotation_euler.z) < 1e-5  # Replaced the turntable keys on the existing curve.
assert tuple(obj.location) == (1.5, 2, 0)
''', self.out / 'motion.blend')

    def test_validation_and_no_clobber(self):
        self.blender('''
for bad in (False, 2.0, '3', None, 0, 10000):
    reject('turntable', object='Cube', start=1, end=bad)
    reject('report', object='Cube', frames=[1, bad])
for bad in (True, float('nan'), float('inf'), '9', 1000001):
    reject('keyframes', object='Cube', keyframes=[{'frame': 1, 'location': [1, 2, 3]},
                                                  {'frame': 2, 'scale': [1, bad, 1]}])
reject('report', object='Missing', frames=[1, 2])
reject('report', object='Cube', frames=[1, 2], expect_motion=1)
reject('turntable', object='Cube', start=4, end=2)
reject('turntable', object='Cube', start=1, end=4, axis='XY')
reject('keyframes', object='Cube', keyframes=[{'frame': 1, 'data_path': 'hide_render'}])
assert scene.objects['Cube'].animation_data is None
for frames in ([], [1, 1], [5, 3], [True], [1.0], list(range(1, 66))):
    reject('render', frames=frames)
for opts in (dict(filepath='../bad.png'), dict(width=True), dict(height=1025), dict(mp4='false'),
             dict(mp4=True, fps=False), dict(mp4=True, width=127), dict(width=1024, height=1024)):
    reject('render', frames=list(range(1, 19)), **opts)
(out / 'frame_0002.png').write_bytes(b'original')
reject('render', FileExistsError, frames=[1, 2])
assert (out / 'frame_0002.png').read_bytes() == b'original'
scene.frame_set(4, subframe=0.5)
scene.objects['Cube'].hide_render = True
reject('render', frames=[1, 3])
assert scene.frame_current == 4 and scene.frame_subframe == 0.5
''')
        self.assertEqual([p.name for p in self.out.iterdir()], ['frame_0002.png'])

    def test_studio_isolation_and_real_motion(self):
        self.blender('''
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.mesh.primitive_cube_add(size=0.04)
obj = bpy.context.object
obj.name = 'Plate'
obj.scale = (2, 1, 0.2)
run('turntable', object=obj.name, start=1, end=49)
scene.frame_set(4, subframe=0.25)
assert not scene.camera
scene.render.filepath = str(out / 'forbidden' / 'bad')
scene.render.resolution_x = 789
scene.render.resolution_percentage = 41
scene.render.use_sequencer = scene.render.use_compositing = True
editor = scene.sequence_editor_create()
if hasattr(editor, 'strips'):
    strip = editor.strips.new_effect('red', 'COLOR', 1, 1, length=30)
else:
    strip = editor.sequences.new_effect('red', 'COLOR', 1, 1, frame_end=31)
strip.color = (1, 0, 0)
if hasattr(scene, 'compositing_node_group'):
    tree = scene.compositing_node_group = bpy.data.node_groups.new('trap', 'CompositorNodeTree')
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.directory = str(out / 'forbidden')
    node.file_output_items.new('RGBA', 'bad')
else:
    scene.use_nodes = True
    tree = scene.node_tree
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.base_path = str(out / 'forbidden')
    node.file_slots[0].path = 'bad'
tree.links.new(tree.nodes.new('CompositorNodeRLayers').outputs['Image'], node.inputs[0])

def state():
    return (bpy.context.scene, scene.frame_current, scene.frame_subframe, scene.camera,
            scene.render.engine, scene.render.filepath, scene.render.resolution_x,
            scene.render.resolution_percentage, scene.render.use_sequencer, scene.render.use_compositing,
            tuple(len(data) for data in (bpy.data.objects, bpy.data.meshes, bpy.data.lights,
                                         bpy.data.cameras, bpy.data.scenes, bpy.data.images)))

before = state()
result = run('render', frames=[1, 7, 13], width=320, height=240)
assert result['verdict'] == 'pass' and state() == before, (result, before, state())
assert all(80 < n < 320 * 240 // 2 for n in result['measurements']['visible_pixels'])
assert result['files'] == ['frame_0001.png', 'frame_0007.png', 'frame_0013.png']
import numpy as np
for name in result['files']:
    image = bpy.data.images.load(str(out / name))
    rgba = np.array(image.pixels[:]).reshape(240, 320, 4)
    y, x = np.nonzero(rgba[:, :, 3] > 0.5)
    assert 0 < x.min() and x.max() < 319 and 0 < y.min() and y.max() < 239
    if name == 'frame_0007.png':
        assert x.max() - x.min() > 0.76 * 320, (x.min(), x.max())
    bpy.data.images.remove(image)
# Force failure after creating studio resources: an edge-on line has no pixel area.
obj.scale = (1, 0, 0)
reject('render', object=obj.name, frames=[10], width=96, height=96)
assert state() == before
''')
        names = ['frame_0001.png', 'frame_0007.png', 'frame_0013.png']
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), names)
        images = [(self.out / name).read_bytes() for name in names]
        for data in images:
            self.assertTrue(data.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertEqual(struct.unpack('>II', data[16:24]), (320, 240))
        self.assertEqual(len(set(images)), 3)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'needs local FFmpeg and ffprobe')
    def test_silent_mp4(self):
        self.blender('''
run('turntable', object='Cube', start=1, end=11, degrees=65)
r = run('render', frames=[1, 6, 11], width=96, height=80, mp4=True, fps=12)
assert r['audio'] is False and 'animation.mp4' in r['files']
reject('render', FileExistsError, frames=[12], mp4=True)
''')
        probe = subprocess.check_output([shutil.which('ffprobe'), '-v', 'error', '-show_streams',
                                         '-of', 'json', self.out / 'animation.mp4'], timeout=15)
        stream, = json.loads(probe)['streams']
        self.assertEqual(stream['codec_name'], 'h264')
        self.assertEqual(stream['nb_frames'], '3')
        self.assertEqual(stream['avg_frame_rate'], '12/1')


if __name__ == '__main__':
    unittest.main()
