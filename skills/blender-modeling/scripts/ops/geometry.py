"""Bounded, data-only mesh operations for Blender. See docs/geometry.md."""

import math
import os
from pathlib import Path
import shutil
import tempfile

import bmesh
import bpy
from mathutils import Matrix, Vector


# Each example also lists the complete set of accepted arguments.
SPECS = {
    'geo_box': {
        'summary': 'Create a solid axis-aligned box in millimeters.',
        'example': {'name': 'Plate', 'size_mm': [80, 40, 8], 'center_mm': [0, 0, 0]},
        'mutates': True,
    },
    'geo_cylinder': {
        'summary': 'Create a capped cylinder along Z.',
        'example': {'name': 'Drill', 'radius_mm': 4, 'depth_mm': 12, 'center_mm': [-20, 0, 0], 'segments': 48},
        'mutates': True,
    },
    'geo_sphere': {
        'summary': 'Create a UV sphere with half as many rings as segments.',
        'example': {'name': 'Ball', 'radius_mm': 10, 'center_mm': [0, 60, 0], 'segments': 48},
        'mutates': True,
    },
    'geo_loft': {
        'summary': 'Loft a solid through circular [height, radius] sections along Z.',
        'example': {'name': 'Boss', 'sections_mm': [[0, 12], [5, 12], [20, 6]],
                    'center_mm': [60, 0, 0], 'segments': 48},
        'mutates': True,
    },
    'geo_sweep': {
        'summary': 'Sweep a solid circular profile along an open 3D polyline.',
        'example': {'name': 'Handle', 'path_mm': [[0, 30, 0], [0, 30, 20], [30, 30, 20], [30, 30, 0]],
                    'radius_mm': 2, 'segments': 32},
        'mutates': True,
    },
    'geo_array': {
        'summary': 'Bake a linear array in local axes into one mesh, including the original.',
        'example': {'target': 'Drill', 'count': 3, 'offset_mm': [20, 0, 0]},
        'mutates': True,
    },
    'geo_boolean': {
        'summary': 'Bake an exact solid difference, union or intersection; optionally hide the cutter.',
        'example': {'target': 'Plate', 'cutter': 'Drill', 'operation': 'DIFFERENCE', 'hide_cutter': True},
        'mutates': True,
    },
    'geo_bevel': {
        'summary': 'Bake a clamped bevel on edges with angles above 30 degrees.',
        'example': {'target': 'Plate', 'width_mm': 0.5, 'segments': 3},
        'mutates': True,
    },
    'geo_material': {
        'summary': 'Assign a new opaque Principled material to every face of a mesh.',
        'example': {'target': 'Plate', 'name': 'Aluminum', 'color': [0.8, 0.81, 0.83],
                    'metallic': 0.9, 'roughness': 0.32},
        'mutates': True,
    },
    'geo_export': {
        'summary': 'Export visible mesh geometry to a new model.glb, model.obj or model.fbx.',
        'example': {'format': 'GLB'},
        'mutates': False,
    },
}


MAX_CORNERS = 1_000_000
MIN_SPAN = 0.01 * (1 - 1e-6)  # Allow float32 rounding of a 0.01 mm vector.


def _number(value, field, low=0.01, high=100_000):
    if type(value) not in (float, int) or not low <= value <= high:
        raise ValueError(f'{field} must be a finite number in [{low}, {high}]')
    return float(value)


def _integer(value, field, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{field} must be an integer in [{low}, {high}]')
    return value


def _vector(value, field, low=-1_000_000, high=1_000_000):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f'{field} must contain three numbers')
    return Vector([_number(c, field, low, high) for c in value])


def _name(value):
    if (not isinstance(value, str) or not value.isprintable() or not value.strip()
            or len(value.encode('utf-8')) > 63 or '/' in value or '\\' in value):
        raise ValueError('Expected a printable name of 1–63 UTF-8 bytes without path separators')
    return value


def _choice(value, choices):
    if not isinstance(value, str) or value.upper() not in choices:
        raise ValueError('Expected one of: ' + ', '.join(choices))
    return value.upper()


def _budget(corners):
    if corners > MAX_CORNERS:
        raise ValueError('Geometry exceeds the face-corner budget')


def _rings(bm, frames, segments):
    """Bridge oriented rings in order, with outward-facing end caps."""
    circle = [(math.cos(math.tau*i/segments), math.sin(math.tau*i/segments)) for i in range(segments)]
    previous = None
    for center, u, v in frames:
        ring = [bm.verts.new(center + u*x + v*y) for x, y in circle]
        if previous is None:
            bm.faces.new(ring[::-1])
        else:
            for i in range(segments):
                bm.faces.new((previous[i-1], previous[i], ring[i], ring[i-1]))
        previous = ring
    bm.faces.new(previous)


def _rows(value, field):
    if not isinstance(value, list) or not 2 <= len(value) <= 128:
        raise ValueError(f'{field} needs 2–128 rows')
    return value


def _loft(sections):
    last = None
    for row in _rows(sections, 'sections_mm'):
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError('Each section must be [height, radius]')
        z = _number(row[0], 'height', -100_000, 100_000)
        r = _number(row[1], 'radius')
        if last is not None and z - last < 0.01:
            raise ValueError('Section heights must increase by at least 0.01 mm')
        last = z
        yield Vector((0, 0, z)), Vector((r, 0, 0)), Vector((0, r, 0))


def _sweep(points, radius):
    # Transport a perpendicular frame along straight spans. At each corner,
    # intersect the incoming cylinder with the bisector plane (a miter).
    spans = [b - a for a, b in zip(points, points[1:])]
    directions = [span.normalized() for span in spans]
    if any(span.length < MIN_SPAN for span in spans) or len(set(map(tuple, points))) != len(points):
        raise ValueError('Expected distinct path points with spans of at least 0.01 mm')
    u = directions[0].orthogonal().normalized() * radius
    inset = 0
    for i, point in enumerate(points):
        before = directions[max(0, i-1)]
        after = directions[min(i, len(directions)-1)]
        normal = (before + after).normalized()
        cosine = normal.dot(before)
        if cosine < 0.25:
            raise ValueError('Sweep turn is too sharp')
        reach = radius * normal.cross(before).length / cosine
        if i and inset + reach >= spans[i-1].length:
            raise ValueError('Sweep bends overlap; lengthen the span or reduce radius_mm')
        inset = reach
        v = before.cross(u)
        yield point, u - before*(u.dot(normal)/cosine), v - before*(v.dot(normal)/cosine)
        u = before.rotation_difference(after) @ u


def _create(op, args, unit):
    name = _name(args.get('name'))
    if bpy.data.objects.get(name) is not None:
        raise ValueError(f'Object already exists: {name}')
    center = _vector(args.get('center_mm', [0, 0, 0]), 'center_mm')
    segments = _integer(args.get('segments', 48), 'segments', 8, 256)
    bm = bmesh.new()
    try:
        if op == 'geo_box':
            size = _vector(args.get('size_mm'), 'size_mm', 0.01, 100_000)
            bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Diagonal((*size, 1)))
        elif op == 'geo_loft':
            _rings(bm, _loft(args.get('sections_mm')), segments)
        else:
            radius = _number(args.get('radius_mm'), 'radius_mm')
            if op == 'geo_cylinder':
                depth = _number(args.get('depth_mm'), 'depth_mm')
                bmesh.ops.create_cone(bm, cap_ends=True, segments=segments, radius1=radius,
                                      radius2=radius, depth=depth)
            elif op == 'geo_sphere':
                bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=segments//2, radius=radius)
            else:
                path = [_vector(row, 'path_mm') for row in _rows(args.get('path_mm'), 'path_mm')]
                center = path[0]
                _rings(bm, _sweep([p - center for p in path], radius), segments)
        bm.transform(Matrix.Scale(unit, 4))
        if any(e.calc_length() == 0 for e in bm.edges) or any(f.calc_area() == 0 for f in bm.faces):
            raise ValueError('Geometry too small for the given coordinates')
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
    finally:
        bm.free()
    scene = bpy.context.scene
    if not bpy.data.filepath and not scene.objects and scene.unit_settings.system == 'METRIC':
        scene.unit_settings.length_unit = 'MILLIMETERS'
    obj = bpy.data.objects.new(name, mesh)
    obj.location = center * unit
    scene.collection.objects.link(obj)
    return obj


def _target(name):
    obj = bpy.context.view_layer.objects.get(_name(name))
    if obj is None or obj.type != 'MESH' or not obj.data.polygons:
        raise ValueError(f'Expected a mesh with faces in the active view layer: {name}')
    if (obj.library or obj.override_library or obj.data.library or obj.data.users != 1
            or len(obj.users_scene) != 1 or obj.mode != 'OBJECT'):
        raise ValueError(f'Expected a local single-user mesh in object mode: {name}')
    _budget(max(len(obj.data.loops), len(obj.data.vertices), len(obj.data.edges)))
    return obj


def _solid(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        if (not bm.faces or any(not e.is_contiguous or e.calc_length() == 0 for e in bm.edges)
                or any(not v.is_manifold or not math.isfinite(v.co.length_squared) for v in bm.verts)
                or any(f.calc_area() == 0 for f in bm.faces)):
            raise ValueError('Expected a nonempty closed mesh with consistent winding')
    finally:
        bm.free()


def _bake(obj, kind, **settings):
    # Evaluate a temporary modifier without changing selection or invoking Apply
    # in the wrong context. Commit only a checked result, never an empty cut.
    original = obj.data
    mod = obj.modifiers.new('Geometry', kind)
    try:
        for key, value in settings.items():
            setattr(mod, key, value)
        graph = bpy.context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(graph)
        _budget(len(evaluated.data.loops))
        _solid(evaluated.data)
        result = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=graph)
    finally:
        obj.modifiers.remove(mod)
    obj.data = result
    if not original.users:
        bpy.data.meshes.remove(original)


def _edit(op, args, obj, unit):
    if obj.modifiers or obj.data.shape_keys or not obj.visible_get():
        raise ValueError('Bake operations require a visible target without modifiers or shape keys')
    bpy.context.view_layer.update()
    if not obj.matrix_world.to_3x3().is_orthogonal:
        raise ValueError('Apply object and parent scales before editing')
    corners = len(obj.data.loops)
    _solid(obj.data)
    if op == 'geo_array':
        count = _integer(args.get('count'), 'count', 2, 256)
        _budget(corners * count)
        offset = _vector(args.get('offset_mm'), 'offset_mm')
        if offset.length < MIN_SPAN:
            raise ValueError('Array offset must be at least 0.01 mm')
        _bake(obj, 'ARRAY', count=count, use_relative_offset=False, use_constant_offset=True,
              constant_offset_displace=offset * unit)
    elif op == 'geo_bevel':
        width = _number(args.get('width_mm'), 'width_mm')
        segments = _integer(args.get('segments', 3), 'segments', 1, 16)
        _budget(corners * (segments+1)**2)
        _bake(obj, 'BEVEL', width=width * unit, segments=segments, limit_method='ANGLE',
              angle_limit=math.radians(30), use_clamp_overlap=True)
    else:
        cutter = _target(args.get('cutter'))
        operation = _choice(args.get('operation', 'DIFFERENCE'), ('DIFFERENCE', 'UNION', 'INTERSECT'))
        hide = args.get('hide_cutter', True)
        if type(hide) is not bool or cutter == obj or cutter.modifiers or cutter.data.shape_keys:
            raise ValueError('Expected a separate plain mesh cutter and boolean hide_cutter')
        if not cutter.matrix_world.to_3x3().is_orthogonal:
            raise ValueError('Apply cutter and parent scales before editing')
        if corners * len(cutter.data.loops) > 100_000_000:
            raise ValueError('Boolean pair too large')
        _solid(cutter.data)
        _bake(obj, 'BOOLEAN', object=cutter, operation=operation, solver='EXACT')
        if hide:
            cutter.hide_set(True)
            cutter.hide_render = True


def _material(obj, args):
    name = _name(args.get('name'))
    if bpy.data.materials.get(name) is not None or len(obj.material_slots) >= 256:
        raise ValueError('Expected an unused material name and fewer than 256 existing slots')
    color = (*_vector(args.get('color'), 'color', 0, 1), 1)
    metal = _number(args.get('metallic', 0), 'metallic', 0, 1)
    rough = _number(args.get('roughness', 0.5), 'roughness', 0, 1)
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:  # Opt in on 4.2; nodes are always enabled on 5.0.
        mat.use_nodes = True
    mat.diffuse_color, mat.metallic, mat.roughness = color, metal, rough
    shader = next(node for node in mat.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
    shader.inputs['Base Color'].default_value = color
    shader.inputs['Metallic'].default_value = metal
    shader.inputs['Roughness'].default_value = rough
    obj.data.materials.append(mat)
    index = len(obj.data.materials) - 1
    obj.data.polygons.foreach_set('material_index', [index] * len(obj.data.polygons))
    obj.active_material_index = index
    obj.data.update()


def _snapshot(scene, scale):
    graph = bpy.context.evaluated_depsgraph_get()
    total = 0
    for obj in bpy.context.view_layer.objects:
        if obj.type != 'MESH' or not obj.visible_get():
            continue
        source = obj.evaluated_get(graph)
        if not source.data.polygons:
            continue
        total += max(len(source.data.loops), len(source.data.vertices), len(source.data.edges))
        _budget(total)
        if len(scene.objects) >= 512:
            raise ValueError('Too many meshes for static export')
        mesh = bpy.data.meshes.new_from_object(source)
        mesh.materials.clear()
        mesh.name = 'Geometry'
        part = bpy.data.objects.new('Part', mesh)
        scene.collection.objects.link(part)
        transform = Matrix.Scale(scale, 4) @ source.matrix_world
        mesh.transform(transform)
        if any(not math.isfinite(v.co.length_squared) for v in mesh.vertices):
            raise ValueError('Cannot export nonfinite world coordinates')
        if transform.is_negative:
            mesh.flip_normals()
    if not scene.objects:
        raise ValueError('No visible mesh faces to export')


def _write_snapshot(path, fmt):
    # Isolate export from source scene settings, other scenes, texture paths,
    # animation, and user-controlled names. Coordinates are baked in meters.
    window = bpy.context.window
    previous, layer = window.scene, window.view_layer
    scene = bpy.data.scenes.new('Geometry export')
    try:
        _snapshot(scene, previous.unit_settings.scale_length)
        window.scene = scene
        filepath = str(path)
        if fmt == 'GLB':
            status = bpy.ops.export_scene.gltf(filepath=filepath, export_format='GLB', use_active_scene=True,
                                               export_materials='NONE', export_animations=False, export_morph=False)
        elif fmt == 'OBJ':
            status = bpy.ops.wm.obj_export(filepath=filepath, export_materials=False)
        else:
            status = bpy.ops.export_scene.fbx(filepath=filepath, object_types={'MESH'}, bake_anim=False,
                                              path_mode='STRIP', embed_textures=False)
        if status != {'FINISHED'} or not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f'{fmt} export did not finish')
    finally:
        window.scene = previous
        window.view_layer = layer
        for part in list(scene.objects):
            mesh = part.data
            bpy.data.objects.remove(part, do_unlink=True)
            bpy.data.meshes.remove(mesh)
        bpy.data.scenes.remove(scene)


def _export(args, out):
    fmt = _choice(args.get('format'), ('GLB', 'OBJ', 'FBX'))
    # out is the parent's private directory, never a field in the JSON payload.
    if not out.is_absolute() or not out.is_dir() or out.resolve(strict=True) != out:
        raise ValueError('Expected a canonical absolute output directory')
    destination = out / ('model.' + fmt.lower())
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(prefix='geo-', dir=out) as tmp:
        path = Path(tmp) / destination.name
        if len(os.fsencode(path)) >= 1024:
            raise ValueError('Export path exceeds Blender path limit')
        _write_snapshot(path, fmt)
        with path.open('rb') as source, destination.open('xb') as output:
            shutil.copyfileobj(source, output)
    return {'file': destination.name, 'bytes': destination.stat().st_size, 'format': fmt}


def run(op: str, args: dict, out: Path) -> dict:
    if not isinstance(op, str) or op not in SPECS or not isinstance(args, dict):
        raise ValueError('Expected a known geometry operation and a JSON object')
    if args.keys() - SPECS[op]['example'].keys():
        raise ValueError(f'Unexpected argument for {op}')
    if op == 'geo_export':
        return _export(args, out)
    unit = 0.001 / bpy.context.scene.unit_settings.scale_length
    if 'target' in SPECS[op]['example']:
        obj = _target(args.get('target'))
        if op == 'geo_material':
            _material(obj, args)
        else:
            _edit(op, args, obj, unit)
    else:
        obj = _create(op, args, unit)
    bpy.context.view_layer.update()
    return {'name': obj.name, 'vertices': len(obj.data.vertices), 'faces': len(obj.data.polygons),
            'dimensions_mm': [d / unit for d in obj.dimensions]}
