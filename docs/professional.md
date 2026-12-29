# V1.0 · Offline professional operation checks

[Run the probe](../tools/probe_professional.py) from the project root with **Blender 5.0** and host Python 3.10+. It uses the existing [upstream adapter](upstream-ops.md), not the native catalog or a running host. No pip installs, add-ons, accounts or input files are needed.

```sh
python -B tools/probe_professional.py
python -B tools/probe_professional.py --blender "/path/to/blender" > professional-report.json
python -B -m unittest discover -s tests -p test_professional.py -v
```

The default executable comes from `BLENDER_BIN` or discovery. The probe rejects other Blender series. The [integration test](../tests/test_professional.py) skips if Blender is missing or reports another series, **not** if version detection fails or the 5.0 probe fails. A skip is not verification.

The launcher starts background factory Blender with auto-execution disabled and offline mode enabled. It redirects user resources, config, home and temporary files into a fresh project-local directory, clears inherited Blender, Python and DSH overrides, and removes the directory after exit. All subjects are original procedural fixtures. Only fixed calls run; there is no job, asset or code input. Use a trusted executable and checkout: Blender offline mode is not a security sandbox.

## Reading the JSON

Stdout is one report. Check the exit status first: require zero, `errors == {}` and `reopen.matched == true`. Startup failures may produce only diagnostics and no report. `blender`, `counts`, `operations`, `reopen`, `errors` and `limitations` describe this run, not previous probes. Each catalog name has its own `operations[name]` entry:

- `tested`: this exact `params` example ran through `upstream_call`, passed independent checks recorded in `evidence`, and the final scene round-tripped. Not a claim about every parameter, mode or dependency.
- `not_tested`: no direct call in this run; see `reason`. Includes host-only names, helpers, aliases, unsupported paths and calls not reached after a failure. Not equivalent to unsupported.
- `failed`: a call or check failed. See `errors`; subsequent dependent steps are not counted. Independent groups continue.
- `unconfirmed`: the operation check succeeded but persistence could not be confirmed. Never promote this to tested.

`$WORK` in examples denotes the disposable directory. Some parameters refer to objects or images made earlier by the probe. The examples are not an executable plan. `reopen.meshes` lists actual mesh names; `objects` also counts marker empties. The saved file is temporary. The probe saves once, adds an unsaved sentinel, reopens **in the same process**, requires the sentinel to disappear and compares all scene object names, types and transforms, vertex coordinates, face indices, active UVs, sculpt masks and material slots. It also compares the test material's roughness and node connections. It does not serialize intermediate steps or re-run image/measurement calls on reload.

## Observed on Windows, Blender 5.0.0

**56 tested names across 17 families; 183 not tested out of 239.** The reopened file matched 64 objects including 34 meshes. These are per-name checks, not 56 distinct underlying algorithms. Do not add earlier smoke or help counts to this result.

| Workload | Names | Examples of checked evidence |
| --- | ---: | --- |
| Vehicle | 7 | 4,500 mm shell, four wheel centers and diameters, package ratios, 160-vertex station loft, actual 10 mm Boolean split, two regional lengths, exact six-control polyline fit vs four controls |
| Human and face | 5 | A-pose mannequin measured from vertices at 1,720 mm, shoulder span from joint empties, head reference span vs actual extent, six ratios and a nonzero nose-position error |
| Sculpt and mesh repair | 7 | Mask weights computed per vertex; draw moved 96 vertices but not the masked pole. Separate spheres at voxel sizes 0.10/0.16 produced 3,996/1,644 triangles. Loose vertex removed and decimation halved triangle count. |
| Surfaces, sweeps and revolve | 8 | Curved patch 60 × 30 × 9 mm, transformed triangulation, 40 boundary edges, loft and swept skin, bent capped handle and revolved knob |
| UV and material | 8 | Cube projection, seam unwrap, smart projection, packing from outside the tile, per-face UV area and out-of-tile counts; shader link, roughness, slot and node scan |
| Audit, clearance, blockout and assembly | 10 | 7 mm separation, 30 × 25 × 20 mm overlap, seeded volume estimate within 10% of 15,000 mm³, touching base/post pair and four enabled assembly gates |
| Print | 3 | 40 mm cube wall samples, 1,600 mm² bed face excluded from overhang, combined report |
| Image and QC | 8 | Synthetic silhouette scans and calibration, 1,200 changed pixels, IoU 9,200/10,400, Dice, threshold sweep and recovery of an eight-pixel translation |

### Example inputs and results

For a trusted **empty** job, these are `args` for two successive `upstream_call` steps (see [CLI pipeline usage](upstream-ops.md)). The profile is `[radius_mm, height_mm]`.

```json
{
  "steps": [
    {"op":"upstream_call","args":{"name":"shape_revolve","params":{"name":"Knob","segments":24,"profile":[[0,0],[12,0],[15,18],[12,24],[0,24]]}}},
    {"op":"upstream_call","args":{"name":"audit_mesh","params":{"objects":["Knob"]}}}
  ]
}
```

The probe checks `Knob` at 30 × 30 × 24 mm and 144 triangles. Its own `audit_mesh` case uses a separate repaired cube. For a per-name report example, `operations.vehicle_panels.evidence.gap_mm` was `10.0002` (10 ± 0.01 mm), measured from the two meshes, not copied from the requested gap.

## Limits and known issues

- Exploratory calls to `shape_loft`, `shape_fit` and `human_spec` encountered rejected short module addresses (`vehicle` or `img`) in the pinned runtime. These and related cross-module wrappers are **not tested** by the final suite. No vendor patches or simulated successes. `surface_blend`, `surface_offset` and `surface_fit` are unimplemented there.
- `uv_stats` initializes bounds with the origin, so a packed map with positive minima can report zero minima. Its case checks a map straddling the origin and 18 out-of-tile loops. Packing checks the actual Blender UV coordinates, not those reported minima. No general UV overlap guarantee.
- Only A-pose body dimensions and markers are checked, not T-pose quality, anatomy, rigging or watertightness. A 220 mm crown/chin reference does **not** imply a 220 mm head mesh (extent 233.2 mm). Sculpt uses the upstream displacement brush, not GUI strokes. The fit fixture is exactly representable, not a reconstruction benchmark.
- The scene holds independent fixtures, often at the origin. Checks are scoped, not a global collision or printability certification. The assembly gate enables mesh health, normals, clash and floaters only. No interactive tools, broad self-tests, render jobs, exports, generators, remote services or user assets are exercised.
