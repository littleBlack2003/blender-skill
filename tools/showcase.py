"""Build the V1.0 showcase with native JSON plans, then probe the saved scenes."""

import argparse
import json
from pathlib import Path
import runpy
import subprocess
import sys
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'skills' / 'blender-modeling' / 'scripts' / 'blender_cli.py'
# Visible mesh counts and retained Boolean helpers (not part of the product).
MODELS = {
    'tideway': (13, {'Wide vault tool', 'Small vault tool'}),
    'cove': (11, set()),
    'orbit': (17, {'Slot tool'}),
}


def probe_saved(root):
    """Read only. No plan arguments, construction results or rendered pixels as oracles."""
    import bpy
    from mathutils import Vector

    def load(name):
        path = root / name / 'model.blend'
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
        objects = bpy.context.scene.objects
        count, cutters = MODELS[name]
        if (len(objects) != count + len(cutters) or any(o.type != 'MESH' for o in objects)
                or {o.name for o in objects if not o.visible_get()} != cutters
                or {o.name for o in objects if o.hide_render} != cutters):
            raise ValueError(f'{name}: unexpected saved objects or cutter visibility')

    def ray(x, y, z, part=None, surface=None):
        # Omit y to look from the front; omit z to look down. Measure in world mm.
        scene = bpy.context.scene
        mm = 1000 * scene.unit_settings.scale_length
        origin, direction, axis = ((x, -1000, z), (0, 1, 0), 1) if y is None else (
            (x, y, 1000), (0, 0, -1), 2)
        hit, point, _, _, obj, _ = scene.ray_cast(
            bpy.context.evaluated_depsgraph_get(), Vector(origin) / mm, direction)
        actual = obj.name if hit else None
        measured = point[axis] * mm if hit else None
        if actual != part or (hit and abs(measured - surface) > 0.08):
            raise ValueError(f'From {origin} expected {part} at {surface} mm; got {actual} at {measured}')

    load('tideway')
    for x in range(-224, 225, 112):
        ray(x, None, 90)
        ray(x, None, 170)
        ray(x + 34, None, 148)
        ray(x, None, 175, 'Archivolts', -33.5)
        ray(x, None, 181, 'Great arcade', -30)
    for x in range(-252, 253, 56):
        ray(x, None, 225)
        ray(x, None, 265)
        ray(x, None, 267, 'Gallery', -15)
    ray(0, 0, None, 'Cornice', 284)
    for y in (-19, 19):
        ray(0, y, None, 'Copings', 311)

    load('cove')
    for i in range(5):
        ray(0, None, 492 + 88*i, 'Bolsters', 197 + 22*i)
        if i < 4:
            ray(0, None, 536 + 88*i)
    ray(0, None, 392, 'Seat piping', -300)
    ray(0, 0, None, 'Squab', 446)
    for x in (-328, 328):
        ray(x, 0, None, 'Arm rests', 650)
        ray(x, None, 400, 'Return frames', -238)
        ray(x + 10, None, 5.5, 'Glides', -164)  # avoid tangent to the runner

    load('orbit')
    ray(195, 0, None, 'Deck', 74)  # blind slot, not a through-cut
    ray(190, 0, None, 'Deck', 82)
    ray(195, -73, None, 'Fader', 94)
    for x in range(104, 180, 25):
        ray(x, -143, None, 'Transport keys', 90)
    ray(-48, 12, None, 'Spindle', 123.8)
    ray(-68, 12, None, 'Label', 111.8)
    for i in range(6):
        ray(-111 - 15*i, 12, None, 'Record', 110.425 - 0.4*i)
    ray(159, 100, None, 'Gimbal', 145)
    ray(159, 140, None, 'Counterweight', 149)
    ray(125, 22, None, 'Tonearm', 135)
    print('Saved-scene probes passed: tideway, cove, orbit')


def build(root, blender=None):
    launcher = runpy.run_path(str(CLI))
    exe = launcher['find_blender'](blender)
    root.mkdir(parents=True, exist_ok=False)
    for name in MODELS:
        start = perf_counter()
        out = root / name
        plan = ROOT / 'examples' / 'showcase' / f'{name}.json'
        cmd = [sys.executable, '-B', CLI, '--blender', exe, 'op', 'pipeline',
               '--args-file', plan, '--out', out]
        result = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE)
        if result.returncode:
            raise RuntimeError(f'{name}: see {out}\n{result.stdout[-2000:].decode(errors="replace")}')
        report = json.loads((out / 'operations.json').read_bytes())
        inspection = json.loads((out / 'inspection.json').read_bytes())
        stages = report['steps'][-3:]
        if (report['skipped'] or report['verdict'] != 'pass' or inspection['verdict'] != 'pass'
                or [s['op'] for s in stages] != ['mesh_audit', 'assembly_gate', 'animate_render']
                or any(s['verdict'] != 'pass' for s in stages)):
            raise ValueError(f'{name}: incomplete evidence in {out}')
        coverage = stages[1]['result']['coverage']
        pixels, = stages[2]['result']['measurements']['visible_pixels']
        print(f"{name}: Blender {report['blender']}, {coverage['met_expected']} interfaces, "
              f'{pixels} foreground pixels, inspected in {perf_counter() - start:.1f}s', flush=True)

    # One more factory process for all the feature tests; never save from it.
    cmd = launcher['blender_command'](exe, script=Path(__file__).resolve(), out=root)
    subprocess.run(cmd, cwd=root, check=True)


if __name__ == '__main__':
    if '--' in sys.argv:
        probe_saved(Path(sys.argv[sys.argv.index('--') + 1]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--out', required=True, type=Path, help='new directory for all three jobs')
        parser.add_argument('--blender', help='Blender executable (otherwise use CLI discovery)')
        args = parser.parse_args()
        build(args.out.resolve(), args.blender)
