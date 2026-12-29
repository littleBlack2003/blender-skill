"""Object-mode checkpoints and an explicitly authorized, unsandboxed Python kernel."""

from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import traceback
from uuid import uuid4

import bpy


def checkpoint(folder):
    if bpy.context.mode != 'OBJECT':
        raise RuntimeError('Switch to Object Mode before editing or taking a checkpoint')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / (uuid4().hex + '.blend')
    saved = bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True, check_existing=False,
                                       relative_remap=True)
    if 'FINISHED' not in saved or not path.is_file() or not path.stat().st_size:
        raise RuntimeError('Recovery copy could not be saved; refusing edit')
    return path


def execute(code, namespace, snapshot):
    """Run once, keeping data in memory on success. Never automatically open a different file."""
    if not bpy.context.preferences.edit.use_global_undo or not bpy.ops.ed.undo_push.poll():
        raise RuntimeError('Global Undo is required for live Python')
    if 'FINISHED' not in bpy.ops.ed.undo_push(message='Before Blender Skill edit'):
        raise RuntimeError('Could not mark undo history; refusing edit')
    output = StringIO()
    response = {'snapshot': str(snapshot)}
    namespace.pop('result', None)
    try:
        with redirect_stdout(output), redirect_stderr(output):
            exec(code, namespace)
        bpy.context.view_layer.update()
        if bpy.context.mode != 'OBJECT':
            raise RuntimeError('Live Python must finish in Object Mode')
        # Copy the result now. Never keep references to RNA objects in a response.
        text = json.dumps(namespace.pop('result', None), ensure_ascii=False, allow_nan=False)
        if len(text.encode()) > 32768:
            raise ValueError('result must fit in 32 KiB')
        if 'FINISHED' not in bpy.ops.ed.undo_push(message='Blender Skill edit'):
            raise RuntimeError('Could not finish undo history')
        response.update(ok=True, result=json.loads(text))
    except BaseException:
        response.update(ok=False, error=traceback.format_exc()[-3000:], recovery='manual_restore_required')
        namespace.clear()
        # No human events interleave with this synchronous timer callback. Undo once
        # only if we can mark the failed operation. The .blend copy is authoritative.
        try:
            if bpy.context.mode != 'OBJECT' and bpy.ops.object.mode_set.poll():
                bpy.ops.object.mode_set(mode='OBJECT')
            if 'FINISHED' in bpy.ops.ed.undo_push(message='Failed Blender Skill edit'):
                if 'FINISHED' in bpy.ops.ed.undo():
                    response['recovery'] = 'undo_applied_verify_scene'
        except Exception as exc:
            response['undo_error'] = str(exc)
    response['stdout'] = output.getvalue()[-4096:]
    return response
