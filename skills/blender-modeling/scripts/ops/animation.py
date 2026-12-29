"""Object animation and isolated, camera-independent clay batches."""

from contextlib import contextmanager, ExitStack
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import bpy
from mathutils import Vector
import numpy as np


SPECS = {
    'animate_turntable': {
        'summary': 'Key a linear rotation around one local Euler axis, in degrees.',
        'example': {'object': 'Cube', 'start': 1, 'end': 49, 'axis': 'Z', 'degrees': 360},
        'mutates': True,
    },
    'animate_keyframes': {
        'summary': 'Insert named object transform keys in local coordinates.',
        'example': {'object': 'Cube', 'keyframes': [
            {'frame': 1, 'location': [0, 0, 0]},
            {'frame': 25, 'location': [2, 0, 0]},
        ]},
        'mutates': True,
    },
    'animate_report': {
        'summary': 'Sample evaluated transforms and check for world-space motion.',
        'example': {'object': 'Cube', 'frames': [1, 13, 25, 37, 49], 'expect_motion': True},
        'mutates': False,
    },
    'animate_render': {
        'summary': 'Render fixed-camera studio PNG frames and optionally encode a silent MP4.',
        'example': {'frames': [1, 7, 13, 19], 'width': 320, 'height': 240},
        'mutates': False,
    },
}


def _fields(data, *allowed):
    if not isinstance(data, dict) or data.keys() - set(allowed):
        raise ValueError(f'Expected an object with fields from {allowed}')


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name} must be an integer in [{low}, {high}]')
    return value


def _number(value, name):
    if type(value) not in (float, int) or not -1_000_000 <= value <= 1_000_000:
        raise ValueError(f'{name} must be finite and within +/-1000000')
    return value


def _flag(args, name, default):
    value = args.get(name, default)
    if type(value) is not bool:
        raise ValueError(f'{name} must be a boolean')
    return value


def _frame(value):
    return _integer(value, 'frame', 1, 9999)


def _frames(values, minimum, maximum):
    if not isinstance(values, list) or not minimum <= len(values) <= maximum:
        raise ValueError(f'Expected {minimum} to {maximum} frames')
    frames = [_frame(f) for f in values]
    if frames != sorted(set(frames)):
        raise ValueError('Frames must be strictly increasing')
    return frames


def _object(scene, args):
    name = args.get('object')
    if not isinstance(name, str) or not name.strip() or '\0' in name:
        raise ValueError('Expected a nonempty object name')
    obj = scene.objects.get(name)
    if obj is None or obj.name not in bpy.context.view_layer.objects:
        raise ValueError(f'Object not found in active view layer: {name}')
    return obj


@contextmanager
def _restore_frame(scene):
    frame, subframe, camera = scene.frame_current, scene.frame_subframe, scene.camera
    try:
        yield
    finally:
        scene.frame_set(frame, subframe=subframe)
        if scene.camera != camera:  # Timeline markers can switch cameras.
            scene.camera = camera


def _insert(scene, obj, channels, interpolation):
    ad = obj.animation_data
    if not obj.is_editable or (ad and (ad.drivers or ad.nla_tracks)):
        raise ValueError('Expected an editable object without drivers or NLA tracks')
    if any(path == 'rotation_euler' for path, axis in channels) and obj.rotation_mode in ('QUATERNION', 'AXIS_ANGLE'):
        raise ValueError('Rotation keys require an Euler rotation mode')
    ad = obj.animation_data_create()
    action = ad.action
    if action is None:
        action = ad.action = bpy.data.actions.new(f'{obj.name} Motion')
    elif not action.is_editable or action.users > 1 + int(action.use_fake_user):
        raise ValueError('Expected an editable single-user action')
    ensure = getattr(action, 'fcurve_ensure_for_datablock', None)
    for (path, axis), keys in channels.items():
        if ensure is not None:  # Blender 5: use the object's assigned slot.
            curve = ensure(obj, path, index=axis)
        else:  # Blender 4.2: curves belong directly to the action.
            curve = action.fcurves.find(path, index=axis)
            if curve is None:
                curve = action.fcurves.new(path, index=axis)
        for frame, value in keys:
            point = curve.keyframe_points.insert(frame, value)
            point.interpolation = interpolation
        curve.update()
    scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
    return {'object': obj.name, 'action': action.name, 'interpolation': interpolation,
            'frames': sorted({f for keys in channels.values() for f, _ in keys}),
            'measurements': {'channels': len(channels), 'keys_written': sum(map(len, channels.values()))}}


def _keyframes(scene, args):
    paths = {'location': 'location', 'rotation_degrees': 'rotation_euler', 'scale': 'scale'}
    _fields(args, 'object', 'keyframes', 'interpolation')
    obj = _object(scene, args)
    interpolation = args.get('interpolation', 'LINEAR')
    if interpolation not in ('LINEAR', 'BEZIER', 'CONSTANT'):
        raise ValueError('Expected LINEAR, BEZIER or CONSTANT interpolation')
    rows = args.get('keyframes')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
        raise ValueError('Expected 1 to 256 keyframes')
    channels = {}
    previous = 0
    for row in rows:
        _fields(row, 'frame', *paths)
        frame = _frame(row.get('frame'))
        if frame <= previous or len(row) < 2:
            raise ValueError('Each key needs a transform and a strictly increasing frame')
        previous = frame
        for name, path in paths.items():
            if name not in row:
                continue
            vector = row[name]
            if not isinstance(vector, list) or len(vector) != 3:
                raise ValueError(f'{name} requires three numbers')
            for axis, value in enumerate(vector):
                _number(value, name)
                if name == 'rotation_degrees':
                    value = math.radians(value)
                channels.setdefault((path, axis), []).append((frame, value))
    return _insert(scene, obj, channels, interpolation)


def _turntable(scene, args):
    _fields(args, 'object', 'start', 'end', 'axis', 'degrees')
    obj = _object(scene, args)
    start, end = _frame(args.get('start')), _frame(args.get('end'))
    axis = args.get('axis', 'Z')
    degrees = _number(args.get('degrees', 360), 'degrees')
    if axis not in ('X', 'Y', 'Z') or start >= end or degrees == 0:
        raise ValueError('Expected X/Y/Z, start < end and nonzero degrees')
    index = 'XYZ'.index(axis)
    with _restore_frame(scene):
        scene.frame_set(start)
        initial = obj.rotation_euler[index]
    keys = [(start, initial), (end, initial + math.radians(degrees))]
    result = _insert(scene, obj, {('rotation_euler', index): keys}, 'LINEAR')
    return dict(result, axis=axis, degrees=degrees)


def _report(scene, args):
    _fields(args, 'object', 'frames', 'expect_motion')
    obj = _object(scene, args)
    frames = _frames(args.get('frames'), 2, 256)
    expected = _flag(args, 'expect_motion', True)
    samples = []
    with _restore_frame(scene):
        for frame in frames:
            scene.frame_set(frame)
            ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
            matrix = np.array(ev.matrix_world)
            if not np.isfinite(matrix).all():
                raise ValueError(f'Non-finite world transform at frame {frame}')
            samples.append({'frame': frame, 'world_location': matrix[:3, 3].tolist(),
                            'matrix_world': matrix.tolist()})
    matrices = np.array([sample['matrix_world'] for sample in samples])
    delta = np.diff(matrices, axis=0)
    distance = np.linalg.norm(delta[:, :3, 3], axis=1).sum()
    change = float(np.abs(delta).max())
    moved = change > 1e-5
    return {'object': obj.name, 'samples': samples,
            'measurements': {'path_length': float(distance), 'max_matrix_delta': change, 'moved': moved},
            'checks': {'motion_matches': moved == expected}, 'verdict': 'pass' if moved == expected else 'fail'}


def _candidates(layer):
    if layer.exclude or not layer.is_visible or layer.collection.hide_render:
        return
    yield from layer.collection.objects
    for child in layer.children:
        yield from _candidates(child)


def _meshes(scene, frame, target):
    scene.frame_set(frame)
    graph = bpy.context.evaluated_depsgraph_get()
    for obj in dict.fromkeys(_candidates(bpy.context.view_layer.layer_collection)):
        if obj.type != 'MESH' or (target and obj != target) or not obj.visible_get():
            continue
        ev = obj.evaluated_get(graph)
        if ev.hide_render or not ev.visible_camera or not ev.data.polygons:
            continue
        if not ev.is_instancer or ev.show_instancer_for_render:
            yield ev


def _fit(scene, frames, target, studio):
    # Fit only vertices used by faces, in camera space. One fit for the whole
    # batch preserves translation and scale changes without zooming per frame.
    axes = np.array(studio.camera.rotation_euler.to_matrix())
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    origin = None
    for frame in frames:
        corners = 0
        for ev in _meshes(scene, frame, target):
            mesh = ev.data
            corners += len(mesh.loops)
            if corners > 2_000_000 or len(mesh.vertices) > 2_000_000:
                raise ValueError('Mesh exceeds preview geometry budget')
            xyz = np.empty((len(mesh.vertices), 3), dtype=np.float32)
            mesh.vertices.foreach_get('co', xyz.ravel())
            indices = np.empty(len(mesh.loops), dtype=np.int32)
            mesh.loops.foreach_get('vertex_index', indices)
            matrix = np.array(ev.matrix_world)
            if origin is None:
                origin = matrix[:3, 3].copy()
            points = xyz[indices] @ (matrix[:3, :3].T @ axes)
            points += (matrix[:3, 3] - origin) @ axes
            low = np.minimum(low, points.min(axis=0))
            high = np.maximum(high, points.max(axis=0))
        if not corners:
            raise ValueError(f'No visible renderable mesh faces at frame {frame}')
    extent = high - low
    if not np.isfinite(extent).all() or max(extent[:2]) <= 0:
        raise ValueError('Invalid or empty mesh bounds')
    # Normalize depth too, keeping the whole subject inside the clipping planes.
    factor = 2 / max(extent)
    width, height = studio.render.resolution_x, studio.render.resolution_y
    fit = max(extent[0] / width, extent[1] / height) * max(width, height)
    studio.camera.data.ortho_scale = 1.12 * factor * fit
    return origin + axes @ ((low + high) / 2), factor


def _owned(stack, collection, data):
    stack.callback(collection.remove, data, do_unlink=True)
    return data


def _link(stack, studio, data, position):
    obj = _owned(stack, bpy.data.objects, bpy.data.objects.new('Batch', data))
    studio.collection.objects.link(obj)
    obj.location = position
    return obj


def _render_result():
    return next((im for im in bpy.data.images if im.type == 'RENDER_RESULT'), None)


def _discard_result():
    result = _render_result()
    if result is not None:
        bpy.data.images.remove(result)


def _studio(stack, width, height):
    if _render_result() is None:
        stack.callback(_discard_result)
    studio = _owned(stack, bpy.data.scenes, bpy.data.scenes.new('Batch'))
    render = studio.render
    render.use_compositing = render.use_sequencer = False
    render.engine = 'CYCLES'
    render.resolution_x, render.resolution_y, render.resolution_percentage = width, height, 100
    render.film_transparent = True
    render.image_settings.file_format = 'PNG'
    render.image_settings.color_mode = 'RGBA'
    render.image_settings.color_depth = '8'
    studio.cycles.device = 'CPU'
    studio.cycles.samples = 8
    studio.cycles.max_bounces = 1
    studio.cycles.use_denoising = True
    studio.cycles.denoiser = 'OPENIMAGEDENOISE'
    studio.cycles.denoising_use_gpu = False
    studio.cycles.use_adaptive_sampling = False
    studio.cycles.seed = 0
    camera = _owned(stack, bpy.data.cameras, bpy.data.cameras.new('Batch'))
    camera.type = 'ORTHO'
    studio.camera = _link(stack, studio, camera, (3, -4, 2.5))
    studio.camera.rotation_euler = (-studio.camera.location).to_track_quat('-Z', 'Y').to_euler()
    for position, power in [((-3, -4, 5), 650), ((4, -1, 2), 260), ((1, 3, 4), 400)]:
        light = _owned(stack, bpy.data.lights, bpy.data.lights.new('Batch', 'AREA'))
        light.size, light.energy = 4, power
        obj = _link(stack, studio, light, position)
        obj.rotation_euler = (-obj.location).to_track_quat('-Z', 'Y').to_euler()
    return studio


def _still(studio, meshes, center, factor, path):
    with ExitStack() as stack:
        for ev in meshes:
            mesh = _owned(stack, bpy.data.meshes, bpy.data.meshes.new_from_object(ev))
            mesh.animation_data_clear()
            mesh.materials.clear()
            matrix = ev.matrix_world.copy()
            matrix.translation = Vector((np.array(matrix.translation) - center) * factor)
            for i in range(3):
                for j in range(3):
                    matrix[i][j] *= factor
            mesh.transform(matrix)
            _link(stack, studio, mesh, (0, 0, 0))
        # Never write via a scene's filepath, including any path templates in the source.
        if bpy.ops.render.render(scene=studio.name, write_still=False) != {'FINISHED'}:
            raise RuntimeError('Blender render failed')
        _render_result().save_render(str(path), scene=studio)
        image = _owned(stack, bpy.data.images, bpy.data.images.load(str(path), check_existing=False))
        if tuple(image.size) != (studio.render.resolution_x, studio.render.resolution_y):
            raise RuntimeError('Unexpected rendered dimensions')
        pixels = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(pixels)
        visible = int(np.count_nonzero(pixels[3::4] >= 0.5))
        if visible < 4:
            raise ValueError(f'No appreciable mesh coverage in {path.name}')
        return visible


def _encoder(out):
    # Do not resolve programs from the working directory or job output.
    for directory in os.get_exec_path():
        root = Path(directory)
        if not root.is_absolute() or root.resolve() in (Path.cwd(), out):
            continue
        exe = root / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
        if exe.is_file() and os.access(exe, os.X_OK):
            return exe
    raise ValueError('mp4 requires FFmpeg with libx264 on the host PATH')


def _encode(exe, paths, fps, movie):
    cmd = [exe, '-nostdin', '-v', 'error', '-n', '-protocol_whitelist', 'pipe',
           '-f', 'image2pipe', '-framerate', str(fps), '-c:v', 'png', '-i', 'pipe:0',
           '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', movie.name]
    subprocess.run(cmd, input=b''.join(path.read_bytes() for path in paths),
                   cwd=movie.parent, check=True, timeout=120)
    with movie.open('rb') as stream:
        if stream.read(12)[4:8] != b'ftyp':
            raise RuntimeError('Invalid MP4 output')


def _render(scene, args, out):
    _fields(args, 'object', 'frames', 'width', 'height', 'mp4', 'fps')
    frames = _frames(args.get('frames'), 1, 64)
    target = _object(scene, args) if 'object' in args else None
    width = _integer(args.get('width', 320), 'width', 64, 1024)
    height = _integer(args.get('height', 240), 'height', 64, 1024)
    mp4 = _flag(args, 'mp4', False)
    fps = _integer(args.get('fps', 24), 'fps', 1, 60)
    if width * height * len(frames) > 16_777_216:
        raise ValueError('Batch exceeds 16 megapixels')
    if mp4 and (width % 2 or height % 2):
        raise ValueError('MP4 requires even dimensions')
    if not mp4 and 'fps' in args:
        raise ValueError('fps requires mp4')
    out = out.resolve(strict=True)
    if not out.is_dir():
        raise NotADirectoryError(out)
    files = [f'frame_{frame:04d}.png' for frame in frames]
    outputs = files + (['animation.mp4'] if mp4 else [])
    for name in outputs:
        if os.path.lexists(out / name):
            raise FileExistsError(out / name)
    encoder = _encoder(out) if mp4 else None
    with tempfile.TemporaryDirectory(dir=out) as temp:
        paths = [Path(temp) / name for name in files]
        with _restore_frame(scene), ExitStack() as stack:
            studio = _studio(stack, width, height)
            center, factor = _fit(scene, frames, target, studio)
            coverage = [_still(studio, _meshes(scene, frame, target), center, factor, path)
                        for frame, path in zip(frames, paths)]
        if mp4:
            _encode(encoder, paths, fps, Path(temp) / 'animation.mp4')
        # Preflight catches normal collisions; exclusive creation also covers races.
        for name in outputs:
            with (Path(temp) / name).open('rb') as source, (out / name).open('xb') as dest:
                shutil.copyfileobj(source, dest)
    result = {'frames': frames, 'files': outputs, 'width': width, 'height': height,
              'measurements': {'frame_count': len(frames), 'visible_pixels': coverage},
              'checks': {'visible': True}, 'verdict': 'pass'}
    if mp4:
        result.update(fps=fps, audio=False)
    return result


def run(op: str, args: dict, out: Path) -> dict:
    scene = bpy.context.scene
    if op == 'animate_turntable':
        return _turntable(scene, args)
    if op == 'animate_keyframes':
        return _keyframes(scene, args)
    if op == 'animate_report':
        return _report(scene, args)
    if op == 'animate_render':
        return _render(scene, args, out)
    raise ValueError(f'Unknown animation operation: {op}')
