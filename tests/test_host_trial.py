"""Test evidence parsing with synthetic event fixtures; never start AI clients here."""

import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from trial_events import evidence
from host_trial import find_blender, invoke, prepare


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.log = self.work / 'test.jsonl'
        self.jobs = ['blender-' + x * 8 for x in 'abc']
        self.view = dict(op='animate_render', args=dict(object='Plate', frames=[1], width=480, height=360))
        self.steps = [dict(op=name) for name in ('geo_cylinder', 'geo_boolean', 'mesh_audit')] + [self.view]
        for index, name in enumerate(self.jobs):
            path = self.work / name
            path.mkdir()
            (path / 'request.json').write_text(json.dumps([self.view] if not index else self.steps))
            (path / 'frame_0001.png').write_bytes(name.encode())

    def events(self, host):
        rows = []

        def call(name, args, data, content=None):
            key = str(len(rows))
            if host == 'pi':
                tool = dict(toolCallId=key, toolName='mcp__blender__' + name)
                rows.append(dict(type='tool_execution_start', **tool, args=args))
                result = dict(structuredContent=dict(structuredContent=data), content=content or [])
                rows.append(dict(type='tool_execution_end', **tool, isError=False, result=result))
            else:
                tool = dict(id=key, type='mcp_tool_call', server='blender', tool=name, arguments=args)
                rows.append(dict(type='item.started', item=tool))
                result = dict(structured_content=data, content=content or [])
                rows.append(dict(type='item.completed', item=dict(tool, status='completed', result=result)))

        for job, action in zip(self.jobs, [self.view, dict(op='pipeline', args=dict(steps=self.steps))]):
            call('blender_op', dict(action, source='starter.blend'), dict(job_id=job, state='running'))
            call('blender_run', dict(action='wait', job_id=job),
                 dict(job_id=job, state='completed', kind='op', verdict='pass'))
            image = dict(type='image', data=base64.b64encode(job.encode()).decode(), mimeType='image/png')
            call('blender_see', dict(job_id=job, filename='frame_0001.png'), {}, [image])
        call('blender_inspect', dict(source=self.jobs[1] + '/model.blend'),
             dict(job_id=self.jobs[2], state='completed', kind='inspect', inspection={'verdict': 'pass'}))
        rows.append(dict(type='agent_end' if host == 'pi' else 'turn.completed'))
        return rows

    def check(self, host, rows):
        self.log.write_text('\n'.join(json.dumps(row) for row in rows))
        return [p.name for p in evidence(host, self.log, self.work)]

    def test_both_protocols(self):
        for host in ('pi', 'codex'):
            self.assertEqual(self.check(host, self.events(host)), self.jobs)

    def test_fail_closed(self):
        rows = self.events('codex')
        for invalid in [rows[:-1], rows[:4] + rows[6:], rows[:-3] + rows[-1:],
                        rows[:5] + [rows[6], rows[5]] + rows[7:]]:
            with self.assertRaises(ValueError):
                self.check('codex', invalid)
        rows = self.events('pi')
        rows[0]['args']['source'] = 'replacement.blend'
        with self.assertRaises(ValueError):
            self.check('pi', rows)
        (self.work / self.jobs[0] / 'frame_0001.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Image bytes differ'):
            self.check('pi', self.events('pi'))

    def test_independent_probe_rejects_original_single_hole(self):
        root = self.work / 'challenge'
        prepare(root, 'pi', Path(sys.executable))
        invoke(find_blender(), script=ROOT / 'tools/trial_geometry.py', source=root / 'work/starter.blend',
               out=self.work)
        result = json.loads((self.work / 'geometry.json').read_bytes())
        self.assertFalse(result['pass'])
        self.assertEqual(result['euler'], 0)
        self.assertLess(result['rays_passed'], result['rays'])


if __name__ == '__main__':
    unittest.main()
