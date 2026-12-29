"""Summarize two local probe reports, without copying paths, images, parameters or error logs."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/blender-modeling'
sys.path.insert(0, str(SKILL / 'scripts'))
from ops.upstream import catalog


def summarize(smoke, measured):
    rows = catalog()
    available = {r['name'] for r in rows if r['supported']}
    if (smoke['errors'] or measured['errors'] or not measured['reopen']['matched']
            or smoke['blender'] != measured['blender'] or smoke['entries'] != len(rows)
            or smoke['resolved'] != len(available) or set(measured['operations']) != {r['name'] for r in rows}):
        raise ValueError('Need matching complete probes, successful resolution and saved geometry checks')
    examples = set(smoke['examples']) - {'turned_audit'}
    help_names = set(smoke['help'].values())
    checked = set()
    for name, row in measured['operations'].items():
        if row['status'] == 'tested' and row.get('evidence'):
            checked.add(name)
        elif row['status'] != 'not_tested':
            raise ValueError('Incomplete measurement: ' + name)
    if (not checked or not examples or not (examples | checked | help_names) <= available
            or help_names != {r['name'] for r in rows if r.get('op') == 'help'}):
        raise ValueError('Mismatch between probes and upstream catalog')
    return dict(blender=smoke['blender'], measured_example=sorted(checked),
                smoke_example=sorted(examples - checked), help_response=sorted(help_names))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('smoke', type=Path, help='tools/probe_upstream.py JSON report')
    parser.add_argument('measured', type=Path, help='tools/probe_professional.py JSON report')
    args = parser.parse_args()
    data = summarize(json.loads(args.smoke.read_bytes()), json.loads(args.measured.read_bytes()))
    sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    print(json.dumps(data, indent=2))
