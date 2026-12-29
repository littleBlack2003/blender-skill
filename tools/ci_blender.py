"""Run the background compatibility subset with a pinned release or an explicit local Blender."""

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'skills/blender-modeling/scripts/blender_cli.py'
RELEASES = 'https://download.blender.org/release'
LINUX = 'linux-x64.tar.xz'
MAC = 'macos-arm64.dmg'
TARGETS = {('Linux', 'x86_64'): LINUX, ('Darwin', 'arm64'): MAC}

# Exact filename entries from Blender's release manifests (links in docs/ci.md).
SHA256 = {
    '4.2.23': {
        LINUX: 'bea0eb3146be13eae6225409a117b215184f41b7f79e799f97cb3abb8f6dc404',
        MAC: '8b6bc5fafd4773e94bb863ca19ba1c9a54d096eecbbc4375eae7dbc3b49fab40',
    },
    '5.0.0': {
        LINUX: '9de96e81432afba9c0a715c7233f1eff616705b75226dc5d0fa2708ddfb0e525',
        MAC: 'b23984753ec8354878acc25cd4073a41ae195522013f1649903a593bccbfa54b',
    },
}


def artifact(version, system, machine):
    try:
        suffix = TARGETS[system, machine]
        digest = SHA256[version][suffix]
    except KeyError:
        raise ValueError(f'Unsupported Blender release or host: {version} {system} {machine}') from None
    series = version.rsplit('.', 1)[0]
    return f'{RELEASES}/Blender{series}/blender-{version}-{suffix}', digest


def download(version, directory):
    url, expected = artifact(version, platform.system(), platform.machine())
    archive = directory / url.rsplit('/', 1)[1]
    print(f'Downloading {url}', flush=True)
    # Ignore curlrc and do not follow redirects. Never unpack or mount unverified bytes.
    subprocess.run(['curl', '--disable', '--proto', '=https', '--fail', '--silent', '--show-error',
                    '--max-time', '300', '--output', archive, url], check=True)
    with archive.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != expected:
        raise ValueError(f'SHA-256 mismatch for {archive.name}: expected {expected}, got {actual}')
    print(f'Verified SHA-256: {actual}', flush=True)
    return archive


@contextmanager
def release_blender(version):
    with tempfile.TemporaryDirectory(prefix='ci-blender-') as tmp:
        directory = Path(tmp)
        archive = download(version, directory)
        if archive.suffix == '.dmg':
            mount = directory / 'volume'
            mount.mkdir()
            subprocess.run(['hdiutil', 'attach', '-readonly', '-nobrowse', '-mountpoint', mount, archive],
                           check=True)
            try:
                yield mount / 'Blender.app/Contents/MacOS/Blender'
            finally:
                subprocess.run(['hdiutil', 'detach', mount], check=True)
        else:
            with tarfile.open(archive, 'r:xz') as bundle:
                bundle.extractall(directory, filter='data')
            yield directory / archive.name.removesuffix('.tar.xz') / 'blender'


def run_tests(version, executable):
    env = dict(os.environ, BLENDER_BIN=str(executable.resolve(strict=True)),
               PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    doctor = subprocess.run([sys.executable, CLI, 'doctor'], env=env, check=True, timeout=60,
                            stdout=subprocess.PIPE, encoding='utf-8', errors='replace')
    ready = f'Blender API ready: {version}'
    if not {ready, ready + ' LTS'}.intersection(doctor.stdout.splitlines()):
        raise RuntimeError(f'Expected Blender {version}; doctor reported:\n{doctor.stdout}')
    print(ready, flush=True)
    subprocess.run([sys.executable, '-m', 'unittest', '-v',
                    'test_install.InstallTests.test_default_dry_run_and_skill_only_update',
                    'test_install.InstallTests.test_merge_idempotent_update_and_live_toggle',
                    'test_blender.BlenderTests.test_demo_reopens_and_rejects_wrong_spec',
                    'test_operations.OperationsTests.test_failed_gate_and_degraded_stop_before_export'],
                   cwd=ROOT / 'tests', env=env, check=True, timeout=420)
    subprocess.run([sys.executable, 'mcp/test_stdio.py', 'StdioTests.test_operations_pipeline_and_batch'],
                   cwd=ROOT, env=env, check=True, timeout=240)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version', choices=SHA256)
    parser.add_argument('--local', type=Path, metavar='EXECUTABLE',
                        help='Use a trusted installed executable instead of downloading (local checks only)')
    args = parser.parse_args()
    if args.local is not None:
        run_tests(args.version, args.local)
    else:
        with release_blender(args.version) as executable:
            run_tests(args.version, executable)


if __name__ == '__main__':
    main()
