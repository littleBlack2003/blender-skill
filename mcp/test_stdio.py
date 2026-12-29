"""Exercise the published stdio interface against real Blender, without a model or credentials."""

import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().with_name('server.py')


@asynccontextmanager
async def connect(root, *flags):
    params = StdioServerParameters(
        command=sys.executable, args=[str(SERVER), '--workspace', str(root), *flags],
        env={key: os.environ[key] for key in ('BLENDER_BIN', 'ProgramFiles') if key in os.environ},
    )
    async with stdio_client(params) as pipes, ClientSession(*pipes) as client:
        await client.initialize()
        yield client


async def call(client, name, **fields):
    response = await client.call_tool(name, fields)
    if response.isError or not response.structuredContent:
        raise AssertionError(response.content)
    return response.structuredContent


async def finish(client, job):
    for _ in range(10):
        if job['state'] != 'running':
            return job
        job = await call(client, 'blender_run', action='wait', job_id=job['job_id'])
    raise AssertionError(job)


class StdioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='Blender 空间 ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    async def test_plate_preview_and_inspection(self):
        async with connect(self.root) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            self.assertEqual(tools, {'blender_session', 'blender_see', 'blender_run', 'blender_inspect', 'blender_op'})
            doctor = await finish(c, await call(c, 'blender_session', action='doctor'))
            self.assertIn('blender_version', doctor)
            job = await call(c, 'blender_run', action='submit', kind='demo')
            self.assertEqual(job['state'], 'running')
            self.assertTrue((await c.call_tool('blender_run', {'action': 'submit', 'kind': 'demo'})).isError)
            done = await finish(c, job)
            self.assertEqual(done['state'], 'completed', done)
            self.assertEqual(done['inspection']['verdict'], 'pass')
            source = f"{done['directory']}/part.blend"
            before = hashlib.sha256((self.root / source).read_bytes()).digest()
            wrong = await finish(c, await call(c, 'blender_inspect', source=source, plate_length_mm=120))
            self.assertEqual(wrong['state'], 'completed')
            self.assertEqual(wrong['inspection']['verdict'], 'fail')
            preview = await finish(c, await call(c, 'blender_run', action='submit', kind='preview', source=source))
            self.assertEqual(preview['state'], 'completed', preview)
            image = await c.call_tool('blender_see', {'job_id': preview['job_id']})
            self.assertFalse(image.isError, image.content[0].type)
            self.assertEqual(image.content[0].mimeType, 'image/png')
            actual = base64.b64decode(image.content[0].data, validate=True)
            self.assertEqual(actual, (self.root / preview['directory'] / 'isometric.png').read_bytes())
            self.assertEqual(hashlib.sha256((self.root / source).read_bytes()).digest(), before)
            for name in ('../isometric.png', 'preview_scene.log'):
                rejected = await c.call_tool('blender_see', {'job_id': preview['job_id'], 'filename': name})
                self.assertTrue(rejected.isError)

    async def test_operations_pipeline_and_batch(self):
        async with connect(self.root) as c:
            native = await call(c, 'blender_op')
            self.assertEqual(native['total'], 25)
            self.assertFalse(native['allow_scripts'])
            vehicle = await call(c, 'blender_op', args={'upstream': True, 'name': 'vehicle_loft'})
            self.assertTrue(vehicle['operations'][0]['supported'])
            recipe = (SERVER.parents[1] / 'examples/fixture.json').read_text(encoding='utf-8')
            job = await finish(c, await call(c, 'blender_op', op='pipeline', args=json.loads(recipe)))
            self.assertEqual(job['state'], 'completed', job)
            self.assertEqual(job['verdict'], 'pass')
            self.assertIn('model.glb', job['files'])
            self.assertIn('inspection.json', job['files'])
            source = job['directory'] + '/model.blend'
            before = hashlib.sha256((self.root / source).read_bytes()).digest()
            render = {'op': 'animate_render', 'args': {'frames': [1]}}
            mismatch = {'op': 'mesh_audit', 'args': {'objects': ['Base'], 'sizes_mm': {'Base': [10, 60, 8]}}}
            items = [{'source': source, 'steps': steps} for steps in ([render], [mismatch, render], [render])]
            batch = await finish(c, await call(c, 'blender_op', op='batch', args={'items': items}))
            self.assertEqual(batch['state'], 'completed', batch)
            self.assertEqual(batch['verdict'], 'fail')
            self.assertEqual(batch['operation']['skipped'], 1)
            self.assertNotIn('item-02/frame_0001.png', batch['files'])
            self.assertNotIn('item-03/request.json', batch['files'])
            image = 'item-01/frame_0001.png'
            response = await c.call_tool('blender_see', dict(job_id=batch['job_id'], filename=image))
            data = (self.root / batch['directory'] / image).read_bytes()
            self.assertEqual(base64.b64decode(response.content[0].data), data)
            name = batch['directory'] + '/' + image
            comparison = await finish(c, await call(c, 'blender_op', op='image_compare',
                                      args=dict(image=name, reference=name, mode='alpha', min_iou=1)))
            self.assertEqual(comparison['verdict'], 'pass', comparison)
            self.assertEqual(comparison['operation']['steps'][0]['result']['iou'], 1)
            self.assertEqual(before, hashlib.sha256((self.root / source).read_bytes()).digest())

    async def test_policy_and_cancellation(self):
        async with connect(self.root) as c:
            (self.root / 'test.py').write_text('raise RuntimeError()')
            session = await call(c, 'blender_session')
            self.assertFalse(session['allow_scripts'])
            self.assertEqual(session['mode'], 'headless')
            self.assertFalse(session['live_python'])
            for tool, args in [
                ('blender_run', dict(action='submit', kind='script', script='test.py')),
                ('blender_run', dict(action='submit', kind='demo', length_mm=20)),
                ('blender_run', dict(action='status', job_id='unknown')),
                ('blender_session', dict(action='list')),
                ('blender_op', dict(op='upstream_call', args={'name': 'audit_mesh'})),
                ('blender_op', dict(op='pipeline', args={'steps': [{'op': 'upstream_call'}]})),
                ('blender_op', dict(op='batch', args={'items': [{'steps': [{'op': 'upstream_call'}]}]})),
                ('blender_op', dict(op='unregistered')),
                ('blender_op', dict(op='image_profile', args={'image': '../photo.png'})),
                ('blender_op', dict(op='geo_box', args={'name': 'Base', 'size_mm': 'bad'})),
                ('blender_op', dict(op='batch', args={'items': [{'source': '../part.blend'}]})),
                ('blender_inspect', dict(live=True)),
                ('blender_see', dict(viewpoint='viewport')),
                ('blender_inspect', dict(source='../other.blend')),
                ('blender_inspect', dict(source=str(self.root / 'absolute.blend'))),
            ]:
                self.assertTrue((await c.call_tool(tool, args)).isError, args)
            self.assertEqual((await call(c, 'blender_session'))['jobs'], [])
            job = await call(c, 'blender_run', action='submit', kind='demo')
            cancelled = await call(c, 'blender_run', action='cancel', job_id=job['job_id'])
            self.assertEqual(cancelled['state'], 'cancelled')
            status = await call(c, 'blender_run', action='status', job_id=job['job_id'])
            self.assertEqual(status['state'], 'cancelled')

    async def test_opt_in_script_and_timeout(self):
        script = self.root / 'job.py'
        script.write_text('import sys, pathlib\npathlib.Path("result.txt").write_text(sys.argv[-1])\n')
        async with connect(self.root, '--allow-scripts') as c:
            submitted = await call(c, 'blender_run', action='submit', kind='script', script=script.name, args=['hello world'])
            job = await finish(c, submitted)
            self.assertEqual(job['state'], 'completed', job)
            self.assertEqual((self.root / job['directory'] / 'result.txt').read_text(), 'hello world')
            self.assertNotIn('inspection', job)
            steps = [{'op': 'geo_box', 'args': {'name': 'Base', 'size_mm': [100, 60, 8]}},
                     {'op': 'upstream_call', 'args': {'name': 'audit_mesh', 'params': {'objects': ['Base']}}}]
            audit = await finish(c, await call(c, 'blender_op', op='pipeline', args={'steps': steps}))
            self.assertEqual(audit['state'], 'completed', audit)
            self.assertEqual(audit['operation']['verdict'], 'pass', audit)
            self.assertEqual(audit['operation']['mesh_verdict'], 'pass')
        script.write_text('import time\ntime.sleep(30)\n')
        async with connect(self.root, '--allow-scripts', '--timeout', '2') as c:
            job = await finish(c, await call(c, 'blender_run', action='submit', kind='script', script=script.name))
            self.assertEqual(job['state'], 'failed', job)
            self.assertIn('exceeded', job['error'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
