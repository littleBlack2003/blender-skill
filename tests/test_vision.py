"""Host-side integration tests. Fixtures and expected values do not use Blender."""

import ast
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'
VISION = SCRIPTS / 'ops' / 'vision.py'
sys.path.insert(0, str(SCRIPTS))
from blender_cli import find_blender
sys.path.pop(0)


DRIVER = '''
import bpy, json, runpy, sys
from pathlib import Path
module, root, jobs = sys.argv[sys.argv.index('--')+1:]
run = runpy.run_path(module)['run']
out = Path(root)
existing = bpy.data.images.load(str(out/'front.png'))
def state():
    scene = bpy.context.scene
    return (bpy.data.filepath, sorted(bpy.data.images.keys()), existing.colorspace_settings.name,
            scene.view_settings.view_transform, scene.render.image_settings.file_format, scene.render.filepath)
before = state()
answers = []
for op, args in json.loads(jobs):
    for key in ('image', 'reference'):
        if key in args:
            args[key] = str(out / args[key])
    try:
        answers.append(run(op, args, out))
    except (ValueError, TypeError) as exc:
        answers.append({'error': str(exc)})
    assert state() == before, 'unexpected scene or image changes'
(out/'results.json').write_text(json.dumps(answers, allow_nan=False), encoding='utf-8')
'''


def png(path, pixel, w=12, h=10):
    def block(name, data):
        return (struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data)))
    rows = b''.join(b'\0' + b''.join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + block(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
                     + block(b'IDAT', zlib.compress(rows)) + block(b'IEND', b''))


def read_pixels(path):
    # Verify the artifact bytes directly, independent of the production decoder.
    with path.open('rb') as f:
        assert f.read(8) == b'\x89PNG\r\n\x1a\n'
        data = b''
        while True:
            size, tag = struct.unpack('>I4s', f.read(8))
            chunk = f.read(size)
            assert zlib.crc32(tag + chunk) == struct.unpack('>I', f.read(4))[0]
            if tag == b'IHDR':
                w, h, depth, color, _, _, _ = struct.unpack('>IIBBBBB', chunk)
                assert depth == 8
                channels = {0: 1, 2: 3, 6: 4}[color]
            if tag == b'IDAT':
                data += chunk
            if tag == b'IEND':
                break
    raw = zlib.decompress(data)
    stride = w * channels + 1
    assert len(raw) == h * stride and not any(raw[::stride])
    return [[tuple(raw[i:i + channels]) for i in range(row + 1, row + stride, channels)]
            for row in range(0, len(raw), stride)]


class VisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='vision 空间 ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        png(self.root / 'front.png', lambda x, y: (0, 0, 0, 255) if 2 <= x < 8 and 1 <= y < 5
            else (255, 255, 255, 255))

    def jobs(self, *jobs):
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        cmd = [find_blender(), '--background', '--factory-startup', '--disable-autoexec',
               '--python-exit-code', '1', '--python-expr', DRIVER, '--', VISION, self.root, json.dumps(jobs)]
        proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)
        return json.loads((self.root / 'results.json').read_text(encoding='utf-8'))

    def test_literal_catalog(self):
        tree = ast.parse(VISION.read_text(encoding='utf-8'))
        specs = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                     and node.targets[0].id == 'SPECS')
        self.assertEqual(set(specs), {'image_calibrate', 'image_measure', 'image_profile',
                                      'image_crop', 'image_compare'})
        for op, spec in specs.items():
            self.assertIs(spec['mutates'], False)
            self.assertTrue(spec['summary'])
            self.assertEqual(set(spec['inputs']), {'image', 'reference'} if op == 'image_compare' else {'image'})
            for key in spec['inputs']:
                self.assertIn(key, spec['example'])
                self.assertEqual(spec['inputs'][key], ['.png', '.jpg', '.jpeg'])
            json.dumps(spec, allow_nan=False)

    def test_calibration_and_points(self):
        segment = dict(image='front.png', a=[2, 1], b=[5, 5])
        cal, measure, scaled, sample = self.jobs(
            ('image_calibrate', dict(segment, known_mm=12.5)),
            ('image_measure', dict(segment, baseline=[[0, 0], [10, 0]])),
            ('image_measure', dict(segment, mm_per_px=2.5)),
            ('image_measure', dict(image='front.png', a=[2.25, 1.5])))
        self.assertEqual(cal['mm_per_px'], 2.5)
        self.assertEqual(measure['distance_px'], 5)
        self.assertEqual(measure['delta_px'], [3, 4])
        self.assertEqual(measure['ratio'], 0.5)
        self.assertNotIn('distance_mm', measure)
        self.assertEqual(scaled['distance_mm'], 12.5)
        self.assertEqual(sample['a_rgba'], [0, 0, 0, 255])
        self.assertEqual(measure['b_rgba'], [255, 255, 255, 255])

    def test_crop_rgba_orientation_and_exclusive_names(self):
        def pixel(x, y):
            return (x * 17, y * 21, 80, (x + y) * 10)
        png(self.root / 'image_crop.png', pixel)
        job = ('image_crop', dict(image='image_crop.png', box=[1, 2, 4, 4]))
        first, second = self.jobs(job, job)
        self.assertEqual([first['artifact'], second['artifact']], ['image_crop_2.png', 'image_crop_3.png'])
        for item in (first, second):
            self.assertEqual(read_pixels(self.root / item['artifact']),
                             [[pixel(x, y) for x in range(1, 4)] for y in (2, 3)])

    def test_silhouette_and_shifted_overlay(self):
        png(self.root / 'shift.png', lambda x, y: (10, 30, 60, 255 if 4 <= x < 10 and 1 <= y < 5 else 0))
        profile, diff, match = self.jobs(
            ('image_profile', dict(image='front.png', samples=3)),
            ('image_compare', dict(image='shift.png', reference='front.png', min_iou=0.8)),
            ('image_compare', dict(image='front.png', reference='front.png', mode='dark', min_iou=1)))
        self.assertEqual(profile['verdict'], 'not_evaluated')
        self.assertEqual(profile['bbox'], [2, 1, 8, 5])
        self.assertEqual(profile['centroid_px'], [4.5, 2.5])
        self.assertEqual(profile['area_px'], 24)
        self.assertEqual(profile['rows'][0], {'at': 1, 'span': [2, 8], 'count_px': 6})
        self.assertEqual(profile['columns'][-1]['span'], [1, 5])
        self.assertEqual(read_pixels(self.root / profile['artifact'])[1][2], (255,))
        self.assertEqual(diff['verdict'], 'fail')
        self.assertEqual(diff['image']['mode'], 'alpha')
        self.assertEqual(diff['reference']['mode'], 'border')
        self.assertEqual(diff['iou'], 0.5)
        self.assertAlmostEqual(diff['dice'], 2 / 3)
        self.assertEqual(diff['missing']['area_px'], 8)
        self.assertEqual(diff['missing']['bbox'], [2, 1, 4, 5])
        self.assertEqual(diff['extra']['bbox'], [8, 1, 10, 5])
        overlay = read_pixels(self.root / diff['artifact'])
        self.assertEqual(overlay[1][2], (255, 64, 64))
        self.assertEqual(overlay[1][9], (0, 200, 255))
        self.assertEqual(overlay[1][5], (180, 180, 180))
        self.assertEqual(overlay[8][2], (24, 24, 24))
        self.assertEqual(match['verdict'], 'pass')
        self.assertEqual(match['iou'], 1)
        self.assertEqual(match['dice'], 1)
        self.assertIsNone(match['missing']['bbox'])
        self.assertNotEqual(match['artifact'], diff['artifact'])

    def test_hole_and_independent_thresholds(self):
        def pixel(x, y):
            inside = 2 <= x < 8 and 1 <= y < 5 and (x, y) != (5, 3)
            return (100, 100, 100, 255) if inside else (0, 0, 0, 255)
        png(self.root / 'hole.png', pixel)
        args = dict(image='hole.png', mode='light', threshold=75)
        profile, diff = self.jobs(
            ('image_profile', dict(args, samples=4)),
            ('image_compare', dict(args, reference='front.png', reference_mode='dark', reference_threshold=140)))
        self.assertEqual(profile['rows'][2], {'at': 3, 'span': [2, 8], 'count_px': 5})
        self.assertEqual(diff['verdict'], 'not_evaluated')
        self.assertEqual(diff['reference']['threshold'], 140)
        self.assertEqual(diff['missing']['area_px'], 1)
        self.assertEqual(diff['missing']['sample_px'], [5, 3])
        self.assertEqual(diff['extra']['area_px'], 0)
        self.assertAlmostEqual(diff['iou'], 23 / 24)
        self.assertAlmostEqual(diff['dice'], 46 / 47)

    def test_ambiguous_masks_degrade(self):
        png(self.root / 'blank.png', lambda x, y: (0, 0, 0, 0))
        png(self.root / 'weak.png', lambda x, y: (32 if 2 <= x <= 4 and 2 <= y <= 4 else 0, 0, 0, 255))
        empty, opaque, weak = self.jobs(
            ('image_compare', dict(image='blank.png', reference='blank.png')),
            ('image_profile', dict(image='front.png', mode='alpha')),
            ('image_compare', dict(image='weak.png', reference='weak.png', min_iou=0.9)))
        for result in (empty, opaque, weak):
            self.assertEqual(result['verdict'], 'degraded')
            self.assertTrue(result['warnings'])
        self.assertIsNone(empty['iou'])
        self.assertIsNone(empty['dice'])
        self.assertIn('threshold_sensitive', weak['image']['warnings'])

    def test_rejects_bad_parameters_and_mismatched_views(self):
        png(self.root / 'small.png', lambda x, y: (0, 0, 0, 255), w=5)
        bad = [('image_calibrate', dict(a=[0, 0], b=[0, 0], known_mm=1)),
               ('image_measure', dict(a=[-1, 0])), ('image_measure', dict(a=[12, 0])),
               ('image_measure', dict(a=[0, 0], b=[2, 1], mm_per_px=True)),
               ('image_measure', dict(a=[0, 0], b=[2, 1], baseline=[[1, 1], [1, 1]])),
               ('image_crop', dict(box=[0, 0, 13, 10])), ('image_crop', dict(box=[2, 3, 2, 4])),
               ('image_crop', dict(box=[0, 0, 1, 1], out='other.png')),
               ('image_profile', dict(mode='guess')), ('image_profile', dict(threshold=256)),
               ('image_profile', dict(samples=False)), ('image_compare', dict(reference='small.png')),
               ('image_compare', dict(reference='front.png', min_iou=2))]
        results = self.jobs(*[(op, dict(args, image='front.png')) for op, args in bad])
        for item in results:
            self.assertIn('error', item)
        self.assertEqual(len(list(self.root.glob('*.png'))), 2)


if __name__ == '__main__':
    unittest.main()
