# Port status and provenance

This is an independent, host-neutral project, not an official distribution of DSH or Blender. The reference for this port is [sixtysevenlf/dsh-blender-plugin at 7eebec7](https://github.com/sixtysevenlf/dsh-blender-plugin/tree/7eebec7321620d72d9a197c329c0009b6b9bd05a), plugin `3.1.0-alpha.2.1`, modeling skill R54. This project has five default MCP tools plus optional `blender_py`, not a drop-in implementation of the upstream protocol. Its 24 native operations are independent of the opt-in adapter's 239-name catalog.

## Scope and licenses

- The portable skill entry point, background CLI, demo, inspection script and integration tests are new implementations. The workflow draws on the upstream practice of measuring before modeling and independently checking the saved result.
- [references/upstream/side_profile.py](skills/blender-modeling/references/upstream/side_profile.py) is an unmodified copy of `skills/blender-modeling/references/side_profile.py` from the pinned source, for optional projected cross-section measurements. Its original [MIT license](skills/blender-modeling/references/upstream/LICENSE) and [source notice](skills/blender-modeling/references/upstream/NOTICE.md) accompany it. The notice describes the original upstream skill, not the tools provided here.
- The [Blender Skill Bridge](blender/blender_skill_bridge/) is a new, independent Blender extension licensed under [GPL-3.0-or-later](blender/blender_skill_bridge/LICENSE) as declared in its manifest. The distributed ZIP contains the complete extension source. It uses a local file mailbox, not the DSH gateway protocol.
- The pinned [Python runtime, catalog and routing data](skills/blender-modeling/scripts/vendor/NOTICE.md) are vendored unchanged, with the upstream root [BSD-3-Clause license](skills/blender-modeling/scripts/vendor/LICENSE). Git object IDs and original paths are recorded in that notice. Neither the DSH host application nor its `blender/addon` extension is included. Keep upstream notices when redistributing. Component licenses are not a blanket grant for unrelated files.

## Migration plan

| Area | Status | Acceptance evidence needed |
| --- | --- | --- |
| Portable skill | Discovery and model turns checked in Pi and Codex | [Image-guided repair](docs/host-trials.md) with saved-scene verification; limited to one synthetic task |
| Background Blender | Implemented | CLI tests cover custom jobs, saved scenes, previews, failed checks and incomplete checks |
| Reference tools | Five native image operations and the original profile helper | Tests cover scale, profiles, image differences, ambiguous masks and out-of-range inputs. Physical calibration still needs user evidence. |
| Local MCP | Headless jobs, operations and optional live session | Pi CLI discovery + bundled MCP client and Codex app-server exercised real tools and returned PNGs. SDK tests cover cancellation, timeout, rejected requests and failed inspections. |
| GUI editing | Opt-in v0.3 preview | Blender 5.0 Windows GUI: capture, single-writer approval, snapshot, failure undo, manual restore, expiry and pause tested with isolated clients. Pi MCP client and Codex app-server verified read-only live access. |
| Operations | [Native plans](skills/blender-modeling/references/operations.md) and [upstream routes](docs/upstream-ops.md) | `tools/probe_upstream.py` checks 32 module imports and 33 family help calls, plus selected real operations. 223 routable names, 16 host-only. Do not infer 223 successful workloads. |
| Assembly and animation | Native gates and motion sampling | [Fixture](examples/fixture.json) and [turntable](examples/turntable.json) were executed through real clients. No continuous collision or simulation guarantee. |
| Cooperative modeling | Offline mesh exchange | [Two publications](examples/modules.json), checked merge, rollback on error and contact test. No agent scheduler or concurrent editing of a shared scene. |
| Installer | [Project-local](docs/install.md) | See the [compatibility record](docs/compatibility.md) and [distribution checks](docs/distribution.md). |

## 1.0 evidence

[Three original scenes](docs/showcase.md) use only native operations. [Professional tests](docs/professional.md) run 56 non-help examples in 17 upstream families through the offline adapter on Blender 5.0.0. The [shipped index](skills/blender-modeling/references/upstream-coverage.json) deduplicates them against the smaller route probe. It distinguishes measured workloads from help-only calls, smoke calls, route-only entries and host-only functions. It does not authorize execution or certify a local installation.

## 0.9 verification snapshot

Windows, Blender 5.0.0, host Python 3.12.10. Test counts refer to top-level unittest cases, not verified catalog entries.

| Command | Result |
| --- | --- |
| `python -B -m unittest discover -s tests -v` | 44 passed, including real Blender jobs, installer preflight and conflict handling, upstream probe and integration recipes |
| `python mcp/test_stdio.py` (MCP environment) | 4 passed, including background operation pipelines, early-stop batches, PNG reads and opt-in policy |
| `python mcp/test_live.py` (MCP environment, desktop) | 2 passed: isolated Blender GUI session and simulated transient reply lock without replaying a write |

Additional client checks used a disposable trusted project with both installer-generated configurations. Pi 1.8.0 discovered five tools; its bundled client built the rotating plate. Codex CLI 0.176.0-alpha.10 app-server built the four-part fixture, then rejected an intentionally wrong size. Both returned PNG bytes identical to the job files. These were protocol-level calls, not autonomous model sessions. The standalone installed skill also built the fixture, resolving all six pairs (four contacts, two gaps) and meeting all five expected interfaces. The optional [video](docs/turntable.mp4) was checked with FFprobe: H.264, 640×480, 48 frames, 3 seconds, no audio stream.

Keep the background route usable without MCP or network access. Track upstream changes by commit and test each migrated feature independently. The upstream `mcode-adapter` targets 3.0.6 and is not a drop-in adapter for the 3.1 gateway.
