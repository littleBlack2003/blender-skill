# Project installer 1.0.0 · 项目安装器

Run from a trusted `blender-skill` checkout with **host Python 3.10+** (stdlib only). Replace the example paths with existing local directories. No administrator rights needed. **Preview first; only `--apply` writes.**

在可信的仓库目录中运行，使用系统 Python，不是 Blender 内置 Python。示例路径请换成已存在的本地目录。默认只预览，只有 `--apply` 才写入，无需管理员权限。

**Windows (PowerShell)** — shared skill + both MCP clients / 共享技能及两个客户端：

```powershell
py -3 install.py --root "D:\项目\Scene A" --pi --codex
py -3 install.py --root "D:\项目\Scene A" --pi --codex --apply
```

**macOS / Linux** — standalone skill, then optional Codex with a separate workspace / 仅技能，再按需配置 Codex：

```sh
python3 install.py --root "$HOME/projects/scene" --apply
python3 install.py --root "$HOME/projects/scene" --codex --workspace "$HOME/jobs" --python "$HOME/tools/venv/bin/python" --apply
```

## What changes · 写入范围

- `--root` (alias `--project`) defaults to the **current directory**, not the installer's location. Relative paths use the current directory. The installer copies the whole `skills/blender-modeling/` tree, including CLI modules, references and licenses, to `<root>/.agents/skills/blender-modeling/` (excluding Python caches). No MCP flags = skill only; no pip or Blender required for installation.
- `--pi` merges `mcpServers.blender` in `<root>/.pi/mcp.json` (strict UTF-8 JSON). `--codex` manages one marked `[mcp_servers.blender]` block in `<root>/.codex/config.toml`. Combine or select either. Unselected clients are untouched. No user configuration, permission or trust changes.
- Both launch the **original checkout's** `mcp/server.py` over stdio, using absolute paths. Keep the checkout in place. `--workspace` defaults to the project root; use a trusted directory of working copies. The workspace limits input paths, **not a sandbox**. Custom scripts and GUI Python stay disabled.

默认根目录是**当前工作目录**，相对路径也按此解析。始终安装完整共享技能（不含 Python 缓存）；`--pi`、`--codex` 可单选或同时指定，只合并所选项目配置，不改用户配置、权限或信任。MCP 引用原仓库，请勿移走。`--workspace` 默认项目根目录，建议改为可信副本目录；它不是沙箱。不会开启自定义脚本或实时 Python 写入。

## MCP Python & bridge · 依赖与桥接

Python selection: trusted `--python` executable → checkout `.venv/Scripts/python.exe` (Windows) or `.venv/bin/python` (macOS/Linux) → current interpreter. Normal installs **do not run or check MCP dependencies**; the chosen environment must already have `mcp/requirements.txt` installed. Install Blender separately; set `BLENDER_BIN` in the client's environment if needed.

优先用 `--python` 指定的可执行文件，其次仓库 `.venv`，最后是当前解释器。默认不安装、不验证 MCP 依赖。仅在需要**新建**仓库 `.venv` 时显式使用以下命令（可能联网下载，不能与 `--python` 同用）：

```sh
python3 install.py --root "$HOME/projects/scene" --pi --bootstrap --apply
python3 install.py --root "$HOME/projects/scene" --pi --live --apply
```

`--bootstrap --apply` creates a new checkout `.venv` and runs pip only there, using `mcp/requirements.txt`. It skips a matching installer-created environment and refuses to modify any other one. Omit `--bootstrap` to reuse an existing environment. On failure inspect any partial `.venv` before moving it aside and retrying. No automatic downloads on normal runs.

已有环境请省略 `--bootstrap`。重复引导会跳过依赖清单未变的已管理环境；其他环境拒绝覆盖。失败后先检查可能残留的 `.venv`，再移走重试。Blender 需自行安装。

For **read-only live** access, add `--live` and manually install the matching `dist/blender_skill_bridge-*.zip` in Blender: **Edit → Preferences → Get Extensions → Install from Disk**, enable the bridge, then **3D View → N → Skill → Connect Read Only**. See [live.md](live.md). Restart the client in the trusted project, inspect `/mcp`, and check `blender_session` → `status`. Rerun without `--live` for headless only.

实时只读需加 `--live`，并按[桥接指南](live.md)手动从磁盘安装匹配的扩展 ZIP，启用后在 3D 视图按 `N → Skill → Connect Read Only`。重启客户端，在可信项目中用 `/mcp` 和 `blender_session` 的 `status` 验证。重新安装时省略 `--live` 即回到后台模式。

## Update / remove · 更新与撤销

Repeat the same options to update; unchanged files are not rewritten. `.blender-skill.json` inside the installed skill tracks ownership by hash. Foreign skills, changed files or managed entries (even reformatting), duplicate keys, links/junctions and ambiguous configs can block installation. Use real paths. Python 3.10 accepts only simple single-line TOML settings and bare table names; use 3.11+ for full TOML parsing. Close editors/clients first: rollback is best effort, not crash-safe. Keep private backups before manual merges; never publish project configs containing secrets.

**Remove** only the Pi `mcpServers.blender` member and the Codex `# BEGIN blender-skill (managed)` through `# END blender-skill (managed)` block. Then remove the installed skill directory. Keep unrelated settings, jobs and shared environments. Delete the checkout `.venv` only if created for this installation and no longer needed. Disable/remove the optional extension in Blender separately.

更新时重复原参数；无变化则不重写。安装目录内 `.blender-skill.json` 记录哈希。已有非托管内容、手改条目、链接或歧义配置会被拒绝，请私下备份后手动合并。复杂 TOML 请用 Python 3.11+。先关闭编辑器和客户端，不保证断电回滚。卸载时仅删 Pi 的 `mcpServers.blender`、Codex 两个标记之间的整块（含标记）和已安装的技能目录。保留其他设置与任务，仅在不再使用时清理专用 `.venv`，扩展另行在 Blender 中卸载。
