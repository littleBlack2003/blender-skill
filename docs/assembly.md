# Assembly QA · V0.6

Three read-only operations for Blender 5.0. Pass JSON arguments inline, not a file, expression or script. The runner stores the result in `operations.json`. Example `pipeline` arguments for a new scene:

```json
{
  "steps": [
    {"op":"geo_box", "args":{"name":"Base", "size_mm":[100,60,10], "center_mm":[0,0,0]}},
    {"op":"geo_box", "args":{"name":"Cap", "size_mm":[60,40,4], "center_mm":[0,0,7]}},
    {"op":"assembly_gate", "args":{
      "objects":["Base","Cap"], "root":"Base", "sizes_mm":{"Base":[100,60,10]},
      "expected":[{"a":"Base","b":"Cap"}]
    }}
  ]
}
```

- **`mesh_audit`** checks each evaluated mesh for one connected, closed manifold shell, consistent outward winding, nondegenerate triangles and nonzero volume. Optional `sizes_mm` maps scoped names to positive **world-axis** XYZ extents. `size_tolerance_mm` is absolute per axis (default 0.05). Example: `{"objects":["Base"],"sizes_mm":{"Base":[100,60,10]},"size_tolerance_mm":0.02}`.
- **`assembly_scan`** also checks every unordered pair for interference. Example: `{"objects":["Base","Cap"],"tolerance_mm":0.05}`. Optional `expected` checks interfaces; optional `root` requires connectivity as below. A plain scan does **not** require parts to touch.
- **`assembly_gate`** requires both `root` and a nonempty `expected`. Every scoped component must be reachable from the root via **verified expected contacts**. Incidental touches, gaps and waivers never connect components. Unlisted pairs are still checked for clashes and containment.

`objects` defaults to all current scene mesh names, including hidden helpers. Scope explicitly to exclude cutters. Units are mm (`1000 × scene scale_length` per Blender unit). Use unique names and at most one expectation per unordered pair. Unknown fields, out-of-scope references, invalid numbers and duplicate rules raise errors.

## Interfaces and evidence

`expected` is an array of objects like these:

```json
[
  {"a":"Base", "b":"Cap", "kind":"contact"},
  {"a":"Base", "b":"Cover", "kind":"gap", "min_mm":1, "max_mm":2},
  {"a":"Cap", "b":"Insert", "kind":"allowed"}
]
```

- `contact` (default) includes point and edge touches and clearances up to `tolerance_mm` (default 0.05). This tolerance does **not** authorize penetration.
- `gap` requires greater separation; optional inclusive `min_mm` and `max_mm` further constrain it.
- `clash` means penetration, including coincident boxes. `contained` means strict nesting (`container` names the `a` or `b` field). Both fail unless waived. `penetration_mm` is the translation depth to separate, not the clearance inside a container.
- `allowed` explicitly waives a pair regardless of its resolved geometry; `measured` preserves the actual relation. Nothing waives `unresolved` or a component defect.

Read `components`, `pairs`, relation `counts`, `coverage` (including expected vs checked vs met) and, when requested, `connectivity.unreachable`. `fail` means a known defect or unmet requirement. Otherwise missing evidence gives `degraded`, never `pass`: e.g. missing meshes, empty scope, fewer than two parts for pair checks or an unresolved pair. Unknown pair `ok` is `null`.

## Limits

Current frame and evaluated view layer, named meshes only. No generated instances, self-intersection certification, contact area or mechanical load analysis. Keep parts near the origin and well above floating-point noise. Roundoff allowance is 2e-7 of extent, clamped to 1e-7–0.001 mm (per axis for sizes, larger component `epsilon_mm` for pairs).

The separating-axis test uses triangle normals and edge cross products, including for rotated or face-aligned boxes. Overlap needs convex solids; ambiguous non-convex overlap is unresolved. For separated surfaces, vertex-to-triangle BVH queries and interior edge-to-edge distances give `distance_mm`. AABB overlap alone never proves interference.

Maximum 32 objects, 100,000 vertices, edges and triangles each per mesh, 100,000 triangulated edge pairs and 4 million projections per test. Over-budget pairs can still prove a simple gap via `lower_bound_mm` from disjoint bounds, never a numeric gap range. Otherwise they remain unresolved. Inline mm values must be finite, nonnegative and at most 1e12.

Run `python -B -m unittest discover -s tests -p test_assembly.py -v` from the repository root. Set `BLENDER_BIN` if Blender is not discovered automatically.
