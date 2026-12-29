# Blender background compatibility

**Manual only.** Once `.github/workflows/compatibility.yml` is on the default branch, open **Actions → Blender background compatibility → Run workflow** and select a reviewed, trusted ref. There are no inputs, push/PR triggers or schedules. The selected code runs as the runner user, not in a sandbox.

One dispatch runs the same Python 3.12 checks in four hosted jobs:

| Runner | Architecture | Blender versions |
| --- | --- | --- |
| `ubuntu-24.04` | Linux x86-64 | 4.2.23 LTS, 5.0.0 |
| `macos-15` | macOS Apple Silicon | 4.2.23 LTS, 5.0.0 |

At most two jobs run concurrently, each limited to 15 minutes. One failure doesn't cancel the other combinations. A new dispatch on the same ref cancels the older run. No cache or artifact uploads, publishing, elevated installation or GUI session. The workflow grants only `contents: read`, disables persisted checkout credentials and needs no configured secrets, personal files, agent accounts or model access.

## What a pass covers

- Offline helper checks, then CLI `doctor` must report the exact expected Blender API version. The verified executable is passed to CLI and MCP via `BLENDER_BIN`.
- `tests/test_install.py`: dry-run, skill install/update and idempotent Pi/Codex configuration merges in disposable projects. The installer doesn't run pip or touch real settings.
- `tests/test_blender.py`: model a drilled plate, save the `.blend`, render three CPU Cycles PNGs, reopen for dimensional and bore checks, reject a wrong specification and protect the original file.
- `tests/test_operations.py`: failed and degraded mesh checks must stop a CLI pipeline before export.
- `mcp/test_stdio.py`: run the fixture pipeline and batch through a real local stdio client/server, check GLB and inspection outputs, compare returned PNG bytes and verify failed-step handling and source preservation.

These are smoke tests, not the full suite, visual approval, live Bridge coverage or a claim that either hosted platform has already passed. Jobs use temporary files; inspect the failed step's console output rather than looking for downloadable models.

## Trust and updates

`tools/ci_blender.py` selects only the named platform archives at `https://download.blender.org/release/`. SHA-256 pins come from the exact filename rows in the official [4.2.23 manifest](https://download.blender.org/release/Blender4.2/blender-4.2.23.sha256) and [5.0.0 manifest](https://download.blender.org/release/Blender5.0/blender-5.0.0.sha256). No latest-version lookup, mirror fallback or runtime trust in a newly downloaded checksum. A mismatch stops the job **before** filtered Linux extraction or read-only macOS mounting. The DMG is detached on normal exit or test failure. Unsupported architectures fail rather than using a system Blender.

When changing releases, review the official manifest, update both platform hashes, the matrix, offline test expectations and this page together. Investigate any unexpected digest change; don't substitute the hash from a failed download.

The two GitHub actions are commit-pinned. The temporary host venv installs `mcp/requirements.txt` from wheels only; missing wheels fail rather than invoking source builds. The MCP SDK version is pinned, but its transitive wheels are resolved at install time, not hash-locked. Nothing is installed into Blender. No third-party Blender installer or downloaded shell script is used.

## Local checks

From the repository root with Python 3.12, the helper tests need neither Blender nor a network connection:

```sh
python -B tests/test_ci_blender.py -v
```

For integration checks, use a host Python with the [MCP dependencies](mcp.md) installed. `--local` explicitly trusts the supplied executable instead of downloading or hashing it; the version check still applies. Example for Windows PowerShell with an existing environment:

```powershell
.\.venv\Scripts\python.exe -B tools/ci_blender.py 5.0.0 --local "$env:ProgramFiles\Blender Foundation\Blender 5.0\blender.exe"
```

On a supported Linux or macOS host, omit `--local` to exercise the verified download path (requires `curl`, plus `hdiutil` on macOS):

```sh
.venv/bin/python -B tools/ci_blender.py 4.2.23
```
