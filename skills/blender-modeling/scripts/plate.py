"""Build a drilled aluminum plate. Blender arguments: -- OUTPUT_DIRECTORY [--length-mm 100]"""

import argparse
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector


MM = 0.001


def mesh_object(name, bm):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def material(name, color, metallic, roughness):
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    inputs = mat.node_tree.nodes.get('Principled BSDF').inputs
    inputs['Base Color'].default_value = (*color, 1)
    inputs['Metallic'].default_value = metallic
    inputs['Roughness'].default_value = roughness
    return mat


def make_plate(length):
    # Model in millimeters, then bake the conversion to meters into the mesh.
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Diagonal((length, 60, 20, 1)))
    rim = [e for e in bm.edges if all(v.co.z > 0 for v in e.verts)]
    bmesh.ops.bevel(bm, geom=rim, affect='EDGES', offset=2, segments=16, profile=0.5)
    plate = mesh_object('Plate', bm)

    # Cut all four bores at once. Overrun both faces to avoid coplanar caps.
    bm = bmesh.new()
    inset = length / 2 - 10
    for x in (-inset, inset):
        for y in (-20, 20):
            bmesh.ops.create_cone(bm, cap_ends=True, segments=96, radius1=2.5,
                                  radius2=2.5, depth=24, matrix=Matrix.Translation((x, y, 0)))
    drills = mesh_object('Drills', bm)
    cut = plate.modifiers.new('Through holes', 'BOOLEAN')
    cut.operation = 'DIFFERENCE'
    cut.solver = 'EXACT'
    cut.object = drills
    bpy.context.view_layer.objects.active = plate
    plate.select_set(True)
    bpy.ops.object.modifier_apply(modifier=cut.name)
    bpy.data.meshes.remove(drills.data)

    # Smooth the curved surfaces but preserve the bore lips and corner seams.
    bm = bmesh.new()
    bm.from_mesh(plate.data)
    bm.normal_update()
    for face in bm.faces:
        face.smooth = True
    for edge in bm.edges:
        if not edge.is_contiguous:
            raise RuntimeError('Plate is not a consistently wound closed solid')
        edge.smooth = edge.calc_face_angle() < math.radians(10)
    bm.to_mesh(plate.data)
    bm.free()
    plate.data.transform(Matrix.Scale(MM, 4))
    plate.data.materials.append(material('Satin aluminum', (0.83, 0.85, 0.88), 0.9, 0.32))
    return plate


def softbox(name, position, width, height, watts, scale):
    light = bpy.data.lights.new(name, 'AREA')
    light.shape = 'RECTANGLE'
    light.size, light.size_y = width * scale, height * scale
    light.energy = watts * scale**2
    obj = bpy.data.objects.new(name, light)
    bpy.context.collection.objects.link(obj)
    obj.location = Vector(position) * scale
    obj.rotation_euler = (-obj.location).to_track_quat('-Z', 'Y').to_euler()


def render_views(scene, plate, output):
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 6
    scene.cycles.max_bounces = 2
    scene.cycles.use_denoising = True
    scene.render.resolution_x, scene.render.resolution_y = 640, 480
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.world.node_tree.nodes.get('Background').inputs['Color'].default_value = (0.15, 0.18, 0.23, 1)

    # Expand the studio for long plates while keeping the same exposure.
    bpy.context.view_layer.update()
    scale = max(1, plate.dimensions.x / (100 * MM))
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=2 * scale)
    floor = mesh_object('Studio floor', bm)
    floor.visible_glossy = False
    floor.data.materials.append(material('Slate', (0.024, 0.039, 0.065), 0, 0.8))
    softbox('Key', (-0.045, 0.11, 0.105), 0.085, 0.19, 0.45, scale)
    softbox('Fill', (-0.08, -0.12, 0.03), 0.075, 0.15, 0.48, scale)
    softbox('Rim', (0.13, 0.055, 0.04), 0.04, 0.14, 0.28, scale)

    camera = bpy.data.cameras.new('Orthographic')
    camera.type = 'ORTHO'
    scene.camera = bpy.data.objects.new('Camera', camera)
    bpy.context.collection.objects.link(scene.camera)
    for name, direction in [('front', (0, -1, 0)), ('top', (0, 0, 1)), ('isometric', (1, -1, 1))]:
        # Use the floor as a vertical backdrop for the head-on shot.
        floor.rotation_euler.x = math.pi / 2 if name == 'front' else 0
        floor.location = (0, 0.22 * scale, 0) if name == 'front' else (0, 0, -10 * MM)
        axis = Vector(direction).normalized()
        rotation = (-axis).to_track_quat('-Z', 'Y')
        scene.camera.location = axis * scale
        scene.camera.rotation_euler = rotation.to_euler()
        # Fit the projected bounding box into a 4:3 frame, including a margin.
        corners = [rotation.inverted() @ Vector(p) for p in plate.bound_box]
        camera.ortho_scale = 2.4 * max(max(abs(p.x), abs(p.y) * 4 / 3) for p in corners)
        scene.render.filepath = str(output / f'{name}.png')
        bpy.ops.render.render(write_still=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--length-mm', type=float, default=100)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    if not math.isfinite(args.length_mm) or args.length_mm < 40:
        parser.error('--length-mm must be finite and at least 40')
    output = args.output.resolve()
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete()
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.scale_length = 1
    scene.unit_settings.length_unit = 'MILLIMETERS'
    plate = make_plate(args.length_mm)
    for area in bpy.context.screen.areas:
        if area.type == 'VIEW_3D':
            area.spaces.active.region_3d.view_distance = args.length_mm * MM * 2
    # Keep the deliverable free of studio geometry and cameras.
    bpy.ops.wm.save_as_mainfile(filepath=str(output / 'part.blend'), copy=True)
    render_views(scene, plate, output)


if __name__ == '__main__':
    main()
