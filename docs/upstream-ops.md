# Offline upstream operations (v0.4)

`upstream_call` runs one public upstream operation in a background Blender process. It uses the [vendored Python runtime](../skills/blender-modeling/scripts/vendor/) and its [license](../skills/blender-modeling/scripts/vendor/LICENSE), not a running DSH server, add-on, gateway or agent account.

**Trusted jobs only.** The CLI and MCP server require `--allow-scripts` for this adapter, including inside plans. Prefer native operations for untrusted requests. This is not a sandbox: upstream operations can run code, change the scene, start processes or use paths outside the workspace. A catalog lookup is not permission to run anything. The low-level Python `run` function assumes its caller has already authorized the job.

## Discover and call

From the repository root, list entries or look up a route and its Python signature without starting Blender:

```sh
python skills/blender-modeling/scripts/blender_cli.py catalog --upstream --family audit
python skills/blender-modeling/scripts/blender_cli.py catalog --upstream --name vehicle_loft
```

Use the returned `name` verbatim. `params` is a JSON object, default `{}`. For example, in a POSIX shell, with a trusted input containing `Pin` and a new output directory:

```sh
python skills/blender-modeling/scripts/blender_cli.py op upstream_call --allow-scripts --input part.blend --out check --args '{"name":"audit_mesh","params":{"objects":["Pin"],"summary_only":true}}'
```

For a self-contained example, save this as `steps.json` and run `python skills/blender-modeling/scripts/blender_cli.py op pipeline --allow-scripts --out turned --args-file steps.json`:

```json
{
  "steps": [
    {"op":"upstream_call","args":{"name":"shape_revolve","params":{"name":"Pin","segments":16,"profile":[[0,0],[10,0],[10,25],[0,25]]}}},
    {"op":"upstream_call","args":{"name":"audit_mesh","params":{"objects":["Pin"],"summary_only":true}}}
  ]
}
```

Here the profile is `[radius_mm, height_mm]`. The CLI starts empty without `--input`; keep dependent calls in the same pipeline. Read `operations.json` → `steps[i].result` for the upstream response. `ok: false` is preserved; `ok: true` does not mean the model passed. Check `verdict`, `clean` and the separate saved-model inspection. Some responses, especially help, have no `ok`. The runner treats every upstream call as potentially mutating, so even `{"name":"audit_help","params":{}}` can trigger a save and an empty-scene inspection if used alone. Signatures are hints, not validated schemas; help text may be in Chinese.

## Evidence in the catalog

The [reference index](../skills/blender-modeling/references/upstream-coverage.json) is a historical snapshot, not a live compatibility check. The CLI and `blender_op` include `reference_blender` and an `evidence` field for each upstream entry. `measured_example` means a [fixed numerical or geometry test](professional.md) succeeded and its final scene was reloaded. `smoke_example` means only a focused non-help probe passed. `help_response` is documentation lookup only. `route_only` has no passing example in the index, and `host_only` has no Python route. Do not infer untested parameters, extrapolate to another Blender version, or treat any label as execution permission.

Rebuild the index in a trusted checkout with Blender 5.0.0. Use a fresh directory for reports; private reports may contain temporary paths. The summarizer checks that both runs completed and match the catalog. Review a diff before updating the shipped index.

```sh
python tools/probe_upstream.py > smoke.json
python tools/probe_professional.py > measured.json
python tools/catalog_evidence.py smoke.json measured.json > coverage.json
```

## What is mapped

[The adapter](../skills/blender-modeling/scripts/ops/upstream.py) exposes `catalog()` in ordinary Python, with no Blender import or runtime initialization. It enumerates `vendor/catalog.json` in family order and joins the public `vendor/ops.json` rows by **address and full name**. It does not expose arbitrary imports, private targets, Python-only extras or a code evaluator. In Blender, `run('upstream_call', args, out)` boots `kernel.offline_bootstrap`, sets the native path helpers and default job directory, then calls `kernel.dispatch.dispatch(address, op, payload)` once. JSON text preserves arguments for legacy dispatchers that ignore a Python dict. The kernel decodes keyword arguments for direct API calls and uses `generated.registry.DISPATCH` for dispatch-only keys.

There are **239 catalog entries in 36 families**. `supported: true` means **addressable**, not tested, safe, or guaranteed to work headlessly. The 223 addressable entries cover 33 families and 32 module addresses: 204 direct API declarations, 17 dispatch-only declarations and two further alias routes. The other 16 entries need host logic. The raw `ops.json` count of 353 includes noncatalog entries and is not an operation count for this adapter.

| Domain | Addressable entries | Catalog families (module in parentheses if different) |
| --- | ---: | --- |
| `geometry` | 66 | sculpt, fix (mesh_fix), uv (uv_tools), sweep, shape (shapegen), face (faceeval), blockout, shapesolve, surface, generator |
| `workflow` | 58 | audit, pipe (pipeline), eval (evalharness), gate, plan, contract |
| `render` | 51 | qc, qc_render, img (imgtools), calib, visualreport, material, render (qc_render), gui (view), montage |
| `assembly` | 27 | vehicle, clearance, human, assembly |
| `animation` | 13 | animation, motion |
| `export` | 8 | print (printcheck), deliver |

- Prefixes need not match families: `asm_scan` maps to `assembly.assembly:scan`, `clear_check` to `assembly.clearance:check`, `uv_stats` to `geometry.uv_tools:stats`. Contract keys such as `register_component` have no prefix.
- Contract and montage both declare `help`. The adapter keeps `help` for `workflow.contract:help` and names the second entry `montage_help` (`catalog_name: help`) for `render.montage:help`.
- `qc_render_help` aliases `render_help` at `render.qc_render:help`. `render_status` aliases `render_lock` at `render.qc_render:lock`; the adapter packs flat parameters into that API's `args` object. Use `{}` for status; an explicit action can change the lock.
- Host-only: `shape_search`, `gltf_validate`, `ext_mesh_check`, `render_state`, `render_wait`, `render_reset`, `render_guard_install`, `render_guard_selftest` and all eight `vision_*` entries. These and unknown names are rejected before bootstrap. Native operations are a separate catalog.
- No host-side session, scheduling, UI or dependency emulation. In particular, resolving a `gui_*` key does not create a viewport. Some routes need external tools, specific scene data, files or a live session. `out` supplies defaults, not path confinement.

## Reproduce the probe

```sh
python tools/probe_upstream.py --blender "/path/to/blender"
python -B -m unittest discover -s tests -p test_upstream.py -v
```

The probe can also discover Blender or use `BLENDER_BIN`. It uses a temporary working directory and user resources, background factory startup, disabled auto-execution, offline mode and no input file. Its JSON separates import and route checks from actual calls. The Blender test skips if no executable is found.

**Observed on Windows, Blender 5.0.0:** all 32 catalog module API tables imported, all 223 routes resolved, and help returned a nonempty response without a reported error in all 33 addressable families. The fixed non-help calls covered eight distinct names:

- `audit_mesh`: factory cube clean, 12 triangles. `uv_stats`, `sculpt_scan` and `material_scan` returned records for the cube.
- `qc_render_catalog` returned default views without rendering; `render_status` checked the temporary lock directory.
- `shape_revolve` created a mesh with 34 vertices and 48 faces; a second `audit_mesh` on that mesh was clean with 64 triangles. Dispatch-only `vehicle_loft` created a separately named mesh with 48 vertices and 38 faces.

The two-step CLI example also passed inspection after reopening the saved model. This is not a full operation test: no network workflows, generator execution, broad self-tests, GUI actions, exports or actual renders were exercised by the probe.
