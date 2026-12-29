"""Private per-user file mailbox. Blender API work stays on the GUI timer thread."""

import base64
import json
import math
import os
from pathlib import Path
import re
import shutil
import time
from uuid import uuid4

import bpy

from . import editing
from .capture import capture
from .scene import inspect_scene


HOME = Path(os.environ.get('BLENDER_SKILL_HOME', Path.home() / '.blender-skill')).expanduser().resolve()
TOKEN = re.compile('[0-9a-f]{32}')


def publish(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    tmp.replace(path)


class Bridge:
    def __init__(self):
        self.directory = None
        self.paused = False
        self.pending = self.owner = self.last_snapshot = None
        self.expiry = self.heartbeat = 0
        self.kernel = {}
        self.issue = ''

    def connect(self):
        if self.directory:
            raise RuntimeError('Already connected')
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name != 'nt' and (HOME.stat().st_mode & 0o077 or HOME.stat().st_uid != os.getuid()):
            raise PermissionError('Bridge directory must be private and owned by the current user')
        root = HOME / 'live'
        root.mkdir(mode=0o700, exist_ok=True)
        path = root / uuid4().hex
        path.mkdir(mode=0o700)
        self.directory = path
        self.window = bpy.context.window.as_pointer()
        self.scene = bpy.context.scene.name
        self.last_snapshot = None
        self.paused = False
        self.issue = ''
        self.revoke()
        self.announce()

    def disconnect(self):
        self.revoke()
        path, self.directory = self.directory, None
        if path:
            shutil.rmtree(path, ignore_errors=True)

    def revoke(self):
        self.owner = self.pending = None
        self.expiry = 0
        self.kernel = {}
        self.generation = uuid4().hex
        self.heartbeat = 0

    def pause(self, paused):
        self.paused = paused
        self.revoke()

    def approve(self, pending):
        if not pending or self.paused or self.pending != pending or time.monotonic() >= self.expiry:
            raise RuntimeError('No matching pending request; claim again')
        self.revoke()
        self.owner = pending
        self.expiry = time.monotonic() + 300
        self.kernel = {'bpy': bpy, '__name__': '__blender_skill__'}

    def announce(self):
        now = time.monotonic()
        publish(self.directory / 'status.json', dict(
            protocol=1, instance_id=self.directory.name, pid=os.getpid(), time=now,
            file=bpy.path.basename(bpy.data.filepath) or None, scene=self.scene, paused=self.paused,
            generation=self.generation, version=bpy.app.version_string,
            writer=self.owner[:8] if self.owner else None))
        self.heartbeat = now + 1

    def dispatch(self, req):
        action, client = req['action'], req['client']
        now = time.monotonic()
        if not TOKEN.fullmatch(client) or not math.isfinite(req['deadline']) or not now < req['deadline'] <= now + 60:
            raise RuntimeError('Invalid or expired request')
        if self.paused or req['generation'] != self.generation:
            raise RuntimeError('Paused or permissions changed; inspect session status')
        if action == 'inspect':
            return inspect_scene(req['scope'], req['offset'], req['limit'])
        if action == 'see':
            if req['viewpoint'] not in ('camera', 'viewport') or not 160 <= req['width'] <= 1280:
                raise ValueError('Invalid capture parameters')
            data = capture(req['viewpoint'], req['width'])
            if len(data) > 4 * 1024 * 1024:
                raise ValueError('Frame too large; reduce width')
            return {'png': base64.b64encode(data).decode('ascii')}
        if action == 'claim':
            if (self.owner or self.pending) not in (None, client):
                raise RuntimeError('Another client has a pending or active write lease')
            if not self.owner:
                self.pending = client
                self.expiry = now + 60
            return {'access': 'writer' if self.owner else 'pending_user_approval', 'client_code': client[:8]}
        if action == 'release':
            if client in (self.pending, self.owner):
                self.revoke()
            return {'access': 'read_only'}
        if action not in ('snapshot', 'python') or client != self.owner or now >= self.expiry:
            raise PermissionError('Write lease required. Claim and request human approval in Blender.')
        if action == 'python':
            code = compile(req['code'], '<blender_skill>', 'exec')
        self.expiry = now + 300
        self.last_snapshot = editing.checkpoint(HOME / 'snapshots')
        if action == 'snapshot':
            return {'snapshot': str(self.last_snapshot)}
        try:
            response = editing.execute(code, self.kernel, self.last_snapshot)
        except Exception:
            self.pause(True)
            raise
        if not response['ok']:
            self.pause(True)
        else:
            for area in bpy.context.screen.areas:
                area.tag_redraw()
        return response

    def service(self, path):
        # Consume before dispatch. An interrupted writer must never be replayed.
        try:
            if path.is_symlink() or path.stat().st_size > 128 * 1024:
                raise ValueError('Invalid request file')
            req = json.loads(path.read_text(encoding='utf-8'))
            path.unlink()
            response = {'data': self.dispatch(req)}
        except Exception as exc:
            path.unlink(missing_ok=True)
            response = {'error': f'{type(exc).__name__}: {exc}'[:2048]}
        if self.directory:
            publish(path.with_suffix('.reply'), response)

    def poll(self):
        now = time.monotonic()
        refresh = now >= self.heartbeat
        if self.expiry and now >= self.expiry:
            self.revoke()
            refresh = True
        if refresh:
            for reply in self.directory.glob('*.reply'):
                try:
                    if time.time() - reply.stat().st_mtime > 90:
                        reply.unlink(missing_ok=True)
                except FileNotFoundError:
                    pass  # The client consumed it concurrently.
        for path in self.directory.glob('*.request'):
            if TOKEN.fullmatch(path.stem):
                self.service(path)
                refresh = True
                break
        if refresh and self.directory:
            self.announce()
            for area in bpy.context.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()

    def tick(self):
        if not self.directory:
            return None
        try:
            # Never silently redirect a writer when another Blender window gains focus.
            windows = bpy.context.window_manager.windows
            target = next((w for w in windows if w.as_pointer() == self.window), None)
            if target is None or target.scene.name != self.scene:
                raise RuntimeError('Window closed or scene changed. Reconnect explicitly.')
            with bpy.context.temp_override(window=target):
                self.poll()
        except Exception as exc:
            self.issue = str(exc)[:160]
            self.disconnect()
            print('Blender Skill disconnected:', self.issue)
            return None
        return 0.1 if self.directory else None
