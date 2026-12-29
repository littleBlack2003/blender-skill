"""Run trusted Blender jobs in isolated background processes. No pip dependencies."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parent


def find_blender(explicit=None):
    configured = explicit or os.environ.get('BLENDER_BIN')
    if configured:
        exe = Path(configured).expanduser().resolve()
        if not exe.is_file():
            raise FileNotFoundError(f'Invalid Blender executable: {exe}')
        return exe
    on_path = shutil.which('blender')
    if on_path:
        return Path(on_path).resolve()
    if sys.platform == 'win32':
        root = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Blender Foundation'
        candidates = root.glob('Blender */blender.exe')
        newest = max(candidates, key=lambda p: tuple(map(int, re.findall(r'\d+', p.parent.name))), default=None)
        if newest:
            return newest
    if sys.platform == 'darwin':
        app = Path('/Applications/Blender.app/Contents/MacOS/Blender')
        if app.is_file():
            return app
    raise FileNotFoundError('Blender not found. Set BLENDER_BIN or pass --blender /path/to/blender.')


def file_path(value, suffix):
    path = Path(value).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() != suffix:
        raise ValueError(f'Expected an existing {suffix} file: {path}')
    return path


def blender_command(exe, *, script=None, source=None, out=None, extra=()):
    """Build argv for the CLI and stdio server. Never send user arguments through a shell."""
    cmd = [exe, '--background', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1']
    if not script:
        return cmd + ['--python-expr', 'import bpy; print("Blender API ready:", bpy.app.version_string)']
    if source:
        cmd.append(source)
    return cmd + ['--python', script, '--', out, *extra]


def invoke(exe, *, script=None, source=None, out=None, extra=()):
    cmd = blender_command(exe, script=script, source=source, out=out, extra=extra)
    if not script:
        subprocess.run(cmd, check=True)
        return
    log = out / (script.stem + '.log')
    with log.open('ab') as stream:
        result = subprocess.run(cmd, cwd=out, stdout=stream, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f'Blender exited with {result.returncode}; see {log}')


def inspect_scene(exe, source, out, length):
    extra = [] if length is None else ['--plate-length-mm', str(length)]
    invoke(exe, script=SCRIPTS / 'inspect_scene.py', source=source, out=out, extra=extra)
    report = out / 'inspection.json'
    verdict = json.loads(report.read_text(encoding='utf-8'))['verdict']
    print(f'{verdict}: {report}')
    return {'pass': 0, 'fail': 2, 'degraded': 3}[verdict]


def check_views(out):
    for view in ('front', 'top', 'isometric'):
        path = out / f'{view}.png'
        with path.open('rb') as png:
            header = png.read(24)
        if not header.startswith(b'\x89PNG\r\n\x1a\n') or header[16:24] != struct.pack('>II', 640, 480):
            raise ValueError(f'Expected a 640x480 PNG: {path}')


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', help='absolute path to the Blender executable')
    subs = parser.add_subparsers(dest='command', required=True)
    subs.add_parser('doctor', help='check Blender discovery and start bpy')
    for name in ('demo', 'inspect', 'preview', 'run'):
        sub = subs.add_parser(name)
        sub.add_argument('--out', type=Path, required=True, help='new output directory (must not exist)')
        if name == 'demo':
            sub.add_argument('--length-mm', type=float, default=100)
        elif name in ('inspect', 'preview'):
            sub.add_argument('input', help='saved .blend file')
            if name == 'inspect':
                sub.add_argument('--plate-length-mm', type=float, help='apply the sample plate specification')
        else:
            sub.add_argument('script', help='trusted .py file; append script arguments after --')
            sub.add_argument('--input', help='optional existing .blend file')
    split = argv.index('--') if '--' in argv else len(argv)
    args = parser.parse_args(argv[:split])
    extra = argv[split + 1:]
    if extra and args.command != 'run':
        parser.error('Only run accepts extra script arguments')
    length = args.length_mm if args.command == 'demo' else getattr(args, 'plate_length_mm', None)
    if length is not None and (not math.isfinite(length) or length < 40):
        parser.error('Plate length must be finite and at least 40 mm')
    exe = find_blender(args.blender)
    if args.command == 'doctor':
        print(f'Executable: {exe}', flush=True)
        invoke(exe)
        return 0
    source = file_path(args.input, '.blend') if getattr(args, 'input', None) else None
    script = file_path(args.script, '.py') if args.command == 'run' else None
    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(f'Output: {out}', flush=True)
    if script:
        invoke(exe, script=script, source=source, out=out, extra=extra)
        print('Script exited successfully. Outputs have not been verified.')
        return 0
    if args.command == 'preview':
        invoke(exe, script=SCRIPTS / 'preview_scene.py', source=source, out=out)
        check_views(out)
        return 0
    if args.command == 'demo':
        invoke(exe, script=SCRIPTS / 'plate.py', out=out, extra=['--length-mm', str(length)])
        check_views(out)
        source = file_path(out / 'part.blend', '.blend')
    return inspect_scene(exe, source, out, length)


if __name__ == '__main__':
    # Agents capture output through pipes, whose default encoding may be a legacy code page.
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f'Error: {exc}')
