# Port status and provenance

This is an independent, host-neutral project, not an official distribution of DSH or Blender. The reference for this port is [sixtysevenlf/dsh-blender-plugin at 7eebec7](https://github.com/sixtysevenlf/dsh-blender-plugin/tree/7eebec7321620d72d9a197c329c0009b6b9bd05a), plugin `3.1.0-alpha.2.1`, modeling skill R54. Upstream documents six tools and 239 operations. Those counts **do not** describe this repository.

## Scope and licenses

- The portable skill entry point, background CLI, demo, inspection script and integration tests are new implementations. The workflow draws on the upstream practice of measuring before modeling and independently checking the saved result.
- [references/upstream/side_profile.py](skills/blender-modeling/references/upstream/side_profile.py) is an unmodified copy of `skills/blender-modeling/references/side_profile.py` from the pinned source, for optional projected cross-section measurements. Its original [MIT license](skills/blender-modeling/references/upstream/LICENSE) and [source notice](skills/blender-modeling/references/upstream/NOTICE.md) accompany it. The notice describes the original upstream skill, not the tools provided here.
- The [Blender Skill Bridge](blender/blender_skill_bridge/) is a new, independent Blender extension licensed under [GPL-3.0-or-later](blender/blender_skill_bridge/LICENSE) as declared in its manifest. The distributed ZIP contains the complete extension source. It uses a local file mailbox, not the DSH gateway protocol.
- The upstream DSH host plugin (BSD-3-Clause), Python runtime and DSH Blender Bridge (GPL-3.0-or-later) are **not** bundled. Review license scope and retain notices before importing additional files. The included third-party license is not a blanket grant for unrelated files.

## Migration plan

| Area | Status | Acceptance evidence needed |
| --- | --- | --- |
| Portable skill | Discovery checked in Pi and Codex | Run an independent agent session in each client |
| Background Blender | Implemented | CLI tests cover custom jobs, saved scenes, previews, failed checks and incomplete checks |
| Reference tools | Partial | A single profile helper runs on a test mesh; validate against calibrated photos separately |
| Local MCP | Headless subset implemented | Pi CLI discovery + bundled MCP client and Codex app-server exercised real tools and returned PNGs. SDK tests cover cancellation, timeout, rejected requests and failed inspections. |
| GUI editing | Opt-in v0.3 preview | Blender 5.0 Windows GUI: capture, single-writer approval, snapshot, failure undo, manual restore, expiry and pause tested with isolated clients. Pi MCP client and Codex app-server verified read-only live access. |
| Operations catalog | Not ported | Check each family against the pinned revision; distinguish skipped from passing tests |

Keep the background route usable without MCP or network access. Track upstream changes by commit and test each migrated feature independently. The upstream `mcode-adapter` targets 3.0.6 and is not a drop-in adapter for the 3.1 gateway.
