"""Opt-in local GUI client. Each MCP connection has its own writer identity."""

import asyncio
import base64
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4


INSTANCE = re.compile('[0-9a-f]{32}')


class Live:
    def __init__(self, writable=False):
        home = Path(os.environ.get('BLENDER_SKILL_HOME', Path.home() / '.blender-skill')).expanduser()
        self.root = home.resolve() / 'live'
        self.client = uuid4().hex
        self.writable = writable
        self.attached = None
        self.lock = asyncio.Lock()

    def status(self, instance):
        if not instance or not INSTANCE.fullmatch(instance):
            raise ValueError('Use the full instance_id from blender_session list')
        directory = self.root / instance
        if directory.is_symlink() or directory.resolve() != directory:
            raise ValueError('Invalid bridge directory')
        path = directory / 'status.json'
        if path.is_symlink() or path.stat().st_size > 4096:
            raise ValueError('Invalid bridge status')
        info = json.loads(path.read_text(encoding='utf-8'))
        if (info['protocol'] != 1 or info['instance_id'] != instance or
                not 0 <= time.monotonic() - info['time'] < 6):
            raise ValueError('Stale or incompatible instance. Check Blender and list again.')
        return info

    def list_instances(self):
        instances = []
        if self.root.is_dir():
            for path in self.root.iterdir():
                with suppress(ValueError, OSError, TypeError, KeyError):
                    info = self.status(path.name)
                    info.pop('generation')
                    instances.append(info)
        return dict(instances=instances, attached=self.attached, client_code=self.client[:8],
                    live_python=self.writable)

    async def attach(self, instance):
        async with self.lock:
            if self.attached and self.attached != instance:
                raise ValueError('Detach the current instance before switching')
            self.status(instance)
            self.attached = instance
            return self.list_instances()

    async def detach(self):
        async with self.lock:
            if self.attached and self.writable:
                with suppress(ValueError, RuntimeError, OSError, KeyError):
                    await self.exchange('release', {}, timeout=1)
            self.attached = None
            self.client = uuid4().hex
            return {'attached': None}

    async def request(self, action, **params):
        if action not in ('inspect', 'see') and not self.writable:
            raise PermissionError('Server was started without --allow-live-python')
        async with self.lock:
            return await self.exchange(action, params)

    async def exchange(self, action, params, timeout=25):
        if not self.attached:
            raise ValueError('List and explicitly attach a Blender instance first')
        status = self.status(self.attached)
        if status['paused']:
            raise ValueError('Paused by the Blender user. Only the user can resume it.')
        folder = self.root / self.attached
        request = folder / (uuid4().hex + '.request')
        tmp, reply = request.with_suffix('.tmp'), request.with_suffix('.reply')
        deadline = time.monotonic() + timeout
        packet = dict(action=action, client=self.client, generation=status['generation'],
                      deadline=deadline, **params)
        encoded = json.dumps(packet, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if len(encoded) > 128 * 1024:
            raise ValueError('Live request exceeds 128 KiB')
        try:
            tmp.write_bytes(encoded)
            tmp.replace(request)
            while time.monotonic() < deadline:
                try:
                    if reply.is_file():
                        if reply.is_symlink() or reply.stat().st_size > 6 * 1024 * 1024:
                            raise ValueError('Invalid live reply')
                        message = json.loads(reply.read_text(encoding='utf-8'))
                        if 'error' in message:
                            raise RuntimeError(message['error'])
                        return message['data']
                except (PermissionError, FileNotFoundError):
                    # On Windows, a renamed reply may briefly be visible but locked.
                    # Only poll this same reply; never resend a possibly committed edit.
                    pass
                if not folder.exists():
                    break
                await asyncio.sleep(0.05)
            raise RuntimeError('Bridge disconnected or timed out. Outcome unknown: inspect before retrying.')
        finally:
            for path in (tmp, request, reply):
                with suppress(OSError):
                    path.unlink(missing_ok=True)

    async def image(self, viewpoint, width):
        response = await self.request('see', viewpoint=viewpoint, width=width)
        data = base64.b64decode(response['png'], validate=True)
        if not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data) > 4 * 1024 * 1024:
            raise ValueError('Invalid live image')
        return data
