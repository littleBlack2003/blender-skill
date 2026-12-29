"""Read-only inspection of the current scene: -- OUTPUT_DIRECTORY [--plate-length-mm 100]."""

import argparse
import json
import math
import sys
from itertools import product
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


SIZE_TOL = 0.05  # mm
PROBE_TOL = 0.08  # mm, allowing for faceted circles and fillets


def bounds(row, points):
    if not all(math.isfinite(c) for p in points for c in p):
        raise ValueError("Non-finite world coordinates")
    low = [min(p[i] for p in points) for i in range(3)]
    high = [max(p[i] for p in points) for i in range(3)]
    row["dimensions_mm"] = [b - a for a, b in zip(low, high)]
    row["center_mm"] = [(a + b) / 2 for a, b in zip(low, high)]


def connected(bm):
    remaining = set(bm.verts)
    if not remaining:
        return False
    stack = [remaining.pop()]
    while stack:
        v = stack.pop()
        for edge in v.link_edges:
            other = edge.other_vert(v)
            if other in remaining:
                remaining.remove(other)
                stack.append(other)
    return not remaining


def inspect_object(obj, mm, row, test_plate):
    world = Matrix.Scale(mm, 4) @ obj.matrix_world
    if obj.type != 'MESH':
        box = obj.bound_box
        if box and any(c != -1 for p in box for c in p):
            bounds(row, [world @ Vector(p) for p in box])
        return None

    # Transform only a private copy, never the evaluated or original mesh.
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.transform(world)
        if bm.verts:
            bounds(row, [v.co for v in bm.verts])
        health = row["mesh"] = {
            "vertices": len(bm.verts), "edges": len(bm.edges), "faces": len(bm.faces),
            "loose_vertices": sum(not v.link_edges for v in bm.verts),
            "wire_edges": sum(e.is_wire for e in bm.edges),
            "boundary_edges": sum(e.is_boundary for e in bm.edges),
            "nonmanifold_edges": sum(not e.is_manifold for e in bm.edges),
            "nonmanifold_vertices": sum(not v.is_manifold for v in bm.verts),
            "inconsistent_winding_edges": sum(e.is_manifold and not e.is_contiguous for e in bm.edges),
            "zero_length_edges": sum(e.calc_length() == 0 for e in bm.edges),
            "zero_area_faces": sum(f.calc_area() == 0 for f in bm.faces),
        }
        if test_plate and bm.faces:
            health["connected"] = connected(bm)
            health["euler_characteristic"] = len(bm.verts) - len(bm.edges) + len(bm.faces)
            bm.normal_update()
            return BVHTree.FromBMesh(bm)
    finally:
        bm.free()


def probe_plate(tree, length, evidence):
    rays = evidence["ray_tests"] = {}

    def probe(label, origin, direction, expected):
        result = rays.setdefault(label, {"samples": 0, "failed": 0})
        result["samples"] += 1
        distance = tree.ray_cast(Vector(origin), Vector(direction))[3]
        if distance is not None and expected is not None:
            error = abs(distance - expected)
            result["max_error_mm"] = max(result.get("max_error_mm", 0.0), error)
            if error <= PROBE_TOL:
                return
        elif distance is expected:  # Both None: unobstructed through the entire plate.
            return
        result["failed"] += 1
        result.setdefault("first_failure", {"origin_mm": list(origin), "direction": list(direction),
                                            "expected_mm": expected, "hit_mm": distance})

    half = length / 2
    centers = list(product((10 - half, half - 10), (-20, 20)))
    evidence.update(target_hole_centers_mm=centers, target_radius_mm=2.5, clear_radius_mm=2.4,
                    rim_radius_mm=2.6, upper_round_mm=2, probe_tolerance_mm=PROBE_TOL)
    for x, y in centers:
        probe("clear_bores", (x, y, 12), (0, 0, -1), None)
        for i in range(16):
            angle = math.tau * (i + 0.37) / 16  # Avoid common tessellation seams.
            u, v = math.cos(angle), math.sin(angle)
            probe("clear_bores", (x + 2.4*u, y + 2.4*v, 12), (0, 0, -1), None)
            for sign in (-1, 1):
                probe("flat_rims", (x + 2.6*u, y + 2.6*v, sign*12), (0, 0, -sign), 2)
            for z in (-9.9, 0, 9.9):
                probe("bore_radius", (x, y, z), (u, v, 0), 2.5)

    # Cast inward along the normals of the expected quarter-circle, not its chords.
    up = Vector((0, 0, 1))
    for axis, sign, fraction in product((0, 1), (-1, 1), (-0.6, 0, 0.6)):
        outward = Vector((sign, 0, 0) if axis == 0 else (0, sign, 0))
        center = outward * ((half, 30)[axis] - 2) + up * 8
        center[1 - axis] = fraction * (30, half)[axis]
        for degrees in (5, 17, 31, 44, 58, 73, 85):
            a = math.radians(degrees)
            normal = outward * math.cos(a) + up * math.sin(a)
            probe("upper_round", center + 4 * normal, -normal, 2)
        probe("square_base", center + 1.95 * outward - 20 * up, up, 2)
    for sx, sy in product((-1, 1), repeat=2):
        probe("square_corners", (sx * (half - 0.05), sy * 29.95, -12), up, 2)
    return {label: result["failed"] == 0 for label, result in rays.items()}


def inspect_scene(length):
    scene = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    scale = scene.unit_settings.scale_length
    objects, checks = [], {}
    limitations = [
        "Current scene and frame; evaluated mesh vertices, not separate generated instances. "
        "Non-mesh bounds use transformed object boxes when available.",
        "Topology counts do not rule out self-intersections or coincident surfaces.",
    ]
    report = dict(objects=objects, unit_system=scene.unit_settings.system, scale_length=scale,
                  checks=checks, limitations=limitations)
    plate = tree = None
    for obj in scene.objects:
        row = dict(name=obj.name, type=obj.type, dimensions_mm=None)
        objects.append(row)
        target = length is not None and obj.name == 'Plate'
        if target:
            plate = row
        try:
            result = inspect_object(obj.evaluated_get(graph), scale * 1000, row, target)
            if target:
                tree = result
        except (ValueError, RuntimeError, ReferenceError) as exc:
            row["inspection_error"] = str(exc)

    incomplete = any("inspection_error" in row for row in objects)
    if length is None:
        limitations.append("Generic checks cover face presence and degeneracy only. Open boundaries, "
                           "loose geometry and other topology counts are informational.")
        meshes = [row["mesh"] for row in objects if "mesh" in row]
        checks["has_mesh_faces"] = any(m["faces"] for m in meshes)
        checks["no_zero_length_edges_or_zero_area_faces"] = not any(
            m["zero_length_edges"] or m["zero_area_faces"] for m in meshes)
        incomplete = incomplete or not checks["has_mesh_faces"]
    else:
        limitations.append("Acceptance covers Plate only. Rays sample bores, rims and edge profiles; "
                           "they cannot certify every point or exclude all extra features.")
        checks["plate_mesh"] = plate is not None and plate["type"] == 'MESH'
        checks["meter_scale"] = math.isclose(scale, 1, abs_tol=1e-6)
        checks["length_fits_four_bores"] = math.isfinite(length) and length > 25
        if checks["plate_mesh"] and "mesh" in plate and checks["length_fits_four_bores"]:
            mesh = plate["mesh"]
            target_size = [length, 60, 20]
            evidence = report["evidence"] = dict(target_dimensions_mm=target_size, size_tolerance_mm=SIZE_TOL)
            checks["dimensions"] = bool(mesh["vertices"]) and all(
                abs(a - b) <= SIZE_TOL for a, b in zip(plate["dimensions_mm"], target_size))
            checks["centered"] = bool(mesh["vertices"]) and all(abs(c) <= SIZE_TOL for c in plate["center_mm"])
            checks["closed_manifold"] = bool(mesh["faces"]) and not any(mesh[k] for k in (
                "nonmanifold_edges", "nonmanifold_vertices", "inconsistent_winding_edges",
                "loose_vertices", "zero_length_edges", "zero_area_faces"))
            # A connected closed orientable surface with four handles has chi = 2 - 2*4.
            checks["four_handles"] = mesh.get("connected", False) and mesh["euler_characteristic"] == -6
            if tree is not None:
                checks.update(probe_plate(tree, length, evidence))
            elif mesh["faces"]:
                incomplete = True
                limitations.append("No ray tree available for Plate.")
    report["verdict"] = "degraded" if incomplete else "pass" if all(checks.values()) else "fail"
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--plate-length-mm", type=float, nargs="?", const=100.0)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    report = inspect_scene(args.plate_length_mm)
    (args.output_directory / "inspection.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
