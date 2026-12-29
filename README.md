# Blender Skill

[简体中文](README.zh-CN.md) · [Skill instructions](skills/blender-modeling/SKILL.md) · [Upstream and roadmap](UPSTREAM.md)

A portable Blender modeling skill for Pi and Codex. Run local `bpy` scripts, render previews, then reopen the saved file in a separate Blender process to check the geometry. The CLI also works without an AI client, DSH, a server or a Blender add-on.

**v1.0.0** · [Download packages](https://github.com/littleBlack2003/blender-skill/releases/tag/v1.0.0) · [Choose a ZIP](docs/distribution.md) · [Install](docs/install.md) · [Compatibility](docs/compatibility.md)

Use the same JSON plans from the CLI or [local MCP](docs/mcp.md). The 24 native operations do not require arbitrary Python permission on MCP. Upstream execution is a separate opt-in. The optional [Bridge 0.3.0](docs/live.md) handles live GUI inspection and separately approved editing. Background operations never edit the open GUI.

| Tideway · architecture | Cove · furniture | Orbit · product |
| --- | --- | --- |
| ![Aqueduct](docs/showcase/tideway.jpg) | ![Lounge chair](docs/showcase/cove.jpg) | ![Record player](docs/showcase/orbit.jpg) |

[Build these three scenes](docs/showcase.md) with `python tools/showcase.py --out runs/showcase`. Each plan includes a scoped assembly gate, a render and independent checks after saving. [Pi and Codex also completed a model-driven repair trial](docs/host-trials.md), identifying and drilling a missing hole from a preview.

## Try it locally

Install Python 3.10+ and Blender. The included demo uses Cycles on CPU. No pip packages are needed. In a shell:

```sh
git clone https://github.com/littleBlack2003/blender-skill.git
cd blender-skill
python skills/blender-modeling/scripts/blender_cli.py doctor
python skills/blender-modeling/scripts/blender_cli.py demo --out runs/plate
```

Use `python3` if needed. The launcher checks `--blender PATH` (before the command), `BLENDER_BIN`, `PATH`, then common Windows/macOS install locations. Each job needs a **new directory**. To try a different length use `demo --length-mm 120 --out runs/longer`.

`runs/plate/` contains `part.blend`, `front.png`, `top.png`, `isometric.png`, logs and `inspection.json`. The demo saves just the editable mesh before adding a temporary studio. To reproduce the lights and camera, rerun the script.

The default plate is 100 × 60 × 20 mm with four Ø5 mm through-holes, centers 10 mm from the edges, and a 2 mm upper edge round. The inspector checks size, connectivity, topology and sampled geometry. Try the wrong specification to see a failure:

```sh
python skills/blender-modeling/scripts/blender_cli.py inspect runs/plate/part.blend --plate-length-mm 120 --out runs/wrong-spec
```

## Build with operations

```sh
python skills/blender-modeling/scripts/blender_cli.py catalog --family geometry
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file examples/fixture.json --out runs/fixture
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file examples/turntable.json --out runs/turntable
python skills/blender-modeling/scripts/blender_cli.py op batch --args-file examples/modules.json --out runs/modules
```

| Four-part fixture · Codex app-server | Drilled plate, frame 7 · Pi MCP client |
| --- | --- |
| ![Fixture clay preview](docs/fixture.jpg) | ![Plate turntable](docs/turntable.jpg) |

[Download the 48-frame turntable video](docs/turntable.mp4) · [Reproduce it](docs/animation.md)

Actual client returns, composited against a dark background. The fixture client also requested `animate_render` after the [fixture recipe](examples/fixture.json). The [turntable](examples/turntable.json) checks motion and renders four samples; [modules](examples/modules.json) publishes two independent parts for review before merging.

| Milestone | Capabilities and limits |
| --- | --- |
| 0.4 | [Geometry](docs/geometry.md): solids, lofts, sweeps, arrays, booleans, bevels, materials, static geometry export. [Offline adapter](docs/upstream-ops.md): 223 of 239 upstream names have Python routes, **not** 223 fully tested features. Requires `--allow-scripts` to run. |
| 0.5 | [Reference images](docs/vision.md): calibration, measurement, crop, profile, registered silhouette comparisons. |
| 0.6 | [Assembly](docs/assembly.md): scoped mesh checks, contact, clearance, interference and connectivity with coverage reports. |
| 0.7 | [Animation](docs/animation.md): keyframes, turntable, sampled motion, clay PNG batches and optional silent H.264 via local FFmpeg. |
| 0.8 | [Team](docs/team.md): independent mesh publications, revision and digest checks, namespaced merge. No shared writable scene. |
| 0.9 | [Installation](docs/install.md): preview, apply, update, conflict checks and project-local configuration. |
| 1.0 | [Professional checks](docs/professional.md), evidence labels in the upstream catalog, [client trials](docs/host-trials.md), [compatibility CI](docs/ci.md) and reproducible ZIPs. |

Read [the operation contract](skills/blender-modeling/references/operations.md). Check `operations.json`, `artifacts.json` and, for saved edits, `inspection.json`. A passing check is limited to its scope; `not_evaluated` isn't a pass. Put checks before exports. Use only trusted files.

## Use with Pi or Codex

For an existing trusted project, preview the installation before applying it. Omit `--pi --codex` for the standalone skill. For MCP, first install [the host dependencies](docs/mcp.md) or add `--bootstrap` for a **new** checkout `.venv`. Keep the original checkout for MCP. No user settings or project trust decisions are changed.

```sh
python install.py --root /path/to/project --pi --codex
python install.py --root /path/to/project --pi --codex --apply
```

Alternatively, copy the whole [blender-modeling](skills/blender-modeling/) directory into `.agents/skills/blender-modeling/` inside a trusted project. Keep `SKILL.md`, `references/` and `scripts/` together. Restart the client. Pi also supports a temporary load from this checkout with `pi --skill ./skills/blender-modeling`.

- Pi: `/skill:blender-modeling Run the plate demo, open the previews and summarize the inspection.`
- Codex: `$blender-modeling Create a 75 mm diameter vessel with a 3 mm wall. Save the scene and show two renders.`

The CLI needs local command access. Visual review needs image support. Check [the script contract](skills/blender-modeling/references/workflow.md) for a minimal example. With [MCP configured](docs/mcp.md), `blender_session`, `blender_op`, `blender_run`, `blender_inspect` and `blender_see` expose the catalog, job control, mesh reports and actual PNG images. Custom Python is disabled by default on MCP.

## Connect an open Blender window

[Download the Blender extension ZIP](https://github.com/littleBlack2003/blender-skill/raw/main/dist/blender_skill_bridge-0.3.0.zip) · [Setup, permissions and recovery](docs/live.md)

Install the ZIP from disk, enable the extension and choose **3D View → N → Skill → Connect Read Only**. Add `--live` to the MCP server arguments and restart your client. Ask the agent to list instances, attach to the intended one and report the current selection. No network listener or automatic desktop attachment. Without `--live`, the existing headless workflow is unchanged.

| Pi MCP client: live viewport | Codex app-server: camera preview |
| --- | --- |
| ![Viewport](docs/live-viewport.jpg) | ![Camera](docs/live-camera.jpg) |

The optional `blender_py` tool requires `--allow-live-python` **and** a matching write approval in Blender. It grants arbitrary code execution as your OS user. Use a project copy. Recovery files are not a sandbox or a guarantee of rollback.

## Use your own scene or script

```sh
python skills/blender-modeling/scripts/blender_cli.py run build.py --out runs/model -- --width-mm 80
python skills/blender-modeling/scripts/blender_cli.py inspect runs/model/model.blend --out runs/check
python skills/blender-modeling/scripts/blender_cli.py preview runs/model/model.blend --out runs/clay
python skills/blender-modeling/scripts/blender_cli.py run revise.py --input original.blend --out runs/revision
```

- `run` explicitly executes a trusted script. A zero exit here means execution, **not** acceptance. The script is responsible for saving its outputs.
- `preview` renders three 640 × 480 neutral clay views without saving the input. It snapshots visible, render-enabled meshes on the current frame in the active view layer. It omits separate instances, non-mesh objects and render-only modifiers; it does not reproduce the original materials or cameras.
- Generic `inspect` reports evaluated mesh bounds and topology. It tests face presence and zero-length/area degeneracy, not watertightness, self-intersection, manufacturability or visual likeness. Check scene scale, particularly with unitless files.
- For inspection, read `verdict`, `checks` and `limitations`: `pass` (exit 0), `fail` (2), `degraded` (3). Execution errors return 1; invalid CLI syntax can also return 2 without a report.

**Security:** The launcher requests factory settings and disables automatic script execution, but explicit Python has your account's privileges. Use only trusted files and scripts, work on copies and review generated code before running it. The fresh-directory check does not sandbox a script.

## Verification

Run `python -B -m unittest discover -s tests -v` with a local Blender install. With the optional MCP environment, run `python mcp/test_stdio.py` and `python mcp/test_live.py`. The latter opens its own temporary Blender GUI to test approval, contention, editing, capture, pause and recovery. Model-driven trials are separate and opt-in. See [tested versions and limits](docs/compatibility.md).

The [upstream catalog](docs/upstream-ops.md) separates 56 measured examples on Blender 5.0.0, 2 other smoke calls, 33 help responses, 132 routes without a passing example, and 16 unavailable host-only names. Never treat all 239 entries as verified implementations.

See [UPSTREAM.md](UPSTREAM.md) for scope and third-party licenses.
