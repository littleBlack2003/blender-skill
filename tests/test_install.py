"""Offline installer tests. No real checkout writes, user settings, pip or Blender."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('installer', Path(__file__).resolve().parents[1] / 'install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode('utf-8'))


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / '工程 A'
        self.repo = base / '工具 B'
        self.home = base / 'home'
        self.root.mkdir()
        self.home.mkdir()
        self.src = self.repo / 'skills/blender-modeling'
        self.skill = self.root / installer.SKILL
        self.pi = self.root / '.pi/mcp.json'
        self.codex = self.root / '.codex/config.toml'
        self.env = self.repo / '.venv'
        self.exe = self.env / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        put(self.src / 'SKILL.md', 'skill')
        put(self.src / 'scripts/blender_cli.py', '# CLI')
        put(self.src / 'scripts/ops/sub/tool.py', '# additional module')
        put(self.src / 'scripts/__pycache__/local.pyc', 'ignored')
        put(self.src / 'references/说明.md', '你好')
        put(self.repo / 'mcp/server.py', 'raise AssertionError')
        put(self.repo / 'mcp/requirements.txt', 'dummy==1')
        for context in [patch.object(installer, 'REPO', self.repo),
                        patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                                   CODEX_HOME='', PI_CODING_AGENT_DIR='')]:
            context.start()
            self.addCleanup(context.stop)
        runner = patch.object(installer.subprocess, 'run', side_effect=AssertionError('Unexpected subprocess'))
        self.run_process = runner.start()
        self.addCleanup(runner.stop)

    def invoke(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            actual = installer.main(['--root', str(self.root), *map(str, args)])
        self.assertEqual(actual, code, out.getvalue())
        self.assertNotIn('SECRET', out.getvalue())
        return out.getvalue()

    def entry(self):
        return json.loads(self.pi.read_bytes())['mcpServers']['blender']

    def fake_env(self):
        self.exe.parent.mkdir(parents=True)
        shutil.copy(sys.executable, self.exe)
        put(self.env / 'pyvenv.cfg', 'fake')

    def test_default_dry_run_and_skill_only_update(self):
        self.assertIn('DRY-RUN', self.invoke())
        self.assertIn('pip install', self.invoke('--pi', '--codex', '--bootstrap'))
        self.assertFalse(self.env.exists())
        self.assertEqual(list(self.root.iterdir()), [])
        self.invoke('--apply')
        self.assertEqual([p.name for p in self.root.iterdir()], ['.agents'])
        module = 'scripts/ops/sub/tool.py'
        self.assertEqual((self.skill / module).read_bytes(), (self.src / module).read_bytes())
        self.assertFalse((self.skill / 'scripts/__pycache__').exists())
        self.assertEqual(json.loads((self.skill / installer.STAMP).read_bytes())['version'], installer.VERSION)
        (self.src / module).unlink()
        put(self.src / 'scripts/new.py', 'new')
        self.invoke('--apply')
        self.assertFalse((self.skill / module).exists())
        self.assertEqual((self.skill / 'scripts/new.py').read_bytes(), b'new')
        put(self.skill / 'local.txt', 'mine')
        self.invoke('--apply', '--pi', code=1)
        self.assertFalse(self.pi.exists())
        self.assertEqual((self.skill / 'local.txt').read_bytes(), b'mine')

    def test_upgrade_managed_09_keeps_client_settings(self):
        self.fake_env()
        flags = ('--pi', '--codex', '--apply')
        with patch.object(installer, 'VERSION', '0.9.0'):
            self.invoke(*flags)
        original = (self.pi.read_bytes(), self.codex.read_bytes())
        put(self.src / 'SKILL.md', 'new skill')
        self.invoke(*flags)
        state = json.loads((self.skill / installer.STAMP).read_bytes())
        self.assertEqual(state['version'], installer.VERSION)
        self.assertEqual((self.skill / 'SKILL.md').read_text(), 'new skill')
        self.assertEqual((self.pi.read_bytes(), self.codex.read_bytes()), original)

    def test_merge_idempotent_update_and_live_toggle(self):
        pi = '{ "number":1.00000000000000000001, "mcpServers": { "other": {"env":{"KEY":"SECRET"}} }}'
        codex = '# SECRET\r\nmodel = "original"\r\n[mcp_servers.other]\r\ncommand = "other"'
        put(self.pi, pi)
        put(self.codex, codex)
        self.fake_env()
        flags = ('--pi', '--codex', '--apply')
        self.invoke(*flags)
        args = [str(self.repo / 'mcp/server.py'), '--workspace', str(self.root)]
        self.assertEqual(self.entry(), dict(command=str(self.exe), args=args, exposure='direct'))
        self.assertIn('1.00000000000000000001', self.pi.read_text('utf-8'))
        self.assertIn('SECRET', self.pi.read_text('utf-8'))
        self.assertTrue(self.codex.read_bytes().startswith(codex.encode()))
        before = self.codex.read_bytes()
        with patch.object(installer, 'commit', side_effect=AssertionError('Not idempotent')):
            self.assertIn('up to date', self.invoke(*flags))
        workspace = self.root / '作业'
        workspace.mkdir()
        self.invoke('--pi', '--apply', '--live', '--workspace', workspace, '--python', sys.executable)
        self.assertEqual(self.entry()['command'], sys.executable)
        self.assertEqual(self.entry()['args'], args[:2] + [str(workspace), '--live'])
        self.assertEqual(before, self.codex.read_bytes())
        tail = b'\r\n# retain\r\n[features]\r\nfoo = true\r\n'
        self.codex.write_bytes(before + tail)
        self.invoke(*flags, '--live')
        self.assertTrue(self.codex.read_bytes().endswith(tail))
        self.assertEqual(self.codex.read_bytes().count(installer.BEGIN.encode()), 1)
        if installer.tomllib:
            parsed = installer.tomllib.loads(self.codex.read_text('utf-8'))
            self.assertEqual(parsed['mcp_servers']['blender'], dict(command=str(self.exe), args=args + ['--live']))
        self.invoke(*flags)
        self.assertEqual(self.codex.read_bytes(), before + tail)
        self.assertEqual(self.entry()['args'], args)

    def test_refuse_foreign_skill_and_config_or_tampering(self):
        flags = ('--apply', '--pi', '--codex')
        put(self.skill / 'mine', 'SECRET')
        self.invoke(*flags, code=1)
        self.assertFalse(self.pi.exists())
        shutil.rmtree(self.skill)
        for text in ['// SECRET', '{"mcpServers":{},"mcpServers":{}}', '{"mcpServers":[]}',
                     '{"mcpServers":{"blender":{"command":"SECRET"}}}']:
            put(self.pi, text)
            self.invoke(*flags, code=1)
            self.assertFalse(self.skill.exists())
            self.assertEqual(self.pi.read_bytes(), text.encode())
        put(self.pi, '{"keep":true}')
        for text in ['[mcp_servers."blender"]\ncommand="SECRET"', 'mcp_servers.blender.command="x"',
                     '[mcp_servers.blender.env]\nkey="SECRET"', installer.BEGIN, '[broken']:
            put(self.codex, text)
            self.invoke(*flags, code=1)
            self.assertEqual(self.pi.read_bytes(), b'{"keep":true}')
            self.assertFalse(self.skill.exists())
        self.codex.unlink()
        self.invoke(*flags)
        put(self.codex, self.codex.read_text('utf-8').replace('command =', '# SECRET\ncommand ='))
        self.invoke(*flags, '--live', code=1)
        self.assertNotIn('--live', self.entry()['args'])
        put(self.pi, self.pi.read_text('utf-8').replace('direct', 'SECRET'))
        self.invoke('--apply', '--pi', code=1)

    def test_conservative_toml_without_tomllib(self):
        with patch.object(installer, 'tomllib', None):
            for text in ['[mcp_servers]\nblender = "a"', '[mcp_servers . blender]',
                         'mcp_servers = {}', 'value = """\nstr\n"""']:
                put(self.codex, text)
                self.invoke('--apply', '--codex', code=1)
            put(self.codex, '# stays\nmodel = "m" # ok\n[mcp_servers.other]\nargs = ["a"]')
            self.invoke('--apply', '--codex')
            self.invoke('--apply', '--codex', '--live')
            self.assertTrue(self.codex.read_bytes().startswith(b'# stays'))
            self.assertFalse(self.pi.exists())

    def test_bootstrap_only_after_preflight_and_only_once(self):
        def fake(command, **kwargs):
            self.assertTrue(kwargs['check'])
            if 'venv' in command:
                self.fake_env()
        flags = ('--apply', '--pi', '--codex', '--bootstrap')
        put(self.codex, '[mcp_servers.blender]')
        self.invoke(*flags, code=1)
        self.run_process.assert_not_called()
        self.codex.unlink()
        self.run_process.side_effect = fake
        self.invoke(*flags)
        self.invoke(*flags)
        self.assertEqual(self.run_process.call_count, 2)
        first, second = [call.args[0] for call in self.run_process.call_args_list]
        self.assertEqual(first[-3:], ['venv', '--copies', str(self.env)])
        self.assertEqual(second[0], str(self.exe))
        self.assertEqual(second[-3:], ['install', '-r', str(self.repo / 'mcp/requirements.txt')])
        self.assertEqual(self.entry()['command'], str(self.exe))

    def test_failed_bootstrap_and_unmanaged_venv(self):
        self.run_process.side_effect = subprocess.CalledProcessError(1, 'SECRET')
        self.invoke('--apply', '--pi', '--bootstrap', code=1)
        self.assertEqual(list(self.root.iterdir()), [])
        self.fake_env()
        self.invoke('--apply', '--pi', '--bootstrap', code=1)
        self.run_process.assert_called_once()

    def test_project_boundaries(self):
        self.invoke('--pi', '--apply', '--root', self.home, code=1)
        self.assertEqual(list(self.home.iterdir()), [])
        self.invoke('--pi', '--apply', '--workspace', self.root / 'absent', code=1)
        with patch.dict(os.environ, CODEX_HOME=str(self.root / '.codex')):
            self.invoke('--apply', '--codex', code=1)
        for flag in ['--allow-scripts', '--allow-live-python', '--app']:
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.invoke('--pi', flag)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_links_and_junctions(self):
        def link(path):
            if os.name == 'nt':
                import _winapi
                _winapi.CreateJunction(str(self.home), str(path))
            else:
                path.symlink_to(self.home, target_is_directory=True)
        link(self.root / '.agents')
        self.invoke('--apply', code=1)
        self.assertEqual(list(self.home.iterdir()), [])
        if os.name == 'nt':
            (self.root / '.agents').rmdir()
        else:
            (self.root / '.agents').unlink()
        link(self.src / 'scripts/linked')
        self.invoke('--apply', code=1)
        self.assertFalse(self.skill.exists())

    def test_hard_linked_config_is_refused(self):
        original = self.home / 'other.json'
        put(original, '{"key":"SECRET"}')
        self.pi.parent.mkdir()
        self.pi.hardlink_to(original)
        self.invoke('--pi', '--apply', code=1)
        self.assertTrue(self.pi.samefile(original))
        self.assertFalse(self.skill.exists())

    def test_rollback_late_rename_failure(self):
        put(self.pi, '{"keep":true}')
        rename = Path.rename

        def fail_on_skill(src, dst):
            if dst == self.skill:
                raise OSError('SECRET')
            return rename(src, dst)
        with patch.object(Path, 'rename', fail_on_skill):
            self.invoke('--apply', '--pi', '--codex', code=1)
        self.assertEqual(self.pi.read_bytes(), b'{"keep":true}')
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.skill.exists())


if __name__ == '__main__':
    unittest.main()
