"""Offline tests for the release guards. Never download or execute Blender here."""

from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tarfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('ci_blender', Path(__file__).resolve().parents[1] / 'tools/ci_blender.py')
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


@unittest.skipUnless(sys.version_info >= (3, 12), 'CI helper uses Python 3.12')
class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        # Do not report fixture digests or mocked versions as real Blender runs.
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_release_matrix_is_closed(self):
        for version in ('4.2.23', '5.0.0'):
            for system, arch, suffix in [('Linux', 'x86_64', 'linux-x64.tar.xz'),
                                         ('Darwin', 'arm64', 'macos-arm64.dmg')]:
                url, digest = ci.artifact(version, system, arch)
                series = version.rsplit('.', 1)[0]
                self.assertEqual(url, f'https://download.blender.org/release/Blender{series}/blender-{version}-{suffix}')
                self.assertRegex(digest, r'^[0-9a-f]{64}$')
        for target in [('latest', 'Linux', 'x86_64'), ('5.0.0', 'Darwin', 'x86_64'), ('4.2.23', 'Linux', 'arm64')]:
            with self.assertRaises(ValueError):
                ci.artifact(*target)

    def fake_release(self, suffix, data, digest=None):
        url = f'https://download.blender.org/release/Blender5.0/blender-5.0.0-{suffix}'
        self.enterContext(patch.object(ci, 'artifact', return_value=(url, digest or hashlib.sha256(data).hexdigest())))

        def fake_run(argv, *, check):
            self.assertTrue(check)
            if argv[0] == 'curl':
                self.assertEqual(argv[-1], url)
                argv[argv.index('--output') + 1].write_bytes(data)

        return self.enterContext(patch.object(ci.subprocess, 'run', side_effect=fake_run))

    def test_bad_digest_stops_before_mount(self):
        run = self.fake_release(ci.MAC, b'wrong bytes', '0' * 64)
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            with ci.release_blender('5.0.0'):
                self.fail('Accepted corrupt download')
        self.assertEqual(run.call_count, 1)

    def test_verified_linux_layout_and_cleanup(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:xz') as bundle:
            bundle.addfile(tarfile.TarInfo('blender-5.0.0-linux-x64/blender'))
        self.fake_release(ci.LINUX, data.getvalue())
        with ci.release_blender('5.0.0') as exe:
            self.assertTrue(exe.is_file())
        self.assertFalse(exe.exists())

    def test_mac_detaches_even_on_failure(self):
        run = self.fake_release(ci.MAC, b'image')
        with self.assertRaisesRegex(RuntimeError, 'test failed'):
            with ci.release_blender('5.0.0') as exe:
                attach = run.call_args.args[0]
                self.assertEqual(attach[:2], ['hdiutil', 'attach'])
                self.assertIn('-readonly', attach)
                mount = attach[attach.index('-mountpoint') + 1]
                self.assertEqual(exe, mount / 'Blender.app/Contents/MacOS/Blender')
                raise RuntimeError('test failed')
        run.assert_called_with(['hdiutil', 'detach', mount], check=True)

    def test_doctor_requires_exact_version(self):
        with patch.object(ci.subprocess, 'run') as run:
            run.return_value.stdout = 'Blender API ready: 4.2.230 LTS\n'
            with self.assertRaisesRegex(RuntimeError, 'Expected Blender'):
                ci.run_tests('4.2.23', Path(__file__))
            self.assertEqual(run.call_count, 1)
            run.return_value.stdout = 'Blender API ready: 4.2.23 LTS\n'
            ci.run_tests('4.2.23', Path(__file__))
            for call in run.call_args_list:
                self.assertEqual(call.kwargs['env']['BLENDER_BIN'], str(Path(__file__).resolve()))
                self.assertTrue(call.kwargs['check'])


if __name__ == '__main__':
    unittest.main()
