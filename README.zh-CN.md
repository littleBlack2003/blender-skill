# Blender Skill｜通用 Blender 建模技能

[English](README.md) · [技能入口](skills/blender-modeling/SKILL.md) · [移植进度与来源](UPSTREAM.md)

一套面向 Pi 和 Codex 的通用技能。让 Agent 编写 Blender Python 脚本、在后台执行、生成预览图，再用独立进程重开保存的工程，检查实际几何。命令行工具也可以独立使用，不需要 DSH、服务端、Blender 插件或模型密钥。

**v1.0.0** · [下载发行包](https://github.com/littleBlack2003/blender-skill/releases/tag/v1.0.0) · [选用哪个 ZIP](docs/distribution.md) · [安装指南](docs/install.md) · [兼容性实测](docs/compatibility.md)

CLI 和 [MCP](docs/mcp.md) 共用 JSON 建模方案。24 个原生算子无需在 MCP 中开放任意 Python 权限。上游适配器需单独授权。实时读取与授权编辑使用可选的 [Bridge 0.3.0](docs/live.md)，后台算子不会修改已打开的 GUI 工程。

| Tideway · 双层拱桥 | Cove · 管架休闲椅 | Orbit · 黑胶唱机 |
| --- | --- | --- |
| ![双层拱桥](docs/showcase/tideway.jpg) | ![管架休闲椅](docs/showcase/cove.jpg) | ![唱机](docs/showcase/orbit.jpg) |

执行 `python tools/showcase.py --out runs/showcase` 可[重建三份可编辑工程](docs/showcase.md)，并在保存后独立检测拱洞、座椅、唱臂等特征。另见 [Pi / Codex 自主建模实测](docs/host-trials.md)：两个模型会话分别先获取渲染图、识别缺孔，再修改和复检。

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

## 用算子建模

```sh
python skills/blender-modeling/scripts/blender_cli.py catalog --family geometry
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file examples/fixture.json --out runs/fixture
python skills/blender-modeling/scripts/blender_cli.py op pipeline --args-file examples/turntable.json --out runs/turntable
python skills/blender-modeling/scripts/blender_cli.py op batch --args-file examples/modules.json --out runs/modules
```

| Codex app-server：四件装配 | Pi 内置 MCP 客户端：三孔板转台第 7 帧 |
| --- | --- |
| ![装配灰模](docs/fixture.jpg) | ![转台灰模](docs/turntable.jpg) |

[下载 48 帧转台动画](docs/turntable.mp4) · [复现方法](docs/animation.md)

上图是客户端实际返回的透明 PNG 加深色背景。[四件装配](examples/fixture.json)先核对四处接触和一道间隙，再导出 GLB；上图在此基础上追加了 `animate_render`。[转台](examples/turntable.json)检查运动并渲染四帧。[分件示例](examples/modules.json)用两个独立进程分别发布零件，供审核后合并。

| 版本 | 功能与限制 |
| --- | --- |
| V0.4 | [几何建模](docs/geometry.md)：实体、放样、扫掠、阵列、布尔、倒角、材质、静态网格导出。[上游适配](docs/upstream-ops.md)：239 项中 223 项有 Python 调用路径，**不等于 223 项均已实测**。调用需 `--allow-scripts`。 |
| V0.5 | [参考图](docs/vision.md)：标定、量测、裁剪、轮廓分析、同视角对齐后的差异定位。 |
| V0.6 | [装配验收](docs/assembly.md)：网格、接触、间隙、干涉、连通和检查覆盖率。复杂重叠无法判断时返回证据不足。 |
| V0.7 | [动画与渲染](docs/animation.md)：关键帧、转台、运动抽检、灰模 PNG 序列，可选本地 FFmpeg 编码无声 MP4。 |
| V0.8 | [多 Agent 分件协作](docs/team.md)：分别发布静态网格、核验版本与哈希、按命名空间合并。不共写同一个工程。 |
| V0.9 | [项目安装器](docs/install.md)：先预览再写入、托管升级、冲突检查和项目级客户端配置。 |
| V1.0 | [专业算子实测](docs/professional.md)、目录证据标记、[模型自主修复](docs/host-trials.md)、[跨平台测试](docs/ci.md)和可复现发行包。 |

[算子调用约定](skills/blender-modeling/references/operations.md)：`pipeline` 在同一场景跑 1–32 步；`batch` 按顺序在不同进程处理 1–16 份方案。把验收步骤放在导出前。查看 `operations.json`、`artifacts.json`，若有新工程再看 `inspection.json`。`not_evaluated` 表示未做质量判定，不是通过。

## 在 Pi 和 Codex 中使用

从仓库目录执行，路径换成已存在的可信项目。第一行仅预览，第二行才写入。只装技能时省略 `--pi --codex`。使用 MCP 时先[安装宿主依赖](docs/mcp.md)，或在仓库没有 `.venv` 时加 `--bootstrap` 新建环境。安装器不改变用户级配置和信任决策，MCP 会引用原仓库，不能移走。

```powershell
python install.py --root "D:\Projects\Scene" --pi --codex
python install.py --root "D:\Projects\Scene" --pi --codex --apply
```

也可以手动把整个 `skills/blender-modeling/` 复制到受信任项目的 `.agents/skills/blender-modeling/` 下，保留脚本与参考资料，重新启动客户端。也可以在本仓库临时运行 `pi --skill ./skills/blender-modeling`。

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
| `blender_op` | 查询算子、执行单步、流水线或批处理，使用 `blender_run` 等待结果 |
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

运行 `python -B -m unittest discover -s tests -v` 可执行真实 Blender 集成测试。在 MCP 虚拟环境运行 `python mcp/test_stdio.py` 和 `python mcp/test_live.py`。后者启动独立 GUI 窗口，测试选中对象、画面、写入冲突、暂停、撤销和恢复。模型自主验收需单独运行。各平台的测试范围见[兼容性实测](docs/compatibility.md)。

[上游目录](docs/upstream-ops.md)按证据分级：Blender 5.0.0 上 56 项完成固定案例量测，另有 2 项基础调用、33 项帮助查询、132 项仅有路由而无通过案例、16 项依赖上游宿主。不能把 239 项都视为已经验证。
