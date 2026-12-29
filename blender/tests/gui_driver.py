"""Test-only operator driver. Never packaged in the add-on. Start via mcp/test_live.py."""

import os
from pathlib import Path
import sys
import time
import traceback

import bpy


root = Path(os.environ['BLENDER_SKILL_TEST_ROOT']).resolve()
assert not bpy.data.is_saved and root == Path.cwd().resolve()
assert Path(os.environ['BLENDER_SKILL_HOME']).resolve() == root / 'private'
assert Path(bpy.utils.user_resource('EXTENSIONS')).resolve() == root / 'extensions'
module = 'bl_ext.user_default.blender_skill_bridge'
assert 'FINISHED' in bpy.ops.preferences.addon_enable(module=module)
addon = sys.modules[module]
assert Path(addon.__file__).resolve().is_relative_to(root)
assert not addon.bridge.directory
bpy.ops.wm.save_as_mainfile(filepath=str(root / 'original.blend'), check_existing=False)
assert 'FINISHED' in bpy.ops.blender_skill.control(action='connect')
end = time.monotonic() + 120


@bpy.app.handlers.persistent
def drive():
    try:
        if (root / 'stop').exists() or time.monotonic() >= end:
            bpy.ops.wm.quit_blender()
            return None
        signal = root / 'command'
        if signal.exists():
            action = signal.read_text(encoding='utf-8')
            signal.unlink()
            if action.startswith('approve:'):
                pending = addon.bridge.pending
                assert pending and pending[:8] == action.split(':')[1]
                assert 'FINISHED' in bpy.ops.blender_skill.approve(client=pending)
            elif action == 'expire':
                addon.bridge.expiry = time.monotonic() - 1
            elif action == 'switch':
                bpy.context.window.scene = bpy.data.scenes.new('Another scene')
            elif action == 'restore':
                assert 'FINISHED' in bpy.ops.blender_skill.restore(snapshot=str(addon.bridge.last_snapshot))
                assert not addon.bridge.directory
                assert bpy.data.objects['Cube'].location.x == 2
                assert Path(bpy.data.filepath).parent == root / 'private' / 'snapshots'
            else:
                assert action in ('pause', 'resume', 'connect')
                assert 'FINISHED' in bpy.ops.blender_skill.control(action=action)
            (root / 'done').touch()
        return 0.1
    except BaseException:
        traceback.print_exc()
        bpy.ops.wm.quit_blender()
        return None


bpy.app.timers.register(drive, first_interval=0.5, persistent=True)
