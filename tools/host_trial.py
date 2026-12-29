"""Prepare and independently verify an opt-in, model-driven, two-view Blender repair trial."""

import argparse
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from tempfile import mkdtemp

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / 'skills/blender-modeling/scripts'
sys.path.insert(0, str(SCRIPTS))
from blender_cli import find_blender, invoke


PROMPT = """Use the blender-modeling skill and only the Blender MCP tools for this task. Do not use a shell, scripts, network, live mode or file tools except reading the skill. The Blender MCP workspace contains starter.blend. This is an original editable part called Plate: a centered 96 x 48 x 8 mm plate, horizontal XY. The final specification is TWO vertical through-holes, radius 6 mm, at x = -28 and +28 mm, y = 0. The starter already has exactly ONE correct hole.

1. First use blender_op with source starter.blend to animate_render a single frame of Plate (frame 1, 480 x 360). Wait and fetch that PNG with blender_see. In this view positive X points to the right. From the image, determine which hole is missing. Do not infer it from hidden helpers, read any other files or rebuild the plate from scratch.
2. Repair the existing starter.blend via a new blender_op pipeline using that source. Drill just the missing hole with one cylinder (64 segments, depth 16 mm, centered at z=0) and one Boolean difference. Keep Plate centered. Include mesh_audit with explicit dimensions for Plate only, then animate_render frame 1 again with the same settings. Use catalog if needed. Each executable operation returns a job: use blender_run wait until completed. Do not enable arbitrary scripts.
3. Fetch the corrected PNG via blender_see and check it visually. Call blender_inspect on the saved model.blend. Report which side was missing, visible hole count before and after, measured size and the workspace-relative final model path. If tools are unavailable report the failure; do not invent success."""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def prepare(root, host, interpreter):
    if host not in ('pi', 'codex'):
        raise ValueError('Choose one host')
    root.mkdir(exist_ok=False, parents=True)
    project, work = root / 'project', root / 'work'
    project.mkdir()
    work.mkdir()
    cmd = [sys.executable, REPO / 'install.py', '--root', project, '--workspace', work, '--' + host, '--apply']
    if interpreter:
        cmd.extend(['--python', interpreter])
    subprocess.run(cmd, check=True)
    x = secrets.choice([-28, 28])
    steps = [dict(op='geo_box', args=dict(name='Plate', size_mm=[96, 48, 8])),
             dict(op='geo_cylinder', args=dict(name='Tool0', center_mm=[x, 0, 0],
                                               radius_mm=6, depth_mm=16, segments=64)),
             dict(op='geo_boolean', args=dict(target='Plate', cutter='Tool0'))]
    plan = root / 'seed.json'
    plan.write_text(json.dumps(dict(steps=steps)), encoding='utf-8')
    subprocess.run([sys.executable, SCRIPTS / 'blender_cli.py', 'op', 'pipeline', '--out', root / 'seed',
                    '--args-file', plan], check=True, stdout=subprocess.DEVNULL)
    shutil.copyfile(root / 'seed/model.blend', work / 'starter.blend')
    (root / 'challenge.json').write_text(json.dumps(dict(host=host, starter=sha(work / 'starter.blend'),
                                                        missing_x=-x)), encoding='utf-8')
    (root / 'prompt.txt').write_text(PROMPT, encoding='utf-8')
    print('Prepared synthetic project. No model has been called. See docs/host-trials.md.')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def verify(root, events):
    from trial_events import evidence

    task = load(root / 'challenge.json')
    work = root / 'work'
    require(sha(work / 'starter.blend') == task['starter'], 'Starter was modified')
    before, after, inspected = evidence(task['host'], events, work)
    steps = load(after / 'request.json')
    edits = [s for s in steps if s['op'] in ('geo_cylinder', 'geo_boolean')]
    require([s['op'] for s in edits] == ['geo_cylinder', 'geo_boolean'], 'Expected one cut')
    cylinder, boolean = [s['args'] for s in edits]
    require(cylinder.get('center_mm') == [task['missing_x'], 0, 0] and cylinder.get('radius_mm') == 6
            and cylinder.get('depth_mm') == 16 and cylinder.get('segments') == 64, 'Incorrect repair')
    require(boolean.get('target') == 'Plate' and boolean.get('cutter') == cylinder['name']
            and boolean.get('operation', 'DIFFERENCE').upper() == 'DIFFERENCE', 'Unexpected Boolean')
    report = load(after / 'operations.json')
    require(report['model'] == 'model.blend' and report['verdict'] == 'pass' and not report['skipped'],
            'No complete passing repair')
    require(any(row['op'] == 'mesh_audit' and row['verdict'] == 'pass' and row['result']['coverage']['checked_sizes'] == 1
                for row in report['steps']), 'Missing size audit')
    require(load(inspected / 'inspection.json')['verdict'] == 'pass', 'Saved scene inspection failed')
    check = Path(mkdtemp(dir=root, prefix='check-'))
    invoke(find_blender(), script=REPO / 'tools/trial_geometry.py', out=check, source=after / 'model.blend')
    actual = load(check / 'geometry.json')
    require(actual['pass'], 'Independent geometry check failed')
    return dict(host=task['host'], verdict='pass', missing_x_mm=task['missing_x'],
                before=before.name, after=after.name, inspected=inspected.name, geometry=actual,
                model_sha256=sha(after / 'model.blend'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    setup = sub.add_parser('prepare')
    setup.add_argument('directory', type=Path)
    setup.add_argument('--host', choices=('pi', 'codex'), required=True)
    setup.add_argument('--python', type=Path, help='MCP Python, defaults to checkout .venv if present')
    check = sub.add_parser('verify')
    check.add_argument('directory', type=Path)
    check.add_argument('--events', type=Path, required=True, help='Private JSONL from the actual client')
    opts = parser.parse_args()
    if opts.action == 'prepare':
        prepare(opts.directory.resolve(), opts.host, opts.python)
    else:
        print(json.dumps(verify(opts.directory.resolve(), opts.events), indent=2))


if __name__ == '__main__':
    main()
