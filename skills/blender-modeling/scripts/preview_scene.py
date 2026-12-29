"""Render clay previews without saving the loaded file. Blender arguments: -- OUTPUT_DIR

Snapshot the active view layer at the current frame using viewport evaluation,
not render-only modifiers. Include directly visible, render-enabled mesh objects
with faces. Skip non-meshes and separate instances (realize instances first).
"""

import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector


VIEWS = {'front': (0, -1, 0), 'top': (0, 0, 1), 'isometric': (1, -1, 1)}


def candidates(layer):
    # An object may have more than one path through the collection tree.
    if layer.exclude or not layer.is_visible or layer.collection.hide_render:
        return
    yield from layer.collection.objects
    for child in layer.children:
        yield from candidates(child)


def snapshot():
    graph = bpy.context.evaluated_depsgraph_get()
    parts = []
    for obj in dict.fromkeys(candidates(bpy.context.view_layer.layer_collection)):
        if obj.type != 'MESH' or not obj.visible_get():
            continue
        ev = obj.evaluated_get(graph)
        if ev.hide_render or not ev.visible_camera or not ev.data.polygons:
            continue
        if ev.is_instancer and not ev.show_instancer_for_render:
            continue
        mesh = bpy.data.meshes.new_from_object(ev, depsgraph=graph)
        mesh.animation_data_clear()
        mesh.materials.clear()

        # Rebase translations before adding local detail, in double precision.
        matrix = np.array(ev.matrix_world, dtype=np.float64)
        if not parts:
            origin = matrix[:3, 3].copy()
        xyz = np.empty((len(mesh.vertices), 3), dtype=np.float32)
        mesh.vertices.foreach_get('co', xyz.ravel())
        points = xyz @ matrix[:3, :3].T + (matrix[:3, 3] - origin)
        # Loose geometry casts no rays and should not affect framing.
        indices = np.empty(len(mesh.loops), dtype=np.int32)
        mesh.loops.foreach_get('vertex_index', indices)
        used = np.zeros(len(points), dtype=bool)
        used[indices] = True
        points[~used] = points[indices[0]]
        parts.append((mesh, points))
    if not parts:
        raise ValueError('No visible, render-enabled mesh objects with faces in the active view layer')

    low = np.min([p.min(axis=0) for _, p in parts], axis=0)
    high = np.max([p.max(axis=0) for _, p in parts], axis=0)
    span = (high - low).max()
    if not np.isfinite(span) or span <= 0:
        raise ValueError('Mesh bounds are non-finite or have zero extent')
    # Fit inside [-1, 1]^3 so lights, camera distance and clipping are unit-independent.
    for mesh, points in parts:
        points -= (low + high) / 2
        points *= 2 / span
        mesh.vertices.foreach_set('co', points.astype(np.float32).ravel())
        mesh.update()
    return parts, (high - low) / span


def material(name, color):
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    inputs = mat.node_tree.nodes['Principled BSDF'].inputs
    inputs['Base Color'].default_value = (*color, 1)
    inputs['Roughness'].default_value = 0.55
    return mat


def studio(parts):
    scene = bpy.data.scenes.new('Preview')
    render = scene.render
    render.use_compositing = render.use_sequencer = False
    render.engine = 'CYCLES'
    render.resolution_x, render.resolution_y, render.resolution_percentage = 640, 480, 100
    render.image_settings.file_format = 'PNG'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 6
    scene.cycles.max_bounces = 2
    scene.cycles.use_denoising = True
    scene.world = bpy.data.worlds.new('Studio')
    if bpy.app.version < (5, 0, 0):
        scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.15, 0.17, 0.21, 1)

    def link(data):
        obj = bpy.data.objects.new(data.name, data)
        scene.collection.objects.link(obj)
        return obj

    clay = material('Clay', (0.62, 0.61, 0.59))
    for mesh, _ in parts:
        mesh.materials.append(clay)
        link(mesh)
    plane = bpy.data.meshes.new('Backdrop')
    plane.from_pydata([(-10, -10, 0), (10, -10, 0), (10, 10, 0), (-10, 10, 0)], [], [(0, 1, 2, 3)])
    plane.materials.append(material('Slate', (0.035, 0.052, 0.08)))
    backdrop = link(plane)
    for name, position, size, power in [
        ('Key', (-3, -4, 5), 4, 640), ('Fill', (4, -2, 2), 4, 110), ('Rim', (-1, 3, 4), 3, 420),
    ]:
        light = bpy.data.lights.new(name, 'AREA')
        light.size, light.energy = size, power
        box = link(light)
        box.location = position
        box.rotation_euler = (-box.location).to_track_quat('-Z', 'Y').to_euler()
    camera = bpy.data.cameras.new('Preview')
    camera.type = 'ORTHO'
    camera.clip_start, camera.clip_end = 0.01, 20
    scene.camera = link(camera)
    return scene, backdrop


def main(output):
    if not output.is_dir():
        raise NotADirectoryError(output)
    parts, half_size = snapshot()
    scene, backdrop = studio(parts)
    bpy.context.window.scene = scene
    camera = scene.camera
    camera.rotation_mode = 'QUATERNION'
    for name, direction in VIEWS.items():
        rotation = Quaternion() if name == 'top' else Vector(direction).to_track_quat('Z', 'Y')
        camera.rotation_quaternion = rotation
        # Project actual vertices, not a world box that can dwarf a diagonal mesh.
        axes = np.array(rotation.to_matrix())[:, :2]
        low, high = np.full(2, np.inf), np.full(2, -np.inf)
        for _, points in parts:
            xy = points @ axes
            low = np.minimum(low, xy.min(axis=0))
            high = np.maximum(high, xy.max(axis=0))
        width, height = high - low
        camera.data.ortho_scale = 1.18 * max(width, height * 4 / 3, 1e-4)
        center = (low + high) / 2
        camera.location = rotation @ Vector((*center, 5))
        front = name == 'front'
        backdrop.rotation_euler.x = np.pi / 2 if front else 0
        backdrop.location = (0, half_size[1] + 0.02, 0) if front else (0, 0, -half_size[2] - 0.002)
        scene.render.filepath = str(output / f'{name}.png')
        bpy.ops.render.render(scene=scene.name, write_still=True)


if __name__ == '__main__':
    directory, = sys.argv[sys.argv.index('--') + 1:]
    main(Path(directory).resolve())
