"""Read-only snapshots of the current Blender scene and view layer."""

from math import isfinite

import bpy


_MAX_ITEMS = 100


def _numbers(values):
    return [v if isfinite(v) else None for v in values]


def _object_info(obj, layer, graph, mm_per_unit):
    info = {
        "name": obj.name,
        "type": obj.type,
        "visible": obj.visible_get(view_layer=layer),
        "hide_render": obj.hide_render,
        "dimensions_mm": None,
        "matrix_world": None,
    }
    evaluated = obj.evaluated_get(graph)
    # Excluded objects can return the original ID with stale bounds and transforms.
    if not evaluated.is_evaluated:
        return info

    info["dimensions_mm"] = _numbers(d * mm_per_unit for d in evaluated.dimensions)
    info["matrix_world"] = [_numbers(row) for row in evaluated.matrix_world]
    if evaluated.type == 'MESH':
        mesh = evaluated.data
        info["mesh"] = {
            "verts": len(mesh.vertices),
            "edges": len(mesh.edges),
            "faces": len(mesh.polygons),
        }
    return info


def inspect_scene(scope='scene', offset=0, limit=50) -> dict:
    """Page objects in Blender order. Selection names are capped independently.

    Matrix translations use Blender units. Mesh counts are evaluated, not base
    topology. Objects outside the view-layer dependency graph have null bounds
    and transforms and no evaluated counts.
    """
    if scope not in ('scene', 'selection'):
        raise ValueError("scope must be 'scene' or 'selection'")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if type(limit) is not int or limit < 1:
        raise ValueError("limit must be a positive integer")
    limit = min(limit, _MAX_ITEMS)

    context = bpy.context
    scene = context.scene
    layer = context.view_layer
    graph = context.evaluated_depsgraph_get()
    units = scene.unit_settings
    active = layer.objects.active
    selected = [obj for obj in layer.objects if obj.select_get(view_layer=layer)]
    objects = scene.objects if scope == 'scene' else selected
    total = len(objects)
    end = min(offset + limit, total)
    page = objects[offset:end] if offset < total else []
    mm_per_unit = units.scale_length * 1000

    return {
        "file": bpy.path.basename(bpy.data.filepath) or None,
        "dirty": bpy.data.is_dirty,
        "scene": scene.name,
        "mode": context.mode,
        "camera": scene.camera.name if scene.camera else None,
        "frame": scene.frame_current,
        "unit_system": units.system,
        "scale_length": units.scale_length,
        "dimensions_note": (
            "Evaluated Object.dimensions (scaled local bounding-box size, not a "
            "world-axis box) times scale_length * 1000, even for unit system NONE."
        ),
        "active": active.name if active else None,
        "selected": [obj.name for obj in selected[:_MAX_ITEMS]],
        "selected_count": len(selected),
        "scope": scope,
        "offset": offset,
        "limit": limit,
        "total": total,
        "next_offset": end if end < total else None,
        "objects": [_object_info(obj, layer, graph, mm_per_unit) for obj in page],
    }
