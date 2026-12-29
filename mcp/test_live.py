"""Real GUI smoke test. Opens and closes its OWN disposable Blender window, never an existing one."""

import asyncio
import base64
from contextlib import asynccontextmanager
from hashlib import sha256
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from jobs import find_blender
from live import Live
from test_stdio import SERVER, call

REPO = SERVER.parents[1]


class MailboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_locked_reply_never_resubmits(self):
        with tempfile.TemporaryDirectory() as directory:
            client = Live(writable=True)
            client.root = Path(directory)
            client.attached = 'a' * 32
            (client.root / client.attached).mkdir()
            writes = []

            def deliver(tmp, dest):
                writes.append(dest)
                dest.with_suffix('.reply').write_text('{"data": 42}')

            with patch.object(client, 'status', return_value=dict(generation='g', paused=False)), \
                    patch.object(Path, 'replace', deliver), \
                    patch.object(Path, 'read_text', side_effect=[PermissionError(), '{"data": 42}']):
                result = await client.exchange('python', {'code': 'result=42'}, timeout=2)
            self.assertEqual(result, 42)
            self.assertEqual(len(writes), 1)


class LiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='Blender GUI test ')
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve()
        env = dict(os.environ, BLENDER_SKILL_TEST_ROOT=str(root), BLENDER_SKILL_HOME=str(root / 'private'),
                   BLENDER_USER_RESOURCES=str(root / 'resources'), BLENDER_USER_EXTENSIONS=str(root / 'extensions'),
                   BLENDER_USER_CONFIG=str(root / 'config'), BLENDER_USER_SCRIPTS=str(root / 'scripts'),
                   TEMP=str(root), TMP=str(root), TMPDIR=str(root))
        exe = find_blender()
        package = root / 'bridge.zip'
        subprocess.run([exe, '--factory-startup', '--command', 'extension', 'build', '--source-dir',
                        REPO / 'blender/blender_skill_bridge', '--output-filepath', package],
                       env=env, cwd=root, check=True, timeout=30)
        with zipfile.ZipFile(package) as archive:
            archive.extractall(root / 'extensions/user_default/blender_skill_bridge')
        self.log = root / 'gui.log'
        with self.log.open('wb') as log:
            self.proc = subprocess.Popen([exe, '--factory-startup', '--disable-autoexec', '-noaudio',
                                          '-p', '20', '20', '800', '600', '--python-exit-code', '1',
                                          '--python', REPO / 'blender/tests/gui_driver.py'],
                                         cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(self.cleanup_gui)

    def cleanup_gui(self):
        (self.root / 'stop').touch()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if self.proc.returncode:
            self.fail(self.log.read_text(encoding='utf-8', errors='replace')[-3000:])

    @asynccontextmanager
    async def connect(self, writer=False):
        args = [str(SERVER), '--workspace', str(self.root), '--live']
        if writer:
            args.append('--allow-live-python')
        params = StdioServerParameters(command=sys.executable, args=args,
                                       env={'BLENDER_SKILL_HOME': str(self.root / 'private')})
        async with stdio_client(params) as pipes, ClientSession(*pipes) as c:
            await c.initialize()
            names = {tool.name for tool in (await c.list_tools()).tools}
            self.assertIn('blender_op', names)
            self.assertEqual(len(names), 6 if writer else 5)
            self.assertEqual('blender_py' in names, writer)
            for _ in range(100):
                sessions = await call(c, 'blender_session', action='list')
                if sessions['instances'] or self.proc.poll() is not None:
                    break
                await asyncio.sleep(0.2)
            self.assertEqual(len(sessions['instances']), 1, self.log.read_text(errors='replace')[-2000:])
            instance = sessions['instances'][0]['instance_id']
            await call(c, 'blender_session', action='attach', instance_id=instance)
            yield c

    async def human(self, action):
        tmp = self.root / 'test.tmp'
        tmp.write_text(action, encoding='utf-8')
        tmp.replace(self.root / 'command')
        done = self.root / 'done'
        for _ in range(100):
            if done.exists():
                done.unlink()
                return
            if self.proc.poll() is not None:
                break
            await asyncio.sleep(0.1)
        self.fail(f'GUI action {action} failed: ' + self.log.read_text(errors='replace')[-2000:])

    async def test_live(self):
        async with self.connect() as reader:
            original = self.root / 'original.blend'
            before = sha256(original.read_bytes()).digest()
            info = await call(reader, 'blender_inspect', live=True, scope='selection')
            self.assertEqual(info['active'], 'Cube')
            self.assertEqual(info['selected'], ['Cube'])
            self.assertTrue((await reader.call_tool('blender_session', {'action': 'claim'})).isError)
            for view in ('camera', 'viewport'):
                response = await reader.call_tool('blender_see', {'viewpoint': view, 'width': 480})
                self.assertFalse(response.isError, str(response.content)[:240])
                data = base64.b64decode(response.content[0].data)
                self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
                self.assertEqual(struct.unpack('>I', data[16:20])[0], 480)
                self.assertGreater(len(data), 1000)
            await self.human('pause')
            self.assertTrue((await reader.call_tool('blender_inspect', {'live': True})).isError)
            await self.human('resume')
        async with self.connect(True) as writer, self.connect(True) as other:
            pending = await call(writer, 'blender_session', action='claim')
            self.assertEqual(pending['access'], 'pending_user_approval')
            self.assertTrue((await writer.call_tool('blender_py', {'code': 'result=0'})).isError)
            await self.human('approve:' + pending['client_code'])
            self.assertTrue((await other.call_tool('blender_session', {'action': 'claim'})).isError)
            self.assertTrue((await other.call_tool('blender_py', {'code': 'result=0'})).isError)
            await self.human('expire')
            self.assertTrue((await writer.call_tool('blender_py', {'code': 'result=0'})).isError)
            await call(writer, 'blender_session', action='claim')
            await self.human('approve:' + pending['client_code'])
            snap = await call(writer, 'blender_session', action='snapshot')
            self.assertTrue(Path(snap['snapshot']).is_file())
            edit = await call(writer, 'blender_py', code="step=2; bpy.data.objects['Cube'].location.x=step")
            self.assertTrue(edit['ok'], edit)
            self.assertTrue(Path(edit['snapshot']).is_file())
            code = "bpy.ops.mesh.primitive_cube_add(location=(step, 1, 0)); result=step+1"
            self.assertEqual((await call(writer, 'blender_py', code=code))['result'], 3)
            info = await call(writer, 'blender_inspect', live=True)
            self.assertEqual(info['total'], 4)
            self.assertEqual(info['file'], 'original.blend')
            bad = await call(writer, 'blender_py', code="bpy.data.objects['Cube'].location.x=99; raise ValueError('probe')")
            self.assertFalse(bad['ok'])
            self.assertEqual(bad['recovery'], 'undo_applied_verify_scene', bad)
            await self.human('resume')
            self.assertTrue((await writer.call_tool('blender_py', {'code': 'result=step'})).isError)
            info = await call(writer, 'blender_inspect', live=True)
            cube = next(o for o in info['objects'] if o['name'] == 'Cube')
            self.assertEqual(cube['matrix_world'][0][3], 2)
            await self.human('restore')
            self.assertEqual((await call(writer, 'blender_session', action='list'))['instances'], [])
            self.assertEqual(sha256(original.read_bytes()).digest(), before)
            await self.human('connect')
            await self.human('switch')
            for _ in range(20):
                sessions = await call(writer, 'blender_session', action='list')
                if not sessions['instances']:
                    break
                await asyncio.sleep(0.1)
            self.assertEqual(sessions['instances'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
