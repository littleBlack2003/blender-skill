# Local Blender MCP · 本地配置

Optional stdio server for Pi and Codex. By default it starts background Blender processes and opens no port. For open GUI scenes, see [Live Bridge setup · 实时桥接指南](live.md). The standalone CLI does not need these dependencies.

可选服务，仅在本机通过标准输入输出通信。以下示例假设仓库在 `D:/tools/blender-skill`，可信工作目录为 `D:/projects/scene`。请替换为自己的绝对路径。**工作目录必须事先存在**，建议使用只含待处理副本的独立文件夹。

For project-local configuration see the [dry-run installer · 项目级安装器](install.md). The manual instructions below use user-level settings instead. Use one configuration per client, not both.

## 1. Install · 安装

From the checkout, create a **host** Python 3.10+ environment, not a Blender environment:

```sh
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r mcp/requirements.txt
.venv/Scripts/python.exe mcp/test_stdio.py
```

On Linux/macOS use `.venv/bin/python` instead. Tests actually start Blender and render images, using temporary directories. If Blender is not found, set `BLENDER_BIN` to the executable in the MCP process environment. Keep the repository intact: the server imports the scripts in `skills/blender-modeling/`.

不要把依赖装进 Blender。测试会实际启动 Blender、生成图片并核对报告，无需登录模型服务。只复制 `SKILL.md` 不能安装 MCP 服务。

## 2. Connect · 配置客户端

Merge the following entry into the existing file; **do not overwrite unrelated settings**. Use absolute paths, even if the project changes. Restart the client after editing. The workspace is where inputs are read and new job directories are created, not the checkout unless you explicitly choose it.

### Pi — `~/.pi/agent/mcp.json`

```json
{
  "mcpServers": {
    "blender": {
      "command": "D:/tools/blender-skill/.venv/Scripts/python.exe",
      "args": ["D:/tools/blender-skill/mcp/server.py", "--workspace", "D:/projects/scene"],
      "exposure": "direct"
    }
  }
}
```

Run `pi mcp list --json` or `/mcp` and check that the server is connected with five tools (six with optional live Python). Pi may display a name such as `mcp__blender__blender_run`.

### Codex — `~/.codex/config.toml`

```toml
[mcp_servers.blender]
command = "D:/tools/blender-skill/.venv/Scripts/python.exe"
args = ["D:/tools/blender-skill/mcp/server.py", "--workspace", "D:/projects/scene"]
```

Use `/mcp` in Codex to check the tools. If using both hosts, each opens an independent stdio connection. They cannot inspect each other's in-memory job IDs. Saved files can be used as new inputs.

## 3. Try a job · 验收

Ask a client: **Use Blender MCP to build the demo, wait for completion, show its isometric image and report measured dimensions and limitations.**

也可直接说：**用 Blender MCP 生成 105 mm 长的四孔板，等待完成，显示等轴测图，再按 100 mm 的规格独立复检。区分执行成功与尺寸不合格。**

The underlying tool calls look like this. Use the `job_id` and `directory` returned by your own submission:

```text
blender_session  {"action":"status"}
blender_session  {"action":"doctor"}
blender_run      {"action":"submit","kind":"demo","length_mm":105}
blender_run      {"action":"wait","job_id":"<job_id>","wait_seconds":20}
blender_see      {"job_id":"<job_id>","filename":"isometric.png"}
blender_inspect  {"source":"<directory>/part.blend","plate_length_mm":100}
```

- `submit` returns immediately. If any response says `state=running`, repeat `wait` with that job ID. The 1–30 second wait only bounds the reply; it does not stop the render. `status` polls without waiting; `cancel` stops the active Blender process. `doctor` and `blender_inspect` wait up to 20 seconds before returning a running job.
- `completed` means execution finished. An inspection may still return `inspection.verdict=fail` or `degraded`. The deliberate 105 vs 100 mm mismatch above should fail. The summary includes up to ten objects; full `inspection.json` remains on disk. For other models omit `plate_length_mm`.
- For a trusted saved scene, submit `{"action":"submit","kind":"preview","source":"example.blend"}`. Once completed, request `front.png`, `top.png` or `isometric.png` with `blender_see`. These are neutral mesh previews, not the original scene's lighting or live viewport. Only a listed PNG up to 4 MiB can be returned. Client/model image support is required.
- Each connection accepts **one active job** and remembers 64 recent jobs. Files stay on disk after disconnect; remove unneeded output directories yourself. The default process timeout is 180 seconds **per stage**, configurable with `--timeout 300`. On `state=failed`, check `error` and the stage log in the job directory. If a request was rejected, check the MCP tool error instead.

## 4. Discover operations · 发现算子

```text
blender_op  {"op":"catalog","args":{"family":"geometry"}}
blender_op  {"op":"pipeline","args":{"steps":[{"op":"geo_box","args":{"name":"Base","size_mm":[80,40,8]}},{"op":"mesh_audit","args":{"objects":["Base"]}},{"op":"animate_render","args":{"frames":[1]}}]}}
blender_run {"action":"wait","job_id":"<job_id>"}
blender_see {"job_id":"<job_id>","filename":"frame_0001.png"}
```

`catalog` is immediate. All other `blender_op` calls start **background** jobs; `source` is optional. Wait until terminal. Review `verdict`, `operation`, `files` and `operations.json`. For batch images use the exact relative filename, e.g. `item-01/frame_0001.png`. See [recipes and limits](../skills/blender-modeling/references/operations.md).

算子不连接 GUI。按 `name` 查询参数示例和顶层类型；按 `family` 查询同类操作。失败或证据不足会停止后续步骤。`--allow-scripts` 同时放开自定义脚本与 [上游适配器](upstream-ops.md)，上游 `params` 不受工作目录限制。默认不要开启。

## Security · 安全边界

For native background jobs, all input names must be relative to `--workspace`. Absolute paths, `..` and links resolving outside it are rejected. This limits **tool arguments**, not Blender's filesystem access. Use trusted projects only; a `.blend` may reference other files. The server starts Blender with `--disable-autoexec` and factory startup settings. MCP responses, including returned images, may be forwarded by your client to a model provider.

Custom Python is **disabled by default**. Only a human operator should opt in by adding `"--allow-scripts"` to the server argument array. This grants arbitrary Python execution as your OS user, **not a sandbox**. After review, `blender_run` accepts `{"action":"submit","kind":"script","script":"build.py","args":["--width-mm","80"]}` and an optional `source` path. Follow [the script contract](../skills/blender-modeling/references/workflow.md); check outputs separately.

默认不允许执行自定义 Python。开启 `--allow-scripts` 等同于允许以当前账户权限执行代码，工作目录限制不能隔离脚本。禁止对不可信项目启用。任务按连接隔离，重启后任务 ID 失效，文件仍保留。请勿将机密模型的预览图发送给未获授权的服务。
