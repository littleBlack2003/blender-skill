"""Blender Skill Bridge. No automatic connection or saved authorization."""

import atexit
import time

import bpy
from bpy.app.handlers import persistent

from .bridge import Bridge, HOME
from .editing import checkpoint

bridge = Bridge()


def tick():
    return bridge.tick()


@persistent
def disconnect(*_):
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    bridge.disconnect()
    bridge.last_snapshot = None


class SKILL_OT_control(bpy.types.Operator):
    bl_idname = 'blender_skill.control'
    bl_label = 'Blender Skill Bridge'
    action: bpy.props.StringProperty()

    def execute(self, context):
        try:
            if self.action == 'connect':
                bridge.connect()
                bpy.app.timers.register(tick, first_interval=0.1)
            elif self.action == 'disconnect':
                disconnect()
            elif self.action == 'revoke':
                bridge.revoke()
            elif self.action in ('pause', 'resume'):
                bridge.pause(self.action == 'pause')
            else:
                return {'CANCELLED'}
            if bridge.directory:
                bridge.announce()
        except Exception as exc:
            disconnect()
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class SKILL_OT_approve(bpy.types.Operator):
    bl_idname = 'blender_skill.approve'
    bl_label = 'Authorize unrestricted local Python?'
    bl_description = 'Only approve a matching client code for a trusted agent. Not a sandbox'
    client: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        self.client = bridge.pending or ''
        return context.window_manager.invoke_props_dialog(self, width=410)

    def draw(self, context):
        self.layout.label(text='Verify client code: ' + self.client[:8], icon='ERROR')
        self.layout.label(text='Grants arbitrary code execution as your OS user.')
        self.layout.label(text='Expires after five inactive minutes. Use a project copy.')

    def execute(self, context):
        try:
            bridge.approve(self.client)
            bridge.announce()
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class SKILL_OT_restore(bpy.types.Operator):
    bl_idname = 'blender_skill.restore'
    bl_label = 'Save rescue copy and open last checkpoint?'
    bl_description = 'Disconnect and open a recovery file as a new working copy, replacing the current scene'
    snapshot: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        bridge.pause(True)
        self.snapshot = str(bridge.last_snapshot)
        return context.window_manager.invoke_props_dialog(self, width=450)

    def draw(self, context):
        self.layout.label(text='The active file and undo history will change.', icon='ERROR')
        self.layout.label(text='External files and Python side effects cannot be reverted.')
        self.layout.label(text='Use Save As after restoring. The original is not overwritten.')

    def execute(self, context):
        path = bridge.last_snapshot
        if not path or str(path) != self.snapshot or not path.is_file():
            self.report({'ERROR'}, 'Checkpoint changed or missing')
            return {'CANCELLED'}
        try:
            rescue = checkpoint(HOME / 'snapshots')
            self.report({'INFO'}, 'Rescue copy: ' + str(rescue))
            return bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}


class SKILL_PT_bridge(bpy.types.Panel):
    bl_label = 'Blender Skill Bridge'
    bl_idname = 'SKILL_PT_bridge'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Skill'

    def draw(self, context):
        ui = self.layout

        def control(action, text):
            ui.operator('blender_skill.control', text=text).action = action

        if not bridge.directory:
            if bridge.issue:
                ui.label(text=bridge.issue, icon='ERROR')
            ui.label(text='Local agents can read this scene')
            control('connect', 'Connect Read Only')
            return
        ui.label(text='Instance: ' + bridge.directory.name[:8])
        if bridge.paused:
            control('resume', 'Resume Read Only')
        else:
            control('pause', 'Pause and Revoke')
            if bridge.owner or bridge.pending:
                remaining = max(0, int(bridge.expiry - time.monotonic()))
                if bridge.owner:
                    ui.label(text=f'Writer {bridge.owner[:8]} ({remaining}s)', icon='ERROR')
                else:
                    ui.label(text=f'Request {bridge.pending[:8]} ({remaining}s)')
                    ui.operator('blender_skill.approve', text='Review Python Access')
                control('revoke', 'Revoke / Reject')
            else:
                ui.label(text='Read Only')
        if bridge.last_snapshot:
            ui.operator('blender_skill.restore', text='Restore Last Checkpoint')
        control('disconnect', 'Disconnect')


CLASSES = (SKILL_OT_control, SKILL_OT_approve, SKILL_OT_restore, SKILL_PT_bridge)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_pre.append(disconnect)
    atexit.register(bridge.disconnect)


def unregister():
    disconnect()
    atexit.unregister(bridge.disconnect)
    bpy.app.handlers.load_pre.remove(disconnect)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
