"""Offline release checks, also runnable in an extracted full ZIP (no Git or Blender)."""

from contextlib import redirect_stdout
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('release', ROOT / 'tools/package_release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
BRIDGE_ZIP = release.bridge_path((ROOT / release.BRIDGE / 'blender_manifest.toml').read_bytes())
TRACKED = release.FULL_FILES | {BRIDGE_ZIP, 'docs/distribution.md', 'tools/package_release.py',
                                'tests/test_package_release.py'}


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def test_git_selection(self):
        records = b'\0'.join([b'100644 abc 0\tfile name', b'100755 abc 0\ttool', b'120000 abc 0\tlink',
                              b'160000 abc 0\tmodule', b'100644 abc 2\tconflict', b''])
        with patch.object(subprocess, 'check_output', return_value=records):
            self.assertEqual(release.tracked_files(ROOT), {'file name', 'tool'})

    def test_version_is_data_not_code(self):
        data = b"VERSION = '12.34.56'\nraise AssertionError()"
        self.assertEqual(release.installer_version(data), '12.34.56')
        for bad in [b'', b"VERSION = '../1.0.0'", b'VERSION = str(1)', data + b"\nVERSION = '2.0.0'"]:
            with self.assertRaises(ValueError):
                release.installer_version(bad)

    def test_reproducible_archives_and_extracted_install(self):
        # Include even tracked lookalikes that should never be opened. No recursive walk.
        extras = {'.env', '.pi/mcp.json', '.codex/config.toml', 'runs/project.blend', '.venv/bin/python',
                  'docs/private.md', 'examples/local.json', 'dist/other.zip', 'tools/local.py',
                  'examples/showcase/_run/request.json', 'docs/showcase/events.jsonl', 'tests/test_private.py',
                  release.SKILL + '.blender-skill.json', release.SKILL + 'scripts/secrets.py',
                  release.SKILL + 'scripts/__pycache__/ops.pyc', '../private'}
        first, second = self.base / 'one', self.base / 'two'
        for out, tracked in [(first, TRACKED | extras), (second, TRACKED)]:
            with patch.object(release, 'tracked_files', return_value=tracked), redirect_stdout(io.StringIO()):
                self.assertEqual(release.main(['--out', str(out)]), 0)
        version = release.installer_version((ROOT / 'install.py').read_bytes())
        full = f'blender-skill-{version}'
        zips = [f'blender-modeling-{version}.zip', full + '.zip']
        self.assertEqual(sorted(p.name for p in first.iterdir()), ['SHA256SUMS', *zips])
        for name in ['SHA256SUMS', *zips]:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
        sums = ''.join(f'{sha256((first / name).read_bytes()).hexdigest()}  {name}\n' for name in zips)
        self.assertEqual((first / 'SHA256SUMS').read_bytes(), sums.encode('ascii'))

        self.assertTrue({'install.py', 'mcp/server.py', 'mcp/requirements.txt', 'docs/install.md',
                         'examples/fixture.json', 'tools/probe_upstream.py', 'tests/test_install.py',
                         'blender/blender_skill_bridge/LICENSE'} <= TRACKED)
        for name, prefix, expected in [(zips[0], 'blender-modeling/', release.SKILL_FILES),
                                       (zips[1], full + '/', TRACKED)]:
            with zipfile.ZipFile(first / name) as archive:
                mapping = {prefix + (path.removeprefix(release.SKILL) if name == zips[0] else path): path
                           for path in expected}
                self.assertEqual(archive.namelist(), sorted(mapping))
                for item in archive.infolist():
                    self.assertEqual(item.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(item.external_attr >> 16, 0o100644)
                    self.assertEqual(archive.read(item), (ROOT / mapping[item.filename]).read_bytes())
                archive.extractall(self.base)

        project = self.base / 'project A'
        home = self.base / 'home'
        project.mkdir()
        home.mkdir()
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CODEX_HOME='', PI_CODING_AGENT_DIR='',
                   PYTHONPATH='', PYTHONUTF8='1')

        def run(script, *args):
            result = subprocess.run([sys.executable, '-B', script, *args], cwd=project, env=env,
                                    capture_output=True, encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        install = self.base / full / 'install.py'
        self.assertEqual(run(install, '--version').strip(), version)
        self.assertIn('DRY-RUN', run(install, '--root', project, '--pi', '--codex', '--bootstrap'))
        self.assertFalse((install.parent / '.venv').exists())
        self.assertEqual(list(project.iterdir()), [])
        self.assertIn('APPLY', run(install, '--root', project, '--apply'))
        skill = project / '.agents/skills/blender-modeling'
        self.assertEqual(json.loads((skill / '.blender-skill.json').read_bytes())['version'], version)
        for rel in ['scripts/vendor/LICENSE', 'scripts/vendor/NOTICE.md',
                    'references/upstream/LICENSE', 'references/upstream/NOTICE.md']:
            self.assertEqual((skill / rel).read_bytes(), (self.base / 'blender-modeling' / rel).read_bytes())
        for folder in [skill, self.base / 'blender-modeling']:
            catalog = run(folder / 'scripts/blender_cli.py', 'catalog', '--family', 'geometry')
            self.assertIn('geo_box', {op['name'] for op in json.loads(catalog)['operations']})
        self.assertEqual(list(home.iterdir()), [])

    def test_missing_license_or_untracked_bridge_fails(self):
        for name in [release.SKILL + 'scripts/vendor/LICENSE', BRIDGE_ZIP]:
            with self.assertRaisesRegex(ValueError, 'not tracked'):
                release.build(ROOT, TRACKED - {name})

    def test_bridge_must_match_exactly(self):
        files = {name: (ROOT / name).read_bytes() for name in release.BRIDGE_FILES}
        for bad in ['stale', 'extra', 'missing', 'link']:
            data = io.BytesIO()
            with zipfile.ZipFile(data, 'w') as archive:
                for name, content in files.items():
                    item = zipfile.ZipInfo(name.removeprefix(release.BRIDGE))
                    if item.filename == 'LICENSE':
                        if bad == 'missing':
                            continue
                        if bad == 'stale':
                            content += b'!'
                        if bad == 'link':
                            item.external_attr = 0o120777 << 16
                    archive.writestr(item, content)
                if bad == 'extra':
                    archive.writestr('../other', b'')
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                release.validate_bridge(data.getvalue(), files)

    def test_refuse_linked_source(self):
        private = self.base / 'private'
        private.write_bytes(b'private')
        (self.base / 'install.py').hardlink_to(private)
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            release.source(self.base, TRACKED, 'install.py')

    def test_output_boundaries(self):
        data = {'test.zip': b'zip', 'SHA256SUMS': b'sums'}
        out = self.base / 'runs/test'
        with self.assertRaises(ValueError):
            release.publish(self.base, self.base / 'dist', data)
        with patch.object(subprocess, 'check_output', return_value=b'runs/test/test.zip\0'):
            with self.assertRaises(ValueError):
                release.publish(self.base, out, data)
        self.assertFalse(out.exists())
        with patch.object(subprocess, 'check_output', return_value=b'runs/test/test.zip\0runs/test/SHA256SUMS\0'), \
                redirect_stdout(io.StringIO()):
            release.publish(self.base, out, data)
            with self.assertRaisesRegex(ValueError, 'already exists'):
                release.publish(self.base, out, {'test.zip': b'other', 'SHA256SUMS': b'other'})
        self.assertEqual((out / 'test.zip').read_bytes(), b'zip')


if __name__ == '__main__':
    unittest.main()
