# Background script contract

`run` launches a new Blender process with factory settings and automatic script execution disabled. It loads the optional `--input` first, then executes the explicit Python script. Blender receives `-- OUTPUT_DIR [user arguments...]`. The working directory is the newly created output directory; use absolute paths for other assets.

Minimal example for a **new** scene (`build.py`):

```python
import argparse
from pathlib import Path
import sys
import bpy

parser = argparse.ArgumentParser()
parser.add_argument('output', type=Path)
parser.add_argument('--width-mm', type=float, default=80)
args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0
bpy.ops.mesh.primitive_cube_add(size=1)
obj = bpy.context.object
obj.name = 'Block'
obj.dimensions = (args.width_mm / 1000, 0.04, 0.01)
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=str(args.output / 'model.blend'))
```

This snippet saves geometry only. For rendered views, use `scripts/plate.py` as a camera and lighting example. Keep the render rig in the saved file if the user needs to rerender it. For edits, **do not** reset factory settings inside the script. Read `scene.unit_settings.scale_length`; one Blender unit corresponds to `1000 * scale_length` millimeters under the metric convention. Ask about scale if a unitless scene has no documented convention. Save under a different filename with `bpy.ops.wm.save_as_mainfile`; avoid `save_mainfile()` on the source.

## Section measurements

For one upright object with an active orthographic or perspective camera, the optional upstream helper compares two projected cross sections, independently of the full bounding box. Load it inside a Blender job, passing the absolute helper path as the first extra argument after the output directory:

```python
from pathlib import Path
import json, runpy, sys

out, helper = sys.argv[sys.argv.index('--') + 1:]
measure = runpy.run_path(helper)['side_profile']
report = measure('Vessel', axis=(0, 0, 1), fractions=(0.1, 0.9))
Path(out, 'profile.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
```

Only use trusted helper paths. The bundled file is `references/upstream/side_profile.py`. Inspect `review`, `lateral`, and `axialExtentMM`. Match the camera, pixel aspect and full canvas before comparing to a photograph. Sections include hidden surfaces; the result cannot certify wall thickness, occlusion, or overall likeness. See the companion [license](upstream/LICENSE) and [notice](upstream/NOTICE.md).
