# V0.8 · Offline team assembly

One coordinator assigns a **case-sensitive module ID** to each agent and agrees on a common `spec`, `revision`, Blender unit scale, origin, axes and mating surfaces. Agents edit separate working files in parallel, never the same `.blend`. Use matching Blender versions: [a 5.0 publication was unreadable in 4.2](compatibility.md), even with valid hashes. The coordinator reviews their publications and integrates an explicit roster into a new job. No GUI connection, lock server or shared writable scene is needed.

## Example: two agents, one fixture

Run from the workspace root with Blender 5.0. Both authors may use the name `Body`. Save these as `base.json` and `cap.json`, respectively:

```json
{"module_id":"base","spec":"fixture","revision":"r2","objects":["Body","Tab"],"asset":{"owner":"alice","version":"v3"}}
```

```json
{"module_id":"cap","spec":"fixture","revision":"r2","objects":["Body"],"transform":{"translation":[0,0,0.04],"rotation_deg":[0,0,90],"scale":1},"asset":{"owner":"bob"}}
```

```sh
python skills/blender-modeling/scripts/blender_cli.py op team_publish --input alice/work.blend --args-file base.json --out jobs/base
python skills/blender-modeling/scripts/blender_cli.py op team_publish --input bob/work.blend --args-file cap.json --out jobs/cap
```

Each fresh output contains `part.blend` (a Blender library with a clean scene), `manifest.json` and the operation report. Publication is non-mutating: keep the working file for future edits. Send the coordinator both artifacts **and** the `manifest_sha256` from the publish result (`operations.json` → `steps[0].result` for a single step) over a trusted channel. Do not reformat the manifest. Review the declared transform, ownership, revision and source inspection before approving the pin.

Create `merge.json` in the workspace, replacing both placeholders with the approved 64-character lowercase SHA-256 values:

```json
{
  "spec": "fixture", "revision": "r2",
  "sources": ["jobs/base/part.blend", "jobs/cap/part.blend"],
  "manifests": ["jobs/base/manifest.json", "jobs/cap/manifest.json"],
  "pins": {"base": "<base manifest_sha256>", "cap": "<cap manifest_sha256>"}
}
```

```sh
python skills/blender-modeling/scripts/blender_cli.py op team_merge --args-file merge.json --out jobs/assembly
```

The runner starts empty unless given `--input existing.blend`. It saves `jobs/assembly/model.blend` after successful mutation. To extend this assembly, supply that model as the next input, **only new** modules and pins, and another new output directory. To replace a module, rebuild from a clean baseline and the revised roster. No overwrite, automatic conflict resolution or in-place update.

## Contract and evidence

- IDs, spec, revision and optional `asset` string keys/values are 1–32 ASCII letters, digits, `_`, `-`, `.`; start with a letter or digit. Object names allow Unicode word characters, spaces, `.` and `-`. The final `TEAM::<module_id>::<name>` must fit 63 UTF-8 bytes. Use public labels, not personal paths or secrets.
- Select distinct named mesh objects with faces in the active view layer, Object Mode. Publication rebuilds editable vertex/edge/face geometry at the current evaluated frame, baking world transforms including parent placement. The module origin is **author world zero**. Merge applies positive uniform `scale`, then XYZ Euler `rotation_deg`, then `translation` in Blender units. Defaults: 1, `[0,0,0]`, `[0,0,0]`. Scene `scale_length` must match exactly; no implicit conversion.
- The host resolves the two workspace-relative lists before launch. Pair by index, one pair per pin. The manifest contains `format: team-v1`, spec, revision, unit scale, module ID, original object names, transform, asset labels and `sha256` of the part bytes. There are no input paths in the manifest. The pin covers the exact manifest bytes; a digest embedded in each mesh binds the contract to the geometry handoff. Merge checks the entire declared roster, hashes, scene contract and reserved namespaces before appending meshes. It requests **mesh IDs only**, checks the inventory and binding, and creates fresh local objects, not linked library objects.
- `TEAM::base` owns `TEAM::base::Body` and `TEAM::base::Tab`. Collections and objects have `team_module`. The cumulative `merge.json` ledger is also JSON in `scene["team_ledger"]`; `modules.base` records hashes, transform, asset labels and owned names. The result's `added` lists this batch. Ledger hashes describe **publication**, not later edits to local vertices.
- Incomplete roster, stale revision, tampering, wrong pairing, duplicate ownership or a namespace collision raises an error. Inspect the failed step in `operations.json` and the job log. Exceptions during merge remove newly staged IDs and restore the previous ledger; never accept a subset or reuse a failed output. A pin list omitting an entire assignment cannot detect that omission: compare against the coordinator's original roster. Fixed artifact names allow one publish and one merge per output at most.

## Limits and verification

Trusted, immutable workspace inputs only. Hashes detect changes, **not** authorship, unsafe Blender files or concurrent replacement. No sandbox, crash-safe transaction, or rollback of the runner's later save/inspection. Reject failed jobs even if artifacts remain. The handoff discards materials, UVs, custom attributes, rigs, animation, modifier stacks and separate instances; realize desired geometry first. Budget memory for staged copies. This checks namespace collisions, **not** spatial interference or mechanical fit. A successful handoff can be `not_evaluated` for quality. Check `inspection.json`, preview the assembly and use `assembly_gate` with explicit contacts/gaps before accepting it.

```sh
python -m unittest discover -s tests -p test_team.py -v
```

The tests launch real background Blender jobs in temporary directories, publish two independent modules, verify a saved/reopened assembly, and exercise invalid data, tampering, namespace conflicts, partial-batch rejection and rollback followed by retry.
