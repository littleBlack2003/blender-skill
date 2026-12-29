# Portable distributions · 便携发行包

Use **one** of these archives. `V` means the literal `VERSION` in the packaged `install.py`. Both need host Python 3.10+; install Blender separately to run Blender jobs. Neither ZIP is itself a Blender extension.

| File | Extracted layout and use |
| --- | --- |
| `blender-modeling-V.zip` | One `blender-modeling/` folder with `SKILL.md`, references, CLI, operations, offline vendor runtime, catalogs, licenses and notices. Extract into an empty staging directory. Copy the **whole folder** to `<project>/.agents/skills/blender-modeling/` for manual use. No installer, MCP or pip required. |
| `blender-skill-V.zip` | One `blender-skill-V/` folder with the same skill under `skills/`, installer, MCP source and `mcp/requirements.txt`, Bridge source and matching extension ZIP, READMEs, provenance, docs, examples, tools and tests. Keep this folder in a stable location if using MCP: installed client entries refer to it by absolute path. |
| `SHA256SUMS` | SHA-256 of the two ZIPs, by filename. Check both in the download directory with `sha256sum -c SHA256SUMS` or `shasum -a 256 -c SHA256SUMS`. On PowerShell compare `Get-FileHash -Algorithm SHA256 *.zip` to `Get-Content SHA256SUMS`. Use checksums from a trusted source; they are not signatures. |

简版解压后将整个 `blender-modeling/` 放进项目 `.agents/skills/`；完整版请解压到固定位置，按[安装说明](install.md)先预览再应用。两者任选其一，不要把手动复制的技能和安装器管理的目录混用。请先核对校验值。仅内含的 `dist/blender_skill_bridge-*.zip` 可作为 Blender 扩展从磁盘安装。

## From the extracted full folder

Use a trusted existing project, **not** your home directory. Do not install over an unmanaged manual copy. Replace the path below. The first command only previews; the second installs the skill into that project.

```sh
python install.py --root /path/to/project
python install.py --root /path/to/project --apply
python skills/blender-modeling/scripts/blender_cli.py catalog --family geometry
```

See [project installation](install.md) for optional `--pi` / `--codex`, Python environments and removal. MCP dependencies are **not** bundled. For optional live access, follow [Bridge setup](live.md) with the **inner** `dist/blender_skill_bridge-*.zip`. Its version is independent of `V`.

Keep both `references/upstream/` and `scripts/vendor/` licenses and notices with the skill, and `blender/blender_skill_bridge/LICENSE` with the extension. See [provenance](../UPSTREAM.md). These component licenses are not a project-wide license. Packaging does not grant redistribution rights; review permissions before publishing.

## Building and checking a release

From a trusted Git checkout with Python 3.10+ (standard library only):

```sh
python -B -m unittest discover -s tests -p test_package_release.py -v
python -B tools/package_release.py
python -B tools/package_release.py --out ../release-check
```

- Default output: `runs/release/V/`. `--out` is a directory relative to the current working directory or an absolute path. Use a fresh directory outside the checkout or under Git-ignored `runs/`; existing output files are not overwritten. Use real directories, not symlinks or junctions.
- The packager intersects its explicit file list with regular files tracked by Git. It reads **working-tree bytes**, including local edits to those files. Use a clean, reviewed release checkout; ensure new release files are tracked. Update the allowlist when adding modules, documentation or assets. No recursive copy of user files, credentials, caches, environments, logs, jobs or previous releases. The extracted ZIP is not a Git checkout and is not a build source.
- Missing required inputs fail the build. The existing Bridge ZIP is selected by manifest identity and version. Its member list and decompressed bytes must match the extension sources including `LICENSE`; the packager embeds the original ZIP unchanged. It does not run Blender, pip, the installer, or any client.
- For the same input bytes and Python/zlib toolchain, sorted members, fixed timestamps, modes and compression settings give byte-identical archives. Compare the two output directories' `SHA256SUMS` files. The offline test above also works from the extracted full distribution: it simulates the tracked list and exercises installation and the catalog in temporary directories without Git, Blender or user settings.
