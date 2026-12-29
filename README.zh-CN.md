# Blender Skill｜通用 Blender 建模技能

[English](README.md) · [技能入口](skills/blender-modeling/SKILL.md) · [移植进度与来源](UPSTREAM.md)

一套面向 Pi 和 Codex 的通用技能。让 Agent 编写 Blender Python 脚本、在后台执行、生成预览图，再用独立进程重开保存的工程，检查实际几何。命令行工具也可以独立使用，不需要 DSH、服务端、Blender 插件或模型密钥。

**v0.2 后台运行预览版。** 支持命令行和可选的[本地 MCP 服务](docs/mcp.md)。暂未支持接管已打开的 Blender 窗口或完整的上游算子库。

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
| `blender_session` | 查询工作目录、脚本权限、最近任务，启动 Blender 自检 |
| `blender_run` | 提交四孔板示例、已有工程灰模预览或已授权的脚本；查看、等待、取消任务 |
| `blender_inspect` | 重新打开已有工程，返回网格检查和尺寸报告 |
| `blender_see` | 从已完成任务取回实际 PNG 图像，不是文件路径或实时视口截图 |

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

运行 `python -m unittest discover -s tests -v` 可执行真实 Blender 集成测试。已在 Windows、Python 3.12、Blender 5.0.0 上测试。在临时项目中验证了 Pi 1.8.0 和 Codex CLI 0.176.0-alpha.10 的技能发现。Pi 内置 MCP 客户端库和 Codex app-server 均已实际调用工具，取回的 PNG 与磁盘文件逐字节一致。尚未验证两个客户端分别由模型自主完成全流程。Blender 4.2、Linux、macOS 待实测。
