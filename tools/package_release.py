"""Build the portable Blender skill and full distribution from a trusted Git checkout."""

import argparse
import ast
from hashlib import sha256
import io
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import zipfile
import zlib


ROOT = Path(__file__).resolve().parents[1]
SKILL = 'skills/blender-modeling/'
BRIDGE = 'blender/blender_skill_bridge/'
VERSION = r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}'


def paths(prefix, names):
    return {prefix + name for name in names.split()}


# Positive list, not a recursive copy or a list of secret filename patterns.
# Keep the pinned runtime explicit too: extra modules must not silently ship.
RUNTIME = {
    '': '__init__ _migration',
    'animation/': '__init__',
    'animation/animation/': '__init__ api common help metrics plan report selftest',
    'animation/motion/': '__init__ common infer measure transforms urdf usda',
    'animation/motion/api/': '__init__ index joints selftest',
    'assembly/': '__init__ clearance human',
    'assembly/assembly/': '__init__ common dispatch gate manifest merge repair scan selftest',
    'assembly/assembly/export/': '__init__ body helpers index ledger manifest plan targets write',
    'assembly/vehicle/': '__init__ api assembled base common fit interfaces joints loft panels shell wheel_contacts',
    'export/': '__init__ open3d_check printcheck',
    'export/deliver/': '__init__ api common export materials verify',
    'generated/': 'registry',
    'geometry/': '__init__ faceeval generator geo mesh_fix sculpt shapegen shapesolve sweep uv_tools',
    'geometry/blockout/': '__init__ api common geometry ops present templates',
    'geometry/surface/': '__init__ api build common objects validate',
    'kernel/': '__init__ act boot dispatch engine errors facts kit offline_bootstrap paths result runner worker',
    'render/': '__init__ calib material montage perf render_guard',
    'render/imgtools/': '__init__ analysis api cache common contour hough measure ops_basic',
    'render/imgtools/digest/': '__init__ features index numbers prepare result shape verdict visual',
    'render/qc/': '__init__ align api common load metrics pnggif',
    'render/qc_render/': '__init__ common dispatch geom help lock main parts rig selftest views views_render',
    'render/view/': '__init__ capture diagnostics gui host matrices png probe',
    'render/visualreport/': '__init__ api common image process',
    'workflow/': '__init__ evalharness pipeline plan presets txn',
    'workflow/audit/': '__init__ api common conn_helpers connectivity drift measure mesh overlap',
    'workflow/contract/': '__init__ api checks common fingerprint fit mate',
    'workflow/gate/': '__init__ api common plan run selftest',
}
SKILL_FILES = paths(SKILL, '''
    SKILL.md references/operations.md references/workflow.md references/upstream-coverage.json
    references/upstream/LICENSE references/upstream/NOTICE.md references/upstream/side_profile.py
    scripts/blender_cli.py scripts/inspect_scene.py scripts/op_runner.py scripts/operations.py
    scripts/plate.py scripts/preview_scene.py scripts/ops/__init__.py scripts/ops/animation.py
    scripts/ops/assembly.py scripts/ops/geometry.py scripts/ops/team.py scripts/ops/upstream.py scripts/ops/vision.py
    scripts/vendor/LICENSE scripts/vendor/NOTICE.md scripts/vendor/catalog.json scripts/vendor/ops.json
    scripts/vendor/dsh_blender_runtime/assembly/assembly_features.json
''') | {SKILL + 'scripts/vendor/dsh_blender_runtime/' + folder + name + '.py'
       for folder, modules in RUNTIME.items() for name in modules.split()}
BRIDGE_FILES = paths(BRIDGE, 'LICENSE __init__.py blender_manifest.toml bridge.py capture.py editing.py scene.py')
FULL_FILES = (
    SKILL_FILES | BRIDGE_FILES
    | paths('', 'install.py README.md README.zh-CN.md UPSTREAM.md blender/tests/gui_driver.py tools/probe_upstream.py')
    | paths('mcp/', 'server.py jobs.py live.py requirements.txt test_live.py test_stdio.py')
    | paths('docs/', '''
        animation.md assembly.md geometry.md install.md live.md mcp.md team.md upstream-ops.md vision.md
        fixture.jpg live-camera.jpg live-viewport.jpg plate.jpg turntable.jpg turntable.mp4
    ''')
    | paths('examples/', 'fixture.json modules.json turntable.json')
    | paths('tests/', '''
        test_animation.py test_assembly.py test_blender.py test_geometry.py test_install.py
        test_operations.py test_team.py test_upstream.py test_vision.py
    ''')
)
# These are explicit too: a release must not silently omit verification tools or docs.
FULL_FILES |= (
    paths('docs/', '''
        distribution.md ci.md compatibility.md host-trials.md showcase.md professional.md
        pi-before.jpg pi-after.jpg codex-before.jpg codex-after.jpg
        showcase/cove.jpg showcase/orbit.jpg showcase/tideway.jpg
    ''')
    | paths('tools/', '''
        package_release.py ci_blender.py host_trial.py trial_events.py trial_geometry.py probe_professional.py
        catalog_evidence.py showcase.py
    ''')
    | paths('tests/', '''
        test_package_release.py test_ci_blender.py test_host_trial.py test_professional.py test_showcase.py
    ''')
    | paths('examples/showcase/', 'cove.json orbit.json tideway.json')
)


def tracked_files(root):
    data = subprocess.check_output(['git', '--no-optional-locks', 'ls-files', '--full-name', '--stage', '-z'], cwd=root)
    names = set()
    for record in data.split(b'\0'):
        if record:
            meta, name = record.split(b'\t', 1)
            mode, _, stage = meta.split()
            if mode in (b'100644', b'100755') and stage == b'0':
                names.add(os.fsdecode(name))
    return names


def check_path(path, *, directory=False):
    """Reject links (including Windows junctions), special files and hard links."""
    info = path.lstat()
    regular = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    valid = stat.S_ISDIR(info.st_mode) if directory else regular
    if not valid or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f'Unsafe path: {path}')


def source(root, tracked, name):
    if name not in tracked:
        raise ValueError(f'Required regular file not tracked: {name}')
    path = root
    for part in name.split('/')[:-1]:
        path /= part
        check_path(path, directory=True)
    check_path(root / name)
    return (root / name).read_bytes()


def installer_version(data):
    # Never execute the installer to determine an output pathname.
    values = [node.value for node in ast.parse(data).body if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in node.targets)]
    if len(values) == 1 and isinstance(values[0], ast.Constant):
        value = values[0].value
        if isinstance(value, str) and re.fullmatch(VERSION, value):
            return value
    raise ValueError('Expected one literal VERSION = x.y.z in install.py')


def bridge_path(data):
    # Only the top-level identity fields in the shipped manifest (Python 3.10+).
    header = data.decode('utf-8').replace('\r\n', '\n').split('\n[', 1)[0]
    ids = re.findall(r'^id[ \t]*=[ \t]*"([^"]+)"[ \t]*$', header, re.M)
    versions = re.findall(r'^version[ \t]*=[ \t]*"([^"]+)"[ \t]*$', header, re.M)
    if ids != ['blender_skill_bridge'] or len(versions) != 1 or not re.fullmatch(VERSION, versions[0]):
        raise ValueError('Invalid Bridge manifest identity')
    return f'dist/blender_skill_bridge-{versions[0]}.zip'


def validate_bridge(data, files):
    expected = {name.removeprefix(BRIDGE): files[name] for name in BRIDGE_FILES}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for item in archive.infolist():
            content = expected.pop(item.orig_filename, None)
            mode = stat.S_IFMT(item.external_attr >> 16)
            if (content is None or mode not in (0, stat.S_IFREG) or item.flag_bits & 1
                    or item.file_size != len(content) or archive.read(item) != content):
                raise ValueError('Unexpected, duplicate or stale Bridge ZIP member')
        if expected:
            raise ValueError('Incomplete Bridge ZIP')


def archive(prefix, files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as package:
        for name in sorted(files):
            member = zipfile.ZipInfo(prefix + '/' + name, (1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            package.writestr(member, files[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def build(root, tracked):
    names = FULL_FILES
    files = {name: source(root, tracked, name) for name in sorted(names)}
    version = installer_version(files['install.py'])
    bridge = bridge_path(files[BRIDGE + 'blender_manifest.toml'])
    files[bridge] = source(root, tracked, bridge)
    validate_bridge(files[bridge], files)
    skill = {name.removeprefix(SKILL): files[name] for name in SKILL_FILES}
    bundles = {
        f'blender-modeling-{version}.zip': archive('blender-modeling', skill),
        f'blender-skill-{version}.zip': archive(f'blender-skill-{version}', files),
    }
    sums = ''.join(f'{sha256(data).hexdigest()}  {name}\n' for name, data in bundles.items())
    bundles['SHA256SUMS'] = sums.encode('ascii')
    return version, bundles


def publish(root, out, bundles):
    out = Path(os.path.abspath(out.expanduser()))
    for folder in [*reversed(out.parents), out]:
        try:
            check_path(folder, directory=True)
        except FileNotFoundError:
            break
    if out.is_relative_to(root):
        if not out.is_relative_to(root / 'runs'):
            raise ValueError('Choose --out outside the checkout or under ignored runs/')
        names = b''.join(os.fsencode((out / name).relative_to(root).as_posix()) + b'\0' for name in bundles)
        ignored = subprocess.check_output(['git', '--no-optional-locks', 'check-ignore', '-z', '--stdin'],
                                          cwd=root, input=names)
        if ignored != names:
            raise ValueError('Output must be ignored by Git')
    out.mkdir(parents=True, exist_ok=True)
    for name in bundles:
        if os.path.lexists(out / name):
            raise ValueError(f'Output already exists: {out / name}; choose a fresh --out')
    for name, data in bundles.items():
        with (out / name).open('xb') as dest:
            dest.write(data)
        print(out / name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--out', type=Path, help='destination directory (default: runs/release/<version>)')
    args = parser.parse_args(argv)
    try:
        version, bundles = build(ROOT, tracked_files(ROOT))
        publish(ROOT, args.out or ROOT / 'runs/release' / version, bundles)
    except (OSError, ValueError, SyntaxError, zipfile.BadZipFile, zlib.error, EOFError,
            NotImplementedError, subprocess.CalledProcessError) as exc:
        print(f'Packaging failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
        sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    raise SystemExit(main())
