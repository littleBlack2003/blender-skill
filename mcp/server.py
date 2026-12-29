"""Local stdio MCP adapter for the portable Blender skill. No listening socket."""

import argparse
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from mcp.server.fastmcp import FastMCP, Image
from mcp.types import ToolAnnotations
from pydantic import Field

from jobs import Jobs, local_file, operations
from live import Live

Length = Annotated[float, Field(ge=40, le=10000, allow_inf_nan=False)]
Seconds = Annotated[int, Field(ge=1, le=30)]


def make_server(workspace, *, allow_scripts=False, timeout=180, live=False, allow_live_python=False):
    jobs = Jobs(workspace, timeout)
    bridge = Live(writable=allow_live_python) if live else None

    def gui():
        if bridge is None:
            raise ValueError('Live mode is disabled. This server is headless only.')
        return bridge

    @asynccontextmanager
    async def lifespan(_):
        try:
            yield
        finally:
            with anyio.CancelScope(shield=True):
                if jobs.active:
                    await jobs.active.cancel()
                if bridge:
                    await bridge.detach()

    server = FastMCP('blender-skill', lifespan=lifespan, log_level='WARNING',
                     instructions='Use workspace-relative paths for background jobs. Check state and verdict. '
                                  'Only use live tools after explicit user authorization and attach.')

    @server.tool()
    async def blender_session(action: Literal['status', 'doctor', 'list', 'attach', 'detach',
                                               'claim', 'release', 'snapshot'] = 'status',
                              instance_id: str | None = None) -> dict[str, Any]:
        """Status and background doctor. Optional live GUI: list, attach by full instance_id, detach.
        Claim requests human approval in Blender. Release clears the kernel. Snapshot needs a lease.
        """
        if action == 'attach':
            return await gui().attach(instance_id)
        if instance_id is not None:
            raise ValueError('Only attach takes instance_id')
        if action == 'list':
            return gui().list_instances()
        if action == 'detach':
            return await gui().detach()
        if action in ('claim', 'release', 'snapshot'):
            return await gui().request(action)
        if action == 'doctor':
            return await jobs.submit('doctor').wait()
        recent = [dict(job_id=key, state=job.result['state'], kind=job.kind)
                  for key, job in jobs.recent.items()]
        return dict(workspace=str(workspace), mode='headless+live' if bridge else 'headless',
                    attached=bridge.attached if bridge else None, live_python=bool(bridge and bridge.writable),
                    allow_scripts=allow_scripts, timeout_seconds_per_stage=timeout, jobs=recent)

    if bridge and bridge.writable:
        @server.tool()
        async def blender_py(code: Annotated[str, Field(min_length=1, max_length=65536)]) -> dict[str, Any]:
            """Run trusted short Python in the explicitly approved Blender GUI. Unsandboxed. bpy is available;
            assign JSON-compatible result. Check ok, snapshot and recovery. Never retry an uncertain edit.
            """
            return await bridge.request('python', code=code)

    @server.tool()
    async def blender_op(op: str = 'catalog', args: dict[str, Any] | None = None,
                         source: str | None = None) -> dict[str, Any]:
        """Discover or submit a background operation. catalog accepts family/name, optional upstream=true,
        offset and limit; query by name for an example. pipeline uses args.steps=[{op,args},...].
        batch uses args.items=[{source?,steps},...] in separate processes. Only use trusted inputs.
        For executable ops, poll blender_run wait with job_id and read verdict, not just state.
        Native file inputs are workspace-relative. upstream_call is unrestricted and needs --allow-scripts.
        """
        params = args or {}
        if op == 'catalog':
            if source is not None:
                raise ValueError('catalog does not open a scene')
            return operations.catalog(params, allow_scripts)
        path = local_file(workspace, source, '.blend') if source is not None else None
        items = operations.plan(workspace, op, params, path, allow_scripts)
        return jobs.submit('batch' if op == 'batch' else 'op', items=items).result.copy()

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
    async def blender_inspect(source: str | None = None, plate_length_mm: Length | None = None,
                              live: bool = False, scope: Literal['scene', 'selection'] = 'scene',
                              offset: Annotated[int, Field(ge=0)] = 0,
                              limit: Annotated[int, Field(ge=1, le=100)] = 50) -> dict[str, Any]:
        """Inspect either a saved .blend source (optional plate_length_mm for demo), or the attached GUI
        with live=true, scope=scene or selection, offset and limit. Live data is not a mesh audit.
        For a running file check call blender_run wait with job_id. Read inspection.limitations.
        """
        if live:
            if source is not None or plate_length_mm is not None:
                raise ValueError('Live inspection cannot take a source or plate specification')
            return await gui().request('inspect', scope=scope, offset=offset, limit=limit)
        if scope != 'scene' or offset or limit != 50:
            raise ValueError('Selection and pagination require live=true')
        job = jobs.submit('inspect', source=local_file(workspace, source, '.blend'), length=plate_length_mm)
        return await job.wait()

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    async def blender_see(job_id: str | None = None, filename: str | None = None,
                          viewpoint: Literal['viewport', 'camera'] | None = None,
                          width: Annotated[int, Field(ge=160, le=1280)] = 640) -> Image:
        """Return PNG from a completed job (job_id, filename defaults to isometric.png), OR a GPU
        preview of the attached GUI (viewpoint=viewport or camera, optional width). Max 4 MiB.
        """
        if viewpoint:
            if job_id is not None or filename is not None:
                raise ValueError('Choose either a job or a live viewpoint')
            return Image(data=await gui().image(viewpoint, width), format='png')
        filename = filename or 'isometric.png'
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
    parser.add_argument('--live', action='store_true', help='enable opt-in local Blender GUI sessions')
    parser.add_argument('--allow-live-python', action='store_true', help='DANGER: allow claiming GUI Python access')
    opts = parser.parse_args()
    if opts.allow_live_python and not opts.live:
        parser.error('--allow-live-python requires --live')
    if not opts.workspace.is_dir() or opts.timeout < 1:
        parser.error('Use an existing workspace directory and positive timeout')
    make_server(opts.workspace.resolve(), allow_scripts=opts.allow_scripts, timeout=opts.timeout,
                live=opts.live, allow_live_python=opts.allow_live_python).run(transport='stdio')
