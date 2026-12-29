"""A bounded, per-connection job runner. Only the launcher runs in host Python."""

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'blender-modeling' / 'scripts'))
from blender_cli import SCRIPTS, blender_command, check_views, find_blender


def local_file(root, name, suffix):
    if not name or Path(name).anchor or ':' in name or '..' in Path(name).parts:
        raise ValueError(f'Expected a relative {suffix} path inside the workspace')
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix.lower() != suffix or not path.is_file():
        raise ValueError(f'Expected a regular {suffix} file inside the workspace')
    return path


def inspection_summary(out):
    path = local_file(out, 'inspection.json', '.json')
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Inspection exceeds 16 MiB; read inspection.json on disk')
    report = json.loads(path.read_text(encoding='utf-8'))
    if report['verdict'] not in ('pass', 'fail', 'degraded'):
        raise ValueError('Unrecognized inspection verdict')
    objects = report['objects']
    report['object_count'] = len(objects)
    # Keep the full report on disk; do not flood the client's context on large scenes.
    report['objects'] = objects[:10]
    report['objects_truncated'] = len(objects) > 10
    return report


class Job:
    def __init__(self, root, kind, timeout):
        self.out = Path(mkdtemp(dir=root, prefix='blender-'))
        self.timeout = timeout
        self.kind = kind
        self.result = dict(job_id=self.out.name, directory=self.out.name, kind=kind, state='running')
        self.task = None

    async def stage(self, script=None, source=None, extra=()):
        name = script.stem if script else 'doctor'
        self.result['stage'] = name
        cmd = blender_command(find_blender(), script=script, source=source, out=self.out, extra=extra)
        log = self.out / f'{name}.log'
        with log.open('xb') as stream:
            proc = await asyncio.create_subprocess_exec(*cmd, cwd=self.out, stdin=subprocess.DEVNULL,
                                                        stdout=stream, stderr=subprocess.STDOUT)
            try:
                code = await asyncio.wait_for(proc.wait(), timeout=self.timeout)
            except asyncio.TimeoutError:
                raise RuntimeError(f'{name} exceeded {self.timeout}s; see {log.name}') from None
            finally:
                if proc.returncode is None:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
        if code:
            raise RuntimeError(f'Blender exited with {code}; see {log.name}')

    async def run(self, source=None, length=None, script=None, args=()):
        try:
            if self.kind == 'doctor':
                await self.stage()
                text = (self.out / 'doctor.log').read_text(encoding='utf-8', errors='replace')
                ready = next((line for line in text.splitlines() if line.startswith('Blender API ready:')), None)
                if not ready:
                    raise RuntimeError('No bpy startup confirmation; see doctor.log')
                self.result['blender_version'] = ready.split(':', 1)[1].strip()
            elif self.kind == 'script':
                await self.stage(script, source, args)
                self.result['note'] = 'Script exited successfully. Inspect the saved file independently.'
            elif self.kind == 'preview':
                await self.stage(SCRIPTS / 'preview_scene.py', source)
                check_views(self.out)
            else:
                if self.kind == 'demo':
                    await self.stage(SCRIPTS / 'plate.py', extra=['--length-mm', str(length)])
                    check_views(self.out)
                    source = local_file(self.out, 'part.blend', '.blend')
                extra = [] if length is None else ['--plate-length-mm', str(length)]
                await self.stage(SCRIPTS / 'inspect_scene.py', source, extra)
                self.result['inspection'] = inspection_summary(self.out)
            self.result['state'] = 'completed'
        except asyncio.CancelledError:
            self.result['state'] = 'cancelled'
        except Exception as exc:
            self.result.update(state='failed', error=str(exc))
        finally:
            self.result['files'] = sorted(p.name for p in self.out.iterdir() if not p.is_symlink() and p.is_file())[:100]

    async def wait(self, seconds=20):
        # A short client wait is not the job's runtime limit. A timeout leaves the job active.
        await asyncio.wait([self.task], timeout=seconds)
        return self.result.copy()

    async def cancel(self):
        if not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.result['state'] = 'cancelled'
        return self.result.copy()


class Jobs:
    def __init__(self, root, timeout):
        self.root = root
        self.timeout = timeout
        self.recent = {}
        self.active = None

    def submit(self, kind, **kwargs):
        if self.active and not self.active.task.done():
            raise ValueError(f'Busy: wait for or cancel {self.active.out.name} first')
        job = Job(self.root, kind, self.timeout)
        job.task = asyncio.create_task(job.run(**kwargs))
        self.active = job
        self.recent[job.out.name] = job
        if len(self.recent) > 64:
            del self.recent[next(iter(self.recent))]
        return job

    def get(self, job_id):
        if job_id not in self.recent:
            raise ValueError('Unknown job_id in this connection. Use blender_session to list recent jobs.')
        return self.recent[job_id]
