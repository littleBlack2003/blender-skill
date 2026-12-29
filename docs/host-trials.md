# Model-driven acceptance · 双宿主自主建模验收

These tests use a **real model turn**, not just `tools/call` from a scripted client. Both hosts repaired separate synthetic `.blend` files via the same skill and local stdio tools. No GUI, `blender_py`, user models, custom scripts or upstream execution were used by the agents.

| Windows, Blender 5.0.0 | First client image | Corrected client image | Independent checks |
| --- | --- | --- | --- |
| Pi 1.8.0 | ![Pi before](pi-before.jpg) | ![Pi after](pi-after.jpg) | 546/546 rays, closed, Euler −2 |
| Codex CLI 0.176.0-alpha.10 | ![Codex before](codex-before.jpg) | ![Codex after](codex-after.jpg) | 546/546 rays, closed, Euler −2 |

The images above are JPEG copies on a dark background. Both independent draws happened to start with the **left** hole. Both agents reported a missing right hole after seeing the first PNG, drilled at X = +28 mm and reported two holes after seeing the second. The saved parts measured 96 × 48 × 8 mm with volume 35,057.348 mm³. These are two observations on one task, not success-rate estimates or proof of general visual reasoning. We also observed setup failures: disabling Pi's built-ins without re-enabling MCP removed the tools; non-interactive Codex refused tools requiring interactive approval. Those runs did not edit the starter and are not counted as successful repairs.

两位模型都只收到缺一个孔的工程和目标规格，未获得缺孔方向或建模脚本。客户端先看图，再自行生成参数、布尔切割、检查尺寸、获取成品图并复查工程。验证器对比工具事件与实际文件，并在新 Blender 进程中检查孔位、体积和拓扑。两次抽到的是同一侧，不能外推为所有任务的通过率。

## Reproduce on trusted disposable data

This is **not** part of unattended CI. The helper never launches a model. Running a client can use your account quota and send tool messages, paths and rendered images to your provider. Use only a trusted checkout, dedicated temporary project, a vision-capable model and an approved client configuration. Keep logs private: they may contain local details and model content. Do not publish raw transcripts or credentials.

1. Install Blender and the [MCP host dependencies](mcp.md). From the checkout, run `python tools/host_trial.py prepare /new/path --host pi` (or `--host codex`). Use a new absolute directory per trial, optionally `--python /path/to/mcp/python`. This installs into `project/` only, generates `work/starter.blend`, and stores the challenge answer outside the workspace. Never provide `challenge.json` or `seed.json` to the agent.
2. From that trial's `project/` directory, use the matching client. Give it **only** `../prompt.txt` and the skill. Save the client's UTF-8 JSONL stdout to `../events.jsonl`, not a terminal transcript. Example POSIX shell, after reviewing project trust and tool permissions:

```sh
pi --approve --no-session --no-extensions -e builtin:mcp --no-skills --skill .agents/skills/blender-modeling --tools 'read,mcp__blender__*' --mode json -p "/skill:blender-modeling $(cat ../prompt.txt)" > ../events.jsonl
```

```sh
codex exec --ephemeral --skip-git-repo-check --sandbox read-only --json - < ../prompt.txt > ../events.jsonl
```

   Pi needs the built-in MCP extension and direct tool exposure. Codex needs an already trusted project and permission to call the synthetic project's Blender MCP tools without interactive prompts. If unsupported, stop and review client policy rather than disabling security globally. For our ephemeral Codex run the installer-generated server `command` and `args` were passed explicitly via `-c mcp_servers.blender.command=...` and `-c mcp_servers.blender.args=...` with `--ignore-user-config`, and approval scoped to that one disposable server for that invocation. No project trust or global approval setting was saved. On Windows use byte-preserving redirection or Python subprocess output to a binary file. The CLI versions above were tested; transcript formats may change.
3. From the checkout, `python tools/host_trial.py verify /new/path --events /new/path/events.jsonl`. Review the final user-visible answer separately. A successful verification is deliberately strict: every trial tool call must succeed, an original PNG must be returned **before** the repair starts, both plans must use the starter as source, the second PNG must match disk and `blender_inspect` must check the resulting model. The script only accepts the prescribed operation sequence and render settings. Other valid workflows may not match this benchmark.
4. A separate background process loads the saved editable mesh, not the preview. It checks center, dimensions, closed winding, Euler characteristic, expected polygonal bore volume and 546 ray samples at both centers, near each rim and on solid stock. This is a sampled geometric check, not exhaustive inspection. The verifier assumes trustworthy logs and files, not adversarial tamper-proof evidence.

Source: [trial launcher](../tools/host_trial.py), [event reader](../tools/trial_events.py), [geometry checks](../tools/trial_geometry.py), [offline regression tests](../tests/test_host_trial.py).
