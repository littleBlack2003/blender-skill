"""Local stdio MCP adapter for the portable Blender skill. No listening socket."""

import argparse
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from mcp.server.fastmcp import FastMCP, Image
from mcp.types import ToolAnnotations
from pydantic import Field

from jobs import Jobs, local_file

Length = Annotated[float, Field(ge=40, le=10000, allow_inf_nan=False)]
Seconds = Annotated[int, Field(ge=1, le=30)]


def make_server(workspace, *, allow_scripts=False, timeout=180):
    jobs = Jobs(workspace, timeout)

    @asynccontextmanager
    async def lifespan(_):
        try:
            yield
        finally:
            if jobs.active:
                with anyio.CancelScope(shield=True):
                    await jobs.active.cancel()

    server = FastMCP('blender-skill', lifespan=lifespan, log_level='WARNING',
                     instructions='Background Blender only. Paths are workspace-relative. '
                                  'Check job state separately from inspection.verdict.')

    @server.tool()
    async def blender_session(action: Literal['status', 'doctor'] = 'status') -> dict[str, Any]:
        """Show workspace, script policy and recent jobs. Doctor starts real background bpy."""
        if action == 'doctor':
            return await jobs.submit('doctor').wait()
        recent = [dict(job_id=key, state=job.result['state'], kind=job.kind)
                  for key, job in jobs.recent.items()]
        return dict(workspace=str(workspace), mode='headless', allow_scripts=allow_scripts,
                    timeout_seconds_per_stage=timeout, jobs=recent)

    @server.tool()
    async def blender_run(action: Literal['submit', 'status', 'wait', 'cancel'],
                          job_id: str | None = None,
                          kind: Literal['demo', 'preview', 'script'] | None = None,
                          source: str | None = None, length_mm: Length | None = None,
                          script: str | None = None, args: list[str] | None = None,
                          wait_seconds: Seconds = 20) -> dict[str, Any]:
        """Submit one job or status/wait/cancel by job_id. demo: plate (length_mm defaults to 100).
        preview: render three clay PNGs from a trusted workspace-relative .blend source.
        script: opt-in reviewed workspace .py path, optional .blend source and args. Not sandboxed.
        Wait returns after 1-30s even if running; repeat until terminal. Completed is not a quality verdict.
        """
        if action != 'submit':
            if any(v is not None for v in (kind, source, length_mm, script, args)):
                raise ValueError('Job parameters are only accepted on submit')
            job = jobs.get(job_id)
            if action == 'wait':
                return await job.wait(wait_seconds)
            if action == 'cancel':
                return await job.cancel()
            return job.result.copy()

        if job_id is not None or not kind:
            raise ValueError('Submit requires kind and assigns its own job_id')
        if kind != 'script' and (script is not None or args is not None):
            raise ValueError('Only script jobs accept script and args')
        if kind != 'demo' and length_mm is not None:
            raise ValueError('Only demo accepts length_mm')
        if kind == 'demo':
            if source is not None:
                raise ValueError('Demo builds a new file and does not accept source')
            job = jobs.submit(kind, length=length_mm or 100)
        elif kind == 'preview':
            job = jobs.submit(kind, source=local_file(workspace, source, '.blend'))
        else:
            if not allow_scripts:
                raise ValueError('Custom Python execution is disabled. Do not bypass the server policy.')
            job = jobs.submit(kind, script=local_file(workspace, script, '.py'), args=args or [],
                              source=local_file(workspace, source, '.blend') if source is not None else None)
        return job.result.copy()

    @server.tool()
    async def blender_inspect(source: str, plate_length_mm: Length | None = None) -> dict[str, Any]:
        """Reopen a trusted workspace-relative .blend file and return mesh checks. Optional plate_length_mm
        applies the demo specification only. If still running, call blender_run wait with this job_id.
        Generic checks are limited; read inspection.limitations and full inspection.json on disk.
        """
        job = jobs.submit('inspect', source=local_file(workspace, source, '.blend'), length=plate_length_mm)
        return await job.wait()

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def blender_see(job_id: str, filename: str = 'isometric.png') -> Image:
        """Return an actual PNG from a completed job, e.g. front.png, top.png or isometric.png (max 4 MiB)."""
        job = jobs.get(job_id)
        if job.result['state'] != 'completed' or filename not in job.result.get('files', []):
            raise ValueError('Choose a listed PNG from a completed job')
        if job.out.resolve() != job.out:
            raise ValueError('Job directory changed')
        path = local_file(job.out, filename, '.png')
        with path.open('rb') as stream:
            data = stream.read(4 * 1024 * 1024 + 1)
        if len(data) > 4 * 1024 * 1024 or not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('Expected a PNG no larger than 4 MiB')
        return Image(data=data, format='png')

    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True, help='existing trusted input/output directory')
    parser.add_argument('--allow-scripts', action='store_true', help='DANGER: permit arbitrary Python as your user')
    parser.add_argument('--timeout', type=int, default=180, help='seconds per Blender process')
    opts = parser.parse_args()
    if not opts.workspace.is_dir() or opts.timeout < 1:
        parser.error('Use an existing workspace directory and positive timeout')
    make_server(opts.workspace.resolve(), allow_scripts=opts.allow_scripts, timeout=opts.timeout).run(transport='stdio')
