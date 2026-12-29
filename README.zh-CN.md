# Blender Skill｜通用 Blender 建模技能

[English](README.md) · [技能入口](skills/blender-modeling/SKILL.md) · [移植进度与来源](UPSTREAM.md)

一套面向 Pi 和 Codex 的通用技能。让 Agent 编写 Blender Python 脚本、在后台执行、生成预览图，再用独立进程重开保存的工程，检查实际几何。命令行工具也可以独立使用，不需要 DSH、服务端、Blender 插件或模型密钥。

**v0.3 实时桥接预览版。** 在命令行和[本地 MCP 服务](docs/mcp.md)之外，新增可选的 [Blender 实时桥接](docs/live.md)。可读取打开的场景、选择集和画面，获得单独授权后可直接编辑。尚未移植完整的上游算子库。

![示例脚本生成的铝合金四孔板](docs/plate.jpg)

## 快速体验

安装 Python 3.10+ 和 Blender。示例通过 CPU 运行 Cycles，不需要额外安装 Python 包。

```sh
git clone https://github.com/littleBlack2003/blender-skill.git
cd blender-skill
python skills/blender-modeling/scripts/blender_cli.py doctor
python skills/blender-modeling/scripts/blender_cli.py demo --out runs/plate
```

找不到 Blender 时，用 `--blender` 在子命令前指定程序路径，或设置 `BLENDER_BIN` 环境变量。每次执行都需要指定**尚不存在的输出目录**，不覆盖已有结果。

```sh
python skills/blender-modeling/scripts/blender_cli.py --blender "C:/Program Files/Blender Foundation/Blender 5.0/blender.exe" demo --length-mm 120 --out runs/longer
```

默认示例生成 100 × 60 × 20 mm 的板，四个直径 5 mm 的通孔，孔心距相邻两边各 10 mm，上边缘圆角半径 2 mm。打开 `runs/plate/` 可以查看：

- `part.blend`：仅包含可编辑零件，摄影棚在保存后临时搭建。
- `front.png`、`top.png`、`isometric.png`：正视、俯视和等轴测渲染图。
- `inspection.json`：重新打开工程后测得的包围盒、拓扑统计、孔位与圆角抽样结果及限制。
- `*.log`：每个脚本的执行日志。

## 在 Pi 和 Codex 中使用

把整个 `skills/blender-modeling/` 复制到受信任项目的 `.agents/skills/blender-modeling/` 下，保留脚本与参考资料，重新启动客户端。也可以在本仓库临时运行 `pi --skill ./skills/blender-modeling`。

Pi 示例：

```text
/skill:blender-modeling 运行四孔板示例，打开三个视图并检查尺寸，告诉我哪些项目仍未验证。
```

Codex 示例：

```text
$blender-modeling 创建一只直径 75 mm、壁厚 3 mm 的圆筒，保存工程并渲染两个角度。
```

使用命令行需要有本地命令执行权限，视觉复核需要能读图的模型。自定义脚本写法见[脚本约定](skills/blender-modeling/references/workflow.md)。

### 可选：本地 MCP 工具

按[配置指南](docs/mcp.md)把同一个 stdio 服务接入 Pi 或 Codex。无需开放端口，默认禁止自定义 Python 脚本。

| 工具 | 当前功能 |
| --- | --- |
| `blender_session` | 后台自检、实例发现、连接、写入授权申请、快照和释放 |
| `blender_run` | 提交四孔板示例、已有工程灰模预览或已授权的脚本；查看、等待、取消任务 |
| `blender_inspect` | 后台重开工程检查网格；实时读取场景、活动对象和选中对象 |
| `blender_see` | 取回任务 PNG 或实时 GPU 视口、相机预览 |
| `blender_py` | 可选：在获批的 GUI 实例中执行短小的 Python 代码，保留变量 |

### 连接已打开的 Blender

[下载 Blender 扩展 ZIP](https://github.com/littleBlack2003/blender-skill/raw/main/dist/blender_skill_bridge-0.3.0.zip) · [安装、授权及恢复指南](docs/live.md)

在 Blender 从磁盘安装 ZIP 并启用扩展，进入 **3D 视图 → N → Skill → Connect Read Only**。在 MCP 启动参数中加入 `--live` 并重启客户端。请先让 Agent 列出实例，确认目标后再读取当前选择。默认不启用实时模式，不监听网络端口。

| Pi 内置 MCP 客户端：视口 | Codex app-server：相机预览 |
| --- | --- |
| ![视口](docs/live-viewport.jpg) | ![相机](docs/live-camera.jpg) |

编辑需额外启用 `--allow-live-python`，并由人在 Blender 中核对客户端代码、确认授权。它能以当前账户权限执行任意代码，**务必使用可信客户端及项目副本**。快照不能恢复所有操作。

## 运行自定义脚本与检查已有工程

```sh
python skills/blender-modeling/scripts/blender_cli.py run build.py --out runs/model -- --width-mm 80
python skills/blender-modeling/scripts/blender_cli.py inspect runs/model/model.blend --out runs/check
python skills/blender-modeling/scripts/blender_cli.py preview runs/model/model.blend --out runs/clay
python skills/blender-modeling/scripts/blender_cli.py run revise.py --input original.blend --out runs/revision
```

`preview` 在独立场景里复制当前帧、当前视图层可见且允许渲染的网格，输出 640 × 480 正视、俯视和等轴测灰模图，不回写原工程。它不还原原材质、相机、非网格对象、独立实例或仅在渲染时生效的修改器。

`run` 返回成功只代表脚本正常退出，不代表模型合格。通用 `inspect` 检查是否有网格面、零长度边和零面积面，并报告其他拓扑统计；不保证没有自交或可以制造。未声明单位的场景需要确认比例。四孔板专项检查只在 `demo` 或明确指定 `--plate-length-mm` 时启用。

检查结论以报告中的 `verdict` 为准：`pass` 通过、`fail` 失败、`degraded` 证据不足。应同时查看 `checks` 与 `limitations`。

**安全提示：** 后台进程不是沙箱。即使禁用了工程自动执行脚本，显式运行的 Python 仍具有当前账户权限。请审查脚本、只处理可信文件并在副本上操作。

## 验证情况

运行 `python -m unittest discover -s tests -v` 可执行真实 Blender 集成测试。已在 Windows、Python 3.12、Blender 5.0.0 上测试。在临时项目中验证了 Pi 1.8.0 和 Codex CLI 0.176.0-alpha.10 的技能发现。Pi 内置 MCP 客户端库和 Codex app-server 均已实际调用工具，取回的 PNG 与磁盘文件逐字节一致。使用 MCP 虚拟环境运行 `python mcp/test_live.py`，会启动临时 GUI 窗口，模拟人工授权，检查选中对象、画面、双客户端写入冲突、暂停、撤销和恢复。尚未验证两个客户端分别由模型自主完成全流程。Blender 4.2、Linux、macOS 待实测。
