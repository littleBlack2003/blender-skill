"""Normalize public MCP tool events; never copy prompts, model output or credentials to reports."""

import base64
import json
import re


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def calls(host, events):
    pending = {}
    ended = False
    with events.open('rb') as stream:
        for index, line in enumerate(stream):
            item = json.loads(line)
            kind = item['type']
            if host == 'pi':
                if kind == 'agent_end':
                    ended = True
                if kind not in ('tool_execution_start', 'tool_execution_end'):
                    continue
                name = item['toolName']
                if name == 'read':
                    if kind.endswith('start'):
                        path = item['args']['path'].replace('\\', '/')
                        require('blender-modeling/' in path and path.endswith('.md') and '..' not in path.split('/'),
                                'Unexpected read outside skill instructions')
                    continue
                require(name.startswith('mcp__blender__'), 'Non-Blender tool used')
                name = name.removeprefix('mcp__blender__')
                key, start = item['toolCallId'], kind.endswith('start')
                args = item.get('args')
                ok = item.get('isError') is False
            else:
                if kind == 'turn.completed':
                    ended = True
                if kind not in ('item.started', 'item.completed'):
                    continue
                item = item['item']
                if item['type'] in ('agent_message', 'reasoning'):
                    continue
                require(item['type'] == 'mcp_tool_call' and item['server'] == 'blender', 'Non-Blender tool used')
                name, key = item['tool'], item['id']
                start, args = kind == 'item.started', item.get('arguments')
                ok = item.get('status') == 'completed' and not item.get('error')
            if start:
                pending[key] = (index, name, args)
                continue
            require(key in pending and ok, 'Incomplete or failed tool call')
            begin, requested, fields = pending.pop(key)
            require(name == requested, 'Mismatched tool name')
            result = item['result']
            data = result.get('structuredContent') or result.get('structured_content') or {}
            require(not result.get('isError') and not data.get('isError'), 'MCP reported a tool error')
            yield begin, index, name, fields, data.get('structuredContent', data), result.get('content', [])
    require(not pending and ended, 'Incomplete host transcript')


def job_dir(work, job):
    require(isinstance(job, str) and re.fullmatch(r'blender-[a-z0-9_]{8}', job), 'Invalid job ID')
    path = work / job
    require(path.is_dir() and path.resolve() == path, 'Missing or redirected job directory')
    return path


def evidence(host, events, work):
    """Require two ordered client image returns tied to the actual plans and saved-scene inspection."""
    require(host in ('pi', 'codex'), 'Unknown host')
    plans, seen, finished = [], [], set()
    inspection = None
    for start, end, tool, args, data, content in calls(host, events):
        if tool == 'blender_session':
            require(args.get('action', 'status') in ('status', 'doctor') and not data.get('allow_scripts')
                    and not data.get('live_python'), 'Unexpected session permissions')
        elif tool == 'blender_op':
            op = args.get('op', 'catalog')
            if op == 'catalog':
                continue
            require(args.get('source') == 'starter.blend' and len(plans) == len(seen) < 2,
                    'Unexpected source or order')
            require(not seen or start > seen[-1], 'Repair started before image return')
            directory = job_dir(work, data.get('job_id'))
            steps = json.loads((directory / 'request.json').read_bytes())
            expected = ['geo_cylinder', 'geo_boolean', 'mesh_audit', 'animate_render'] if plans else ['animate_render']
            submitted = args['args']['steps'] if op == 'pipeline' else [dict(op=op, args=args['args'])]
            require(submitted == steps and [s['op'] for s in steps] == expected, 'Unexpected trial plan')
            require(steps[-1]['args'] == dict(object='Plate', frames=[1], width=480, height=360), 'Unexpected view')
            plans.append(directory)
        elif tool == 'blender_run':
            require(args['action'] in ('wait', 'status') and args['job_id'] == data['job_id'], 'Unexpected job')
        elif tool == 'blender_see':
            require(len(seen) < len(plans), 'Image without corresponding render')
            directory = plans[len(seen)]
            require(args['job_id'] == directory.name and directory.name in finished
                    and args['filename'] == 'frame_0001.png', 'Incorrect image reference')
            images = [v for v in content if v['type'] == 'image' and v.get('mimeType') == 'image/png']
            require(len(images) == 1 and base64.b64decode(images[0]['data'], validate=True)
                    == (directory / 'frame_0001.png').read_bytes(), 'Image bytes differ')
            seen.append(end)
        elif tool == 'blender_inspect':
            require(len(plans) == 2 and args.get('source') == plans[-1].name + '/model.blend',
                    'Wrong inspection target')
            inspection = job_dir(work, data.get('job_id'))
        else:
            raise ValueError('Unexpected tool')
        if data.get('state') == 'completed':
            if data.get('kind') == 'op':
                require(data.get('verdict') == 'pass', 'Missing or failed operation verdict')
            if data.get('kind') == 'inspect':
                require(data.get('inspection', {}).get('verdict') == 'pass', 'Failed saved-file inspection')
            finished.add(data['job_id'])
    require(len(seen) == 2 and inspection is not None and inspection.name in finished,
            'Missing before/after view or inspection')
    return plans[0], plans[1], inspection
