# Native geometry operations (V0.4)

These ten operations run inside background Blender 4.2 LTS or 5.0 with factory startup and automatic script execution disabled. They accept JSON data only. They need neither the upstream adapter nor `--allow-scripts`.

## Make a drilled plate

Save this as `plate.json`. Each operation sees the objects created by earlier steps. The array makes three cutters in one mesh; a single Boolean uses all three. The cylinders extend beyond both faces of the plate.

```json
{
  "steps": [
    {"op":"geo_box", "args":{"name":"Plate", "size_mm":[80,40,8]}},
    {"op":"geo_cylinder", "args":{"name":"Drill", "radius_mm":4, "depth_mm":12, "center_mm":[-20,0,0]}},
    {"op":"geo_array", "args":{"target":"Drill", "count":3, "offset_mm":[20,0,0]}},
    {"op":"geo_boolean", "args":{"target":"Plate", "cutter":"Drill", "operation":"DIFFERENCE"}},
    {"op":"geo_bevel", "args":{"target":"Plate", "width_mm":0.5, "segments":3}},
    {"op":"geo_material", "args":{"target":"Plate", "name":"Aluminum", "color":[0.8,0.81,0.83], "metallic":0.9, "roughness":0.32}},
    {"op":"geo_export", "args":{"format":"GLB"}}
  ]
}
```

From the repository root, choose a **new** output directory:

```sh
python skills/blender-modeling/scripts/blender_cli.py catalog --family geometry
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file plate.json --out plate-build
```

The runner saves `plate-build/model.blend` for a successful modeling plan. `geo_export` writes `plate-build/model.glb` separately. To export an existing file without editing it, put `{"format":"OBJ"}` in `export.json` and run:

```sh
python skills/blender-modeling/scripts/blender_cli.py op geo_export --input plate-build/model.blend --args-file export.json --out obj-build
```

## More shapes

These steps can also be used together as a plan. The loft bridges circular sections, not arbitrary profiles. The sweep makes a solid rod with flat caps and mitered corners, not a hollow pipe.

```json
{
  "steps": [
    {"op":"geo_sphere", "args":{"name":"Ball", "radius_mm":10, "center_mm":[0,60,0], "segments":48}},
    {"op":"geo_loft", "args":{"name":"Boss", "sections_mm":[[0,12],[5,12],[20,6]], "center_mm":[60,0,0]}},
    {"op":"geo_sweep", "args":{"name":"Handle", "path_mm":[[0,30,0],[0,30,20],[30,30,20],[30,30,0]], "radius_mm":2, "segments":32}}
  ]
}
```

## Argument reference

All lengths are millimeters. One Blender unit represents `1000 × scene.unit_settings.scale_length` mm. The module does not rescale existing scenes. XYZ coordinates are in world axes unless noted. A new object needs an unused `name`; `target` and `cutter` are exact object names, not selection queries. Names are printable, nonblank, at most 63 UTF-8 bytes and contain no path separators. Unknown fields, numeric strings, nonfinite numbers and booleans in numeric fields are rejected.

| Operation | Required arguments | Options and behavior |
| --- | --- | --- |
| `geo_box` | `name`, `size_mm` | Full XYZ lengths; `center_mm` defaults to `[0,0,0]`. |
| `geo_cylinder` | `name`, `radius_mm`, `depth_mm` | Capped along Z, full depth. Optional `center_mm` and `segments`. |
| `geo_sphere` | `name`, `radius_mm` | UV sphere with `floor(segments / 2)` latitude divisions. Optional `center_mm` and `segments`. |
| `geo_loft` | `name`, `sections_mm` | 2–128 `[z,radius]` pairs relative to `center_mm` (origin by default). Heights in ±100,000 mm, increasing by at least 0.01 mm. Optional `segments`. |
| `geo_sweep` | `name`, `path_mm`, `radius_mm` | 2–128 distinct absolute XYZ points; origin at first point. Spans at least 0.01 mm. Rejects near reversals and adjacent miters that overlap. Optional `segments`. |
| `geo_array` | `target`, `count`, `offset_mm` | 2–256 copies **including** the original. Local XYZ displacement per copy, at least 0.01 mm long. One mesh, no welding or union. |
| `geo_boolean` | `target`, `cutter` | Exact solver. `operation`: `DIFFERENCE` (default), `UNION` or `INTERSECT`. `hide_cutter` defaults to `true`: keep the cutter but hide it in the current view layer and from renders. `false` leaves visibility unchanged. |
| `geo_bevel` | `target`, `width_mm` | Edges above 30°. `segments` 1–16, default 3. Blender clamps the offset to avoid overlap, so the actual width can be smaller. |
| `geo_material` | `target`, `name`, `color` | New, uniquely named opaque Principled material assigned to every base face. Linear RGB `color`, `metallic` (default 0), `roughness` (default 0.5) all in [0,1]. Keeps old slots; requires fewer than 256. Apply last for uniform color. |
| `geo_export` | `format` | `GLB`, `OBJ` or `FBX`. No path, file name, exporter options or scripts accepted. |

Sizes, radii, depths and widths are 0.01–100,000 mm. Centers default to the origin. Center, path and offset components are bounded by ±1,000,000 mm. Round primitives, lofts and sweeps use 8–256 radial segments (default 48). Counts must be integers. Export formats and Boolean modes are case-insensitive.

## Existing scenes and limits

- Edits require a local, single-user mesh with faces in the active view layer, in Object mode. Array, bevel and Boolean **replace the target mesh** with the evaluated result. Use visible targets with applied scale, no modifiers or shape keys, and closed, consistently wound solids. The same mesh restrictions apply to cutters, which need not be visible. Empty or nonmanifold results are rejected. Keep the original `.blend` as the editable source.
- Mesh operations return `name`, `vertices`, `faces` and `dimensions_mm` (Blender object dimensions). A successful operation is not a manufacturing check. Overlapping array copies, nonadjacent sweep intersections, ineffective cuts and tolerance issues are not ruled out. Very small details far from the origin can lose precision. Hidden cutters remain in the saved scene and can appear in whole-scene inspections.
- The mesh budget is 1,000,000 face corners, also limiting edge and vertex counts. Preflight uses `corners × count` for arrays, `corners × (segments + 1)²` for bevels and a maximum input corner-count product of 100,000,000 for Booleans. Complex existing modifiers may still be expensive to evaluate.
- Export takes a **static geometry-only snapshot** of visible, evaluated meshes with faces in the active view layer at the current frame. Up to 512 meshes share the mesh budget. World transforms and scene scale are baked in meters before format-specific axis/unit conversion. OBJ coordinates are in meters. Object names are generic; materials, external textures, separate generated instances, animation, cameras and lights are not exported. Keep `model.blend` for materials and scene data.
- The runner supplies a private, canonical output directory. Export stages inside it and exclusively creates `model.glb`, `model.obj` or `model.fbx`. Existing entries are never overwritten. Use different formats or a new directory for another export. The result includes `file` (basename), `format` and `bytes`.

Run `python -B tests/test_geometry.py -v` to check the literal catalog and exercise the module directly in a temporary factory-startup Blender process. Set `BLENDER_BIN` if discovery cannot find the desired version.
