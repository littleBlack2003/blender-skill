---
name: blender-modeling
description: Create, render or inspect editable Blender scenes using local background Blender and bpy. Use for procedural 3D modeling, reference-driven shapes, previews, mesh checks and .blend files. 支持 Blender 建模、看图还原、渲染和网格检查。
---

# Blender modeling

Use a fresh **background** Blender process. No desktop control, MCP, DSH or network is required. If the task needs a user's live session, ask for a saved copy instead. Never reset an open scene or overwrite a source file.

## Run

Resolve `scripts/blender_cli.py` relative to this file, **not** the working directory. In these examples replace `CLI` with its quoted absolute path. Run the launcher with host Python 3.10+; only Blender's Python imports `bpy`. Use a new output path for every invocation. Store scripts and outputs in the user's project, not the skill installation.

```text
python CLI doctor
python CLI demo --out runs/plate
python CLI run build.py --out runs/v1 -- --width-mm 80
python CLI run revise.py --input source.blend --out runs/v2
python CLI inspect runs/v1/model.blend --out runs/check-v1
```

If detection fails use `python CLI --blender /absolute/path/to/blender doctor`. Do not install applications, change user preferences or disable security settings on your own. Only execute reviewed scripts and trusted files: background mode is not a sandbox.

## Model a new subject

1. Note the target, reference views, known dimensions, object names, axes, and required outputs. Keep assumptions distinct from measured values. Without calibration retain pixel ratios; do not infer millimeters or hidden structures as facts.
2. Write a reproducible `bpy` script following [the script contract](references/workflow.md). For new scenes remove the factory objects; for edits load the user's file with `--input`, identify objects by name, and preserve everything outside scope. Keep dimensions in one spec. Check scene scale before converting to Blender units.
3. Start with a plain blockout. Compare silhouette, openings, feature spacing and occlusion in the reference view and an independent view. Fix large shape errors before adding details, materials and lights. For a drilled solid see `scripts/plate.py`; `demo` is only this benchmark, not a general model generator.
4. Save a new `.blend` and render PNG views. Read the actual images if a vision tool is available; do not claim visual verification without seeing them. For upright profiles with a calibrated camera see [section measurements](references/workflow.md#section-measurements).
5. Reopen the saved file via `inspect`. Read `inspection.json`, compare measured world dimensions to the spec, and add independent checks for specific features as needed. Mesh health cannot prove assembly fit or visual fidelity. On changes rerun in a new directory, retaining the previous result.

## Report

A successful script exit is not acceptance. Return artifact paths, measured values, checks performed, unresolved issues and assumptions. Distinguish `pass`, `fail` and `degraded` (incomplete evidence). Limit each conclusion to what was actually checked. If Blender fails, read the per-script log before retrying. Do not invent results or advertise unavailable upstream operations.
