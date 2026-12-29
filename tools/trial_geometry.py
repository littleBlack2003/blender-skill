"""Reopen the synthetic repair in a separate Blender process; check the actual solid in mm."""

import json
import math
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Matrix
from mathutils.bvhtree import BVHTree


def check():
    unit = 1000 * bpy.context.scene.unit_settings.scale_length
    obj = bpy.context.scene.objects['Plate'].evaluated_get(bpy.context.evaluated_depsgraph_get())
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        bm.transform(Matrix.Scale(unit, 4) @ obj.matrix_world)
        bm.normal_update()
        bounds = [[fn(v.co[i] for v in bm.verts) for i in range(3)] for fn in (min, max)]
        dims = [round(b - a, 4) for a, b in zip(*bounds)]
        centered = all(abs(a+b) < 0.001 for a, b in zip(*bounds))
        closed = all(e.is_contiguous for e in bm.edges) and all(v.is_manifold for v in bm.verts)
        euler = len(bm.verts) - len(bm.edges) + len(bm.faces)
        volume = bm.calc_volume(signed=True)
        # Each regular 64-sided bore removes the area of its polygon times the thickness.
        expected = (96 * 48 - 2 * 32 * 6**2 * math.sin(math.tau / 64)) * 8
        tree = BVHTree.FromBMesh(bm)
        samples = []

        def probe(x, y, void):
            for sign in (-1, 1):
                hit = tree.ray_cast((x, y, 10 * sign), (0, 0, -sign), 20)[3]
                samples.append(hit is None if void else hit is not None and abs(hit - 6) < 0.001)

        for center in (-28, 28):
            probe(center, 0, True)
            for i in range(64):
                angle = (i + 0.25) * math.tau / 64
                for radius in (5.95, 6.05):
                    probe(center + radius * math.cos(angle), radius * math.sin(angle), radius < 6)
        for x in (-46, -14, 0, 14, 46):
            for y in (-22, 0, 22):
                probe(x, y, False)
        passed = (centered and closed and euler == -2 and abs(volume - expected) < 0.1
                  and all(abs(a-b) < 0.001 for a, b in zip(dims, [96, 48, 8])) and all(samples))
        return {'pass': passed, 'dimensions_mm': dims, 'closed': closed, 'euler': euler,
                'volume_mm3': round(volume, 4), 'rays_passed': sum(samples), 'rays': len(samples)}
    finally:
        bm.free()


if __name__ == '__main__':
    out = Path(sys.argv[sys.argv.index('--') + 1])
    with (out / 'geometry.json').open('x', encoding='utf-8') as stream:
        json.dump(check(), stream, allow_nan=False)
