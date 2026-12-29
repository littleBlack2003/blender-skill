# 1.0 compatibility · 兼容性实测

| Environment | Blender 4.2.23 LTS | Blender 5.0.0 |
| --- | --- | --- |
| Windows x64 · host Python 3.12.10 | Background, MCP, packaged GUI Bridge and three showcase models passed. The 5.0 professional workload is skipped. | Background, MCP, packaged GUI Bridge, showcase, professional workload and model-driven Pi/Codex trials passed. |
| Ubuntu 24.04 x64 · GitHub Actions | Background smoke subset passed | Background smoke subset passed |
| macOS 15 arm64 | Not yet verified | Not yet verified |

[Hosted run](https://github.com/littleBlack2003/blender-skill/actions/runs/52556658964) on `da306c2` · [What CI covers](ci.md) · [Model-driven trials](host-trials.md) · [Showcase](showcase.md) · [Professional operation evidence](professional.md). A queued job is not a pass. Hosted checks exercised the compatibility commit before final packaging, not the release ZIP, GUI or agent credentials. No Intel Mac, Linux desktop or other Blender series is claimed.

Windows 两版均实际运行了后台、MCP、临时 GUI 和三套场景。Ubuntu 仅验证后台子集，不能推断桌面桥接可用。macOS 尚未计入通过。专业算子实测及两个模型自主修复使用 Blender 5.0.0，不外推到其他版本。

## Windows operation suites

The following is a subset of the Windows regression suite, not additional tests.

| Blender | Geometry | Animation | Team (same version) |
| --- | --- | --- | --- |
| 4.2.23 LTS, portable ZIP | 2/2 | 5/5 | 3/3 |
| 5.0.0 | 2/2 | 5/5 | 3/3 |

The geometry suite includes six in-Blender tests, including Principled material values and GLB, OBJ and FBX export. Animation checks evaluated motion after saving and reopening, render isolation, PNGs and silent H.264 encoding. Team checks publication, merge, reopening, tamper rejection and rollback.

## Version differences

- **Materials:** New 4.2 materials need `use_nodes = True` to create the Principled node tree. On 5.0 the tree already exists.
- **Animation:** 4.2 finds or creates action F-curves by data path and array index. On 5.0 `fcurve_ensure_for_datablock` targets the object's assigned slot. Both reuse existing curves. The render-isolation test sets up sequencer and compositor outputs using each version's API.
- **Team files:** Use the same Blender version to publish and merge. In a separate single-cube check, 5.0.0 merged a 4.2.23 publication, but 4.2.23 rejected the 5.0.0 `part.blend` as “not a blend file” despite valid hashes. A manifest pin verifies bytes, not file-format compatibility.

## Recheck

The [official 4.2 release directory](https://download.blender.org/release/Blender4.2/) contains `blender-4.2.23-windows-x64.zip` and `blender-4.2.23.sha256`. The ZIP matched the official SHA-256 before extraction: `82e791475779a7342424a480bdde9a20b43710da9264c60346125aa16cd910cb`.

Run from the repository root once per executable. This example uses a temporary resource directory and sets variables only for the test process and its children. The suites use factory startup and disable automatic script execution. The movie check requires `ffmpeg` with libx264 and `ffprobe` on the existing PATH; otherwise it skips.

```python
import os, subprocess, sys, tempfile

with tempfile.TemporaryDirectory() as resources:
    env = dict(os.environ, BLENDER_BIN=r'C:\path\to\blender.exe',
               BLENDER_USER_RESOURCES=resources)
    subprocess.run([sys.executable, '-B', '-m', 'unittest', '-v',
                    'tests/test_animation.py', 'tests/test_geometry.py', 'tests/test_team.py'],
                   env=env, check=True)
```
