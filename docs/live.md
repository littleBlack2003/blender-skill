# Blender Skill Bridge 0.3 · 实时桥接

[Download ZIP / 下载扩展](https://github.com/littleBlack2003/blender-skill/raw/main/dist/blender_skill_bridge-0.3.0.zip) · [Source / 源码](../blender/blender_skill_bridge/) · [MCP setup / 后台配置](mcp.md)

This optional extension connects **one explicitly selected open Blender process** to the local stdio MCP server. It does not use DSH, listen on a network port, or attach at startup. Tested on Windows with Blender 5.0.0. Blender 4.2+ is targeted but other versions and operating systems are unverified.

## 1. Read-only first · 先以只读方式连接

1. Install the [MCP environment](mcp.md) in the checkout. The v0.9 server still uses Bridge 0.3.0; background operations do not require the bridge. In Blender, **Edit → Preferences → Get Extensions → menu → Install from Disk**. Select `dist/blender_skill_bridge-0.3.0.zip` without extracting it. Enable **Blender Skill Bridge**.
2. Open a trusted project copy. In the 3D View press **N → Skill → Connect Read Only**. Note the short instance ID. The panel is not in the Properties editor.
3. Add `"--live"` to the MCP server's existing `args` in Pi or Codex. Restart the client. Replace the example paths with absolute paths. `--workspace` is still required for file jobs.

先按 [MCP 配置](mcp.md) 安装依赖。从 Blender 的偏好设置中选择「从磁盘安装」，直接选 ZIP 并启用扩展。在 **3D 视图** 中按 `N` 打开 **Skill** 页签，点 **Connect Read Only**。将客户端原来的 `args` 改成下方形式，替换为自己的路径后重启客户端。不要直接把整个仓库 ZIP 当扩展安装。

Pi `~/.pi/agent/mcp.json` — inside `mcpServers.blender`:

```json
{
  "command": "D:/tools/blender-skill/.venv/Scripts/python.exe",
  "args": ["D:/tools/blender-skill/mcp/server.py", "--workspace", "D:/projects/scene", "--live"],
  "exposure": "direct"
}
```

Codex `~/.codex/config.toml`:

```toml
[mcp_servers.blender]
command = "D:/tools/blender-skill/.venv/Scripts/python.exe"
args = ["D:/tools/blender-skill/mcp/server.py", "--workspace", "D:/projects/scene", "--live"]
```

Try: **列出已连接的 Blender 实例，确认目标后读取活动物体和选择集，显示实时视口图，不要改动场景。**

```text
blender_session  {"action":"status"}
blender_session  {"action":"list"}
blender_session  {"action":"attach","instance_id":"<full instance_id>"}
blender_inspect  {"live":true,"scope":"selection"}
blender_inspect  {"live":true,"scope":"scene","offset":0,"limit":20}
blender_see      {"viewpoint":"viewport","width":640}
blender_see      {"viewpoint":"camera","width":640}
```

- `list` reports the full instance ID, process ID, scene, file basename, pause status and any writer code. Match the prefix shown in Blender. An unsaved file has `file=null`. There is no implicit fallback to another window. A different file, scene change or closed target window requires reconnecting. Detach before switching instances. `doctor` only checks background startup.
- `blender_inspect` returns up to 100 objects per page. Dimensions are evaluated Blender object sizes in mm under the scene scale convention, not world-axis bounds. Translation in `matrix_world` uses Blender units. Verify the scale of unitless scenes.
- `blender_see` returns an actual PNG (160–1280 px wide, at most 4 MiB). Use a visible **Solid** 3D view. It uses the largest 3D region in the connected window and inherits overlays. Camera mode uses the scene camera's projection, not final Cycles shading. It is not a desktop screenshot. A graphics-capable desktop is required.

`list` 后用面板短编号核对目标，`attach` 必须传完整 ID。切换文件或场景要重新连接。实时检查不是完整网格验收。视口图可能带网格线和选中轮廓，可自行关闭叠加层。相机图是 GPU 预览，不是最终渲染。看不到窗口时先确认有可见的实体着色 3D 视图，且已点连接。

## 2. Optional live edits · 授权编辑

**Unrestricted Python, not a sandbox.** Only a human operator should enable this in a trusted environment. The background `--allow-scripts` flag does not enable GUI writes. To expose `blender_py`, append `"--allow-live-python"` alongside `"--live"` in the MCP server arguments and restart. Attach again. Keep Global Undo enabled and start in Object Mode.

1. `blender_session {"action":"claim"}` returns a client code, **not** permission. Within 60 seconds, compare that code with **Skill → Review Python Access** in Blender and confirm only the matching request. Reject unexpected requests. Only one writer is allowed per connected instance.
2. Check that `list` shows the matching `writer`. Run a short, reviewed edit, then inspect and capture the result. `bpy` is preloaded; `result` must be JSON-compatible (≤32 KiB). Variables persist for the lease; look up objects again by name instead of retaining RNA references. This example creates a cube **only in a disposable test scene**:

```text
blender_session  {"action":"snapshot"}
blender_py       {"code":"side = 0.25\nbpy.ops.mesh.primitive_cube_add(size=side, location=(2,0,0))\nresult = bpy.context.object.name"}
blender_inspect  {"live":true,"scope":"selection"}
blender_see      {"viewpoint":"viewport"}
blender_session  {"action":"release"}
blender_session  {"action":"detach"}
```

3. Review the scene before **Save As**. Release, pause, disconnect or five idle minutes clear the kernel and revoke access. Changing files disconnects the session. The user can **Pause and Revoke** or **Revoke / Reject** in Blender. Resume returns to read-only. These controls cannot interrupt a Python call already running on Blender's main thread.

**写入权限等同于以当前系统账户执行任意 Python。** 只在可信工程副本中使用。需同时配置 `--live` 和 `--allow-live-python`，重新连接并申请 `claim`。在 Blender 面板手动核对客户端代码，60 秒内确认。授权后可多次执行，不是逐条审批。五分钟无写入即失效。暂停会同时撤销权限，恢复后只读。不要在 GUI 主线程运行长任务；暂停按钮无法终止已经执行的脚本。

## 3. Recovery and privacy · 恢复与隐私

Before each live Python edit the extension saves a separate `.blend` copy under `~/.blender-skill/snapshots/` and creates an undo marker. It refuses the edit if a copy cannot be created. A runtime exception attempts one Blender undo, revokes access and pauses the bridge. Check `ok`, `error`, `snapshot` and `recovery`. **An undo is not proof of recovery.** A 25-second response timeout only stops waiting: the edit may already have run. Never blindly repeat it.

To restore, use **Restore Last Checkpoint** in Blender and confirm. This saves another rescue copy, then opens the checkpoint as the active working file without overwriting the original. This changes the file path and undo history, and disconnects the bridge. Previous copies can be opened manually. The user must clean up snapshots; they may be large. External assets, filesystem or network side effects, settings and changes made by arbitrary scripts are not protected.

每次实时写入前会保存独立 `.blend` 副本。运行时异常会尝试撤销一次并暂停，必须人工复核。**超时不代表未执行，请勿重发写入命令。** 面板 **Restore Last Checkpoint** 会先保存当前现场的救援副本，再打开上次快照，当前工作文件路径会改变，恢复后请另存。快照需自行清理，不包括外部依赖、文件副作用或系统设置。

The add-on and server exchange short-lived files in the same OS user's `~/.blender-skill/live/` (override the base directory with `BLENDER_SKILL_HOME` **on both processes**). Use a private local directory, not a shared, cloud-synced or untrusted project folder. The trust boundary is the OS account. Other processes with access to this directory can read requests, scene data and responses. Client codes distinguish cooperating clients, not malicious local software. Abrupt termination may leave stale files. Model clients may forward data to their providers.

两个进程通过同一系统账户下的私有本地目录交换文件。不要使用共享盘、同步盘或不可信工程目录。客户端代码不能防范同账户恶意程序。异常退出可能留下临时文件。场景名称、图像和代码可能被客户端发给模型提供商。

## 4. Build and test · 构建和验证

From the repository root, create `dist/` if necessary. Replace `blender` with the absolute executable path if it is not on `PATH`.

```sh
blender --command extension build --source-dir blender/blender_skill_bridge --output-dir dist
blender --command extension validate dist/blender_skill_bridge-0.3.0.zip
.venv/Scripts/python.exe mcp/test_live.py
```

The GUI test builds the package, loads it under temporary Blender user directories, drives the approval operators in that disposable window and checks the original file hash. It never needs a model key. Use `.venv/bin/python` on POSIX. The test-only driver is not included in the installable ZIP.
