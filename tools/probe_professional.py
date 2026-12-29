"""Fixed offline modeling checks for Blender 5.0. No input files or arbitrary jobs."""

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'skills' / 'blender-modeling' / 'scripts'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def near(actual, expected, tol=1e-5):
    require(type(actual) in (float, int) and abs(actual - expected) <= tol,
            f'Expected {expected} +/- {tol}, got {actual}')


def vector(actual, expected, tol=1e-5):
    for a, b in zip(actual, expected, strict=True):
        near(a, b, tol)


def accepted(name, result):
    # vehicle_spec returns the spec directly. No other missing success flag is allowed.
    require(isinstance(result, dict) and result and not result.get('error') and not result.get('errors')
            and result.get('ok', name == 'vehicle_spec') is True
            and not result.get('failed') and not result.get('degraded')
            and result.get('state', 'pass') == 'pass', f'{name}: {str(result)[:400]}')
    for row in result.get('objects', []) if isinstance(result.get('objects'), list) else []:
        if isinstance(row, dict):
            require(row.get('ok', True) is True and not row.get('error') and not row.get('skipped'),
                    f'{name}: {str(row)[:300]}')
    verdict = {'img_calib': 'ok', 'audit_interference': 'supported'}.get(name, 'pass')
    require(result.get('verdict', 'pass') == verdict, f'{name}: unexpected verdict {result.get("verdict")}')
    return result


class Probe:
    def __init__(self, out, upstream):
        self.out = out
        self.upstream = upstream
        self.ops = {r['name']: {'family': r['family'], 'status': 'not_tested',
                                'reason': 'outside fixed cases' if r['supported'] else 'host only'}
                    for r in upstream.catalog()}
        # Legacy short module addresses are rejected by this pinned offline kernel.
        for name in ('shape_loft', 'shape_panels', 'shape_regions', 'shape_fit', 'shape_sections',
                     'vehicle_sections', 'human_spec'):
            self.ops[name]['reason'] = 'legacy cross-module lookup (vehicle or img), not verified offline'
        self.ops['sculpt_filter']['reason'] = 'requires a GUI viewport'
        for name in ('surface_blend', 'surface_offset', 'surface_fit'):
            self.ops[name]['reason'] = 'not implemented in pinned pure-Python runtime'
        self.errors = {}
        self.current = None

    def call(self, op, /, **params):
        require(self.current is None and self.ops[op]['status'] == 'not_tested', 'Unfinished or duplicate call')
        self.current = op
        example = {k: v.replace(str(self.out), '$WORK') if isinstance(v, str) else v for k, v in params.items()}
        self.ops[op] = {'family': self.ops[op]['family'], 'status': 'failed', 'params': example}
        result = self.upstream.run('upstream_call', {'name': op, 'params': params}, self.out)
        bpy.context.view_layer.update()
        return accepted(op, result)

    def checked(self, **evidence):
        require(evidence and self.current, 'Missing evidence or call')
        json.dumps(evidence, allow_nan=False)
        self.ops[self.current].update(status='checked', evidence=evidence)
        self.current = None

    def case(self, fn):
        try:
            fn(self)
            require(self.current is None, 'No check for last call')
        except Exception as exc:
            key = self.current or fn.__name__
            self.errors[key] = f'{type(exc).__name__}: {exc}'
            self.current = None

    def report(self, reopened):
        for row in self.ops.values():
            if row['status'] == 'checked':
                row['status'] = 'tested' if reopened else 'unconfirmed'
        return {'blender': bpy.app.version_string, 'operations': self.ops,
                'counts': Counter(r['status'] for r in self.ops.values()), 'errors': self.errors,
                'reopen': reopened, 'limitations': [
                    'Only the listed parameters and measurements, not every mode or production quality.',
                    'Synthetic fixtures in one background process. Saved final scene, not intermediate states.',
                    '$WORK denotes temporary local inputs and outputs, deleted at exit.',
                    'uv_stats bounds include the origin; tested on an origin-straddling map only.',
                    'Human A-pose dimensions and markers only; no anatomy, T-pose or rig guarantee.',
                    'No GUI, rendering, exports, self-tests, external assets, services or generator execution.']}


def obj(name):
    return bpy.context.scene.objects[name]


def mesh(name):
    ob = obj(name)
    require(ob.type == 'MESH' and ob.data.polygons and ob.data.vertices, f'{name}: missing geometry')
    return ob.data


def points(name):
    ob = obj(name)
    return [tuple(ob.matrix_world @ v.co) for v in mesh(name).vertices]


def bounds(name):
    return [(min(axis) * 1000, max(axis) * 1000) for axis in zip(*points(name))]


def dimensions(name):
    return [round(hi - lo, 4) for lo, hi in bounds(name)]


def tris(name):
    return sum(len(f.vertices) - 2 for f in mesh(name).polygons)


def cube(name, x=0):
    bpy.ops.mesh.primitive_cube_add(size=0.04, location=(x, 0, 0), calc_uvs=False)
    bpy.context.object.name = name
    require(len(mesh(name).vertices) == 8, 'Expected cube')


def sphere(name):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=1, calc_uvs=False)
    bpy.context.object.name = name
    return mesh(name)


def vehicle(p):
    spec = p.call('vehicle_spec', length_mm=4500, height_mm=1300, width_mm=1900,
                  wheelbase_mm=2700, track_mm=1600, wheel_r_mm=330, wheel_w_mm=230)
    vector([spec[k] for k in ('length_mm', 'wheelbase_mm', 'track_mm', 'front_axle_from_front_mm',
                              'wheel_r_mm', 'ride_mm')], [4500, 2700, 1600, 900, 330, 110])
    p.checked(length_mm=spec['length_mm'], default_ride_mm=spec['ride_mm'])
    r = p.call('vehicle_package', spec=spec)
    metrics = {x['metric']: x['value'] for x in r['rows'] if x['verdict'] == 'pass'}
    require(len(metrics) == 7 and not r['failed'], 'Incomplete package')
    near(metrics['wheelbase_over_len'], 0.6)
    near(metrics['wheel_to_body_ratio'], 660 / 1300, 0.0001)
    near(metrics['rear_overhang_mm'], 570)
    p.checked(metrics=metrics)
    r = p.call('vehicle_base', spec=spec, name='Coupe', stations=24, section_pts=16)
    size = dimensions('Coupe')
    vector(size, [4500, 1900, 1300 - spec['ride_mm']], 1)
    require(tris('Coupe') > 500, 'Missing shell topology')
    wheels = r['wheel_objects']
    require(len(set(wheels)) == 4 and len(wheels) == 4, 'Expected four wheels')
    centers = []
    for name in wheels:
        vector(dimensions(name), [660, 230, 660], 0.01)
        centers.append([round((a + b) / 2, 2) for a, b in bounds(name)])
    require(sorted(centers) == [[x, y, 280.5] for x in (900, 3600) for y in (-800, 800)], centers)
    p.checked(size_mm=size, wheel_centers_mm=centers, triangles=tris('Coupe'))


def bodywork(p):
    stations = [dict(x_mm=i * 500, z_top_mm=z, z_bottom_mm=150, half_w_mm=800)
                for i, z in enumerate([680, 760, 810, 1100, 1320, 1340, 1280, 960, 840, 780])]
    kw = dict(section_pts=16, subsurf=0)
    r = p.call('vehicle_loft', name='Cabin', stations=stations, **kw)
    me = mesh('Cabin')
    require(r['stations_used'] == 10 and len(me.vertices) == 160 and len(me.polygons) == 146,
            'Wrong ring topology')
    size = dimensions('Cabin')
    vector(size, [4500, 1600, 1190], 0.1)
    p.checked(size_mm=size, vertices=len(me.vertices), faces=len(me.polygons))

    # Cut a copy so the intact loft is also checked after reload.
    copy = obj('Cabin').copy()
    copy.data = me.copy()
    copy.name = 'CabinCut'
    bpy.context.scene.collection.objects.link(copy)
    bpy.context.view_layer.update()
    r = p.call('vehicle_panels', object_name=copy.name, cuts_mm=[2250], gap_mm=10, separate=True)
    parts = r['parts']
    require(len(parts) == len(set(parts)) == 2 and copy.name in parts, parts)
    left, right = sorted(bounds(n)[0] for n in parts)
    vector([*left, *right], [0, 2245, 2255, 4500], 0.01)
    p.checked(parts=parts, gap_mm=round(right[0] - left[1], 4))

    r = p.call('vehicle_regions', name='Cabin', stations=stations, loft_kw=kw, regions=[
        dict(name='Fore', x0_mm=500, x1_mm=2000), dict(name='Aft', x0_mm=2500, x1_mm=4500)])
    fore, aft = 'Cabin_Fore', 'Cabin_Aft'
    require([a['object'] for a in r['regions'] if a['ok']] == [fore, aft], 'Missing region')
    vector([*bounds(fore)[0], *bounds(aft)[0]], [500, 2000, 2500, 4500], 0.01)
    p.checked(lengths_mm=[dimensions(n)[0] for n in (fore, aft)])


def fit(p):
    # Stations spaced away from wheel arches. Exactly representable with six controls.
    rows = [dict(x_mm=x, z_top_mm=z, z_bottom_mm=150)
            for x, z in zip([0, 1400, 1800, 2600, 3000, 4500], [700, 860, 1200, 1200, 900, 780])]
    r = p.call('vehicle_fit', stations=rows, family='polyline', control_points=[4, 6], iterations=60, seed=7)
    pts = r['best']['profile_pts']
    require(r['hit_target'] and pts == [[s['x_mm'], s['z_top_mm']] for s in rows], pts)
    near(r['best']['iou'], 1)
    require(0 < r['iou_start'] < r['best']['iou'], 'Expected improvement')
    p.checked(profile_mm=pts, start=r['iou_start'], iou=r['best']['iou'])


def silhouette(p, name, widths):
    # Black rows centered on opaque white. Blender image pixels run bottom to top.
    path = p.out / (name + '.png')
    w = max(widths) + 20
    image = bpy.data.images.new(name, width=w, height=len(widths) + 60)
    pixels = []
    for span in [0] * 30 + widths[::-1] + [0] * 30:
        pad = (w - span) // 2
        pixels.extend([1, 1, 1, 1] * pad + [0, 0, 0, 1] * span + [1, 1, 1, 1] * pad)
    image.pixels[:] = pixels
    image.filepath_raw = str(path)
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)
    return str(path)


def imaging(p):
    path = silhouette(p, 'Side', [80] * 20 + [200] * 40)
    r = p.call('img_scan', path=path, threshold=0.5)
    require(r['bbox'] == [10, 30, 200, 60] and r['foreground_pixels'] == 9600, str(r)[:250])
    p.checked(bbox=r['bbox'], foreground=r['foreground_pixels'])
    r = p.call('img_probe', path=path, op='scan_y', y_px=40)
    near(r['width_px'], 80, 0.5)
    near(r['n_segments'], 1)
    p.checked(width_px=r['width_px'])
    r = p.call('img_measure', path=path, px_per_mm=2, targets=[dict(key='length', feature='bbox_w', expect_mm=100)])
    row = r['rows'][0]
    require(row['verdict'] == 'pass', row)
    near(row['value_mm'], 100)
    p.checked(length_mm=row['value_mm'])


def quality(p):
    ref = silhouette(p, 'Wide', [120] * 20 + [200] * 40)
    other = silhouette(p, 'Narrow', [60] * 20 + [200] * 40)
    r = p.call('img_diff', a=ref, b=other, align=False, out=str(p.out / 'difference.png'))
    near(r['a_only_px'], 1200)
    near(r['b_only_px'], 0)
    near(r['iou'], 9200 / 10400, 0.0001)
    require((p.out / 'difference.png').stat().st_size > 100, 'No difference map')
    p.checked(iou=r['iou'], missing=r['a_only_px'])
    args = dict(ref_path=ref, render_path=other)
    r = p.call('qc_mask_sweep', **args, sats=[0.1, 0.2], vs=[0.6, 0.8])
    cells = [c['iou'] for c in r['cells']]
    vector(cells, [9200 / 10400] * 4, 0.01)
    p.checked(iou=cells)
    r = p.call('qc_compare_auto', **args, out_dir=str(p.out), search=False, work=220)
    near(r['metrics']['iou_fixed'], 9200 / 10400, 0.01)
    near(r['metrics']['dice'], 2 * 9200 / (10400 + 9200), 0.01)
    for k in ('overlay', 'sheet'):
        path = Path(r[k])
        require(path.parent == p.out and path.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'), 'No QC image')
    p.checked(iou=r['metrics']['iou_fixed'], dice=r['metrics']['dice'])
    r = p.call('qc_robustness_check', ref_path=ref, dx=8, dy=0, zoom=1, work=220)
    # Moving the original by eight columns loses eight pixels in each of sixty rows.
    near(r['perturbed_direct_iou'], (10400 - 480) / (10400 + 480), 0.001)
    require(0.99 <= r['perturbed_searched_iou'] <= 1 and r['recovered'] > 0.07, 'Shift not recovered')
    p.checked(direct=r['perturbed_direct_iou'], aligned=r['perturbed_searched_iou'])


def calibration(p):
    r = p.call('img_calib', assert_same_scale=True, views=[
        dict(id='front', known_len=[dict(mm=45, px=90), dict(mm=25, px=50)]),
        dict(id='side', known_len=[dict(mm=100, px=200)])])
    scales = [v['px_per_mm'] for v in r['per_view']]
    vector(scales, [2, 2])
    require(r['consistency']['same_scale'] is True, 'Scale mismatch')
    p.checked(px_per_mm=scales)


def human(p):
    r = p.call('human_base', name='Dummy', pose='A', height_mm=1720, heads=7.5, shoulder_w_mm=390)
    size = dimensions('Dummy')
    near(size[2], 1720, 0.1)
    require(950 < size[0] < 1250 and tris('Dummy') > 300, size)
    joints = [o for o in bpy.context.scene.objects if o.type == 'EMPTY' and o.name.startswith('Dummy_J_')]
    require(len(joints) == r['marker_count'] and len(joints) >= 15, 'Missing joints')
    a, b = [o.location.x for o in joints if '_J_shoulder_' in o.name]
    width = abs(a - b) * 1000
    near(width, 390, 5)
    p.checked(size_mm=size, joints=len(joints), triangles=tris('Dummy'))
    r = p.call('human_measure', name='Dummy')
    near(r['height_mm'], size[2], 0.01)
    near(r['shoulder_w_mm'], width, 0.01)
    near(r['joints_found'], len(joints))
    p.checked(height_mm=r['height_mm'], shoulder_mm=r['shoulder_w_mm'])


def head(p):
    lm = dict(top=[80, 0], chin=[80, 200], face_l=[8, 100], face_r=[152, 100],
              eye_l=[47, 100], eye_r=[113, 100], nose_base=[80, 144], mouth_l=[56, 164], mouth_r=[104, 164])
    r = p.call('human_head', name='Form', landmarks=lm, head_mm=220, subsurf=0)
    size = dimensions('Form')
    vector(size, [158.4, 198, 233.2], 0.01)  # crown/chin reference span is not mesh extent
    near((obj('Form_M_crown').location - obj('Form_M_chin').location).length, 0.22)
    require(len(r['markers']) == 6 and tris('Form') > 600, 'Missing head geometry')
    p.checked(size_mm=size, markers=len(r['markers']))
    r = p.call('face_ratios', landmarks=lm)
    ratios = r['ratios']
    vector([ratios[k] for k in ('face_w_over_h', 'eye_line_frac', 'ipd_over_width', 'nose_base_frac',
                                'mouth_line_frac', 'mouth_width_over_width')], [0.72, 0.5, 0.4583, 0.72, 0.82, 0.3333])
    p.checked(ratios=ratios)
    r = p.call('face_compare', ref=lm, attempt=dict(lm, nose_base=[80, 150]))
    require(len(r['rows']) == 6 and r['failed'] == [], 'Bad comparison')
    near(r['worst_rel_err'], 6 / 144, 0.0001)
    p.checked(worst_relative_error=r['worst_rel_err'])


def surface(p):
    grid = [[[20 * i, 10 * j, 16 if i in (1, 2) and j in (1, 2) else 0]
             for j in range(4)] for i in range(4)]
    r = p.call('surface_patch', name='Canopy', control_grid=grid, tessellation={'u': 13, 'v': 9})
    size = dimensions('Canopy')
    vector(size, [60, 30, 9], 0.001)
    near(r['verts'], len(mesh('Canopy').vertices))
    near(tris('Canopy'), 192)
    p.checked(size_mm=size, triangles=tris('Canopy'))
    obj('Canopy').location.z = 0.05
    bpy.context.view_layer.update()
    r = p.call('surface_tessellate', spec_or_object='Canopy', name='Baked')
    require(r['mode'] == 'object_bake' and len(mesh('Baked').polygons) == 192
            and all(len(f.vertices) == 3 for f in mesh('Baked').polygons), 'Not triangulated')
    vector(bounds('Baked')[2], [50, 59], 0.001)
    require(sorted(points('Canopy')) == sorted(points('Baked')), 'Baked coordinates changed')
    p.checked(z_mm=bounds('Baked')[2], faces=len(mesh('Baked').polygons))
    r = p.call('surface_validate', spec_or_object='Baked', thickness=False, continuity=False)
    checks = r['checks']
    require(r['verdict'] == 'pass' and not r['defects'] and checks['self_intersection']['state'] == 'pass', checks)
    near(checks['mesh_quality']['boundary_edges'], 40)
    near(r['metrics']['tris'], tris('Baked'))
    p.checked(boundary_edges=checks['mesh_quality']['boundary_edges'], triangles=r['metrics']['tris'])


def ring(radius):
    return [[radius * math.cos(i * math.pi / 8), radius * math.sin(i * math.pi / 8)] for i in range(16)]


def skins(p):
    tess = {'u': 16, 'v': 13}
    sections = [dict(z_mm=z, points_mm=ring(radius)) for z, radius in [(0, 12), (30, 16), (60, 16), (90, 12)]]
    r = p.call('surface_loft', sections=sections, closed=True, tessellation=tess, name='Sleeve')
    size = dimensions('Sleeve')
    require(31 <= size[0] <= 35 and size[0] == size[1], size)
    near(size[2], 90, 0.001)
    near(tris('Sleeve'), 384)
    near(r['verts'], len(mesh('Sleeve').vertices))
    p.checked(size_mm=size, triangles=tris('Sleeve'))
    r = p.call('surface_sweep', profile_mm=ring(8), rail_mm=[[0, 0, z] for z in (0, 25, 50, 75)],
               closed=True, tessellation=tess, name='Pipe')
    vector(dimensions('Pipe'), [16, 16, 75], 0.001)
    near(tris('Pipe'), 384)
    near(r['verts'], 208)
    p.checked(size_mm=dimensions('Pipe'), triangles=tris('Pipe'))


def solids(p):
    path = [[0, 0, 0], [0, 0, 0.1], [0.03, 0, 0.14], [0.08, 0, 0.14]]
    profile = dict(type='circle', radius=0.008, segments=12)
    r = p.call('sweep_analyze', path=path, profile=profile)
    near(r['total_length'], 0.2)
    near(r['points'], 4)
    p.checked(length=r['total_length'])
    r = p.call('sweep_build', name='Handle', path=path, profile=profile, cap=True)
    require(r['cap'] and len(mesh('Handle').vertices) == 50 and len(mesh('Handle').polygons) == 60,
            'Expected four rings and two caps')
    vector(dimensions('Handle'), [88, 16, 148], 0.01)
    p.checked(size_mm=dimensions('Handle'), triangles=tris('Handle'))
    r = p.call('shape_revolve', name='Knob', segments=24, profile=[[0, 0], [12, 0], [15, 18], [12, 24], [0, 24]])
    vector(dimensions('Knob'), [30, 30, 24], 0.001)
    near(len(mesh('Knob').vertices), 74)
    near(tris('Knob'), 144)
    p.checked(size_mm=dimensions('Knob'), triangles=tris('Knob'))


def sculpt(p):
    me = sphere('Clay')
    before = points('Clay')
    pole = max(range(len(before)), key=lambda i: before[i][2])
    require(not me.attributes.get('.sculpt_mask'), 'Unexpected mask')
    p.call('sculpt_mask', objects=['Clay'], mode='sphere', center=[0, 0, 1], radius=0.4)
    mask = [v.value for v in me.attributes['.sculpt_mask'].data]
    vector(mask, [max(0, 1 - math.dist(v, (0, 0, 1)) / 0.4) for v in before])
    covered = sum(x > 0.05 for x in mask)
    require(0 < covered < len(mask) and mask[pole] > 0.999, 'Missing partial mask')
    p.checked(covered=covered, vertices=len(mask))
    r = p.call('sculpt_apply', object='Clay', use_mask=True, strokes=[
        dict(brush='draw', points=[[0, 0, 1]], radius=0.65, strength=0.6)])
    after = points('Clay')
    deltas = [math.dist(a, b) for a, b in zip(before, after, strict=True)]
    moved = sum(d > 1e-6 for d in deltas)
    require(20 < moved < len(mask) / 2 and max(deltas) > 0.01, 'No localized deformation')
    near(deltas[pole], 0, 1e-6)
    peak_axis = max(abs(x - y) for a, b in zip(before, after) for x, y in zip(a, b))
    near(peak_axis, r['results'][0]['strokes'][0]['max_delta'], 1e-6)
    require(all(d == 0 for v, d in zip(before, deltas) if v[2] < 0), 'Unexpected southern displacement')
    p.checked(moved=moved, peak=max(deltas), masked_pole=deltas[pole])
    r = p.call('sculpt_scan', objects=['Clay'])['objects'][0]
    require(r['name'] == 'Clay' and r['mask_attr'], 'Wrong scan')
    near(r['mask_coverage'], covered / len(mask), 0.0001)
    near(r['tris'], tris('Clay'))
    p.checked(mask_fraction=r['mask_coverage'], triangles=r['tris'])


def topology(p):
    for op, name, voxel in [('sculpt_setup', 'Fine', 0.1), ('sculpt_remesh', 'Coarse', 0.16)]:
        sphere(name)
        before = tris(name)
        r = p.call(op, object=name, mode='VOXEL', voxel_size=voxel)['objects'][0]
        count = tris(name)
        require('FINISHED' in r['op'] and r['tris_after'] == count and count > before,
                'Voxel conversion did not increase topology')
        near(r['voxel_size'], voxel)
        vector(dimensions(name), [2000] * 3, 150)
        if op == 'sculpt_remesh':
            require(count < tris('Fine') * 0.6, 'Larger voxels should make a coarser mesh')
        p.checked(before=before, after=count, size_mm=dimensions(name))
    sphere('Light')
    before = tris('Light')
    r = p.call('fix_decimate', objects=['Light'], ratio=0.5)['objects'][0]
    near(tris('Light'), before / 2, 2)
    near(r['tris_after'], tris('Light'))
    p.checked(before=before, after=tris('Light'))


def uv_coords(me):
    return [tuple(v.uv) for v in me.uv_layers.active.data] if me.uv_layers.active else []


def uv(p):
    for op, name, kw in [('uv_project', 'BoxMap', {'cube_size': 0.08}),
                         ('uv_unwrap', 'Seams', {'method': 'ANGLE_BASED'}),
                         ('uv_smart_project', 'Islands', {'island_margin': 0.03}),
                         ('uv_pack', 'Islands', {'margin': 0.01})]:
        if op != 'uv_pack':
            cube(name)
        me = mesh(name)
        if op == 'uv_unwrap':
            for e in me.edges:
                e.use_seam = True
        if op == 'uv_pack':
            for item in me.uv_layers.active.data:
                item.uv.x += 2  # force an observable change even if already packed
        prior = uv_coords(me)
        r = p.call(op, objects=[name], **kw)['objects'][0]
        coords = uv_coords(me)
        require('FINISHED' in r['op'] and coords != prior and len(coords) == 24, 'UVs unchanged')
        areas = []
        for face in me.polygons:
            poly = [coords[i] for i in face.loop_indices]
            areas.append(abs(sum(x * v - y * u for (x, y), (u, v) in zip(poly, poly[1:] + poly[:1]))) / 2)
        require(all(a > 0.001 for a in areas), 'Collapsed UV face')
        if op == 'uv_project':
            vector(areas, [0.25] * 6)
        else:
            require(0.5 < sum(areas) < 1 and all(-1e-5 <= c <= 1.00001 for pair in coords for c in pair),
                    'Not spread within one tile')
        p.checked(loops=len(coords), min_area=min(areas), total_area=sum(areas))
    # Deliberately straddle the origin and check how many loops leave the unit tile.
    for item in mesh('BoxMap').uv_layers.active.data:
        item.uv.x -= 0.5
        item.uv.y -= 0.5
    coords = uv_coords(mesh('BoxMap'))
    outside = sum(min(c) < 0 or max(c) > 1 for c in coords)
    r = p.call('uv_stats', objects=['BoxMap'])['objects'][0]
    xs, ys = zip(*coords)
    vector(r['uv_bbox'], [min(xs), min(ys), max(xs), max(ys)])
    require(r['name'] == 'BoxMap' and r['faces'] == 6 and r['degenerate_uv_faces'] == 0, 'Bad UV stats')
    require(0 < outside == r['loops_outside_0_1'] < 24, 'Bad out-of-tile count')
    p.checked(bbox=r['uv_bbox'], faces=r['faces'], outside=outside)


def finish(p):
    p.call('material_build', name='Ocean', preset='plastic', params=dict(
        base_color=[0.04, 0.2, 0.4, 1], roughness=0.31, metallic=0.15))
    mat = bpy.data.materials['Ocean']
    tree = mat.node_tree
    shader, = [n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED']
    rough = shader.inputs['Roughness'].default_value
    near(rough, 0.31)
    require(any(link.from_node == shader and link.to_node.type == 'OUTPUT_MATERIAL' for link in tree.links),
            'No material output')
    p.checked(roughness=rough, nodes=len(tree.nodes))
    cube('Tile')
    require(not mesh('Tile').materials, 'Expected no slots')
    p.call('material_apply', objects=['Tile'], material='Ocean')
    require(list(mesh('Tile').materials) == [mat], 'Wrong material slot')
    p.checked(material=mat.name, users=mat.users)
    r = p.call('material_scan', objects=['Tile'])['materials'][0]
    require(r['name'] == mat.name and r['principled'] and r['nodes'] == len(tree.nodes)
            and r['links'] == len(tree.links), 'Incorrect node scan')
    p.checked(nodes=r['nodes'], links=r['links'])


def metrology(p):
    cube('Gauge')
    cube('Stop', 0.047)
    names = ['Gauge', 'Stop']
    gap = bounds('Stop')[0][0] - bounds('Gauge')[0][1]
    near(gap, 7)
    r = p.call('audit_measure', objects=names)
    require(set(r['object_names']) == set(names), 'Wrong scope')
    near(r['pairs'][0]['gap_mm'], gap)
    vector(r['aabb']['size_mm'], [87, 40, 40])
    p.checked(gap_mm=r['pairs'][0]['gap_mm'], size_mm=r['aabb']['size_mm'])
    r = p.call('clear_check', pairs=[dict(id='slot', a=['Gauge'], b=['Stop'], min_mm=6)])['pairs'][0]
    require(r['verdict'] == 'pass' and r['interpenetrating'] is False, 'Expected separation')
    near(r['gap_mm'], gap, 0.01)
    p.checked(gap_mm=r['gap_mm'])
    r = p.call('audit_connectivity', objects=['Gauge'])
    require(r['analyzed'] and len(r['components']) == 1 and r['floater_count'] == 0 and r['tris'] == 12,
            'Expected one connected cube')
    p.checked(components=len(r['components']), triangles=r['tris'])


def intersection(p):
    cube('Slab')
    cube('Cross')
    obj('Cross').location = (0.01, 0.015, 0.02)
    bpy.context.view_layer.update()
    sides = dict(objects_a=['Slab'], objects_b=['Cross'])
    r = p.call('audit_overlap', **sides)
    require(r['analyzed'] and r['pair_count'] == len(r['pairs']) > 0, 'No intersections')
    vector(r['intersection_bbox_mm']['size'], [30, 25, 20], 0.001)
    p.checked(pairs=r['pair_count'], box_mm=r['intersection_bbox_mm']['size'])
    r = p.call('audit_interference', **sides, samples=12000, seed=4)
    require(r['analyzed'] and r['verdict'] == 'supported', 'Inconclusive volume')
    near(r['volume_mm3'], 30 * 25 * 20, 1500)
    p.checked(volume_mm3=r['volume_mm3'], expected_mm3=15000)


def blockout(p):
    r = p.call('blockout_base', name='Foot', anchor='center', bevel_mm=0, parts=[
        dict(id='base', prim='box', size_mm=[90, 50, 12], at_mm=[0, 0, 6]),
        dict(id='post', prim='cylinder', radius_mm=10, depth_mm=48, axis='z', at_mm=[0, 0, 36])])
    base, post = sorted(r['objects'], key=lambda n: dimensions(n)[2])
    vector(dimensions(base), [90, 50, 12], 0.01)
    vector(dimensions(post), [20, 20, 48], 0.01)
    near(bounds(base)[2][1], bounds(post)[2][0], 0.01)
    p.checked(objects=[base, post], sizes_mm=[dimensions(base), dimensions(post)])
    r = p.call('asm_scan', objects=[base, post], use_contract=False)
    require(r['analyzed'] and r['verdict'] == 'pass' and set(r['object_names']) == {base, post}
            and r['counts']['contact'] == 1 and r['counts']['clash'] == 0, r['counts'])
    p.checked(contacts=r['counts']['contact'], clashes=r['counts']['clash'])
    r = p.call('asm_gate', objects=[base, post], use_contract=False,
               require=['mesh_health', 'normals', 'clash', 'floaters'])
    passed = [g['id'] for g in r['gates'] if g['state'] == 'pass']
    require(r['analyzed'] and r['export_allowed'] and r['trend']['contact'] == 1
            and set(passed) == {'mesh_health', 'normals', 'clash_all', 'floaters'}, passed)
    p.checked(passed=passed, contacts=r['trend']['contact'])


def repair(p):
    cube('Repair')
    me = mesh('Repair')
    me.vertices.add(1)
    me.vertices[-1].co = (1, 1, 1)
    me.update()
    r = p.call('fix_repair', objects=['Repair'], actions=['delete_loose'])['objects'][0]
    require(r['before']['loose_verts'] == 1 and r['after']['loose_verts'] == 0 and len(me.vertices) == 8,
            'Loose vertex not removed')
    vector(dimensions('Repair'), [40] * 3)
    p.checked(loose_before=1, loose_after=0, vertices=len(me.vertices))
    r = p.call('audit_mesh', objects=['Repair'])
    require(r['clean'] and r['totals']['tris'] == tris('Repair') == 12
            and r['totals']['nonmanifold_edges'] == 0 and r['objects'][0]['name'] == 'Repair', 'Audit mismatch')
    p.checked(triangles=r['totals']['tris'], clean=r['clean'])
    r = p.call('audit_gate', objects=['Repair'], envelope=[-0.021] * 3 + [0.021] * 3)
    require(r['analyzed'] and r['ship_ok'] and r['verdict'] == 'pass' and r['tris'] == 12
            and r['verdicts']['envelope']['violations'] == 0 and r['verdicts']['connectivity']['ok'],
            'Expected a connected mesh inside envelope')
    p.checked(triangles=r['tris'], violations=r['verdicts']['envelope']['violations'])


def printing(p):
    cube('Sample')
    vector(dimensions('Sample'), [40] * 3)
    r = p.call('print_walls', objects=['Sample'], min_mm=20)['objects'][0]
    vector([r['min_mm'], r['max_mm']], [40, 40], 0.01)
    require(r['thin_samples'] == 0 and r['samples'] > 0, 'Missing samples')
    p.checked(min_mm=r['min_mm'], samples=r['samples'])
    r = p.call('print_overhang', objects=['Sample'])['objects'][0]
    vector([r['bed_area_mm2'], r['overhang_area_mm2']], [1600, 0], 0.01)
    p.checked(bed_mm2=r['bed_area_mm2'], overhang_mm2=r['overhang_area_mm2'])
    r = p.call('print_report', objects=['Sample'], min_mm=25)
    near(r['worst_min_mm'], 40, 0.01)
    near(r['objects'][0]['overhang_area_incl_bed_mm2'], 1600, 0.01)
    require(r['walls_ok'] and r['overhang_ok'], 'Combined checks failed')
    p.checked(worst_mm=r['worst_min_mm'], thin=r['thin_samples_total'])


def snapshot():
    bpy.context.view_layer.update()
    state = {}
    for ob in bpy.context.scene.objects:
        row = {'type': ob.type, 'world': [tuple(v) for v in ob.matrix_world]}
        if ob.type == 'MESH':
            me = mesh(ob.name)
            mask = me.attributes.get('.sculpt_mask')
            row.update(vertices=[tuple(v.co) for v in me.vertices], faces=[tuple(f.vertices) for f in me.polygons],
                       uv=uv_coords(me), mask=[v.value for v in mask.data] if mask else [],
                       slots=[m.name for m in me.materials])
            if ob.name == 'Tile' and me.materials:
                tree = me.materials[0].node_tree
                row['roughness'] = [n.inputs['Roughness'].default_value for n in tree.nodes
                                    if n.type == 'BSDF_PRINCIPLED']
                row['links'] = sorted((e.from_node.name, e.to_node.name) for e in tree.links)
        state[ob.name] = row
    json.dumps(state, allow_nan=False)
    return state


def reopen(out):
    before = snapshot()
    require(any(v['type'] == 'MESH' for v in before.values()), 'No meshes to persist')
    path = out / 'professional.blend'
    require(bpy.ops.wm.save_as_mainfile(filepath=str(path)) == {'FINISHED'} and path.is_file(), 'Save failed')
    bpy.context.scene['unsaved'] = True
    require(bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False) == {'FINISHED'}
            and 'unsaved' not in bpy.context.scene and Path(bpy.data.filepath) == path, 'Reload failed')
    after = snapshot()
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    require(not changed, f'Reloaded data mismatch: {changed}')
    return {'matched': True, 'meshes': sorted(n for n, row in after.items() if row['type'] == 'MESH'),
            'objects': len(after), 'bytes': path.stat().st_size}


def probe(out):
    from ops import upstream

    require(bpy.app.background and not bpy.data.filepath and bpy.app.version[:2] == (5, 0)
            and not bpy.app.online_access and Path.cwd() == out and out.parent == ROOT
            and out.name.startswith('.professional-')
            and os.environ.get('BLENDER_USER_RESOURCES') == str(out), 'Expected isolated offline Blender 5.0')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    require(not bpy.context.scene.objects and not bpy.app.online_access, 'Expected empty offline scene')
    near(bpy.context.scene.unit_settings.scale_length, 1)
    p = Probe(out, upstream)
    for fn in (vehicle, bodywork, fit, imaging, calibration, quality, human, head, surface, skins, solids,
               sculpt, topology, uv, finish, metrology, repair, printing, intersection, blockout):
        p.case(fn)
    try:
        reopened = reopen(out)
    except Exception as exc:
        p.errors['reopen'] = f'{type(exc).__name__}: {exc}'
        reopened = None
    return p.report(reopened)


def environment(out):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('DSH_', 'BLENDER_', 'PYTHON'))}
    for key in ('TMP', 'TEMP', 'TMPDIR', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
                'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'BLENDER_USER_RESOURCES',
                'BLENDER_USER_CONFIG', 'BLENDER_USER_SCRIPTS', 'BLENDER_USER_EXTENSIONS'):
        env[key] = str(out)
    return env


def launch():
    from blender_cli import find_blender

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', help='Path to Blender 5.0 (default: BLENDER_BIN or discovery)')
    exe = find_blender(parser.parse_args().blender)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.professional-') as tmp:
        out = Path(tmp).resolve()
        cmd = [exe, '--background', '--factory-startup', '--disable-autoexec', '--offline-mode',
               '--python-exit-code', '1', '--python', Path(__file__).resolve(), '--', out]
        child = subprocess.run(cmd, cwd=out, env=environment(out), capture_output=True, timeout=150)
        path = out / 'report.json'
        if child.returncode or not path.is_file():
            sys.exit((child.stdout + child.stderr).decode('utf-8', errors='replace') or 'No Blender report')
        report = json.loads(path.read_text(encoding='utf-8'))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(bool(report['errors']) or not report['reopen'] or not report['reopen']['matched']
               or set(report['counts']) != {'tested', 'not_tested'})


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SCRIPTS))
    if 'bpy' in sys.modules:
        import bpy
        directory = Path(sys.argv[sys.argv.index('--') + 1])
        (directory / 'report.json').write_text(json.dumps(probe(directory), allow_nan=False), encoding='utf-8')
    else:
        sys.exit(launch())
